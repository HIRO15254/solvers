//! Pack the trunk's preflop class profile and public tree into a solution.
use crate::metrics::MULTIWAY_SCHEMA_VERSION;
use crate::mwsol::{
    MultiwayHistoryNode, MultiwayPublicAction, MultiwayPublicState, MultiwaySolution,
    MultiwayStrategyBlock, MultiwayStrategyKey,
};
use crate::{HoldemGame, Street};
use anyhow::Result;

fn public_action(action: &crate::Action) -> MultiwayPublicAction {
    match action {
        crate::Action::Fold => MultiwayPublicAction::Fold,
        crate::Action::Check => MultiwayPublicAction::Check,
        crate::Action::Call { amount, all_in } => MultiwayPublicAction::Call {
            amount_chips: amount.raw(),
            all_in: *all_in,
        },
        crate::Action::BetTo {
            to,
            all_in,
            full_raise,
        } => MultiwayPublicAction::BetTo {
            amount_chips: to.raw(),
            all_in: *all_in,
            full_raise: *full_raise,
        },
        crate::Action::RaiseTo {
            to,
            all_in,
            full_raise,
        } => MultiwayPublicAction::RaiseTo {
            amount_chips: to.raw(),
            all_in: *all_in,
            full_raise: *full_raise,
        },
    }
}

/// Fingerprints and completion status supplied by the trunk runner.
pub struct TrunkSolutionIdentity {
    pub algorithm_fingerprint: [u8; 32],
    pub abstraction_fingerprint: [u8; 32],
    pub configuration_fingerprint: [u8; 32],
    pub stop_status: String,
}

/// Convert a class profile and its actual betting tree into a preflop artifact.
/// Boundary states are retained but have no postflop decisions or strategies.
pub fn make_trunk_solution(
    config_toml: &str,
    game: &HoldemGame,
    tree: &crate::trunk::l0::Tree,
    profile: &crate::trunk::l0::Profile,
    action_values: Option<&crate::trunk::l1::ActionValues>,
    identity: TrunkSolutionIdentity,
) -> Result<MultiwaySolution> {
    anyhow::ensure!(
        tree.game_fingerprint == game.game_fingerprint(),
        "tree/game mismatch"
    );
    anyhow::ensure!(!tree.nodes.is_empty(), "empty preflop tree");
    let mut pending = vec![(0usize, game.root_state())];
    let mut histories = Vec::new();
    let mut public_states = Vec::with_capacity(tree.nodes.len());
    let mut strategies = Vec::new();
    while let Some((index, state)) = pending.pop() {
        let node = &tree.nodes[index];
        let actions = if node.actor.is_some() {
            game.legal_actions(&state)
        } else {
            Vec::new()
        };
        let public_actions: Vec<_> = actions.iter().map(public_action).collect();
        anyhow::ensure!(
            node.labels
                == public_actions
                    .iter()
                    .map(MultiwayPublicAction::label)
                    .collect::<Vec<_>>()
                && actions.len() == node.children.len(),
            "preflop tree actions differ from game"
        );
        public_states.push(MultiwayPublicState {
            history: node.history.0,
            street: state.street.index() as u8,
            actor: node.actor.map(|actor| actor as u8),
            pot_chips: state.pot_size().raw(),
            remaining_stacks_chips: state
                .seats
                .iter()
                .map(|seat| seat.remaining.raw())
                .collect(),
            legal_actions: public_actions,
        });
        if let Some(actor) = node.actor {
            anyhow::ensure!(
                state.street == Street::Preflop && game.actor(&state) == Some(actor),
                "preflop decision mismatch"
            );
            let active_opponents = state.non_folded_mask().len().saturating_sub(1) as u8;
            for class in 0..169 {
                if profile.is_defaulted(index, class) {
                    continue;
                }
                let action_ev = action_values
                    .map(|values| values.row(tree, index, class))
                    .filter(|row| row[0].is_finite())
                    .map_or_else(Vec::new, <[f32]>::to_vec);
                strategies.push(MultiwayStrategyBlock {
                    key: MultiwayStrategyKey {
                        history: node.history.0,
                        actor: actor as u8,
                        street: 0,
                        active_opponents,
                        bucket_path: [class as u32, u32::MAX, u32::MAX, u32::MAX],
                    },
                    actions: node.labels.clone(),
                    action_ev,
                    probabilities: profile
                        .row(tree, index, class)
                        .iter()
                        .map(|&p| p as f32)
                        .collect(),
                });
            }
            for (action_index, &child_index) in node.children.iter().enumerate().rev() {
                let child = &tree.nodes[child_index];
                anyhow::ensure!(
                    child.parent == Some((index, action_index))
                        && child.history == node.history.child(actor, action_index),
                    "invalid preflop edge"
                );
                histories.push(MultiwayHistoryNode {
                    key: child.history.0,
                    parent: node.history.0,
                    actor: actor as u8,
                    action_index: action_index as u32,
                    action: node.labels[action_index].clone(),
                });
                pending.push((
                    child_index,
                    game.next_state_with(&state, &actions, action_index),
                ));
            }
        }
    }
    anyhow::ensure!(
        public_states.len() == tree.nodes.len(),
        "disconnected preflop tree"
    );
    histories.sort_by_key(|entry| entry.key);
    public_states.sort_by_key(|entry| entry.history);
    strategies.sort_by_key(|entry| entry.key);
    Ok(MultiwaySolution {
        schema_version: MULTIWAY_SCHEMA_VERSION,
        config_toml: config_toml.to_owned(),
        config_fingerprint: runfiles::config_hash(config_toml.as_bytes()),
        game_fingerprint: game.game_fingerprint(),
        algorithm_fingerprint: identity.algorithm_fingerprint,
        abstraction_fingerprint: identity.abstraction_fingerprint,
        configuration_fingerprint: identity.configuration_fingerprint,
        stop_status: identity.stop_status,
        bb_chips: game.config().nominal_big_blind.raw(),
        histories,
        public_states,
        strategies,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::Path;
    const SMOKE: &str = include_str!("../tests/fixtures/preflop_multiway_v1_3max_smoke.toml");
    #[test]
    fn trunk_solution_roundtrips_preflop_profile_and_public_tree() {
        use crate::mwsol::{
            MwSolReader, MwsolStorage, TrunkSolutionMetadata, write_trunk_mwsol_with,
        };
        use crate::trunk::l0::{FlopValues, Profile, Tree, game_from_config};

        let game = game_from_config(SMOKE, Path::new("smoke.toml")).unwrap();
        let tree = Tree::build_with(&game, FlopValues::CHECKDOWN).unwrap();
        let profile = Profile::uniform(&tree);
        let solution = make_trunk_solution(
            SMOKE,
            &game,
            &tree,
            &profile,
            None,
            TrunkSolutionIdentity {
                algorithm_fingerprint: [1; 32],
                abstraction_fingerprint: [2; 32],
                configuration_fingerprint: [3; 32],
                stop_status: "max-iterations".into(),
            },
        )
        .unwrap();
        assert_eq!(solution.public_states.len(), tree.nodes.len());
        assert_eq!(solution.histories.len() + 1, tree.nodes.len());
        assert!(
            solution
                .strategies
                .iter()
                .all(|block| block.key.street == 0)
        );
        let metadata = TrunkSolutionMetadata {
            action_ev: false,
            iterations: 42,
            pass1_iterations: 10,
            evaluation: None,
            wall_secs: 1.0,
            evaluation_boards: 8,
            evaluation_seed: 9,
            card_spec: "test".into(),
            leaf_groups: "none".into(),
            pass1_profile_hash: None,
            flop_groups_id: "none".into(),
            ehs2_hash: None,
            source_identity: [4; 32],
            t2_hash: [5; 32],
            t3_hash: [6; 32],
            t3_samples: 4096,
            t3_seed: 0,
            k4_samples: crate::trunk::K4_SAMPLES,
            k4_min_samples: crate::trunk::K4_MIN_SAMPLES,
            eval_seed: 9,
            alpha: 1.5,
            beta: 1.0,
            gamma: 2.0,
            eval_every: 10,
            value_providers: crate::mwsol::ValueProviders::new(crate::trunk::l0::FlopValues {
                three_way: crate::trunk::l0::FlopProvider::Solve,
                ..crate::trunk::l0::FlopValues::JOINT
            }),
        };
        let dir = tempfile::tempdir().unwrap();
        for storage in [MwsolStorage::F32, MwsolStorage::U16] {
            let path = dir.path().join("solution.mwsol");
            write_trunk_mwsol_with(&path, &solution, &metadata, storage).unwrap();
            let mut reader = MwSolReader::open(&path).unwrap();
            assert_eq!(reader.format_version(), crate::mwsol::MWSOL_FORMAT_VERSION);
            assert_eq!(&reader.metadata().trunk, &metadata);
            assert_eq!(reader.metadata().public_states, solution.public_states);
            let mut imported = Profile::missing(&tree);
            let mut offset = 0;
            while offset < reader.strategy_count() {
                let page = reader.read_strategy_page(offset, 128).unwrap();
                imported.apply_blocks(&tree, &page.strategies).unwrap();
                offset += page.strategies.len();
            }
            for (index, node) in tree.nodes.iter().enumerate() {
                if node.actor.is_some() {
                    for class in 0..169 {
                        assert!(!imported.is_defaulted(index, class));
                        for (a, b) in imported
                            .row(&tree, index, class)
                            .iter()
                            .zip(profile.row(&tree, index, class))
                        {
                            assert!((a - b).abs() < 0.0001);
                        }
                    }
                }
            }
        }
    }
}
