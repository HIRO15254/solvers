//! Frozen-profile subtree traversal with whole-tree reporting.
use crate::index::GameIndex;
use crate::profile::LineTarget;
use anyhow::Result;
use hu_engine::{NodeKind, Solver, Storage, SubtreeRoot, TerminalEvaluator};
use nlh::{PerPlayer, Player};
use std::collections::BTreeSet;

/// The selected execution scope, retained in run.json but not in legacy .sol metadata.
#[derive(Clone, Debug)]
pub struct SolveScope {
    pub scope: &'static str,
    pub subtree_roots: usize,
    pub fallback_reason: Option<&'static str>,
}

pub(crate) struct SubtreeSolve {
    roots: Vec<SubtreeRoot>,
    outside_ev: PerPlayer<f64>,
    outside_gain: PerPlayer<f64>,
    /// `freeze_upstream.line` only: one entry per root, in the same order.
    lines: Vec<Line>,
}

struct Line {
    target: LineTarget,
    /// Share of all deals that reach the line node with the entry reaches.
    weight: f64,
}

/// One line of a `freeze_upstream.line` solve (NL8). The values hold on the
/// condition that every hand arriving at `parent` takes `action`.
#[derive(Clone, Debug, serde::Serialize)]
pub struct LineReport {
    pub parent: String,
    pub action: String,
    pub node: String,
    /// Pot at the line node, in BB.
    pub pot_bb: f64,
    /// Share of all deals that reach the line node under the condition.
    pub reach: f64,
    /// NashConv / 2 below the line node given that it is reached, in the run's utility unit.
    pub exploitability: f64,
    /// The stop threshold for `exploitability`; absent without a stop target.
    pub target: Option<f64>,
}

impl LineReport {
    /// Exploitability over its stop threshold; at most 1 once the line has converged.
    pub fn ratio(&self) -> Option<f64> {
        self.target.map(|target| self.exploitability / target)
    }
}

/// Construct the maximal disjoint profile entries and their frozen entry reaches.
pub fn roots<S: Storage>(
    solver: &Solver<crate::PostflopEvaluator, S>,
    index: &GameIndex,
    targets: &BTreeSet<hu_engine::NodeId>,
) -> Vec<SubtreeRoot> {
    let game = solver.game();
    let tree = &game.tree;
    targets
        .iter()
        .filter_map(|&node| {
            let path = hu_engine::path_from_root(&index.parents, node);
            if path[..path.len() - 1].iter().any(|id| targets.contains(id)) {
                return None;
            }
            let reach = hu_engine::reach_on_path(
                tree,
                PerPlayer::new(
                    game.root_ranges[Player::P0].as_slice(),
                    game.root_ranges[Player::P1].as_slice(),
                ),
                &path,
                |id, _, out| out.copy_from_slice(&solver.average_strategy_at(id)),
            );
            let mut chance_weight = 1.0;
            let mut chance_depth = 0;
            for hop in path.windows(2) {
                let parent = tree.node(hop[0]);
                if parent.kind == NodeKind::Chance {
                    chance_depth += 1;
                    chance_weight *= f64::from(
                        tree.deal(parent, (hop[1] - parent.first_child) as usize)
                            .weight,
                    );
                }
            }
            Some(SubtreeRoot {
                node,
                reach,
                chance_weight,
                chance_depth,
            })
        })
        .collect()
}

fn subtree_values<S: Storage>(
    solver: &Solver<crate::PostflopEvaluator, S>,
    roots: &[SubtreeRoot],
) -> (PerPlayer<f64>, PerPlayer<f64>) {
    let mut ev = PerPlayer::new(0.0, 0.0);
    let mut gain = PerPlayer::new(0.0, 0.0);
    for value in solver.subtree_values(roots) {
        for p in Player::BOTH {
            ev[p] += value[p].0;
            gain[p] += value[p].1 - value[p].0;
        }
    }
    (ev, gain)
}

impl SubtreeSolve {
    pub fn step<S: Storage>(
        &self,
        solver: &mut Solver<crate::PostflopEvaluator, S>,
        iterations: u64,
    ) {
        for _ in 0..iterations {
            solver.step_subtrees(&self.roots);
        }
    }
    pub fn evaluate<S: Storage>(
        &self,
        solver: &Solver<crate::PostflopEvaluator, S>,
    ) -> (PerPlayer<f64>, PerPlayer<f64>) {
        let (ev, gain, _) = self.evaluate_lines(solver, None);
        (ev, gain)
    }

    /// Whether this solve stops on its lines instead of the whole tree.
    pub fn has_lines(&self) -> bool {
        !self.lines.is_empty()
    }

    /// Whole-tree EV and gain as in `evaluate`, plus every line's conditional
    /// exploitability from the same value pass. `target` is the whole-tree
    /// threshold; `pot_relative` scales it by each line's pot over the root pot.
    pub fn evaluate_lines<S: Storage>(
        &self,
        solver: &Solver<crate::PostflopEvaluator, S>,
        target: Option<(f64, bool)>,
    ) -> (PerPlayer<f64>, PerPlayer<f64>, Vec<LineReport>) {
        let values = solver.subtree_values(&self.roots);
        // Same summation order as before lines existed: the roots first, then the outside.
        let mut ev = PerPlayer::new(0.0, 0.0);
        let mut gain = PerPlayer::new(0.0, 0.0);
        for value in &values {
            for p in Player::BOTH {
                ev[p] += value[p].0;
                gain[p] += value[p].1 - value[p].0;
            }
        }
        let ev = PerPlayer::new(
            self.outside_ev[Player::P0] + ev[Player::P0],
            self.outside_ev[Player::P1] + ev[Player::P1],
        );
        let gain = PerPlayer::new(
            self.outside_gain[Player::P0] + gain[Player::P0],
            self.outside_gain[Player::P1] + gain[Player::P1],
        );
        let lines = self
            .lines
            .iter()
            .zip(&values)
            .map(|(line, value)| {
                let gain: f64 = Player::BOTH
                    .into_iter()
                    .map(|p| value[p].1 - value[p].0)
                    .sum();
                LineReport {
                    parent: line.target.parent_history.clone(),
                    action: line.target.action.clone(),
                    node: line.target.history.clone(),
                    pot_bb: line.target.pot_bb,
                    reach: line.weight,
                    exploitability: gain / 2.0 / line.weight,
                    target: target.map(|(target, pot_relative)| {
                        if pot_relative {
                            target * line.target.pot_ratio
                        } else {
                            target
                        }
                    }),
                }
            })
            .collect();
        (ev, gain, lines)
    }
}

/// Attach the lines to their entry roots and measure each line's deal share.
fn lines_for<S: Storage>(
    solver: &Solver<crate::PostflopEvaluator, S>,
    roots: &[SubtreeRoot],
    lines: &[LineTarget],
) -> Result<Vec<Line>> {
    if lines.is_empty() {
        return Ok(Vec::new());
    }
    let game = solver.game();
    assert_eq!(roots.len(), lines.len(), "one entry root per line");
    roots
        .iter()
        .zip(lines)
        .map(|(root, line)| {
            assert_eq!(root.node, line.node, "lines are ordered by node");
            let mut mass = vec![0.0f32; root.reach[Player::P0].len()];
            game.evaluator.compat_mass(
                line.space,
                Player::P0,
                &root.reach[Player::P1],
                &mut mass,
            );
            let joint: f64 = root.reach[Player::P0]
                .iter()
                .zip(&mass)
                .map(|(&reach, &mass)| f64::from(reach) * f64::from(mass))
                .sum();
            let weight = root.chance_weight * joint / game.normalizer;
            if !(weight.is_finite() && weight > 0.0) {
                anyhow::bail!(
                    "NLH003: profile: freeze_upstream.line: no hand reaches {:?} under the base solution",
                    line.parent_history
                );
            }
            Ok(Line {
                target: line.clone(),
                weight,
            })
        })
        .collect()
}
/// Select maximal targeted subtrees before allocating CFR storage.
/// With `lines` (`freeze_upstream.line`) the roots are the line nodes instead:
/// the subtree below each locked action, also when the locked node is the root.
pub(crate) fn select_roots(
    tree: &hu_engine::PublicTree,
    index: &GameIndex,
    summary: &crate::profile::ProfileSummary,
    lines: &[LineTarget],
    base: &crate::artifact::LoadedSol,
    map: &crate::base_map::BaseMap,
) -> std::result::Result<Vec<u32>, &'static str> {
    let roots: Vec<_> = if lines.is_empty() {
        let targets: BTreeSet<_> = summary
            .resolved_nodes
            .iter()
            .filter(|n| !matches!(n.kind, crate::profile::ResolvedNodeKind::Frozen))
            .map(|n| n.node)
            .collect();
        if targets.is_empty() {
            return Err("no-targets");
        }
        if targets.contains(&0) {
            return Err("root-target");
        }
        targets
            .iter()
            .copied()
            .filter(|&node| {
                let path = hu_engine::path_from_root(&index.parents, node);
                !path[..path.len() - 1].iter().any(|id| targets.contains(id))
            })
            .collect()
    } else {
        lines.iter().map(|line| line.node).collect()
    };
    let mut spans: Vec<_> = roots
        .iter()
        .map(|&node| {
            let span = tree.storage_spans[node as usize];
            (span.sref_start, span.sref_end)
        })
        .collect();
    spans.sort_unstable();
    for (id, node) in tree.nodes.iter().enumerate() {
        if node.kind != NodeKind::Action {
            continue;
        }
        let s = tree.storage_ref(node).index;
        let i = spans.partition_point(|&(start, _)| start <= s);
        let inside = i != 0 && s < spans[i - 1].1;
        if !inside && !map.is_stored(base, id as u32) {
            return Err("missing-base-strategy");
        }
    }
    Ok(roots)
}

/// Calculate the frozen residual using a solver with streamed outside averages.
/// Runs before checkpoint restoration so resumed solves use the same baseline.
/// With `lines` the outside residual never forces a whole-tree solve: the stop
/// condition is each line's own exploitability, which the outside cannot change.
pub(crate) fn prepare_compact<S: Storage>(
    solver: &Solver<crate::PostflopEvaluator, S>,
    index: &GameIndex,
    summary: &crate::profile::ProfileSummary,
    lines: &[LineTarget],
    target: Option<f64>,
) -> Result<Option<SubtreeSolve>> {
    let targets = if lines.is_empty() {
        summary
            .resolved_nodes
            .iter()
            .filter(|n| !matches!(n.kind, crate::profile::ResolvedNodeKind::Frozen))
            .map(|n| n.node)
            .collect()
    } else {
        lines.iter().map(|line| line.node).collect()
    };
    let roots = roots(solver, index, &targets);
    let lines = lines_for(solver, &roots, lines)?;
    let (full_ev, full_gain) = solver.evaluate();
    let (part_ev, part_gain) = subtree_values(solver, &roots);
    let outside_ev = PerPlayer::new(
        full_ev[Player::P0] - part_ev[Player::P0],
        full_ev[Player::P1] - part_ev[Player::P1],
    );
    let outside_gain = PerPlayer::new(
        full_gain[Player::P0] - part_gain[Player::P0],
        full_gain[Player::P1] - part_gain[Player::P1],
    );
    if lines.is_empty()
        && target.is_some_and(|target| {
            (outside_gain[Player::P0] + outside_gain[Player::P1]) / 2.0 >= target
        })
    {
        Ok(None)
    } else {
        Ok(Some(SubtreeSolve {
            roots,
            outside_ev,
            outside_gain,
            lines,
        }))
    }
}

/// Initialize outside averages and calculate a deterministic baseline for queries.
pub(crate) fn prepare<S: Storage>(
    solver: &mut Solver<crate::PostflopEvaluator, S>,
    index: &GameIndex,
    summary: Option<&crate::profile::ProfileSummary>,
    base: Option<&(crate::artifact::LoadedSol, crate::base_map::BaseMap)>,
    target: Option<f64>,
) -> Result<(Option<SubtreeSolve>, Option<SolveScope>)> {
    let Some((base, map)) = base else {
        return Ok((None, None));
    };
    let summary = summary.expect("freeze has a resolved profile");
    let fallback = |reason| {
        Ok((
            None,
            Some(SolveScope {
                scope: "whole-tree",
                subtree_roots: 0,
                fallback_reason: Some(reason),
            }),
        ))
    };
    let targets: BTreeSet<_> = summary
        .resolved_nodes
        .iter()
        .filter(|n| !matches!(n.kind, crate::profile::ResolvedNodeKind::Frozen))
        .map(|n| n.node)
        .collect();
    if targets.is_empty() {
        return fallback("no-targets");
    }
    if targets.contains(&0) {
        return fallback("root-target");
    }
    let roots = roots(solver, index, &targets);
    let mut spans: Vec<_> = roots
        .iter()
        .map(|root| {
            let span = solver.game().tree.storage_spans[root.node as usize];
            (span.sref_start, span.sref_end)
        })
        .collect();
    spans.sort_unstable();
    let inside = |s: u32| {
        let i = spans.partition_point(|&(start, _)| start <= s);
        i != 0 && s < spans[i - 1].1
    };
    // Reuse the already hash-checked and tree-validated base reader.
    let outside = |id: u32| {
        let tree = &solver.game().tree;
        let node = tree.node(id);
        let s = tree.storage_ref(node).index;
        !inside(s)
    };
    for (id, node) in solver.game().tree.nodes.iter().enumerate() {
        if node.kind == NodeKind::Action && outside(id as u32) && !map.is_stored(base, id as u32) {
            return fallback("missing-base-strategy");
        }
    }
    // The base reader is chunked; only one node's strategy is retained at once.
    for id in 0..solver.game().tree.nodes.len() {
        let node = *solver.game().tree.node(id as u32);
        if node.kind != NodeKind::Action {
            continue;
        }
        let r = solver.game().tree.storage_ref(&node);
        if inside(r.index) {
            continue;
        }
        let strategy = map
            .strategy(base, id as u32)?
            .expect("stored node checked above");
        solver.restore_stream(0, |storage| -> Result<()> {
            storage.seed_strategy(r, r.index, &strategy);
            Ok(())
        })?;
    }
    let (full_ev, full_gain) = solver.evaluate();
    let (part_ev, part_gain) = subtree_values(solver, &roots);
    let outside_ev = PerPlayer::new(
        full_ev[Player::P0] - part_ev[Player::P0],
        full_ev[Player::P1] - part_ev[Player::P1],
    );
    let outside_gain = PerPlayer::new(
        full_gain[Player::P0] - part_gain[Player::P0],
        full_gain[Player::P1] - part_gain[Player::P1],
    );
    if target
        .is_some_and(|target| (outside_gain[Player::P0] + outside_gain[Player::P1]) / 2.0 >= target)
    {
        // A whole-tree fallback must start from exactly the original zero state,
        // not the base averages installed for the residual calculation.
        solver.restore_stream(0, |storage| -> Result<()> {
            match storage.arrays_mut() {
                hu_engine::StorageArraysMut::F32 { strategy_sum, .. }
                | hu_engine::StorageArraysMut::Mixed { strategy_sum, .. } => strategy_sum.fill(0.0),
                hu_engine::StorageArraysMut::I16 {
                    strategy_sum,
                    strategy_scales,
                    ..
                } => {
                    strategy_sum.fill(0);
                    strategy_scales.fill(1.0);
                }
            }
            Ok(())
        })?;
        return fallback("outside-residual");
    }
    let scope = SolveScope {
        scope: "subtree",
        subtree_roots: roots.len(),
        fallback_reason: None,
    };
    Ok((
        Some(SubtreeSolve {
            roots,
            outside_ev,
            outside_gain,
            lines: Vec::new(),
        }),
        Some(scope),
    ))
}
