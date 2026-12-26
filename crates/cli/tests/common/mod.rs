use std::path::Path;

use mw_preflop::mwsol::{
    MwsolStorage, TrunkEvaluation, TrunkSolutionMetadata, ValueProviders, write_trunk_mwsol_with,
};
use mw_preflop::trunk::l0::{FlopProvider, FlopValues, Profile, Tree, game_from_config};
use mw_preflop::trunk::l1::SeatEvaluation;
use mw_preflop::trunk_solution::{TrunkSolutionIdentity, make_trunk_solution};

pub const PREFLOP: &str = r#"schema = 'solvers.nlh/v1'
[table]
players = 3
stack = 3
[ranges]
BTN = 'AA,KK,QQ'
SB = 'AA,KK,QQ'
BB = 'AA,KK,QQ'
[tree]
script = 'preflop { replace raise [2x, 2.5x] } flop, turn, river { checkdown } preflop when aggressions >= 1 { remove raise }'
[solver]
bunching = false
[solver.stop]
max_iterations = 2
check_every = 1
[solver.leaves]
boards = 2
eval_boards = 2
first_pass_iterations = 1
[solver.values]
three_way = 'checkdown'
[run]
threads = 1
memory = '2GiB'
"#;

/// Write a uniform policy with fixture evaluation metrics and optional action values.
#[allow(dead_code)] // Not used by every integration test that imports this module.
pub fn write_uniform_trunk_solution(path: &Path, raw: &str) -> [u8; 32] {
    write_uniform_solution(path, raw, true, false)
}

#[allow(dead_code)] // Not used by every integration test that imports this module.
pub fn write_uniform_trunk_solution_without_evaluation(path: &Path, raw: &str) -> [u8; 32] {
    write_uniform_solution(path, raw, false, false)
}

#[allow(dead_code)] // Only the bundled Preflop export test needs a partial artifact.
pub fn write_uniform_trunk_solution_without_root_fold(path: &Path, raw: &str) {
    write_uniform_solution(path, raw, true, true);
}

fn write_uniform_solution(
    path: &Path,
    raw: &str,
    store_evaluation: bool,
    omit_root_fold: bool,
) -> [u8; 32] {
    let prepared = mw_preflop::prepare::prepare(raw, path).unwrap();
    let settings = &prepared.lowered.trunk;
    let flop = FlopValues {
        two_way: settings.values.two_way,
        three_way: settings.values.three_way,
        four_plus: settings.values.four_plus,
    };
    let game = game_from_config(&prepared.effective, path).unwrap();
    let tree = Tree::build_with(&game, flop).unwrap();
    let mut solution = make_trunk_solution(
        &prepared.effective,
        &game,
        &tree,
        &Profile::uniform(&tree),
        None,
        TrunkSolutionIdentity {
            algorithm_fingerprint: [1; 32],
            abstraction_fingerprint: [2; 32],
            configuration_fingerprint: [3; 32],
            stop_status: "max-iterations".into(),
        },
    )
    .unwrap();
    if omit_root_fold {
        let fold = solution
            .histories
            .iter()
            .find(|edge| edge.parent == [0; 16] && edge.action_index == 0)
            .unwrap()
            .key;
        solution
            .strategies
            .retain(|block| block.key.history != fold);
    }
    let mut action_ev = false;
    if store_evaluation && prepared.lowered.output.action_ev {
        for block in &mut solution.strategies {
            let offset = match block.key.bucket_path[0] {
                0 => -1.0, // AA
                14 => 2.0, // KK
                _ => continue,
            };
            block.action_ev = (0..block.actions.len())
                .map(|a| a as f32 + offset)
                .collect();
            action_ev = true;
        }
    }
    let evaluation = store_evaluation.then(|| TrunkEvaluation {
        nash_conv: 0.0,
        held_nash_conv: 0.0,
        auxiliary_nash_conv: 0.0,
        auxiliary_held_nash_conv: 0.0,
        seats: (0..solution.public_states[0].remaining_stacks_chips.len())
            .map(|seat| SeatEvaluation {
                seat,
                value: 0.0,
                value_a: 0.0,
                value_b: 0.0,
                best_response: 0.0,
                gain: 0.0,
                held_a_to_b: 0.0,
                held_b_to_a: 0.0,
                held_gain: 0.0,
                auxiliary_best_response: 0.0,
                auxiliary_gain: 0.0,
                auxiliary_held_a_to_b: 0.0,
                auxiliary_held_b_to_a: 0.0,
                auxiliary_held_gain: 0.0,
                l1_reach_share: 0.0,
                telescoping_residual: 0.0,
                auxiliary_telescoping_residual: 0.0,
            })
            .collect(),
        seconds: 0.0,
    });
    let metadata = TrunkSolutionMetadata {
        action_ev,
        iterations: settings.stop.max_iterations,
        pass1_iterations: 0,
        evaluation,
        wall_secs: 0.0,
        evaluation_boards: settings.leaves.eval_boards as usize,
        evaluation_seed: 0,
        card_spec: "uniform integration fixture".into(),
        leaf_groups: settings.leaves.leaf_groups.clone(),
        pass1_profile_hash: None,
        flop_groups_id: "none".into(),
        ehs2_hash: None,
        source_identity: [4; 32],
        t2_hash: [5; 32],
        t3_hash: [6; 32],
        t3_samples: 4096,
        t3_seed: 0,
        k4_samples: 256,
        k4_min_samples: 16,
        alpha: 1.5,
        beta: 1.0,
        gamma: 2.0,
        eval_every: 1,
        value_providers: ValueProviders {
            flop,
            turn: FlopProvider::Joint,
            river: FlopProvider::Joint,
        },
    };
    write_trunk_mwsol_with(path, &solution, &metadata, MwsolStorage::F32).unwrap();
    solution.config_fingerprint
}
