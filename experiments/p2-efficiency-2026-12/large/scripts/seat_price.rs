// Load inside trunk::l0::values in a separate test build. No HU state needed.
// Fix opponents, all postflop play, and the terminal reach factors at the
// supplied reference profile. This is not a new equilibrium or cross-play.
use super::*;
use crate::mwsol::MwSolReader;
use crate::trunk::tables::{HuShowdownTable, OpponentDeal, ThreeWayTable};
use serde_json::{Value, json};
use std::io::BufReader;

fn read_profile(tree: &Tree, file: &Path) -> Result<Profile> {
    let doc: crate::trunk::l0::ClassProfileDocument =
        serde_json::from_reader(BufReader::new(std::fs::File::open(file)?))?;
    ensure!(doc.nodes.len() == tree.nodes.iter().filter(|n| n.actor.is_some()).count());
    Profile::from_json(tree, &doc)
}

fn read_values(
    tree: &Tree,
    profile: &Profile,
    folder: &Path,
    run: &Value,
) -> Result<Vec<Vec<f64>>> {
    let mut reader = MwSolReader::open(&folder.join("solution.mwsol"))?;
    let m = reader.metadata();
    let fingerprint: String = m
        .config_fingerprint
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect();
    ensure!(m.trunk.action_ev && run["configHash"] == fingerprint && run["utilityUnit"] == "BB");
    ensure!(
        run["iterations"] == m.trunk.iterations
            && run["pass1Iterations"] == m.trunk.pass1_iterations
    );
    let indices: std::collections::HashMap<_, _> = tree
        .nodes
        .iter()
        .enumerate()
        .filter(|(_, n)| n.actor.is_some())
        .map(|(z, n)| (n.history, z))
        .collect();
    ensure!(indices.len() * 169 == reader.strategy_count());
    let mut values = vec![Vec::new(); tree.nodes.len()];
    let mut start = 0;
    while start < reader.strategy_count() {
        let page = reader.read_strategy_page(start, 169 * 24)?;
        ensure!(!page.strategies.is_empty() && page.strategies.len().is_multiple_of(169));
        for blocks in page.strategies.chunks_exact(169) {
            let history = blocks[0].key.history;
            let z = *indices
                .get(&crate::HistoryKey(history))
                .context("missing decision")?;
            let node = &tree.nodes[z];
            let k = node.labels.len();
            ensure!(values[z].is_empty());
            values[z].resize(169 * k, f64::NAN);
            for (c, b) in blocks.iter().enumerate() {
                ensure!(
                    b.key.history == history
                        && b.key.street == 0
                        && b.key.bucket_path[0] as usize == c
                );
                ensure!(node.actor == Some(usize::from(b.key.actor)) && node.labels == b.actions);
                ensure!(
                    b.probabilities.len() == k
                        && b.probabilities
                            .iter()
                            .zip(profile.row(tree, z, c))
                            .all(|(&x, &y)| (f64::from(x) - y).abs() < 1e-4),
                    "wrong reference profile {z}:{c}"
                );
                if !b.action_ev.is_empty() {
                    ensure!(b.action_ev.len() == k && b.action_ev.iter().all(|x| x.is_finite()));
                    for (a, &x) in b.action_ev.iter().enumerate() {
                        values[z][c * k + a] = f64::from(x);
                    }
                }
            }
        }
        start += page.strategies.len();
    }
    Ok(values)
}

// An action value is divided by its own continuation mass, even at a
// decision with multiple legal actions. Rebuild these separate denominators
// before subtracting the old expected value. Fold-card factors are not a
// probability distribution over continuations; assuming mass=1 is wrong.
fn recover(
    tree: &Tree,
    model: &Model<'_>,
    base: &Profile,
    q: &mut [Vec<f64>],
    run: &Value,
    mut plan: Option<&mut Profile>,
) -> Result<Vec<Value>> {
    let reach = solver_reaches(tree, base, model);
    let mut mass = vec![[0.; 169]; tree.nodes.len()];
    let mut br = vec![[0.; 169]; tree.nodes.len()];
    let mut checks = Vec::new();
    for s in 0..tree.seats {
        let mut absent = 0;
        let mut partial = 0;
        for (z, n) in tree.nodes.iter().enumerate().rev() {
            if n.terminal.is_some() {
                for c in 0..169 {
                    mass[z][c] = reach[z].others(tree.seats, s, c);
                }
                continue;
            }
            for c in 0..169 {
                if n.actor != Some(s) {
                    mass[z][c] = n.children.iter().map(|&v| mass[v][c]).sum();
                    br[z][c] = n.children.iter().map(|&v| br[v][c]).sum();
                    continue;
                }
                let k = n.children.len();
                let p = base.row(tree, z, c);
                mass[z][c] = n
                    .children
                    .iter()
                    .zip(p)
                    .map(|(&v, &w)| mass[v][c] * w)
                    .sum();
                let row = &mut q[z][c * k..(c + 1) * k];
                if row[0].is_nan() {
                    absent += 1;
                    partial += usize::from(n.children.iter().any(|&v| mass[v][c] > 0.));
                    br[z][c] = n.children.iter().zip(p).map(|(&v, &w)| br[v][c] * w).sum();
                    continue;
                }
                let prior = Classes::get().n(c) as f64 * model.weights[s][c] / model.normalizers[s];
                for (&v, x) in n.children.iter().zip(row.iter_mut()) {
                    ensure!(mass[v][c] > 0.);
                    *x *= mass[v][c] * prior;
                }
                let old: f64 = p.iter().zip(row.iter()).map(|(w, x)| w * x).sum();
                let actions = n
                    .children
                    .iter()
                    .zip(row.iter())
                    .map(|(&v, x)| br[v][c] + x);
                let best = actions.clone().fold(f64::NEG_INFINITY, f64::max);
                if let Some(out) = plan.as_deref_mut() {
                    // Preserve the old mix on ties if it already plays optimally.
                    let dst = out.row_mut(tree, z, c);
                    let mut mass = 0.;
                    for (value, probability) in actions.clone().zip(dst.iter_mut()) {
                        if value != best {
                            *probability = 0.;
                        }
                        mass += *probability;
                    }
                    if mass > 0. {
                        for x in dst {
                            *x /= mass;
                        }
                    } else {
                        dst[actions.clone().position(|v| v == best).unwrap()] = 1.;
                    }
                }
                br[z][c] = best - old;
            }
        }
        let gain: f64 = br[0].iter().sum();
        let seat = run["evaluation"]["seats"]
            .as_array()
            .unwrap()
            .iter()
            .find(|r| r["seat"] == s)
            .unwrap();
        let target = seat["gain"].as_f64().unwrap();
        eprintln!("REPLAY_BR {s} {gain} {target} {absent} {partial}");
        ensure!(
            (gain - target).abs() < 1e-5,
            "stored gain mismatch for seat {s}"
        );
        checks.push(json!({"seat":s,"name":seat["position"],"gain":gain,"stored":target,"absent":absent,"partial":partial}));
    }
    Ok(checks)
}

// All 16 subsets of unopened, facing open, facing 3bet and facing 4bet+.
// Changing a later decision can have a very different effect after an
// earlier change. Reuse the recovered Qs, not the original hero reach.
fn combinations(
    tree: &Tree,
    base: &Profile,
    other: &Profile,
    q: &[Vec<f64>],
    checks: &[Value],
    full: &Value,
) -> Result<Vec<[f64; 16]>> {
    let mut gains = vec![[0.; 16]; tree.seats];
    let mut bits = vec![0usize; tree.nodes.len()];
    let mut prior = Vec::new();
    for (z, n) in tree.nodes.iter().enumerate() {
        let Some(seat) = n.actor else { continue };
        let mut cursor = z;
        let mut level = 0usize;
        prior.clear();
        while let Some((u, a)) = tree.nodes[cursor].parent {
            if tree.nodes[u].actor == Some(seat) {
                prior.push((u, a, bits[u]));
            }
            level += usize::from(tree.nodes[u].labels[a].starts_with("raise-to:"));
            cursor = u;
        }
        let bit = 1 << level.min(3);
        bits[z] = bit;
        // Insert a set bit at the current stage into each three-bit subset.
        let masks: [usize; 8] = std::array::from_fn(|i| (i / bit * 2 + 1) * bit + i % bit);
        let k = n.children.len();
        for (c, row) in q[z].chunks_exact(k).enumerate() {
            if row[0].is_nan() {
                continue;
            }
            let delta: f64 = other
                .row(tree, z, c)
                .iter()
                .zip(base.row(tree, z, c))
                .zip(row)
                .map(|((new, old), ev)| (new - old) * ev)
                .sum();
            if delta == 0. {
                continue;
            }
            let mut weight = [delta; 8];
            for &(u, a, earlier) in &prior {
                let p = base.row(tree, u, c)[a];
                let r = if q[u][c * tree.nodes[u].children.len()].is_nan() {
                    p
                } else {
                    other.row(tree, u, c)[a]
                };
                for (mask, x) in masks.into_iter().zip(&mut weight) {
                    *x *= if mask & earlier == 0 { p } else { r };
                }
            }
            for (mask, x) in masks.into_iter().zip(weight) {
                gains[seat][mask] += x;
            }
        }
    }
    for (s, row) in gains.iter().enumerate() {
        ensure!(row[0] == 0. && (row[15] - full["total"][s].as_f64().unwrap()).abs() < 1e-9);
        let limit = checks[s]["gain"].as_f64().unwrap() + 1e-8;
        ensure!(row.iter().all(|&x| x <= limit));
    }
    Ok(gains)
}

const LIMITS: [f64; 8] = [0., 0.005, 0.02, 0.05, 0.1, 0.2, 0.5, 1.];

// Two distinct restrictions at each reached decision and hand class:
// limit the *total* mass moved, or permit reductions only from actions
// already played at most `limit`. Both allow any legal destination.
fn bounded_value(choices: &mut [(f64, f64)], lane: usize) -> f64 {
    let limit = LIMITS[lane % LIMITS.len()];
    let best = choices
        .iter()
        .map(|x| x.0)
        .fold(f64::NEG_INFINITY, f64::max);
    if lane >= LIMITS.len() {
        return choices
            .iter()
            .map(|&(v, w)| w * if w <= limit { best } else { v })
            .sum();
    }
    // Pour mass from the worst actions to a best one. Continuing until
    // the bound is exhausted cannot help once the donor is also best.
    choices.sort_unstable_by(|x, y| x.0.total_cmp(&y.0));
    let mut left = limit;
    let mut sum = 0.;
    for &(v, w) in choices.iter() {
        let take = left.min(w);
        sum += take * best + (w - take) * v;
        left -= take;
    }
    sum
}

#[test]
fn bounded_response_matches_enumeration() {
    // Enumerate every strategy with a 5-point grid. Here all constraints
    // and the source are on that grid, so it contains an optimum.
    let old = [0.1, 0.6, 0.3];
    for payoffs in [[-8., 1., 4.], [2., 2., -4.], [0., -5., -1.]] {
        for (lane, &limit) in LIMITS.iter().cycle().take(16).enumerate() {
            if limit > 0. && limit < 0.05 {
                continue;
            }
            let mut best = f64::NEG_INFINITY;
            for x in 0..=20 {
                for y in 0..=20 - x {
                    let row = [x, y, 20 - x - y].map(|v| f64::from(v) / 20.);
                    let valid = if lane < 8 {
                        (0..3).map(|i| (old[i] - row[i]).max(0.)).sum::<f64>() <= limit + 1e-12
                    } else {
                        (0..3).all(|i| old[i] <= limit || row[i] >= old[i])
                    };
                    if valid {
                        best = best.max((0..3).map(|i| row[i] * payoffs[i]).sum());
                    }
                }
            }
            let mut choices: [_; 3] = std::array::from_fn(|i| (payoffs[i], old[i]));
            assert!((bounded_value(&mut choices, lane) - best).abs() < 1e-12);
        }
    }
}

// The destination matters as well as the donor. Does the best response
// require reviving an action the average strategy rarely, if ever, takes?
const FLOORS: [f64; 8] = [1., 0.5, 0.1, 0.02, 0.005, 0.0001, 1e-8, 0.];
// The last lane of either family is unconstrained.
const FACTORS: [f64; 7] = [1., 1.125, 1.5, 2., 4., 16., 256.];

fn revival_value(choices: &mut [(f64, f64)], lane: usize) -> f64 {
    if lane < 8 || lane == 15 {
        let best = choices
            .iter()
            .filter(|x| x.1 >= FLOORS[lane % 8])
            .map(|x| x.0)
            .fold(f64::NEG_INFINITY, f64::max);
        return choices.iter().map(|&(v, w)| w * v.max(best)).sum();
    }
    // A per-action upper bound, with no lower bound. Spend the available
    // mass on the best unfilled action until reaching its cap.
    choices.sort_unstable_by(|a, b| b.0.total_cmp(&a.0));
    let mut left = choices.iter().map(|x| x.1).sum::<f64>();
    let mut value = 0.;
    for &(v, w) in choices.iter() {
        let take = left.min(w * FACTORS[lane - 8]);
        value += take * v;
        left -= take;
        if left == 0. {
            break;
        }
    }
    value
}

#[test]
fn revival_includes_ties_zero_support_and_better_rare_actions() {
    for prior in [[0, 2, 6], [1, 5, 2], [4, 4, 0], [3, 2, 3]] {
        for values in [[4., -2., 1.], [-6., -6., -3.], [0., 3., 1.]] {
            for lane in 0..16 {
                let mut best = f64::NEG_INFINITY;
                for x in 0..=64 {
                    for y in 0..=64 - x {
                        let next = [x, y, 64 - x - y];
                        let valid = (0..3).all(|a| {
                            let p = f64::from(prior[a]) / 8.;
                            let q = f64::from(next[a]) / 64.;
                            if lane < 8 {
                                q <= p || p >= FLOORS[lane]
                            } else {
                                lane == 15 || q <= p * FACTORS[lane - 8]
                            }
                        });
                        if valid {
                            best = best
                                .max((0..3).map(|a| f64::from(next[a]) * values[a] / 64.).sum());
                        }
                    }
                }
                let mut row: [_; 3] =
                    std::array::from_fn(|a| (values[a], f64::from(prior[a]) / 8.));
                assert_eq!(revival_value(&mut row, lane), best);
            }
        }
    }
}

// The recovered Qs already contain opponent reach and the reference
// continuation. Send only the improvement on to the previous own action.
fn responses<const MODE: u8>(
    tree: &Tree,
    base: &Profile,
    q: &[Vec<f64>],
    checks: &[Value],
) -> Result<Vec<[f64; 16]>> {
    let mut totals = vec![[0.; 16]; tree.seats];
    let mut pending: Vec<Vec<[f64; 16]>> = vec![Vec::new(); tree.nodes.len()];
    for (z, n) in tree.nodes.iter().enumerate().rev() {
        let Some(s) = n.actor else { continue };
        let mut cursor = z;
        let mut parent = None;
        let mut level = 0usize;
        while let Some((u, a)) = tree.nodes[cursor].parent {
            if tree.nodes[u].actor == Some(s) && parent.is_none() {
                parent = Some((u, a));
            }
            level += usize::from(tree.nodes[u].labels[a].starts_with("raise-to:"));
            cursor = u;
        }
        let bit = 1 << level.min(3);
        let next = std::mem::take(&mut pending[z]);
        let k = n.children.len();
        let mut choices = if MODE != 0 {
            vec![(0., 0.); k]
        } else {
            Vec::new()
        };
        let mut dest = if let Some((u, a)) = parent {
            ensure!(u < z);
            let rows = &mut pending[u];
            if rows.is_empty() {
                rows.resize(q[u].len(), [0.; 16]);
            }
            Some((rows, tree.nodes[u].children.len(), a))
        } else {
            None
        };
        for (c, row) in q[z].chunks_exact(k).enumerate() {
            let p = base.row(tree, z, c);
            let old: f64 = row.iter().zip(p).map(|(x, w)| x * w).sum();
            let out = match &mut dest {
                Some((r, width, a)) => &mut r[c * *width + *a],
                None => &mut totals[s],
            };
            for mask in 1..16 {
                let child = |a: usize| {
                    if next.is_empty() {
                        0.
                    } else {
                        next[c * k + a][mask]
                    }
                };
                out[mask] += if MODE != 0 && !row[0].is_nan() {
                    for a in 0..k {
                        choices[a] = (row[a] + child(a), p[a]);
                    }
                    let value = if MODE == 2 {
                        revival_value(&mut choices, mask)
                    } else {
                        bounded_value(&mut choices, mask)
                    };
                    value - old
                } else if mask & bit != 0 && !row[0].is_nan() {
                    row.iter()
                        .enumerate()
                        .map(|(a, x)| x + child(a))
                        .fold(f64::NEG_INFINITY, f64::max)
                        - old
                } else {
                    p.iter().enumerate().map(|(a, w)| w * child(a)).sum()
                };
            }
        }
    }
    for (s, row) in totals.iter().enumerate() {
        ensure!((row[15] - checks[s]["gain"].as_f64().unwrap()).abs() < 1e-9);
        if MODE != 0 {
            ensure!(row[8].abs() < 1e-10 && (row[7] - row[15]).abs() < 1e-9);
            for part in row.chunks_exact(8) {
                ensure!(part.windows(2).all(|w| w[0] <= w[1] + 1e-10));
            }
            continue;
        }
        for mask in 0..16 {
            for bit in [1, 2, 4, 8] {
                ensure!(row[mask] <= row[mask | bit] + 1e-10);
            }
        }
    }
    Ok(totals)
}

// Attribute an action change without picking a privileged baseline action.
// The two mixes define independent old/new draws. Opposite flows between
// each pair cancel. This is an accounting identity, not observed hand swaps.
fn exchange(
    kinds: &[usize],
    old: &[f64],
    new: &[f64],
    values: &[f64],
    reach: f64,
    out: &mut [f64; 4],
) {
    for i in 0..kinds.len() {
        for j in i + 1..kinds.len() {
            let slot = match (kinds[i].min(kinds[j]), kinds[i].max(kinds[j])) {
                (0, 1) => 0, // fold vs call
                (0, 2) => 1, // fold vs raise
                (1, 2) => 2, // call vs raise
                (2, 2) => 3, // two raise sizes
                _ => unreachable!(),
            };
            let flow = old[i] * new[j] - old[j] * new[i];
            out[slot] += reach * flow * (values[j] - values[i]);
        }
    }
}

#[test]
fn exchange_matches_direct_gain_with_reordered_sizes_and_zero_reach() {
    // Old: 50% small raise, 50% call. New: 25% big raise, 75% fold.
    let args = |reach, out: &mut [f64; 4]| {
        exchange(
            &[2, 0, 2, 1],
            &[0.5, 0., 0., 0.5],
            &[0., 0.75, 0.25, 0.],
            &[3., 1., 9., -1.],
            reach,
            out,
        );
    };
    let mut parts = [0.; 4];
    args(0.5, &mut parts);
    args(0., &mut parts);
    assert_eq!(parts, [0.375, -0.375, 0.625, 0.375]);
    assert_eq!(parts.iter().sum::<f64>(), 0.5 * (3. - 1.));
}

// In the subtree after folds (or a check when the blind is free), change
// only our PF plan. Values in q already include every opponent's reach.
struct EntryPlan<'a> {
    tree: &'a Tree,
    base: &'a Profile,
    alt: &'a Profile,
    q: &'a [Vec<f64>],
    seat: usize,
}

impl EntryPlan<'_> {
    // Gain with the replacement plan, and gain with a full best response.
    fn below(&self, z: usize, c: usize) -> [f64; 2] {
        let n = &self.tree.nodes[z];
        if n.actor != Some(self.seat) {
            let mut sum = [0.; 2];
            for &child in &n.children {
                let pair = self.below(child, c);
                sum[0] += pair[0];
                sum[1] += pair[1];
            }
            return sum;
        }
        let p = self.base.row(self.tree, z, c);
        let r = self.alt.row(self.tree, z, c);
        let mut gain = 0.;
        let mut best = f64::NEG_INFINITY;
        let mut old = 0.;
        for (a, &child) in n.children.iter().enumerate() {
            let value = self.q[z][c * p.len() + a];
            let [later, response] = self.below(child, c);
            gain += (r[a] - p[a]) * value + r[a] * later;
            old += p[a] * value;
            best = best.max(value + response);
        }
        [gain, best - old]
    }

    fn measure(&self, z: usize) -> Result<Value> {
        let n = &self.tree.nodes[z];
        let k = n.children.len();
        let mut direct = 0.;
        let mut later = 0.;
        let mut old_later = 0.;
        let mut ceiling = 0.;
        let mut response = 0.;
        for c in 0..169 {
            let p = self.base.row(self.tree, z, c);
            let r = self.alt.row(self.tree, z, c);
            let mut old = 0.;
            let mut best = f64::NEG_INFINITY;
            let mut full = f64::NEG_INFINITY;
            for (a, &child) in n.children.iter().enumerate() {
                let value = self.q[z][c * k + a];
                let [future, br] = self.below(child, c);
                old += p[a] * value;
                direct += (r[a] - p[a]) * value;
                later += r[a] * future;
                old_later += p[a] * future;
                best = best.max(value);
                full = full.max(value + br);
            }
            ceiling += best - old;
            response += full - old;
        }
        ensure!(direct <= ceiling + 1e-9 && ceiling <= response + 1e-9);
        ensure!(direct + later <= response + 1e-9 && old_later <= response + 1e-9);
        Ok(json!({
            "direct":direct,"later":later,"later_only":old_later,
            "ceiling":ceiling,"best":response,
        }))
    }
}

fn entry_plans(
    tree: &Tree,
    base: &Profile,
    alt: &Profile,
    q: &[Vec<f64>],
    checks: &[Value],
) -> Result<Vec<Value>> {
    ensure!(checks.iter().all(|r| r["absent"] == 0));
    let mut out = vec![Value::Null; tree.seats];
    let mut z = 0;
    while let Some(seat) = tree.nodes[z].actor {
        ensure!(out[seat].is_null());
        let row = EntryPlan {
            tree,
            base,
            alt,
            q,
            seat,
        }
        .measure(z)?;
        ensure!(row["best"].as_f64().unwrap() <= checks[seat]["gain"].as_f64().unwrap() + 1e-8);
        out[seat] = row;
        let n = &tree.nodes[z];
        let Some(a) = n.labels.iter().position(|v| v == "fold" || v == "check") else {
            break;
        };
        z = n.children[a];
    }
    Ok(out)
}

// Conditional experiment: change nothing until our response to the first
// raise. Then either revert immediately or keep the replacement strategy
// for the rest of PF. A seat can face the first raise at most once.
struct OpenPaths {
    source: Vec<Option<(usize, usize)>>,
    own: Vec<[f64; 169]>,
    // Direct gain, later gain, and the direct-only best-response ceiling.
    values: Vec<Vec<[[f64; 3]; 4]>>,
}

impl OpenPaths {
    fn new(tree: &Tree) -> Self {
        Self {
            source: vec![None; tree.nodes.len()],
            own: vec![[1.; 169]; tree.nodes.len()],
            values: vec![vec![[[0.; 3]; 4]; tree.seats]; tree.seats],
        }
    }
}

// Each player switches separately. The only new reach multiplier is the
// product of that player's own earlier actions, not the reference's reach.
fn price(
    tree: &Tree,
    base: &Profile,
    other: &Profile,
    q: &[Vec<f64>],
    checks: &[Value],
) -> Result<Value> {
    let mut by_stage = vec![[0.; 4]; tree.seats];
    // Seat -> first raiser -> limper / cold caller flags -> action pair.
    let mut openers =
        std::env::var_os("OPENER_PRICE").map(|_| vec![vec![[[0.; 4]; 4]; tree.seats]; tree.seats]);
    let mut paths = openers.as_ref().map(|_| OpenPaths::new(tree));
    let mut first = vec![0.; tree.seats];
    let mut restricted = vec![0usize; tree.seats];
    let mut own = vec![[1.; 169]; tree.nodes.len()];
    for (z, n) in tree.nodes.iter().enumerate() {
        let Some(s) = n.actor else { continue };
        let mut cursor = z;
        let mut parent = None;
        let mut level = 0usize;
        let mut opener = None;
        let mut calls = 0;
        while let Some((u, a)) = tree.nodes[cursor].parent {
            if tree.nodes[u].actor == Some(s) && parent.is_none() {
                parent = Some((u, a));
            }
            let label = &tree.nodes[u].labels[a];
            if label.starts_with("raise-to:") {
                opener = tree.nodes[u].actor;
                level += 1;
            } else if label.starts_with("call:") {
                // Walk backwards: a call before finding the raise was a
                // cold call. Calls earlier in the history were limps.
                calls |= if level == 0 { 1 } else { 2 };
            }
            cursor = u;
        }
        let mut detail = if level == 1 && openers.is_some() {
            let kinds = n
                .labels
                .iter()
                .map(|x| match x.as_str() {
                    "fold" => Ok(0),
                    label if label.starts_with("call:") => Ok(1),
                    label if label.starts_with("raise-to:") => Ok(2),
                    _ => anyhow::bail!("unexpected response to first raise"),
                })
                .collect::<Result<Vec<_>>>()?;
            let raiser = opener.context("missing raiser")?;
            ensure!(raiser != s);
            openers.as_mut().map(|v| (kinds, &mut v[s][raiser][calls]))
        } else {
            None
        };
        if let Some(p) = &mut paths {
            let ancestor = parent.and_then(|(u, _)| p.source[u]);
            if level == 1 {
                ensure!(ancestor.is_none());
                p.source[z] = Some((opener.unwrap(), calls));
            } else {
                p.source[z] = ancestor;
            }
            if let Some((u, a)) = parent {
                ensure!(u < z);
                let strategy = if ancestor.is_some() { other } else { base };
                for c in 0..169 {
                    p.own[z][c] = p.own[u][c] * strategy.row(tree, u, c)[a];
                }
            }
        }
        for c in 0..169 {
            if let Some((u, a)) = parent {
                let k = tree.nodes[u].children.len();
                let policy = if q[u][c * k].is_nan() { base } else { other };
                own[z][c] = own[u][c] * policy.row(tree, u, c)[a];
            }
            let k = n.children.len();
            let row = &q[z][c * k..(c + 1) * k];
            let p = base.row(tree, z, c);
            let alt = other.row(tree, z, c);
            if row[0].is_nan() {
                restricted[s] += usize::from(own[z][c] > 0. && p != alt);
                continue;
            }
            let diff = row
                .iter()
                .enumerate()
                .map(|(a, x)| (alt[a] - p[a]) * x)
                .sum::<f64>();
            let gain = own[z][c] * diff;
            if let Some(path) = &mut paths
                && let Some((raiser, flags)) = path.source[z]
            {
                let out = &mut path.values[s][raiser][flags];
                let reach = path.own[z][c];
                out[usize::from(level > 1)] += reach * diff;
                if level == 1 {
                    let old: f64 = row.iter().zip(p).map(|(x, y)| x * y).sum();
                    let best = row.iter().copied().fold(f64::NEG_INFINITY, f64::max);
                    out[2] += reach * (best - old);
                }
            }
            by_stage[s][level.min(3)] += gain;
            if let Some((kinds, out)) = &mut detail {
                exchange(kinds, p, alt, row, own[z][c], out);
            }
            if parent.is_none() {
                first[s] += gain;
            }
        }
    }
    let total: Vec<f64> = by_stage.iter().map(|row| row.iter().sum()).collect();
    for (s, gain) in total.iter().enumerate() {
        ensure!(*gain <= checks[s]["gain"].as_f64().unwrap() + 1e-8);
    }
    let mean = total.iter().sum::<f64>() / tree.seats as f64;
    let first_mean = first.iter().sum::<f64>() / tree.seats as f64;
    let mut result = json!({
        "mean":mean,"total":total,"stages":by_stage,"restricted":restricted,
        "first":first,"first_mean":first_mean
    });
    if let Some(openers) = openers {
        for (s, part) in openers.iter().enumerate() {
            let sum: f64 = part.iter().flatten().flatten().sum();
            ensure!((sum - by_stage[s][1]).abs() < 1e-9);
        }
        result["openers"] = json!(openers);
    }
    if let Some(paths) = paths {
        ensure!(checks.iter().all(|r| r["absent"] == 0));
        for (s, groups) in paths.values.iter().enumerate() {
            let mut gain = 0.;
            for v in groups.iter().flatten() {
                ensure!(v[0] <= v[2] + 1e-9 && v[2] >= -1e-9);
                gain += v[0] + v[1];
            }
            ensure!(gain <= checks[s]["gain"].as_f64().unwrap() + 1e-8);
        }
        result["paths"] = json!(paths.values);
    }
    Ok(result)
}

// The opponent table is not revealed. Each decision must take the same
// action in both games, but its gains retain the two different reach factors.
#[derive(Default)]
struct TwoTables {
    // One row per own decision and hand. Destination is the previous own
    // action, or slot zero for a first decision.
    rows: Vec<(usize, usize)>,
    gain: Vec<[f64; 2]>,
}

impl TwoTables {
    fn program(tree: &Tree, bases: [&Profile; 2], q: [&[Vec<f64>]; 2], s: usize) -> Self {
        let mut game = Self::default();
        let mut offsets = vec![0; tree.nodes.len()];
        for (z, n) in tree.nodes.iter().enumerate() {
            if n.actor != Some(s) {
                continue;
            }
            let (mut dest, mut stride) = (0, 0);
            let mut cursor = z;
            while let Some((u, a)) = tree.nodes[cursor].parent {
                if tree.nodes[u].actor == Some(s) {
                    assert!(u < z);
                    dest = offsets[u] + a;
                    stride = tree.nodes[u].children.len();
                    break;
                }
                cursor = u;
            }
            let k = n.children.len();
            offsets[z] = game.gain.len() + 1;
            for c in 0..169 {
                let values = q.map(|v| &v[z][c * k..(c + 1) * k]);
                let old: [f64; 2] = std::array::from_fn(|j| {
                    values[j]
                        .iter()
                        .zip(bases[j].row(tree, z, c))
                        .map(|(x, p)| x * p)
                        .sum()
                });
                game.rows.push((dest + c * stride, k));
                for a in 0..k {
                    game.gain
                        .push([values[0][a] - old[0], values[1][a] - old[1]]);
                }
            }
        }
        game
    }

    // The exact best response to one weighted objective. Subtract from
    // the single-table optima to return regrets, not gains.
    fn solve(&self, w: f64, opt: [f64; 2], pending: &mut [[f64; 2]]) -> [f64; 2] {
        let mut end = self.gain.len();
        for &(to, k) in self.rows.iter().rev() {
            let mut best = f64::NEG_INFINITY;
            let mut pair = [0.; 2];
            for i in end - k..end {
                let [a, b] = std::mem::take(&mut pending[i + 1]);
                let x = a + self.gain[i][0];
                let y = b + self.gain[i][1];
                let v = w * x + (1. - w) * y;
                if v > best {
                    pair = [x, y];
                    best = v;
                }
            }
            pending[to][0] += pair[0];
            pending[to][1] += pair[1];
            end -= k;
        }
        let [x, y] = std::mem::take(&mut pending[0]);
        [opt[0] - x, opt[1] - y]
    }

    // A candidate can be priced later without replaying the full tree.
    // The minimum weighted regret is concave. On each interval its chord
    // is a lower bound, and the better of the two endpoint policies an
    // upper bound. Their largest gap is at the policies' intersection.
    fn frontier(&self, opt: [f64; 2], tolerance: f64) -> Result<Vec<[f64; 3]>> {
        let mut pending = vec![[0.; 2]; self.gain.len() + 1];
        let mut point = |w| {
            let [x, y] = self.solve(w, opt, &mut pending);
            [w, x, y]
        };
        let mut result = vec![point(0.)];
        let mut remaining = vec![point(1.)];
        while let Some(right) = remaining.pop() {
            let &[l, a, b] = result.last().unwrap();
            let [h, c, d] = right;
            let den = (a - c) + (d - b);
            ensure!(den >= -1e-9);
            if den > 0. {
                let w = ((d - b) / den).clamp(l, h);
                let x = l * a + (1. - l) * b;
                let y = h * c + (1. - h) * d;
                let chord = x + (y - x) * ((w - l) / (h - l));
                let ceiling = (w * a + (1. - w) * b).min(w * c + (1. - w) * d);
                if ceiling - chord > tolerance {
                    ensure!(l < w && w < h);
                    remaining.push(right);
                    remaining.push(point(w));
                    continue;
                }
            }
            result.push(right);
        }
        Ok(result)
    }

    fn bounds(&self, opt: [f64; 2]) -> Result<Value> {
        let mut pending = vec![[0.; 2]; self.gain.len() + 1];
        let mut solve = |w| self.solve(w, opt, &mut pending);
        let (mut lo, mut hi) = (0., 1.);
        let (mut left, mut right) = (solve(lo), solve(hi));
        ensure!(left[1].abs() < 1e-9 && right[0].abs() < 1e-9);
        let mut lower = 0.0_f64;
        let mut upper = left[0].max(left[1]).min(right[0].max(right[1]));
        let half = solve(0.5);
        for i in 0..32 {
            let w = 0.5 * (lo + hi);
            let r = if i == 0 { half } else { solve(w) };
            ensure!(r[0] >= -1e-9 && r[1] >= -1e-9);
            // Any weighted average lower-bounds the worst-table regret.
            lower = lower.max(w * r[0] + (1. - w) * r[1]);
            upper = upper.min(r[0].max(r[1]));
            if r[0] > r[1] {
                lo = w;
                left = r;
            } else {
                hi = w;
                right = r;
            }
            // A coin flip between two complete policies before the deal
            // achieves this convex combination; no knowledge of the table.
            let a = left[0] - left[1];
            let b = right[1] - right[0];
            if a > 0. && b > 0. {
                let mix = (b * left[0] + a * right[0]) / (a + b);
                upper = upper.min(mix);
            }
            if upper - lower < 1e-8 {
                break;
            }
        }
        ensure!((upper - lower).abs() < 1e-8);
        Ok(json!({"lower":lower,"upper":upper,"balanced":0.5 * (half[0] + half[1])}))
    }
}

#[test]
fn hidden_table_minimax_matches_nested_choices() -> Result<()> {
    // Stop for (0,0) or continue for (-1,0) plus (4,0) or (0,1).
    // Gain pairs: (0,0), (3,0), (-1,1). The last two mixed with
    // weights 4/5 and 1/5 attain regret 0.8 in both games.
    let game = TwoTables {
        rows: vec![(0, 2), (2, 2)],
        gain: vec![[0., 0.], [-1., 0.], [4., 0.], [0., 1.]],
    };
    let r = game.bounds([3., 1.])?;
    for k in ["lower", "upper"] {
        ensure!((r[k].as_f64().unwrap() - 0.8).abs() < 1e-8);
    }
    ensure!(r["balanced"] == 0.5);
    let curve = game.frontier([3., 1.], 1e-6)?;
    ensure!(curve.len() == 3 && (curve[1][0] - 0.2).abs() < 1e-12);
    for [w, a, b] in curve {
        ensure!((w * a + (1. - w) * b - (4. * w).min(1. - w)).abs() < 1e-12);
    }
    let same = TwoTables {
        rows: vec![(0, 2)],
        gain: vec![[1., 2.], [0., 0.]],
    };
    ensure!(same.bounds([1., 2.])?["upper"] == 0.);
    ensure!(same.frontier([1., 2.], 1e-6)? == [[0.; 3], [1., 0., 0.]]);
    Ok(())
}

#[test]
#[ignore = "rebuild whole-seat PF gain from a trusted cash solution"]
fn seat_replay() -> Result<()> {
    let path = |s| PathBuf::from(std::env::var_os(s).unwrap());
    let cfg = path("GAME_FILE");
    let folder = path("RUN_DIR");
    let cache = path("EQUITY_DIR");
    let run: Value = serde_json::from_slice(&std::fs::read(folder.join("run.json"))?)?;
    let game = super::super::game_from_config(&std::fs::read_to_string(&cfg)?, &cfg)?;
    ensure!(game.is_chip_ev());
    let tree = Tree::build_with(&game, FlopValues::CHECKDOWN)?;
    let profile = read_profile(&tree, &path("REFERENCE"))?;
    let mut q = read_values(&tree, &profile, &folder, &run)?;
    let checks = {
        let t2 = HuShowdownTable::load_or_build(&cache)?;
        let t3 = ThreeWayTable::load_or_build_dealt(&cache, 4096, 0, OpponentDeal::Disjoint)?;
        let tables = (&t2, &t3);
        let model = Model::new(
            &game,
            &tables,
            super::super::EvaluationOptions {
                fold_cards: true,
                disjoint_hands: true,
                ..Default::default()
            },
        )?;
        ensure!(model.support.iter().all(|v| v.len() == 169));
        let dest = std::env::var_os("RESPONSE_PLAN");
        let mut plan = dest.as_ref().map(|_| profile.clone());
        let checks = recover(&tree, &model, &profile, &mut q, &run, plan.as_mut())?;
        if let (Some(path), Some(plan)) = (dest, plan) {
            ensure!(std::env::var_os("SECOND_RUN").is_none());
            ensure!(checks.iter().all(|r| r["absent"] == 0));
            let replay = price(&tree, &profile, &plan, &q, &checks)?;
            for (s, check) in checks.iter().enumerate() {
                let actual = replay["total"][s].as_f64().unwrap();
                ensure!((actual - check["gain"].as_f64().unwrap()).abs() < 1e-8);
            }
            let mut out = std::io::BufWriter::new(std::fs::File::create_new(path)?);
            serde_json::to_writer(&mut out, &plan.export(&tree))?;
            out.flush()?;
        }
        if let Some(other_dir) = std::env::var_os("SECOND_RUN") {
            let dir = PathBuf::from(other_dir);
            let second: Value = serde_json::from_slice(&std::fs::read(dir.join("run.json"))?)?;
            let alt = read_profile(&tree, &path("SECOND_REFERENCE"))?;
            let mut values = read_values(&tree, &alt, &dir, &second)?;
            let extra = recover(&tree, &model, &alt, &mut values, &second, None)?;
            ensure!(checks.iter().chain(&extra).all(|r| r["absent"] == 0));
            let mut floors = Vec::new();
            for s in 0..tree.seats {
                ensure!(checks[s]["name"] == extra[s]["name"]);
                let opt = [&checks, &extra].map(|v| v[s]["gain"].as_f64().unwrap());
                let game = TwoTables::program(&tree, [&profile, &alt], [&q, &values], s);
                let mut floor = game.bounds(opt)?;
                if std::env::var_os("FRONTIER").is_some() {
                    floor["frontier"] = json!(game.frontier(opt, 5e-6)?);
                }
                floors.push(floor);
            }
            let report = json!({
                "first":checks, "second":extra, "floors":floors,
                "to_second":price(&tree, &profile, &alt, &q, &checks)?,
                "to_first":price(&tree, &alt, &profile, &values, &extra)?,
            });
            let f = std::fs::File::create_new(path("REPORT"))?;
            serde_json::to_writer(f, &report)?;
            return Ok(());
        }
        checks
    };
    let mut report = json!({"checks":checks});
    if std::env::var_os("STAGE_BR").is_some() {
        report["responses"] = json!(responses::<0>(&tree, &profile, &q, &checks)?);
    }
    if std::env::var_os("BOUNDED_BR").is_some() {
        report["limits"] = json!(LIMITS);
        report["bounded"] = json!(responses::<1>(&tree, &profile, &q, &checks)?);
    }
    if std::env::var_os("REVIVAL_BR").is_some() {
        ensure!(checks.iter().all(|r| r["absent"] == 0));
        report["floors"] = json!(FLOORS);
        report["factors"] = json!(FACTORS);
        report["revival"] = json!(responses::<2>(&tree, &profile, &q, &checks)?);
    }
    let mut results = Vec::new();
    for file in std::env::split_paths(&std::env::var_os("ALTERNATIVES").unwrap()) {
        let other = read_profile(&tree, &file)?;
        let mut r = price(&tree, &profile, &other, &q, &checks)?;
        if std::env::var_os("ENTRY_PLANS").is_some() {
            r["entries"] = json!(entry_plans(&tree, &profile, &other, &q, &checks)?);
        }
        if std::env::var_os("SUBSETS").is_some() {
            r["subsets"] = json!(combinations(&tree, &profile, &other, &q, &checks, &r)?);
        }
        eprintln!("SEAT_PRICE {} {}", results.len(), r["mean"]);
        results.push(r);
    }
    ensure!(!results.is_empty());
    let mut f = std::io::BufWriter::new(std::fs::File::create_new(path("REPORT"))?);
    report["rows"] = Value::Array(results);
    serde_json::to_writer(&mut f, &report)?;
    f.flush()?;
    Ok(())
}
