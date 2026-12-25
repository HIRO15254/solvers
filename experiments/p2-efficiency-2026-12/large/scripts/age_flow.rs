// Rename main in physical.rs to original_main and append. Cash/full ranges.
// Prediction uses only the two earlier saves. Last input is for scoring only.
const METRICS: usize = 7;
const STAGES: usize = 5;

fn outcome(
    rows: &[Row],
    nodes: &[Node],
    root: usize,
    hands: &[usize; 9],
    u: &[f64],
    seats: usize,
) -> Result<usize> {
    let mut count = seats;
    let mut raises = 0usize;
    let mut z = root;
    for &x in u {
        let a = action_at(&nodes[z], hands, x);
        let action = &rows[z].actions[a];
        count -= usize::from(action == "fold");
        raises += usize::from(action.starts_with("raise-to:"));
        z = nodes[z].next[a];
        if z == OUT {
            break;
        }
    }
    ensure!(z == OUT && count > 0);
    Ok(if count == 1 {
        0
    } else {
        1 + 3 * usize::from(count > 2) + raises.saturating_sub(1).min(2)
    })
}

fn age_flow(
    start: usize,
    end: usize,
    seats: usize,
    deals: usize,
    early: Document,
    mut full: Document,
    check: Option<Document>,
) -> Result<()> {
    ensure!(
        (2..=9).contains(&seats)
            && deals > 0
            && deals.is_multiple_of(40)
            && start > 0
            && start < end
    );
    let (nodes, root) = build(&full, &HashMap::new(), seats)?;
    let depth = full
        .nodes
        .iter()
        .map(|r| r.path.len() + 1)
        .max()
        .context("empty tree")?;
    let empty = interval(start, end, &early, &mut full, false)?;
    drop(full);
    let other = if let Some(next) = check {
        ensure!(next.nodes.len() == early.nodes.len());
        for (a, b) in early.nodes.iter().zip(&next.nodes) {
            ensure!(a.path == b.path && a.actions == b.actions && a.actor == b.actor);
        }
        let (q, r) = build(&next, &HashMap::new(), seats)?;
        ensure!(r == root);
        Some(q)
    } else {
        None
    };
    let alpha = weight_sum(start, false) / weight_sum(end, false);
    let fresh = 1. - weight_sum(end, false) / weight_sum(2 * end - start, false);
    let mut deck: [u8; 52] = std::array::from_fn(|i| i as u8);
    let mut rng = ChaCha8Rng::seed_from_u64(1701);
    let mut policy = ChaCha8Rng::seed_from_u64(5173);
    let mut hands = [0usize; 9];
    let mut draws = vec![0.; depth];
    let mut blocks = Vec::new();
    let mut worst: f64 = 0.;
    for _ in 0..40 {
        let mut totals = [[0.; STAGES + 4]; METRICS];
        for _ in 0..deals / 40 {
            for (s, h) in hands.iter_mut().take(seats).enumerate() {
                let i = 2 * s;
                deck.swap(i, rng.gen_range(i..52));
                deck.swap(i + 1, rng.gen_range(i + 1..52));
                *h = class(deck[i], deck[i + 1]);
            }
            for x in &mut draws {
                *x = policy.gen_range(0.0..1.0);
            }
            let mut count = seats;
            let mut raises = 0usize;
            let mut flat = false;
            let mut z = root;
            let mut old = [alpha; 9];
            let mut parts = [[0.; STAGES]; 9];
            for &x in &draws {
                let row = &nodes[z];
                let s = row.actor;
                let a = action_at(row, &hands, x);
                let i = hands[s] * row.next.len() + a;
                let prob = row.cumulative[i] - if a == 0 { 0. } else { row.cumulative[i - 1] };
                let before = old[s];
                let after = before * early.nodes[z].probabilities[hands[s]][a] / prob;
                ensure!((0.0..=1.0000001).contains(&after));
                old[s] = after.min(1.);
                let stage = match raises {
                    0 => 0,
                    1 => 1 + usize::from(flat),
                    2 => 3,
                    _ => 4,
                };
                parts[s][stage] += fresh * (before - old[s]) / (1. - alpha);
                let action = &early.nodes[z].actions[a];
                count -= usize::from(action == "fold");
                raises += usize::from(action.starts_with("raise-to:"));
                flat |= action.starts_with("call:");
                z = row.next[a];
                if z == OUT {
                    break;
                }
            }
            ensure!(z == OUT && count > 0);
            let k = if count == 1 {
                0
            } else {
                1 + 3 * usize::from(count > 2) + raises.saturating_sub(1).min(2)
            };
            let diff = old.map(|x| fresh * (alpha - x) / (1. - alpha));
            let ratio = diff[..seats].iter().map(|&x| 1. + x).product::<f64>();
            let row = &mut totals[k];
            row[0] += 1.;
            row[1] += ratio;
            row[2] += 1. + diff[..seats].iter().sum::<f64>();
            // Integrate the product of the other seats' likelihood ratios.
            // Its degree is at most eight, so five Gauss points are exact.
            let mut effect = [0.; STAGES];
            for (t, w) in [
                (0.046910077030668, 0.118463442528095),
                (0.230765344947158, 0.239314335249683),
                (0.5, 0.284444444444444),
                (0.769234655052842, 0.239314335249683),
                (0.953089922969332, 0.118463442528095),
            ] {
                let value = w * diff[..seats].iter().map(|&d| 1. + t * d).product::<f64>();
                for s in 0..seats {
                    let other = value / (1. + t * diff[s]);
                    for (v, &x) in effect.iter_mut().zip(&parts[s]) {
                        *v += other * x;
                    }
                }
            }
            worst = worst.max((effect.iter().sum::<f64>() + 1. - ratio).abs());
            for (v, x) in row[4..].iter_mut().zip(effect) {
                *v += x;
            }
            if let Some(ref other) = other {
                let actual = outcome(&early.nodes, other, root, &hands, &draws, seats)?;
                totals[actual][3] += 1.;
            }
        }
        blocks.push(totals);
    }
    ensure!(worst < 1e-10);
    println!(
        "{}",
        serde_json::json!({"start":start,"end":end,"seats":seats,"deals":deals,"empty":empty,"worst":worst,"alpha":alpha,"fresh":fresh,"checked":other.is_some(),"blocks":blocks})
    );
    Ok(())
}

fn main() -> Result<()> {
    let args = std::env::args().collect::<Vec<_>>();
    if args.get(1).map(String::as_str) != Some("--age-flow") {
        return original_main();
    }
    ensure!((8..=9).contains(&args.len()));
    age_flow(
        args[2].parse()?,
        args[3].parse()?,
        args[4].parse()?,
        args[5].parse()?,
        profile(&args[6])?,
        profile(&args[7])?,
        args.get(8).map(|f| profile(f)).transpose()?,
    )
}
