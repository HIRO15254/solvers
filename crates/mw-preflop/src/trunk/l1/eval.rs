#[cfg(any(test, feature = "research"))]
use super::pass::{Matchups, informed_best_response, relative_leaf_buckets};
use super::{
    Board, Options, Strategies,
    pass::{
        CHUNK, FoldedSums, Mapping, Pass, class_values, folded_expectations, folded_seat_values,
        folded_values_all, inputs, mapping_inputs, scratch,
    },
};
use crate::input::invalid;
use crate::trunk::{
    classes::Classes,
    l0::{
        Model, Profile, Tree,
        eval::{Reach, reaches},
        leaves::{K4Plan, leaf_values},
    },
};
use anyhow::{Result, ensure};
#[cfg(any(test, feature = "research"))]
use nlh::class_of_combo as class;
#[cfg(any(test, feature = "research"))]
use nlh::{NUM_COMBOS, combo_cards};
use rayon::prelude::*;
use serde::{Deserialize, Serialize};
use std::time::Instant;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct SeatEvaluation {
    pub seat: usize,
    pub value: f64,
    pub value_a: f64,
    pub value_b: f64,
    pub best_response: f64,
    pub gain: f64,
    pub held_a_to_b: f64,
    pub held_b_to_a: f64,
    pub held_gain: f64,
    pub auxiliary_best_response: f64,
    pub auxiliary_gain: f64,
    pub auxiliary_held_a_to_b: f64,
    pub auxiliary_held_b_to_a: f64,
    pub auxiliary_held_gain: f64,
    pub l1_reach_share: f64,
    pub telescoping_residual: f64,
    pub auxiliary_telescoping_residual: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Evaluation {
    pub nash_conv: f64,
    pub held_nash_conv: f64,
    pub auxiliary_nash_conv: f64,
    pub auxiliary_held_nash_conv: f64,
    pub seats: Vec<SeatEvaluation>,
    #[serde(rename = "evaluation_seconds")]
    pub seconds: f64,
    /// Per half of the boards (even and odd index) and seat, the seat's best
    /// response to the profile on that half: the action at
    /// `node * 169 + class` of its own decisions. Only retained by the
    /// standalone research evaluator, never by solve or checkpoint I/O.
    #[cfg(any(test, feature = "research"))]
    #[serde(skip)]
    pub half_best_responses: [Vec<Vec<u8>>; 2],
}

type Slab = Vec<[f64; 169]>;

/// Per-decision Preflop action values in class-major order. An undefined row
/// contains only NaNs; terminal nodes have no rows.
#[derive(Debug)]
pub struct ActionValues(pub(super) Vec<Vec<f32>>);

impl ActionValues {
    fn new(tree: &Tree) -> Self {
        Self(
            tree.nodes
                .iter()
                .map(|node| vec![f32::NAN; 169 * node.children.len()])
                .collect(),
        )
    }

    pub fn row(&self, tree: &Tree, node: usize, class: usize) -> &[f32] {
        let count = tree.nodes[node].children.len();
        &self.0[node][class * count..(class + 1) * count]
    }
}

fn collect_action_values(
    pass: &ResponsePass<'_>,
    values: &Slab,
    mass: &mut Slab,
    output: &mut ActionValues,
) {
    let ResponsePass {
        tree,
        profile,
        model,
        reach,
        seat: p,
    } = *pass;
    for (z, node) in tree.nodes.iter().enumerate().rev() {
        for &c in &model.support[p] {
            if node.terminal.is_some() {
                mass[z][c] = reach[z].others(tree.seats, p, c);
            } else if node.actor == Some(p) {
                let strategy = profile.row(tree, z, c);
                let count = node.children.len();
                let row = &mut output.0[z][c * count..(c + 1) * count];
                let mut total_mass = 0.0;
                for (a, &child) in node.children.iter().enumerate() {
                    let child_value = values[child][c];
                    let child_mass = mass[child][c];
                    total_mass += strategy[a] * child_mass;
                    if child_mass > 0.0 {
                        row[a] = (child_value / child_mass) as f32;
                    }
                }
                if row.iter().any(|v| !v.is_finite()) {
                    row.fill(f32::NAN);
                }
                mass[z][c] = total_mass;
            } else {
                mass[z][c] = node.children.iter().map(|&child| mass[child][c]).sum();
            }
        }
    }
}

fn aggregate(model: &Model<'_>, p: usize, values: &[f64; 169]) -> f64 {
    model.support[p]
        .iter()
        .map(|&c| Classes::get().n(c) as f64 * model.weights[p][c] * values[c])
        .sum::<f64>()
        / model.normalizers[p]
}

struct Backward {
    value: f64,
    // Primary and auxiliary response, respectively.
    best: [f64; 2],
    residual: [f64; 2],
}

struct ResponsePass<'a> {
    tree: &'a Tree,
    profile: &'a Profile,
    model: &'a Model<'a>,
    reach: &'a [Reach],
    seat: usize,
}

impl ResponsePass<'_> {
    /// Evaluate the profile once for both deviations. Internal rows are scratch;
    /// only terminal rows survive from one traversal to the next.
    fn backward(
        &self,
        values: &mut Slab,
        primary: &mut Slab,
        auxiliary: &mut Slab,
        mut actions: Option<&mut [Vec<u8>; 2]>,
    ) -> Result<Backward> {
        let Self {
            tree,
            profile,
            model,
            reach,
            seat: p,
        } = *self;
        let mut local_total = [0.0; 2];
        let mut terminal_value = 0.0;
        let mut terminal_reach = 0.0;
        for (z, n) in tree.nodes.iter().enumerate().rev() {
            for &c in &model.support[p] {
                let weight =
                    Classes::get().n(c) as f64 * model.weights[p][c] / model.normalizers[p];
                let mass = weight * reach[z].pi(p, c);
                if n.terminal.is_some() {
                    primary[z][c] = values[z][c];
                    local_total[1] += mass * (auxiliary[z][c] - values[z][c]);
                    terminal_value += mass * values[z][c];
                    terminal_reach += mass * reach[z].others(tree.seats, p, c);
                } else if n.actor == Some(p) {
                    let row = profile.row(tree, z, c);
                    let mut maximum = [f64::NEG_INFINITY; 2];
                    let mut mixed = [0.0; 2];
                    let mut selected = [0; 2];
                    let mut value = 0.0;
                    for (a, &child) in n.children.iter().enumerate() {
                        value += row[a] * values[child][c];
                        for (k, v) in [primary[child][c], auxiliary[child][c]]
                            .into_iter()
                            .enumerate()
                        {
                            mixed[k] += row[a] * v;
                            if v > maximum[k] {
                                maximum[k] = v;
                                selected[k] = a as u8;
                            }
                        }
                    }
                    values[z][c] = value;
                    [primary[z][c], auxiliary[z][c]] = maximum;
                    if let Some(actions) = &mut actions {
                        for k in 0..2 {
                            actions[k][z * 169 + c] = selected[k];
                        }
                    }
                    for k in 0..2 {
                        local_total[k] += mass * (maximum[k] - mixed[k]);
                    }
                } else {
                    values[z][c] = n.children.iter().map(|&child| values[child][c]).sum();
                    primary[z][c] = n.children.iter().map(|&child| primary[child][c]).sum();
                    auxiliary[z][c] = n.children.iter().map(|&child| auxiliary[child][c]).sum();
                }
            }
        }
        let value = aggregate(model, p, &values[0]);
        let best = [
            aggregate(model, p, &primary[0]),
            aggregate(model, p, &auxiliary[0]),
        ];
        let mut residual = [0.0; 2];
        for k in 0..2 {
            let gain = best[k] - value;
            residual[k] = local_total[k] - gain;
            ensure!(
                gain >= -1e-9 * (1.0 + value.abs()),
                "L1 BR below profile value for seat {p}"
            );
            ensure!(
                residual[k].abs() <= 1e-9 * (1.0 + gain.abs()),
                "L1 local gains do not telescope for seat {p}: {}",
                residual[k]
            );
        }
        // The fold_cards factors do not keep the reach normalized (see l0::evaluate).
        let tolerance = if model.evaluation_options().fold_cards {
            0.1
        } else {
            1e-9
        };
        ensure!(
            (terminal_reach - 1.0).abs() <= tolerance,
            "L1 terminal reach does not sum to one"
        );
        ensure!(
            (terminal_value - value).abs() <= 1e-9 * (1.0 + value.abs()),
            "L1 terminal values do not sum to value"
        );
        Ok(Backward {
            value,
            best,
            residual,
        })
    }

    /// Score the opposite half's two policies in place. Both leaf slabs still
    /// hold exactly the terminal rows that `backward` started with.
    fn fixed_response(
        &self,
        primary: &mut Slab,
        auxiliary: &mut Slab,
        actions: &[Vec<u8>; 2],
    ) -> [f64; 2] {
        let p = self.seat;
        for (z, n) in self.tree.nodes.iter().enumerate().rev() {
            if n.terminal.is_some() {
                continue;
            }
            for &c in &self.model.support[p] {
                if n.actor == Some(p) {
                    let at = z * 169 + c;
                    primary[z][c] = primary[n.children[actions[0][at] as usize]][c];
                    auxiliary[z][c] = auxiliary[n.children[actions[1][at] as usize]][c];
                } else {
                    primary[z][c] = n.children.iter().map(|&child| primary[child][c]).sum();
                    auxiliary[z][c] = n.children.iter().map(|&child| auxiliary[child][c]).sum();
                }
            }
        }
        [
            aggregate(self.model, p, &primary[0]),
            aggregate(self.model, p, &auxiliary[0]),
        ]
    }
}

pub fn evaluate(
    tree: &Tree,
    profile: &Profile,
    model: &Model<'_>,
    strategies: &Strategies,
    boards: &[Board],
    #[cfg(any(test, feature = "research"))] (control, regression): (bool, bool),
) -> Result<Evaluation> {
    #[cfg(any(test, feature = "research"))]
    {
        evaluate_with_action_values::<true>(
            tree, profile, model, strategies, boards, control, regression, false,
        )
        .map(|(evaluation, _)| evaluation)
    }
    #[cfg(not(any(test, feature = "research")))]
    {
        evaluate_configured(
            tree,
            profile,
            model,
            strategies,
            boards,
            &Options::default(),
        )
    }
}

pub(crate) fn evaluate_configured(
    tree: &Tree,
    profile: &Profile,
    model: &Model<'_>,
    strategies: &Strategies,
    boards: &[Board],
    options: &Options<'_>,
) -> Result<Evaluation> {
    let (control, regression) = options.evaluation_variates();
    evaluate_with_action_values::<false>(
        tree, profile, model, strategies, boards, control, regression, false,
    )
    .map(|(evaluation, _)| evaluation)
}

#[allow(clippy::too_many_arguments)]
pub(super) fn evaluate_with_action_values<const KEEP_RESPONSES: bool>(
    tree: &Tree,
    profile: &Profile,
    model: &Model<'_>,
    strategies: &Strategies,
    boards: &[Board],
    control: bool,
    regression: bool,
    action_values: bool,
) -> Result<(Evaluation, Option<ActionValues>)> {
    ensure!(
        !regression || control,
        invalid("evaluation", "regression needs the control variate")
    );
    ensure!(
        boards.len() >= 2 && boards.len().is_multiple_of(2),
        invalid(
            "solver.leaves.eval_boards",
            "L1 evaluation boards must be even and >= 2"
        )
    );
    profile.validate(tree)?;
    ensure!(
        tree.game_fingerprint == model.game().game_fingerprint(),
        invalid("evaluation", "model/tree mismatch")
    );
    let start = Instant::now();
    let reach = reaches(tree, profile, model);
    // K4/T3 is computed exactly once, shared by all primary/auxiliary halves.
    let base = leaf_values(
        tree,
        model,
        &reach,
        &(0..tree.seats).collect::<Vec<_>>(),
        K4Plan::model(model),
    )?
    .values;
    let folded: Vec<_> = strategies
        .leaves
        .par_iter()
        .map(|storage| {
            let z = storage.terminal;
            let subtree = tree.nodes[z].terminal.as_ref().unwrap().joint().unwrap();
            if model.game().is_chip_ev() || subtree.active.len() == tree.seats {
                return None;
            }
            let rows = storage.profile(subtree, true);
            // With `fold_cards` a folded seat's payoff is a mean over the boards of a half.
            let corrected = reach[z].cards.is_some();
            let chunks: Vec<_> = boards
                .par_chunks(CHUNK)
                .enumerate()
                .map_init(scratch, |scratch, (i, chunk)| {
                    let mut values = vec![[[0.0; 169]; 2]; tree.seats];
                    let mut sums = [FoldedSums::default(); 2];
                    for (k, board) in chunk.iter().enumerate() {
                        let half = (i * CHUNK + k) % 2;
                        if corrected {
                            let v = folded_expectations(
                                tree, model, &reach[z], storage, &rows, board, scratch,
                            );
                            sums[half].add(&v, 1.0);
                            continue;
                        }
                        let v = folded_values_all(
                            tree, model, &reach[z], storage, &rows, board, scratch,
                        );
                        for p in 0..tree.seats {
                            for c in 0..169 {
                                values[p][half][c] += v[p][c] / (boards.len() / 2) as f64;
                            }
                        }
                    }
                    (values, sums)
                })
                .collect();
            let mut values = vec![[[0.0; 169]; 2]; tree.seats];
            let mut sums = [FoldedSums::default(); 2];
            for (chunk, chunk_sums) in chunks {
                for p in 0..tree.seats {
                    for h in 0..2 {
                        for c in 0..169 {
                            values[p][h][c] += chunk[p][h][c];
                        }
                    }
                }
                for (sums, chunk) in sums.iter_mut().zip(&chunk_sums) {
                    sums.add(chunk, 1.0);
                }
            }
            if corrected {
                for p in (0..tree.seats).filter(|p| !subtree.active.contains(p)) {
                    for (values, sums) in values[p].iter_mut().zip(&sums) {
                        *values = folded_seat_values(tree, model, &reach[z], z, p, sums);
                    }
                }
            }
            Some(values)
        })
        .collect();
    let mut seats = Vec::new();
    #[cfg(any(test, feature = "research"))]
    let mut half_best_responses = [Vec::new(), Vec::new()];
    let mut action_values = action_values.then(|| ActionValues::new(tree));
    let mut primary = vec![[0.0; 169]; tree.nodes.len()];
    let mut actions: [[Vec<u8>; 2]; 2] = Default::default();
    for (p, base) in base.into_iter().enumerate() {
        let mut sigma = [base.clone(), base.clone()];
        let mut beta = [base.clone(), base];
        let output: Vec<_> = strategies
            .leaves
            .par_iter()
            .enumerate()
            .map(|(index, storage)| {
                let z = storage.terminal;
                let terminal = tree.nodes[z].terminal.as_ref().unwrap();
                let subtree = terminal.joint().unwrap();
                let ordered = reach[z].ordered();
                // Analytic T2 (including native board tilt) is not the
                // expectation of an Ordered board sample with folded seats.
                let control = control && ordered.is_none();
                let regression = regression && control;
                if !subtree.active.contains(&p) {
                    let Some(folded) = &folded[index] else {
                        return None;
                    };
                    let mut values = folded[p].to_vec();
                    if control {
                        for row in &mut values {
                            for c in 0..169 {
                                row[c] -= sigma[0][z][c];
                            }
                        }
                    }
                    return Some((z, values.clone(), values, vec![[[0.0; 169]; 2]; 4]));
                }
                let (opponent, own, scale) = inputs(tree, model, &reach[z], z, p);
                // Per half; on the heap like inputs(). moments holds the sums of
                // checkdown, its square, and its products with the primary and
                // auxiliary differences.
                let mut sigma = vec![[0.0; 169]; 2];
                let mut beta = vec![[0.0; 169]; 2];
                let mut moments = vec![[[0.0; 169]; 2]; 4];
                if opponent.iter().any(|&r| r != 0.0) {
                    let uniform = storage.sums.iter().all(|&v| v == 0.0);
                    let rows = storage.profile(subtree, true);
                    let mapping = (ordered.is_some() && !uniform && boards[0].relative.is_some())
                        .then(|| mapping_inputs(model, &reach[z], &subtree.active, p));
                    let chunks: Vec<_> = boards
                        .par_chunks(CHUNK)
                        .enumerate()
                        .map_init(scratch, |scratch, (i, chunk)| {
                            let mut sigma = vec![[0.0; 169]; 2];
                            let mut beta = vec![[0.0; 169]; 2];
                            let mut moments = vec![[[0.0; 169]; 2]; 4];
                            for (k, board) in chunk.iter().enumerate() {
                                let j = i * CHUNK + k;
                                let pass = Pass {
                                    tree: subtree,
                                    storage,
                                    rows: &rows,
                                    board,
                                    hero: p,
                                    opponent: &opponent,
                                    own: &own,
                                    scale: &scale,
                                    auxiliary: true,
                                    mapping: mapping.as_ref().map(|(opponent, own)| Mapping {
                                        opponent,
                                        own,
                                        rows: &rows,
                                    }),
                                    ordered,
                                };
                                if uniform {
                                    scratch.uniform_evaluation(&pass);
                                } else {
                                    scratch.pass(&pass, None);
                                }
                                let s = class_values(&scratch.values, &scale);
                                let b = class_values(&scratch.best, &scale);
                                let checkdown = if control {
                                    scratch.checkdown(board, terminal, p, &opponent, &scale)
                                } else {
                                    [0.0; 169]
                                };
                                let half = (boards.len() / 2) as f64;
                                for c in 0..169 {
                                    sigma[j % 2][c] += (s[c] - checkdown[c]) / half;
                                    beta[j % 2][c] += (b[c] - checkdown[c]) / half;
                                }
                                if regression {
                                    let m = &mut moments;
                                    for c in 0..169 {
                                        let x = checkdown[c];
                                        m[0][j % 2][c] += x;
                                        m[1][j % 2][c] += x * x;
                                        m[2][j % 2][c] += (s[c] - x) * x;
                                        m[3][j % 2][c] += (b[c] - x) * x;
                                    }
                                }
                            }
                            (sigma, beta, moments)
                        })
                        .collect();
                    let mut chunks = chunks.into_iter();
                    (sigma, beta, moments) = chunks.next().unwrap();
                    for (s, b, m) in chunks {
                        for h in 0..2 {
                            for c in 0..169 {
                                sigma[h][c] += s[h][c];
                                beta[h][c] += b[h][c];
                                for k in 0..4 {
                                    moments[k][h][c] += m[k][h][c];
                                }
                            }
                        }
                    }
                }
                Some((z, sigma, beta, moments))
            })
            .collect();
        let n = (boards.len() / 2) as f64;
        for (z, s, b, m) in output.into_iter().flatten() {
            for h in 0..2 {
                if control && reach[z].ordered().is_none() {
                    // leaf_values left the exact checkdown value (T2) here.
                    for c in 0..169 {
                        let t2 = sigma[h][z][c];
                        sigma[h][z][c] += s[h][c];
                        beta[h][z][c] += b[h][c];
                        // Regression: mean(L1) - beta (mean(checkdown) - T2) with
                        // beta = Cov(L1, checkdown) / Var(checkdown) from this half.
                        let mean = m[0][h][c] / n;
                        let second = m[1][h][c] / n;
                        let variance = second - mean * mean;
                        // A nearly zero sample can still have high relative variance.
                        // Do not extrapolate its slope out to a much larger T2.
                        if regression && variance > 1e-12 * second.max(t2 * t2) {
                            let primary = (m[2][h][c] / n - s[h][c] * mean) / variance;
                            let auxiliary = (m[3][h][c] / n - b[h][c] * mean) / variance;
                            sigma[h][z][c] -= primary * (mean - t2);
                            beta[h][z][c] -= auxiliary * (mean - t2);
                        }
                    }
                } else {
                    sigma[h][z] = s[h];
                    beta[h][z] = b[h];
                }
            }
        }
        if let Some(solve) = tree.solve_values() {
            let [sa, sb] = &mut sigma;
            let [ba, bb] = &mut beta;
            solve.apply(tree, model, &reach, p, [sa, sb, ba, bb]);
        }
        let all = |halves: [&Slab; 2]| {
            halves[0]
                .iter()
                .zip(halves[1])
                .map(|(a, b)| std::array::from_fn(|c| (a[c] + b[c]) * 0.5))
                .collect::<Slab>()
        };
        let mut sa = all([&sigma[0], &sigma[1]]);
        let mut ba = all([&beta[0], &beta[1]]);
        let pass = ResponsePass {
            tree,
            profile,
            model,
            reach: &reach,
            seat: p,
        };
        let full = pass.backward(&mut sa, &mut primary, &mut ba, None)?;
        if let Some(output) = &mut action_values {
            collect_action_values(&pass, &sa, &mut primary, output);
        }
        for action in actions.iter_mut().flatten() {
            action.resize(tree.nodes.len() * 169, 0);
        }
        let a = pass.backward(
            &mut sigma[0],
            &mut primary,
            &mut beta[0],
            Some(&mut actions[0]),
        )?;
        let b = pass.backward(
            &mut sigma[1],
            &mut primary,
            &mut beta[1],
            Some(&mut actions[1]),
        )?;
        let [held_a_to_b, auxiliary_held_a_to_b] = pass
            .fixed_response(&mut sigma[1], &mut beta[1], &actions[0])
            .map(|v| v - b.value);
        let [held_b_to_a, auxiliary_held_b_to_a] = pass
            .fixed_response(&mut sigma[0], &mut beta[0], &actions[1])
            .map(|v| v - a.value);
        let mut l1_reach_share = 0.0;
        for (z, n) in tree.nodes.iter().enumerate() {
            if n.terminal.as_ref().is_some_and(|t| t.joint().is_some()) {
                for &c in &model.support[p] {
                    l1_reach_share += Classes::get().n(c) as f64 * model.weights[p][c]
                        / model.normalizers[p]
                        * reach[z].pi(p, c)
                        * reach[z].others(tree.seats, p, c);
                }
            }
        }
        seats.push(SeatEvaluation {
            seat: p,
            value: full.value,
            value_a: a.value,
            value_b: b.value,
            best_response: full.best[0],
            gain: full.best[0] - full.value,
            held_a_to_b,
            held_b_to_a,
            held_gain: (held_a_to_b + held_b_to_a) * 0.5,
            auxiliary_best_response: full.best[1],
            auxiliary_gain: full.best[1] - full.value,
            auxiliary_held_a_to_b,
            auxiliary_held_b_to_a,
            auxiliary_held_gain: (auxiliary_held_a_to_b + auxiliary_held_b_to_a) * 0.5,
            l1_reach_share,
            telescoping_residual: full.residual[0],
            auxiliary_telescoping_residual: full.residual[1],
        });
        #[cfg(any(test, feature = "research"))]
        if KEEP_RESPONSES {
            for (kept, action) in half_best_responses.iter_mut().zip(&mut actions) {
                kept.push(std::mem::take(&mut action[0]));
            }
        }
    }
    Ok((
        Evaluation {
            nash_conv: seats.iter().map(|s| s.gain).sum(),
            held_nash_conv: seats.iter().map(|s| s.held_gain).sum(),
            auxiliary_nash_conv: seats.iter().map(|s| s.auxiliary_gain).sum(),
            auxiliary_held_nash_conv: seats.iter().map(|s| s.auxiliary_held_gain).sum(),
            seats,
            seconds: start.elapsed().as_secs_f64(),
            #[cfg(any(test, feature = "research"))]
            half_best_responses,
        },
        action_values,
    ))
}

/// One L1 leaf's per-class values for one hero, summed over `boards`: the
/// saved Postflop average, the hero's real-card best response to it, the
/// checkdown line, and the opponent mass they are relative to. Every entry
/// carries the same folded-seat scale, so `value / mass` is the hero's
/// expected payoff per combo at this leaf.
#[derive(Debug, Clone, Serialize)]
#[cfg(any(test, feature = "research"))]
pub struct LeafDiagnostic {
    pub profile: Vec<f64>,
    pub best: Vec<f64>,
    pub checkdown: Vec<f64>,
    pub mass: Vec<f64>,
    /// Opponent matchup mass with the folded-seat scale removed. Multiplying
    /// by the hero's reach and nominal combo count gives the conditional
    /// range-vs-range weighting used by real-card P1 root EVs.
    pub matchup_mass: Vec<f64>,
}

#[cfg(any(test, feature = "research"))]
pub fn leaf_diagnostic(
    tree: &Tree,
    profile: &Profile,
    model: &Model<'_>,
    strategies: &Strategies,
    boards: &[Board],
    (terminal, hero): (usize, usize),
) -> Result<LeafDiagnostic> {
    profile.validate(tree)?;
    let storage = strategies
        .leaves
        .iter()
        .find(|s| s.terminal == terminal)
        .ok_or_else(|| anyhow::anyhow!("node {terminal} is not an L1 leaf"))?;
    let leaf = tree.nodes[terminal].terminal.as_ref().unwrap();
    let subtree = leaf.joint().unwrap();
    ensure!(subtree.active.contains(&hero), "seat {hero} is not at leaf");
    let reach = reaches(tree, profile, model);
    let rows = storage.profile(subtree, true);
    let (opponent, own, scale) = inputs(tree, model, &reach[terminal], terminal, hero);
    let ordered = reach[terminal].ordered();
    let mapping = (ordered.is_some() && boards.first().is_some_and(|b| b.relative.is_some()))
        .then(|| mapping_inputs(model, &reach[terminal], &subtree.active, hero));
    let ones = vec![vec![1.0; tree.seats]];
    let sums = boards
        .par_chunks(CHUNK)
        .map_init(scratch, |scratch, chunk| {
            let mut sums = [[0.0; 169]; 4];
            let mut values = vec![0.0; NUM_COMBOS];
            for board in chunk {
                let pass = Pass {
                    tree: subtree,
                    storage,
                    rows: &rows,
                    board,
                    hero,
                    opponent: &opponent,
                    own: &own,
                    scale: &scale,
                    auxiliary: true,
                    mapping: mapping.as_ref().map(|(opponent, own)| Mapping {
                        opponent,
                        own,
                        rows: &rows,
                    }),
                    ordered,
                };
                scratch.pass(&pass, None);
                let s = class_values(&scratch.values, &scale);
                let b = class_values(&scratch.best, &scale);
                scratch.settle_root(&pass, &leaf.payoffs, &mut values);
                let x = class_values(&values, &scale);
                scratch.settle_root(&pass, &ones, &mut values);
                let m = class_values(&values, &scale);
                for c in 0..169 {
                    sums[0][c] += s[c];
                    sums[1][c] += b[c];
                    sums[2][c] += x[c];
                    sums[3][c] += m[c];
                }
            }
            sums
        })
        .reduce(
            || [[0.0; 169]; 4],
            |mut a, b| {
                for (a, b) in a.iter_mut().zip(&b) {
                    for (a, b) in a.iter_mut().zip(b) {
                        *a += b;
                    }
                }
                a
            },
        );
    Ok(LeafDiagnostic {
        profile: sums[0].to_vec(),
        best: sums[1].to_vec(),
        checkdown: sums[2].to_vec(),
        mass: sums[3].to_vec(),
        matchup_mass: (0..169)
            .map(|c| {
                let folded = scale[Classes::get().combos(c)[0]];
                if folded > 0.0 {
                    sums[3][c] / folded
                } else {
                    0.0
                }
            })
            .collect(),
    })
}

/// The hero's per-class value at one L1 leaf when every combo best-responds
/// to the saved opponent strategy with only the cards it has seen (flop
/// decisions see the flop, turn decisions the turn), summed over one flop's
/// `boards` on the scale of [`LeafDiagnostic::profile`]. Comparing it with the
/// saved strategy's value isolates what sharing a bucket's strategy costs a
/// class; [`LeafDiagnostic::best`] instead sees the whole runout.
#[cfg(any(test, feature = "research"))]
pub fn leaf_informed_best_response(
    tree: &Tree,
    profile: &Profile,
    model: &Model<'_>,
    strategies: &Strategies,
    boards: &[Board],
    terminal: usize,
    hero: usize,
) -> Result<Vec<f64>> {
    profile.validate(tree)?;
    ensure!(
        boards.iter().all(|b| b.cards[..3] == boards[0].cards[..3]),
        "the boards do not share one flop"
    );
    ensure!(
        boards.iter().all(|b| b
            .relative
            .as_ref()
            .is_none_or(|s| s.iter().all(|s| s.opponent.is_none()))),
        "the informed best response does not support opponent levels"
    );
    let storage = strategies
        .leaves
        .iter()
        .find(|s| s.terminal == terminal)
        .ok_or_else(|| anyhow::anyhow!("node {terminal} is not an L1 leaf"))?;
    let subtree = tree.nodes[terminal]
        .terminal
        .as_ref()
        .unwrap()
        .joint()
        .unwrap();
    ensure!(subtree.active.contains(&hero), "seat {hero} is not at leaf");
    let reach = reaches(tree, profile, model);
    let rows = storage.profile(subtree, true);
    let (opponent, _, scale) = inputs(tree, model, &reach[terminal], terminal, hero);
    let ordered = reach[terminal].ordered().map(|f| {
        let (fitted, _) = mapping_inputs(model, &reach[terminal], &subtree.active, hero);
        (f, fitted)
    });
    let values = informed_best_response(
        subtree,
        storage,
        &rows,
        boards,
        hero,
        &opponent,
        ordered.as_ref().map(|(folds, fitted)| (*folds, &***fitted)),
    );
    Ok(class_values(&values, &scale).to_vec())
}

/// The hero's saved average Postflop strategy at one decision node of an L1
/// leaf, per class, over `boards`.
#[derive(Debug, Clone, Serialize)]
#[cfg(any(test, feature = "research"))]
pub struct LeafStrategyNode {
    pub node: usize,
    /// Action labels from the leaf root.
    pub path: Vec<String>,
    pub labels: Vec<String>,
    /// Hero reach times card-compatible opponent reach, summed over the class's
    /// live combos and the boards. `weight / root` is the share of the class
    /// that reaches this node.
    pub weight: Vec<f64>,
    /// `[class][action]`, each row summing to 1 where `weight` is positive.
    pub frequencies: Vec<Vec<f64>>,
}

#[derive(Debug, Clone, Serialize)]
#[cfg(any(test, feature = "research"))]
pub struct LeafStrategyDump {
    /// The class's weight at the leaf root, the denominator of reach shares.
    pub root: Vec<f64>,
    pub nodes: Vec<LeafStrategyNode>,
}

/// Every hero decision of one L1 leaf with the solver's selected relative
/// reach mapping, so class frequencies are comparable with a real-card solve
/// of the same spot.
#[cfg(any(test, feature = "research"))]
pub fn leaf_strategy(
    tree: &Tree,
    profile: &Profile,
    model: &Model<'_>,
    strategies: &Strategies,
    boards: &[Board],
    (terminal, hero): (usize, usize),
) -> Result<LeafStrategyDump> {
    profile.validate(tree)?;
    let storage = strategies
        .leaves
        .iter()
        .find(|s| s.terminal == terminal)
        .ok_or_else(|| anyhow::anyhow!("node {terminal} is not an L1 leaf"))?;
    let leaf = tree.nodes[terminal].terminal.as_ref().unwrap();
    let subtree = leaf.joint().unwrap();
    ensure!(subtree.active.contains(&hero), "seat {hero} is not at leaf");
    let local = usize::from(subtree.active[0] != hero);
    let reach = reaches(tree, profile, model);
    let rows = storage.profile(subtree, true);
    let (opponent, own, _) = inputs(tree, model, &reach[terminal], terminal, hero);
    let ordered = reach[terminal].ordered();
    let mapping = (ordered.is_some() && boards.first().is_some_and(|b| b.relative.is_some()))
        .then(|| mapping_inputs(model, &reach[terminal], &subtree.active, hero));
    let nodes = &subtree.nodes;
    let width = |z: usize| 169 * nodes[z].children.len();
    // [root weight, then per node weight [169] followed by frequencies [169 * k]].
    let layout: Vec<usize> = std::iter::once(0)
        .chain(nodes.iter().enumerate().scan(169, |at, (z, n)| {
            let start = *at;
            if n.actor == Some(local) && subtree.plays_street(n.street) {
                *at += 169 + width(z);
            }
            Some(start)
        }))
        .collect();
    let total = layout[nodes.len()]
        + nodes
            .last()
            .filter(|n| n.actor == Some(local) && subtree.plays_street(n.street))
            .map_or(0, |_| 169 + width(nodes.len() - 1));
    let sums = boards
        .par_iter()
        .fold(
            || vec![0.0; total],
            |mut sums, board| {
                let size = nodes.len() * NUM_COMBOS;
                let mut own_slab = vec![0.0; size];
                let mut opponent_slab = vec![0.0; size];
                own_slab[..NUM_COMBOS].copy_from_slice(&own[..]);
                opponent_slab[..NUM_COMBOS].copy_from_slice(&opponent[..]);
                let mut map_reach = mapping.as_ref().map(|(other, own)| {
                    let mut my_slab = vec![0.0; size];
                    let mut other_slab = vec![0.0; size];
                    my_slab[..NUM_COMBOS].copy_from_slice(&own[..]);
                    other_slab[..NUM_COMBOS].copy_from_slice(&other[..]);
                    (my_slab, other_slab)
                });
                let mut joint = ordered.map(|folds| {
                    let mut matchups = Matchups::default();
                    matchups.prepare(board, folds, &opponent[..]);
                    (matchups, Vec::new(), vec![[0.0; 3]; NUM_COMBOS])
                });
                let mut mapped = vec![0_u32; NUM_COMBOS];
                let mut stack = vec![0_usize];
                while let Some(z) = stack.pop() {
                    let n = &nodes[z];
                    let Some(actor) = n.actor else { continue };
                    let mine = actor == local;
                    let at = z * NUM_COMBOS;
                    let street = n.street.index() - 1;
                    let map: &[u32] = if let Some(strength) = &board.relative {
                        let (own_map, other_map) = map_reach
                            .as_ref()
                            .map_or((&own_slab, &opponent_slab), |(own, other)| (own, other));
                        let (slab, other) = if mine {
                            (own_map, other_map)
                        } else {
                            (other_map, own_map)
                        };
                        // The actor's and the opponent's reach at the node.
                        relative_leaf_buckets(
                            &strength[street],
                            storage.variant,
                            &slab[at..at + NUM_COMBOS],
                            Some(&other[at..at + NUM_COMBOS]),
                            &mut mapped,
                        );
                        &mapped
                    } else {
                        &board.buckets[street]
                    };
                    let k = n.children.len();
                    let offset = storage.offsets[z];
                    if mine || z == 0 {
                        let opponent = &opponent_slab[at..at + NUM_COMBOS];
                        let mut cards = [0.0; 52];
                        let mut all = 0.0;
                        let joint_totals = if let Some((matchups, compact, totals)) = &mut joint {
                            matchups.outcomes(board, opponent, compact, totals);
                            Some(totals.as_slice())
                        } else {
                            // Opponent combos sharing no card with h, by inclusion-exclusion.
                            for &h in &board.sorted {
                                let w = opponent[h];
                                let (a, b) = combo_cards(h);
                                cards[a.index()] += w;
                                cards[b.index()] += w;
                                all += w;
                            }
                            None
                        };
                        let base = layout[z + 1];
                        for &h in &board.sorted {
                            let compatible = if let Some(totals) = joint_totals {
                                let [w, t, l] = totals[h];
                                w + t + l
                            } else {
                                let (a, b) = combo_cards(h);
                                all - cards[a.index()] - cards[b.index()] + opponent[h]
                            };
                            let w = own_slab[at + h] * compatible;
                            let c = class(h);
                            if z == 0 {
                                sums[c] += w;
                            }
                            if mine {
                                sums[base + c] += w;
                                let row = offset + map[h] as usize * k;
                                for a in 0..k {
                                    sums[base + 169 + c * k + a] += w * rows[row + a];
                                }
                            }
                        }
                    }
                    for (a, &child) in n.children.iter().enumerate() {
                        if subtree.boundary(child).is_some() {
                            continue;
                        }
                        let to = child * NUM_COMBOS;
                        for &h in board.tracked(street) {
                            let p = rows[offset + map[h] as usize * k + a];
                            let (o, m) = (opponent_slab[at + h], own_slab[at + h]);
                            opponent_slab[to + h] = if mine { o } else { o * p };
                            own_slab[to + h] = if mine { m * p } else { m };
                            if let Some((own, other)) = &mut map_reach {
                                own[to + h] = if mine { own[at + h] * p } else { own[at + h] };
                                other[to + h] = if mine {
                                    other[at + h]
                                } else {
                                    other[at + h] * p
                                };
                            }
                        }
                        stack.push(child);
                    }
                }
                sums
            },
        )
        .reduce(
            || vec![0.0; total],
            |mut a, b| {
                for (a, b) in a.iter_mut().zip(&b) {
                    *a += b;
                }
                a
            },
        );
    let path = |mut z: usize| {
        let mut labels = Vec::new();
        while let Some((parent, a)) = nodes[z].parent {
            labels.push(nodes[parent].labels[a].clone());
            z = parent;
        }
        labels.reverse();
        labels
    };
    Ok(LeafStrategyDump {
        root: sums[..169].to_vec(),
        nodes: nodes
            .iter()
            .enumerate()
            .filter(|(_, n)| n.actor == Some(local) && subtree.plays_street(n.street))
            .map(|(z, n)| {
                let k = n.children.len();
                let base = layout[z + 1];
                let weight = sums[base..base + 169].to_vec();
                LeafStrategyNode {
                    node: z,
                    path: path(z),
                    labels: n.labels.clone(),
                    frequencies: (0..169)
                        .map(|c| {
                            let row = &sums[base + 169 + c * k..base + 169 + (c + 1) * k];
                            if weight[c] > 0.0 {
                                row.iter().map(|x| x / weight[c]).collect()
                            } else {
                                vec![0.0; k]
                            }
                        })
                        .collect(),
                    weight,
                }
            })
            .collect(),
    })
}
