//! Full starting ranges. Read class profiles and a table_probe tree dump.
//! Reports visits, not EV. All sampled profiles use the same seed.
use anyhow::{Context, Result, ensure};
use rand::{Rng, SeedableRng};
use rand_chacha::ChaCha8Rng;
use serde::Deserialize;
use std::collections::{HashMap, HashSet};
use std::fs::File;
use std::io::{BufRead, BufReader};

#[derive(Deserialize, serde::Serialize)]
struct Document {
    format: String,
    version: u32,
    nodes: Vec<Row>,
}

#[derive(Deserialize, serde::Serialize)]
struct Row {
    path: Vec<String>,
    actor: usize,
    actions: Vec<String>,
    probabilities: Vec<Vec<f64>>,
}

#[derive(Deserialize)]
struct Leaf {
    path: Vec<String>,
    pot: u64,
    active: Vec<usize>,
}

struct Node {
    actor: usize,
    next: Vec<usize>,
    cumulative: Vec<f64>,
}

const HIGH: usize = usize::MAX;
const OTHER: usize = HIGH - 1;
const OUT: usize = HIGH - 2;

fn profile(file: &str) -> Result<Document> {
    let doc: Document = serde_json::from_reader(BufReader::new(File::open(file)?))?;
    ensure!(doc.version == 1 && doc.format == "p2-class-profile");
    Ok(doc)
}

type Reach = [[f64; 169]; 9];

struct Frame {
    early: Reach,
    late: Reach,
    index: usize,
    original: Vec<Vec<f64>>,
}

fn weight_sum(t: usize, cubic: bool) -> f64 {
    let t = t as f64;
    if cubic {
        (t * (t + 1.0)).powi(2)
    } else {
        t * (t + 1.0) * (2.0 * t + 1.0)
    }
}

// Subtract each seat's realization plan, never its conditional probabilities.
// Both input profiles must be in the same phase with the same averaging law.
fn interval(
    start: usize,
    end: usize,
    early: &Document,
    late: &mut Document,
    cubic: bool,
) -> Result<usize> {
    ensure!(start > 0 && start < end && early.nodes.len() == late.nodes.len());
    let alpha = weight_sum(start, cubic) / weight_sum(end, cubic);
    let mut stack = Vec::<Frame>::new();
    let mut empty = 0;
    for (i, a) in early.nodes.iter().enumerate() {
        let b = &mut late.nodes[i];
        ensure!(a.actor == b.actor && a.actions == b.actions && a.path == b.path);
        ensure!(a.actor < 9 && a.probabilities.len() == 169 && b.probabilities.len() == 169);
        stack.truncate(a.path.len());
        ensure!(stack.len() == a.path.len());
        let mut frame = Frame {
            early: [[1.0; 169]; 9],
            late: [[1.0; 169]; 9],
            index: i,
            original: std::mem::take(&mut b.probabilities),
        };
        if let Some(parent) = stack.last() {
            let p = &early.nodes[parent.index];
            ensure!(p.path == a.path[..a.path.len() - 1]);
            let k = p
                .actions
                .iter()
                .position(|v| Some(v) == a.path.last())
                .context("missing edge")?;
            frame.early = parent.early;
            frame.late = parent.late;
            for c in 0..169 {
                frame.early[p.actor][c] *= p.probabilities[c][k];
                frame.late[p.actor][c] *= parent.original[c][k];
            }
        } else {
            ensure!(i == 0);
        }
        ensure!(!a.actions.is_empty());
        for row in a.probabilities.iter().chain(&frame.original) {
            ensure!(row.len() == a.actions.len() && row.iter().all(|&x| x >= 0.0));
            ensure!((row.iter().sum::<f64>() - 1.0).abs() < 1e-8);
        }
        b.probabilities.reserve(169);
        for (c, current) in frame.original.iter().enumerate() {
            let prev = alpha * frame.early[a.actor][c];
            let total = frame.late[a.actor][c];
            let mass = total - prev;
            ensure!(mass >= -1e-10, "negative realization mass");
            if mass <= 1e-14 {
                empty += 1;
                b.probabilities.push(current.clone());
                continue;
            }
            let mut row = Vec::with_capacity(a.actions.len());
            for (&x, &y) in current.iter().zip(&a.probabilities[c]) {
                let delta = x * total - y * prev;
                ensure!(delta >= -1e-10, "negative realization at {i} / {c}");
                row.push(delta.max(0.0));
            }
            let sum = row.iter().sum::<f64>();
            ensure!(sum > 0.0 && (sum - mass).abs() <= 1e-9);
            for x in &mut row {
                *x /= sum;
            }
            b.probabilities.push(row);
        }
        stack.push(frame);
    }
    Ok(empty)
}

fn build(
    doc: &Document,
    leaves: &HashMap<Vec<String>, usize>,
    seats: usize,
) -> Result<(Vec<Node>, usize)> {
    let paths: HashMap<_, _> = doc
        .nodes
        .iter()
        .enumerate()
        .map(|(i, r)| (&r.path, i))
        .collect();
    ensure!(paths.len() == doc.nodes.len());
    let root = paths[&Vec::new()];
    let mut found = 0;
    let mut nodes = Vec::with_capacity(paths.len());
    for r in &doc.nodes {
        let width = r.actions.len();
        ensure!(r.actor < seats && width > 0 && r.probabilities.len() == 169);
        ensure!(r.actions.iter().collect::<HashSet<_>>().len() == width);
        let mut next = Vec::with_capacity(width);
        let mut path = r.path.clone();
        for action in &r.actions {
            path.push(action.clone());
            next.push(if let Some(&tag) = leaves.get(&path) {
                ensure!(!paths.contains_key(&path));
                found += 1;
                tag
            } else {
                paths.get(&path).copied().unwrap_or(OUT)
            });
            path.pop();
        }
        let mut cumulative = Vec::with_capacity(169 * width);
        for row in &r.probabilities {
            let sum = row.iter().sum::<f64>();
            ensure!(row.len() == width && (sum - 1.0).abs() <= 1e-6);
            let mut x = 0.0;
            for &p in row {
                ensure!(p >= 0.0);
                x += p;
                cumulative.push(x / sum);
            }
        }
        nodes.push(Node {
            actor: r.actor,
            next,
            cumulative,
        });
    }
    ensure!(found == leaves.len());
    Ok((nodes, root))
}

fn class(a: u8, b: u8) -> usize {
    let (x, y) = (usize::from(a / 4), usize::from(b / 4));
    if a % 4 == b % 4 {
        x.min(y) * 13 + x.max(y)
    } else {
        x.max(y) * 13 + x.min(y)
    }
}

fn sample(
    nodes: &[Node],
    root: usize,
    seats: usize,
    n: u64,
    physical: bool,
    count: &mut [u64],
    mut visit: impl FnMut(usize, usize),
) {
    let mut cards: [u8; 52] = std::array::from_fn(|i| i as u8);
    let mut deal = ChaCha8Rng::seed_from_u64(1701);
    let mut play = ChaCha8Rng::seed_from_u64(5173);
    let mut classes = [0; 9];
    for _ in 0..n {
        for (s, c) in classes.iter_mut().take(seats).enumerate() {
            let i = if physical { 2 * s } else { 0 };
            cards.swap(i, deal.gen_range(i..52));
            cards.swap(i + 1, deal.gen_range(i + 1..52));
            *c = class(cards[i], cards[i + 1]);
        }
        let mut z = root;
        while z < nodes.len() {
            let row = &nodes[z];
            visit(z, classes[row.actor]);
            let len = row.next.len();
            let i = len * classes[row.actor];
            let u = play.gen_range(0.0..1.0);
            let a = row.cumulative[i..i + len].partition_point(|&x| x <= u);
            z = row.next[a];
        }
        count[HIGH - z] += 1;
    }
}

fn terminal_counts(doc: Document, seats: usize, n: u64) -> Result<()> {
    ensure!((2..=9).contains(&seats) && n > 0);
    let (mut nodes, root) = build(&doc, &HashMap::new(), seats)?;
    let mut labels = Vec::new();
    for (row, node) in doc.nodes.iter().zip(&mut nodes) {
        for (action, child) in row.actions.iter().zip(&mut node.next) {
            if *child == OUT {
                *child = HIGH - labels.len();
                labels.push((&row.path, action));
            }
        }
    }
    let mut visits = vec![0; labels.len()];
    sample(&nodes, root, seats, n, true, &mut visits, |_, _| {});
    ensure!(visits.iter().sum::<u64>() == n);
    let mut out = std::io::BufWriter::new(std::io::stdout().lock());
    for ((path, action), count) in labels.into_iter().zip(visits) {
        serde_json::to_writer(&mut out, &(path, action, count))?;
        std::io::Write::write_all(&mut out, b"\n")?;
    }
    std::io::Write::flush(&mut out)?;
    Ok(())
}

// Follow both strategies while their actions still match. At a given
// history and deal, action a is shared with probability min(p_a,q_a).
// The remaining probability is TV; once the actions differ, stop the
// shared walk. This measures disagreement, not loss of utility.
fn couple(a: &Document, b: &Document, seats: usize, deals: u64) -> Result<()> {
    ensure!((3..=9).contains(&seats) && deals > 0 && a.nodes.len() == b.nodes.len());
    let (left, root) = build(a, &HashMap::new(), seats)?;
    let (right, other) = build(b, &HashMap::new(), seats)?;
    ensure!(root == other);
    let mut family = Vec::with_capacity(left.len());
    for (x, y) in a.nodes.iter().zip(&b.nodes) {
        ensure!(x.path == y.path && x.actor == y.actor && x.actions == y.actions);
        let raises = x
            .path
            .iter()
            .filter(|k| k.starts_with("raise-to:") || k.starts_with("bet-to:"))
            .count();
        let folds = x.path.iter().filter(|k| k.as_str() == "fold").count();
        ensure!(folds + 2 <= seats);
        family.push(if raises < 3 {
            raises
        } else if folds + 2 == seats {
            3
        } else {
            4
        });
    }
    let mut cards: [u8; 52] = std::array::from_fn(|i| i as u8);
    let mut deal = ChaCha8Rng::seed_from_u64(1701);
    let mut actions = [
        ChaCha8Rng::seed_from_u64(5173),
        ChaCha8Rng::seed_from_u64(5173),
    ];
    let mut shared = ChaCha8Rng::seed_from_u64(7351);
    let mut classes = [0; 9];
    let mut visits = [[0u64; 5]; 3];
    let mut seen_four = [0u64; 3];
    let mut diverged = [0u64; 5];
    let mut same = 0;
    for _ in 0..deals {
        for (s, c) in classes.iter_mut().take(seats).enumerate() {
            let i = 2 * s;
            cards.swap(i, deal.gen_range(i..52));
            cards.swap(i + 1, deal.gen_range(i + 1..52));
            *c = class(cards[i], cards[i + 1]);
        }
        for (k, nodes) in [&left, &right].into_iter().enumerate() {
            let mut z = root;
            let mut four = false;
            while z < nodes.len() {
                let r = &nodes[z];
                four |= family[z] >= 3;
                visits[k][family[z]] += 1;
                let width = r.next.len();
                let start = classes[r.actor] * width;
                let u = actions[k].gen_range(0.0..1.0);
                let selected = r.cumulative[start..start + width].partition_point(|&p| p <= u);
                z = r.next[selected];
            }
            seen_four[k] += u64::from(four);
        }
        let mut z = root;
        let mut four = false;
        'walk: while z < left.len() {
            visits[2][family[z]] += 1;
            four |= family[z] >= 3;
            let (x, y) = (&left[z], &right[z]);
            let start = classes[x.actor] * x.next.len();
            let u = shared.gen_range(0.0..1.0);
            let (mut p, mut q, mut overlap) = (0.0, 0.0, 0.0);
            for (j, &child) in x.next.iter().enumerate() {
                let (px, qx) = (x.cumulative[start + j], y.cumulative[start + j]);
                overlap += (px - p).min(qx - q);
                if u < overlap {
                    z = child;
                    continue 'walk;
                }
                (p, q) = (px, qx);
            }
            diverged[family[z]] += 1;
            break;
        }
        if z >= left.len() {
            same += 1;
        }
        seen_four[2] += u64::from(four);
    }
    ensure!(same + diverged.iter().sum::<u64>() == deals);
    println!(
        "{}",
        serde_json::json!({
            "seats":seats,"deals":deals,"visits":visits,"seen_four":seen_four,
            "first_difference":diverged,"same":same,
        })
    );
    Ok(())
}

fn class_counts(doc: Document, seats: usize, n: u64) -> Result<()> {
    ensure!((2..=9).contains(&seats) && n > 0);
    let (nodes, root) = build(&doc, &HashMap::new(), seats)?;
    let mut counts = vec![[0_u64; 169]; nodes.len()];
    sample(&nodes, root, seats, n, true, &mut [0; 3], |z, c| {
        counts[z][c] += 1;
    });
    ensure!(counts[root].iter().sum::<u64>() == n);
    let mut out = std::io::BufWriter::new(std::io::stdout().lock());
    for (node, row) in doc.nodes.iter().zip(counts) {
        if row.iter().any(|&x| x != 0) {
            serde_json::to_writer(&mut out, &(&node.path, row.as_slice()))?;
            std::io::Write::write_all(&mut out, b"\n")?;
        }
    }
    std::io::Write::flush(&mut out)?;
    Ok(())
}

// Under a realization-weighted average, each seat independently selects
// the prefix or the suffix once per hand. Infer the prefix probability
// conditional on all of that seat's actions, including any final fold.
fn age(
    early: Document,
    mut full: Document,
    seats: usize,
    deals: u64,
    start: usize,
    end: usize,
) -> Result<()> {
    const BLOCKS: u64 = 40;
    ensure!((2..=9).contains(&seats) && deals > 0 && deals.is_multiple_of(BLOCKS));
    let (nodes, root) = build(&full, &HashMap::new(), seats)?;
    let depth = full
        .nodes
        .iter()
        .map(|n| n.path.len() + 1)
        .max()
        .context("empty profile")?;
    // Validate the decomposition even along histories not sampled below.
    let empty = interval(start, end, &early, &mut full, false)?;
    drop(full);
    let alpha = weight_sum(start, false) / weight_sum(end, false);
    let mut cards: [u8; 52] = std::array::from_fn(|i| i as u8);
    let mut deal = ChaCha8Rng::seed_from_u64(1701);
    let mut play = ChaCha8Rng::seed_from_u64(5173);
    let mut classes = [0; 9];
    let mut draws = vec![0.0; depth];
    let mut blocks = Vec::with_capacity(BLOCKS as usize);
    for _ in 0..BLOCKS {
        let mut totals = [[0.0; 6]; 7];
        for _ in 0..deals / BLOCKS {
            for (s, c) in classes.iter_mut().take(seats).enumerate() {
                let i = 2 * s;
                cards.swap(i, deal.gen_range(i..52));
                cards.swap(i + 1, deal.gen_range(i + 1..52));
                *c = class(cards[i], cards[i + 1]);
            }
            for draw in &mut draws {
                *draw = play.gen_range(0.0..1.0);
            }
            let mut prior = [alpha; 9];
            let mut live = [true; 9];
            let mut count = seats;
            let mut raises = 0_usize;
            let mut z = root;
            for &u in &draws {
                let row = &nodes[z];
                let s = row.actor;
                ensure!(live[s]);
                let width = row.next.len();
                let i = classes[s] * width;
                let cdf = &row.cumulative[i..i + width];
                let k = cdf.partition_point(|&p| p <= u);
                let prob = cdf[k] - if k > 0 { cdf[k - 1] } else { 0.0 };
                prior[s] *= early.nodes[z].probabilities[classes[s]][k] / prob;
                ensure!((0.0..=1.0000001).contains(&prior[s]), "incompatible prefix");
                let action = &early.nodes[z].actions[k];
                if action == "fold" {
                    live[s] = false;
                    count -= 1;
                } else if action.starts_with("raise-to:") {
                    raises += 1;
                }
                z = row.next[k];
                if z == OUT {
                    break;
                }
            }
            ensure!(z == OUT && count > 0);
            let group = if count == 1 {
                0
            } else {
                1 + 3 * usize::from(count > 2) + raises.saturating_sub(1).min(2)
            };
            let mut none = 1.0;
            let mut one = 0.0;
            let mut no_folded = 1.0;
            for (&p, &active) in prior[..seats].iter().zip(&live) {
                let p = p.min(1.0);
                if active {
                    one = one * (1.0 - p) + none * p;
                    none *= 1.0 - p;
                } else {
                    no_folded *= 1.0 - p;
                }
            }
            let chance = 1.0 - (1.0 - alpha).powi(count as i32);
            let values = [
                1.0,
                chance,
                one,
                1.0 - none - one,
                none * no_folded,
                count as f64,
            ];
            for (x, v) in totals[group].iter_mut().zip(values) {
                *x += v;
            }
        }
        blocks.push(totals);
    }
    println!(
        "{}",
        serde_json::json!({ "alpha":alpha, "seats":seats, "start":start,
        "end":end, "empty":empty, "deals":deals, "blocks":blocks })
    );
    Ok(())
}

fn action_at(node: &Node, classes: &[usize; 9], draw: f64) -> usize {
    let width = node.next.len();
    let start = classes[node.actor] * width;
    node.cumulative[start..start + width].partition_point(|&p| p <= draw)
}

struct Facing {
    opener: usize,
    callers: usize,
    actions: Vec<usize>,
}

fn facing_open(doc: &Document, bits: &[usize]) -> Result<Vec<Option<Facing>>> {
    let actors: HashMap<_, _> = doc
        .nodes
        .iter()
        .map(|r| (r.path.as_slice(), r.actor))
        .collect();
    doc.nodes
        .iter()
        .zip(bits)
        .map(|(row, &bit)| {
            if bit != 2 {
                return Ok(None);
            }
            let at = row
                .path
                .iter()
                .position(|s| s.starts_with("raise-to:"))
                .context("missing open")?;
            let opener = actors[&row.path[..at]];
            ensure!(opener != row.actor);
            let callers = row.path[at + 1..]
                .iter()
                .filter(|s| s.starts_with("call:"))
                .count();
            let mut actions = Vec::new();
            for label in &row.actions {
                actions.push(if label == "fold" {
                    0
                } else if label.starts_with("call:") {
                    1
                } else {
                    ensure!(label.starts_with("raise-to:"), "unexpected response");
                    2
                });
            }
            Ok(Some(Facing {
                opener,
                callers,
                actions,
            }))
        })
        .collect()
}

// Visit a prefix according to `before`. At each visited decision integrate
// the difference in action probabilities, then play every changed action out
// under `after`. The conditional values telescope in expectation. A draw
// from a later depth is independent of how this prefix was reached.
fn integrate_changes(
    before: &[Node],
    after: &[Node],
    mut z: usize,
    payoffs: &[[u64; 6]],
    classes: &[usize; 9],
    draws: &[f64],
    delta: &mut [f64; 6],
) {
    for (depth, &draw) in draws.iter().enumerate() {
        let node = &before[z];
        let start = classes[node.actor] * node.next.len();
        let mut previous = 0.0;
        for (k, &child) in node.next.iter().enumerate() {
            let diff = after[z].cumulative[start + k] - node.cumulative[start + k];
            let weight = diff - previous;
            previous = diff;
            if weight == 0.0 {
                continue;
            }
            let mut leaf = child;
            for &u in &draws[depth + 1..] {
                if leaf >= after.len() {
                    break;
                }
                let n = &after[leaf];
                leaf = n.next[action_at(n, classes, u)];
            }
            for (out, &x) in delta.iter_mut().zip(&payoffs[leaf - after.len()]) {
                *out += weight * x as f64;
            }
        }
        z = node.next[action_at(node, classes, draw)];
        if z >= before.len() {
            return;
        }
    }
    unreachable!("decision path exceeded maximum depth");
}

// Simulate every subset of the four groups of decisions on shared cards
// and one independent action draw per decision depth. A path never reuses a draw.
fn switches(
    a: Document,
    b: Document,
    seats: usize,
    deals: u64,
    tags: &str,
    mode: &str,
) -> Result<()> {
    let blind_split = mode == "--blind-switches";
    let explain_open = mode == "--open-switches";
    let explain_lines = mode == "--line-switches";
    let smooth = mode == "--smooth-delta";
    const BLOCKS: u64 = 40;
    ensure!((2..=9).contains(&seats) && deals > 0 && deals.is_multiple_of(BLOCKS));
    let mut leaves = HashMap::new();
    let mut payoffs = Vec::new();
    for line in BufReader::new(File::open(tags)?).lines() {
        let (path, values): (Vec<String>, [u64; 6]) = serde_json::from_str(&line?)?;
        let id = a.nodes.len() + payoffs.len();
        ensure!(leaves.insert(path, id).is_none());
        payoffs.push(values);
    }
    ensure!(a.nodes.len() == b.nodes.len() && !leaves.is_empty());
    let (left, root) = build(&a, &leaves, seats)?;
    let (right, other) = build(&b, &leaves, seats)?;
    ensure!(other == root);
    let mut bits = Vec::with_capacity(left.len());
    let mut depth = 0;
    let mut entry = false;
    if blind_split {
        ensure!(seats >= 3, "blind split expects BTN, SB and BB");
    }
    for (x, y) in a.nodes.iter().zip(&b.nodes) {
        ensure!(x.path == y.path && x.actor == y.actor && x.actions == y.actions);
        let group = if !blind_split {
            x.path
                .iter()
                .filter(|k| k.starts_with("raise-to:"))
                .count()
                .min(3)
        } else if x.path.len() < seats - 2 || x.path[..seats - 2].iter().any(|k| k != "fold") {
            0
        } else if x.path.len() == seats - 2 {
            ensure!(x.actor == 1 && x.actions.iter().any(|a| a == "check"));
            entry = true;
            1
        } else {
            ensure!(
                matches!(x.actor, 1 | 2),
                "unexpected actor after folds to SB"
            );
            1 + x.actor
        };
        bits.push(1_usize << group);
        depth = depth.max(x.path.len() + 1);
    }
    ensure!(!blind_split || entry, "missing SB check option");
    let explain = explain_open.then(|| facing_open(&a, &bits)).transpose()?;
    ensure!(left.iter().all(|n| !n.next.contains(&OUT)));
    drop((a, b, leaves));
    let mut cards: [u8; 52] = std::array::from_fn(|i| i as u8);
    let mut deal = ChaCha8Rng::seed_from_u64(1701);
    let mut play = ChaCha8Rng::seed_from_u64(5173);
    let mut draws = vec![0.0; depth];
    let mut classes = [0; 9];
    for _ in 0..BLOCKS {
        let mut totals = [[0_u64; 6]; 16];
        let mut integrated = [[0.0; 6]; 2];
        let mut changes = std::collections::BTreeMap::<[usize; 5], [i64; 6]>::new();
        let mut visits = std::collections::BTreeMap::<[usize; 4], [u64; 2]>::new();
        for _ in 0..deals / BLOCKS {
            for (s, c) in classes.iter_mut().take(seats).enumerate() {
                let i = 2 * s;
                cards.swap(i, deal.gen_range(i..52));
                cards.swap(i + 1, deal.gen_range(i + 1..52));
                *c = class(cards[i], cards[i + 1]);
            }
            for draw in &mut draws {
                *draw = play.gen_range(0.0..1.0);
            }
            if smooth {
                integrate_changes(
                    &left,
                    &right,
                    root,
                    &payoffs,
                    &classes,
                    &draws,
                    &mut integrated[0],
                );
                integrate_changes(
                    &right,
                    &left,
                    root,
                    &payoffs,
                    &classes,
                    &draws,
                    &mut integrated[1],
                );
            }
            for (mask, total) in totals.iter_mut().enumerate() {
                if smooth && mask != 0 && mask != 15 {
                    continue;
                }
                let mut z = root;
                for (depth, &u) in draws.iter().enumerate() {
                    let row = if mask & bits[z] == 0 {
                        &left[z]
                    } else {
                        &right[z]
                    };
                    let k = action_at(row, &classes, u);
                    let info = explain.as_ref().and_then(|v| v[z].as_ref());
                    if explain_lines || info.is_some() {
                        let bit = bits[z];
                        let [x, y, w] =
                            info.map_or([bit, z, row.actor], |s| [s.opener, row.actor, s.callers]);
                        let code = |i: usize| info.map_or(i, |s| s.actions[i]);
                        if mask == 0 || mask == 15 {
                            visits.entry([x, y, w, code(k)]).or_default()[mask / 15] += 1;
                        }
                        // Follow the selected prefix, switch the current stage
                        // for the remaining decisions, then telescope. Average
                        // both directions with Shapley weights for the other stages.
                        let other = mask ^ bit;
                        let alternate = |i: usize| {
                            if other & bits[i] == 0 {
                                &left[i]
                            } else {
                                &right[i]
                            }
                        };
                        let j = action_at(alternate(z), &classes, u);
                        if j != k {
                            let finish = |mut v: usize| {
                                for &draw in &draws[depth + 1..] {
                                    if v >= left.len() {
                                        break;
                                    }
                                    let n = alternate(v);
                                    v = n.next[action_at(n, &classes, draw)];
                                }
                                payoffs[v - left.len()]
                            };
                            let (before, after) = if mask & bit == 0 { (k, j) } else { (j, k) };
                            let key = [x, y, w, code(before), code(after)];
                            let remaining = mask & !bit;
                            let weight = if remaining == 0 || remaining == 15 - bit {
                                3
                            } else {
                                1
                            };
                            let a = finish(row.next[before]);
                            let b = finish(row.next[after]);
                            for ((sum, x), y) in
                                changes.entry(key).or_default().iter_mut().zip(a).zip(b)
                            {
                                *sum += weight * (y as i64 - x as i64);
                            }
                        }
                    }
                    z = row.next[k];
                    if z >= left.len() {
                        for (x, y) in total.iter_mut().zip(payoffs[z - left.len()]) {
                            *x += y;
                        }
                        break;
                    }
                }
                ensure!(z >= left.len());
            }
        }
        if explain_open || explain_lines {
            println!(
                "{}",
                serde_json::to_string(&(
                    totals,
                    changes.into_iter().collect::<Vec<_>>(),
                    visits.into_iter().collect::<Vec<_>>()
                ))?
            );
        } else if smooth {
            let record = (totals[0], totals[15], integrated);
            println!("{}", serde_json::to_string(&record)?);
        } else {
            println!("{}", serde_json::to_string(&totals)?);
        }
    }
    Ok(())
}

fn main() -> Result<()> {
    let mut args = std::env::args().skip(1);
    let dump = args.next().context("table dump")?;
    if matches!(dump.as_str(), "--terminals" | "--visits") {
        let seats = args.next().context("seat count")?.parse()?;
        let deals = args.next().context("number of deals")?.parse()?;
        let doc = profile(&args.next().context("profile")?)?;
        ensure!(args.len() == 0);
        if dump == "--visits" {
            return class_counts(doc, seats, deals);
        }
        return terminal_counts(doc, seats, deals);
    }
    if matches!(
        dump.as_str(),
        "--switches"
            | "--blind-switches"
            | "--open-switches"
            | "--line-switches"
            | "--smooth-delta"
    ) {
        let seats = args.next().context("seat count")?.parse()?;
        let deals = args.next().context("number of deals")?.parse()?;
        let tags = args.next().context("terminal labels")?;
        let a = profile(&args.next().context("left profile")?)?;
        let b = profile(&args.next().context("right profile")?)?;
        ensure!(args.len() == 0);
        return switches(a, b, seats, deals, &tags, &dump);
    }
    if dump == "--age" {
        let start = args.next().context("prefix length")?.parse()?;
        let end = args.next().context("full length")?.parse()?;
        let seats = args.next().context("seat count")?.parse()?;
        let deals = args.next().context("number of deals")?.parse()?;
        let early = profile(&args.next().context("prefix profile")?)?;
        let full = profile(&args.next().context("cumulative profile")?)?;
        ensure!(args.len() == 0);
        return age(early, full, seats, deals, start, end);
    }
    if dump == "--couple" {
        let seats = args.next().context("seat count")?.parse()?;
        let deals = args.next().context("number of deals")?.parse()?;
        let a = profile(&args.next().context("left profile")?)?;
        let b = profile(&args.next().context("right profile")?)?;
        ensure!(args.len() == 0);
        return couple(&a, &b, seats, deals);
    }
    if matches!(dump.as_str(), "--export-window" | "--export-window-cubic") {
        let start = args.next().context("start")?.parse()?;
        let end = args.next().context("end")?.parse()?;
        let early = profile(&args.next().context("early profile")?)?;
        let mut late = profile(&args.next().context("late profile")?)?;
        let out = args.next().context("output profile")?;
        ensure!(args.len() == 0);
        let empty = interval(start, end, &early, &mut late, dump.ends_with("-cubic"))?;
        let mut file = std::io::BufWriter::new(File::create_new(out)?);
        serde_json::to_writer(&mut file, &late)?;
        std::io::Write::flush(&mut file)?;
        eprintln!("WINDOW {start} {end} {empty}");
        return Ok(());
    }
    let seats: usize = args.next().context("number of seats")?.parse()?;
    let threshold: u64 = args.next().context("large pot in chips")?.parse()?;
    let n: u64 = args.next().context("sample size")?.parse()?;
    ensure!((3..=9).contains(&seats) && n > 0 && threshold > 0);
    let mut leaves = HashMap::new();
    for line in BufReader::new(File::open(dump)?).lines() {
        let leaf: Leaf = serde_json::from_str(&line?)?;
        ensure!(leaf.active.len() == 3);
        let kind = if leaf.pot >= threshold { HIGH } else { OTHER };
        ensure!(leaves.insert(leaf.path, kind).is_none());
    }
    ensure!(!leaves.is_empty() && args.len() > 0);
    while let Some(file) = args.next() {
        let (file, doc, block) = if file == "--window" {
            let start = args.next().context("start")?.parse()?;
            let end = args.next().context("end")?.parse()?;
            let prefix = args.next().context("early profile")?;
            let file = args.next().context("late profile")?;
            let early = profile(&prefix)?;
            let mut late = profile(&file)?;
            let missing = interval(start, end, &early, &mut late, false)?;
            (
                file,
                late,
                Some(
                    serde_json::json!({"prefix":prefix,"start":start,"end":end,"empty_rows":missing}),
                ),
            )
        } else {
            let doc = profile(&file)?;
            (file, doc, None)
        };
        let (nodes, root) = build(&doc, &leaves, seats)?;
        drop(doc);
        let mut physical = [0; 3];
        let mut independent = [0; 3];
        sample(&nodes, root, seats, n, true, &mut physical, |_, _| {});
        sample(&nodes, root, seats, n, false, &mut independent, |_, _| {});
        let mut outcome = serde_json::json!({"file":file,"deals":n,"threshold":threshold,
            "seats":seats,"leaves":leaves.len(),"physical":physical,"independent":independent});
        if let Some(block) = block {
            outcome["window"] = block;
        }
        println!("{outcome}");
    }
    Ok(())
}
