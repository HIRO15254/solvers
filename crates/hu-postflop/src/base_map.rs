use crate::{Player, PostflopConfig, index::GameIndex};
use anyhow::Result;
use hu_engine::{NodeKind, PublicTree};
use nlh::iso::{Board, SuitPerm, all_suit_perms, permute_card, permute_combo, stabilizer};
use spot::{Code, SpotError};

fn incompatible(message: &'static str) -> SpotError {
    SpotError::new(Code::NLH003, "profile.freeze_upstream", message)
}

const DIFFERENT_TREE: &str = "freeze_upstream solution has a different tree";

#[derive(Clone, Copy, Default)]
struct Entry {
    node: u32,
    perm: u8,
}

/// Mapping from profiled nodes to base nodes. An empty vector is the identity.
/// Each non-identity entry occupies eight bytes per profiled node.
pub(crate) struct BaseMap {
    entries: Vec<Entry>,
}

impl BaseMap {
    pub fn new(
        base: &crate::artifact::LoadedSol,
        tree: &PublicTree,
        index: &GameIndex,
        config: &PostflopConfig,
    ) -> Result<Self, SpotError> {
        if base.config.board != config.board
            || base.config.scale != config.scale
            || base.config.pot != config.pot
            || base.config.effective_stack != config.effective_stack
            || Player::BOTH.into_iter().any(|seat| {
                base.game.index.hands.combos(seat) != index.hands.combos(seat)
                    || base.game.index.root_ranges[seat] != index.root_ranges[seat]
            })
        {
            return Err(incompatible(
                "freeze_upstream solution does not match tree or hand support",
            ));
        }
        let perms = all_suit_perms();
        let symmetry = |config: &PostflopConfig| -> Vec<SuitPerm> {
            perms
                .iter()
                .copied()
                .filter(|perm| {
                    (config.iso_merging || *perm == [0, 1, 2, 3])
                        && config
                            .profile_suit_perms
                            .as_ref()
                            .is_none_or(|p| p.contains(perm))
                        && (0..nlh::NUM_COMBOS).all(|combo| {
                            Player::BOTH.into_iter().all(|seat| {
                                config.ranges[seat].weight(combo)
                                    == config.ranges[seat].weight(permute_combo(perm, combo))
                            })
                        })
                })
                .collect()
        };
        let allowed = symmetry(&base.config);
        let current = symmetry(config);
        let view = crate::index::TreeView { tree, index };
        let old = base.view();
        if current.iter().all(|p| allowed.contains(p))
            && base.game.tree.nodes.len() == tree.nodes.len()
            && tree.nodes.iter().enumerate().all(|(id, node)| {
                let other = base.game.tree.node(id as u32);
                node.kind == other.kind
                    && node.player == other.player
                    && node.num_children == other.num_children
                    && (node.kind != NodeKind::Action
                        || view
                            .action_labels(id as u32)
                            .eq(old.action_labels(id as u32)))
                    && (node.kind != NodeKind::Chance
                        || (0..node.num_children as usize).all(|pos| {
                            view.deal_card(id as u32, pos) == old.deal_card(id as u32, pos)
                                && tree.deal(node, pos).weight
                                    == base.game.tree.deal(other, pos).weight
                        }))
            })
        {
            return Ok(Self {
                entries: Vec::new(),
            });
        }
        let mut entries = vec![Entry::default(); tree.nodes.len()];
        let mut board = config.board.clone();
        let mut walker = Walker {
            base,
            tree,
            view,
            allowed: &allowed,
            current: &current,
            perms: &perms,
            entries: &mut entries,
        };
        walker.walk(0, 0, [0, 1, 2, 3], &mut board)?;
        Ok(Self { entries })
    }

    pub fn is_stored(&self, base: &crate::artifact::LoadedSol, node: u32) -> bool {
        base.is_stored(self.base_node(node))
    }

    fn base_node(&self, node: u32) -> u32 {
        if self.entries.is_empty() {
            node
        } else {
            self.entries[node as usize].node
        }
    }

    pub fn strategy(
        &self,
        base: &crate::artifact::LoadedSol,
        node: u32,
    ) -> Result<Option<Vec<f32>>> {
        let base_node = self.base_node(node);
        if !base.is_stored(base_node) {
            return Ok(None);
        }
        let n = base.game.tree.node(base_node);
        let s = base.game.tree.storage_ref(n);
        let mut result = vec![0.0; s.num_actions as usize * s.num_hands as usize];
        if self.strategy_into(base, node, &mut result)? {
            Ok(Some(result))
        } else {
            Ok(None)
        }
    }

    /// Decode directly into the caller's profiled-order buffer without heap scratch.
    pub fn strategy_into(
        &self,
        base: &crate::artifact::LoadedSol,
        node: u32,
        out: &mut [f32],
    ) -> Result<bool> {
        let base_node = self.base_node(node);
        if !base.stored_strategy_into(base_node, out)? {
            return Ok(false);
        }
        if self.entries.is_empty() || self.entries[node as usize].perm == 0 {
            return Ok(true);
        }
        let perm = all_suit_perms()[self.entries[node as usize].perm as usize];
        let actor = base.game.tree.node(base_node).player;
        let hands = &base.game.index.hands;
        let combos = hands.combos(actor);
        let next = |i: usize| {
            hands
                .local(actor, permute_combo(&perm, combos[i] as usize))
                .expect("base symmetry preserves hand support")
        };
        // Each combo permutation is a short cycle. Rotate only its lowest
        // index, avoiding a visited bitmap or shared mutable scratch.
        for i in 0..combos.len() {
            let mut j = next(i);
            while j > i {
                j = next(j);
            }
            if j != i {
                continue;
            }
            for action in 0..out.len() / combos.len() {
                let row = &mut out[action * combos.len()..(action + 1) * combos.len()];
                let first = row[i];
                let mut current = i;
                loop {
                    let following = next(current);
                    if following == i {
                        row[current] = first;
                        break;
                    }
                    row[current] = row[following];
                    current = following;
                }
            }
        }
        Ok(true)
    }
}

struct Walker<'a> {
    base: &'a crate::artifact::LoadedSol,
    tree: &'a PublicTree,
    view: crate::index::TreeView<'a>,
    allowed: &'a [SuitPerm],
    current: &'a [SuitPerm],
    perms: &'a [SuitPerm; 24],
    entries: &'a mut [Entry],
}

impl Walker<'_> {
    fn walk(
        &mut self,
        node: u32,
        base_node: u32,
        perm: SuitPerm,
        board: &mut Vec<nlh::Card>,
    ) -> Result<(), SpotError> {
        let a = self.tree.node(node);
        let b = self.base.game.tree.node(base_node);
        if a.kind != b.kind || a.player != b.player {
            return Err(incompatible(DIFFERENT_TREE));
        }
        self.entries[node as usize] = Entry {
            node: base_node,
            perm: self.perms.iter().position(|p| *p == perm).unwrap() as u8,
        };
        match a.kind {
            NodeKind::Terminal => {}
            NodeKind::Action => {
                if a.num_children != b.num_children
                    || !self
                        .view
                        .action_labels(node)
                        .eq(self.base.view().action_labels(base_node))
                {
                    return Err(incompatible(DIFFERENT_TREE));
                }
                for pos in 0..a.num_children as u32 {
                    self.walk(a.first_child + pos, b.first_child + pos, perm, board)?;
                }
            }
            NodeKind::Chance => {
                let span = self.tree.storage_spans[node as usize];
                let base_span = self.base.game.tree.storage_spans[base_node as usize];
                // Runouts without decisions have no strategies to map; their
                // suit classes can differ even when both trees represent the same deals.
                if span.sref_start == span.sref_end && base_span.sref_start == base_span.sref_end {
                    return Ok(());
                }
                let base_board: Vec<_> = board
                    .iter()
                    .map(|&card| permute_card(&perm, card))
                    .collect();
                let stab = stabilizer(&Board::new(&base_board[..3], &base_board[3..]));
                let stab: Vec<_> = stab
                    .into_iter()
                    .filter(|p| self.allowed.contains(p))
                    .collect();
                // Only symmetries that stabilize this board can merge its
                // next cards. Compare them in the base board's coordinates.
                let current_stab = stabilizer(&Board::new(&board[..3], &board[3..]));
                let mut inverse = [0; 4];
                for (suit, &mapped) in perm.iter().enumerate() {
                    inverse[mapped as usize] = suit as u8;
                }
                for p in current_stab.iter().filter(|p| self.current.contains(p)) {
                    let conjugate = [
                        perm[p[inverse[0] as usize] as usize],
                        perm[p[inverse[1] as usize] as usize],
                        perm[p[inverse[2] as usize] as usize],
                        perm[p[inverse[3] as usize] as usize],
                    ];
                    if !stab.contains(&conjugate) {
                        return Err(incompatible(
                            "freeze_upstream base and current suit symmetry differ at a merged runout; keep the base profile's suit restrictions in the current profile, or solve a new base with matching suit symmetry",
                        ));
                    }
                }
                let old_view = self.base.view();
                let mut weights = vec![0.0f32; b.num_children as usize];
                let mut skipped_weight = 0.0f32;
                for pos in 0..a.num_children as usize {
                    let child = a.first_child + pos as u32;
                    let weight = self.tree.deal(a, pos).weight;
                    let Some(card) = self.view.deal_card(node, pos) else {
                        let span = self.tree.storage_spans[child as usize];
                        if span.sref_start != span.sref_end {
                            return Err(incompatible(DIFFERENT_TREE));
                        }
                        skipped_weight += weight;
                        continue;
                    };
                    let mapped = permute_card(&perm, card);
                    let found = (0..b.num_children as usize).find_map(|j| {
                        let rep = old_view.deal_card(base_node, j)?;
                        stab.iter()
                            .find(|p| permute_card(p, mapped) == rep)
                            .map(|p| (j, *p))
                    });
                    let Some((j, next)) = found else {
                        return Err(incompatible(DIFFERENT_TREE));
                    };
                    weights[j] += weight;
                    let composed = [
                        next[perm[0] as usize],
                        next[perm[1] as usize],
                        next[perm[2] as usize],
                        next[perm[3] as usize],
                    ];
                    board.push(card);
                    self.walk(child, b.first_child + j as u32, composed, board)?;
                    board.pop();
                }
                let mut old_skipped = 0.0f32;
                for (j, &weight) in weights.iter().enumerate() {
                    let expected = self.base.game.tree.deal(b, j).weight;
                    if old_view.deal_card(base_node, j).is_none() {
                        old_skipped += expected;
                    } else if (weight - expected).abs() > 1e-6 {
                        return Err(incompatible(DIFFERENT_TREE));
                    }
                }
                if (skipped_weight - old_skipped).abs() > 1e-6 {
                    return Err(incompatible(DIFFERENT_TREE));
                }
            }
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::AtomicBool;
    use std::time::Duration;

    fn relock_cyclic_base(board: &str) -> Result<()> {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("spot.toml");
        let sol = dir.path().join("base.sol");
        let input = TURN
            .replace("2s 7s Ks 4s", board)
            .replace("max_iterations = 20", "max_iterations = 1")
            .replace("check_every = 20", "check_every = 1");
        let base_input = format!(
            "{input}\n[[profile.lock]]\nnode = 'root'\nhands = 'AcKd,AdKh,AhKc'\nstrategy = {{ check = 1.0 }}\n"
        );
        let p = crate::prepare::prepare(&base_input, &path)?;
        crate::run::run(
            crate::run::RunRequest {
                prepared: &p,
                checkpoint: &dir.path().join("base.ckpt"),
                solution: &sol,
                state: None,
                evaluation_history: vec![],
                elapsed_before: Duration::ZERO,
                cancel: &AtomicBool::new(false),
            },
            &mut |_| Ok(()),
            &mut |_| {},
        )?;
        let relock = format!(
            "{input}\n[profile]\nfreeze_upstream = {{ solution = '{}' }}\n[[profile.lock]]\nnode = 'xx[?]x'\nstrategy = {{ check = 1.0 }}\n",
            sol.display()
        );
        let p = crate::prepare::prepare(&relock, &path)?;
        crate::run::build_profiled(&p)?;
        Ok(())
    }

    #[test]
    fn rejects_cyclic_base_symmetry_at_merged_runout() {
        let error = relock_cyclic_base("2s 7s Ks 4s").unwrap_err();
        assert!(format!("{error:#}").contains("base and current suit symmetry differ"));
    }

    #[test]
    fn maps_cyclic_base_when_board_has_no_suit_merging() {
        relock_cyclic_base("2s 7h Ks 4d").unwrap();
    }

    const TURN: &str = r#"
schema = "solvers.nlh/v1"
[table]
players = 2
stack = 21
[spot]
line = "BTN c, BB x / BB x, BTN x"
board = "2s 7s Ks 4s"
[ranges]
BB = "AK,44"
BTN = "AK,44"
[tree]
script = "turn { checkdown } river { replace bet [50%] } river when aggressions >= 1 { remove raise }"
[solver]
storage = "f32"
[solver.stop]
max_iterations = 20
check_every = 20
[run]
memory = "1GiB"
threads = 1
"#;

    #[test]
    fn maps_suit_restricted_tree_with_all_in_runouts() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("spot.toml");
        let sol = dir.path().join("base.sol");
        let input = TURN
            .replace("turn { checkdown }", "turn { replace bet [a] }")
            .replace("max_iterations = 20", "max_iterations = 1")
            .replace("check_every = 20", "check_every = 1");
        let p = crate::prepare::prepare(&input, &path).unwrap();
        crate::run::run(
            crate::run::RunRequest {
                prepared: &p,
                checkpoint: &dir.path().join("base.ckpt"),
                solution: &sol,
                state: None,
                evaluation_history: vec![],
                elapsed_before: Duration::ZERO,
                cancel: &AtomicBool::new(false),
            },
            &mut |_| Ok(()),
            &mut |_| {},
        )
        .unwrap();
        let base = crate::artifact::load_sol(&sol, 0, None).unwrap();
        let profiled = format!(
            "{input}\n[profile]\nfreeze_upstream = {{ solution = '{}' }}\n[[profile.lock]]\nnode = 'xx[?]x'\nhands = '4c4h'\nstrategy = {{ check = 1.0 }}\n",
            sol.display()
        );
        let p = crate::prepare::prepare(&profiled, &path).unwrap();
        let (game, index, _) = crate::run::build_profiled(&p).unwrap();
        let map = BaseMap::new(&base, &game.tree, &index, &p.config).unwrap();
        let view = crate::index::TreeView {
            tree: &game.tree,
            index: &index,
        };
        assert!(game.tree.nodes.iter().enumerate().any(|(id, node)| {
            let span = game.tree.storage_spans[id];
            node.kind == NodeKind::Chance
                && span.sref_start == span.sref_end
                && (0..node.num_children as usize)
                    .any(|pos| view.deal_card(id as u32, pos).is_some())
                && (0..node.num_children as usize)
                    .any(|pos| view.deal_card(id as u32, pos).is_none())
        }));
        for (id, node) in game.tree.nodes.iter().enumerate() {
            if node.kind == NodeKind::Action {
                assert!(map.strategy(&base, id as u32).unwrap().is_some());
            }
        }
    }

    #[test]
    fn every_mapped_action_reindexes_the_base_strategy() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("spot.toml");
        let sol = dir.path().join("base.sol");
        let p = crate::prepare::prepare(TURN, &path).unwrap();
        crate::run::run(
            crate::run::RunRequest {
                prepared: &p,
                checkpoint: &dir.path().join("base.ckpt"),
                solution: &sol,
                state: None,
                evaluation_history: vec![],
                elapsed_before: Duration::ZERO,
                cancel: &AtomicBool::new(false),
            },
            &mut |_| Ok(()),
            &mut |_| {},
        )
        .unwrap();
        let base = crate::artifact::load_sol(&sol, 0, None).unwrap();
        let input = format!(
            "{TURN}\n[profile]\nfreeze_upstream = {{ solution = '{}' }}\n[[profile.lock]]\nnode = 'xx[?]x'\nhands = '4c4h'\nstrategy = {{ check = 1.0 }}\n",
            sol.display()
        );
        let p = crate::prepare::prepare(&input, &path).unwrap();
        let (game, index, _) = crate::run::build_profiled(&p).unwrap();
        let map = BaseMap::new(&base, &game.tree, &index, &p.config).unwrap();
        assert_eq!(std::mem::size_of::<Entry>(), 8);
        assert!(map.entries.iter().any(|entry| entry.perm != 0));
        for (id, node) in game.tree.nodes.iter().enumerate() {
            if node.kind != NodeKind::Action {
                continue;
            }
            let entry = map.entries[id];
            let source = base.stored_strategy(entry.node).unwrap().unwrap();
            let actual = map.strategy(&base, id as u32).unwrap().unwrap();
            let hands = &index.hands;
            let combos = hands.combos(node.player);
            let perm = all_suit_perms()[entry.perm as usize];
            for (i, &combo) in combos.iter().enumerate() {
                let j = hands
                    .local(node.player, permute_combo(&perm, combo as usize))
                    .unwrap();
                for action in 0..node.num_children as usize {
                    assert_eq!(
                        actual[action * combos.len() + i],
                        source[action * combos.len() + j]
                    );
                }
            }
        }
        let mut checked = 0;
        for (id, node) in game.tree.nodes.iter().enumerate() {
            if node.kind != NodeKind::Chance {
                continue;
            }
            let other = base.game.tree.node(map.entries[id].node);
            let mut weights = vec![0.0f32; other.num_children as usize];
            for pos in 0..node.num_children as usize {
                let child = node.first_child + pos as u32;
                assert_eq!(game.tree.node(child).kind, NodeKind::Action);
                let mapped = map.entries[child as usize].node;
                weights[(mapped - other.first_child) as usize] += game.tree.deal(node, pos).weight;
            }
            for (pos, weight) in weights.into_iter().enumerate() {
                assert!((weight - base.game.tree.deal(other, pos).weight).abs() < 1e-6);
                checked += 1;
            }
        }
        assert!(checked > 0);
    }
}
