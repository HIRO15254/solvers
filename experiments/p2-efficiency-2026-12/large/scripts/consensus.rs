// Append to seat_price.rs inside the isolated l0::values test module.
// Fit each seat separately against two fixed opponents. No third-table
// information (including its reach probabilities) enters the fitted plan.
#[derive(Clone, Copy, PartialEq)]
enum Rule {
    Pooled,
    Dominant,
    Overlap,
}

fn move_mass(rule: Rule, prior: &[f64], values: &[[f64; 2]], next: &mut [f64]) {
    next.fill(0.);
    if rule == Rule::Pooled {
        let best = values
            .iter()
            .map(|[a, b]| a + b)
            .fold(f64::NEG_INFINITY, f64::max);
        let selected = |i: usize| values[i][0] + values[i][1] == best;
        let weight: f64 = (0..prior.len())
            .filter(|&i| selected(i))
            .map(|i| prior[i])
            .sum();
        if weight > 0. {
            for (i, &p) in prior.iter().enumerate() {
                if selected(i) {
                    next[i] = p / weight;
                }
            }
        } else {
            next[(0..prior.len()).find(|&i| selected(i)).unwrap()] = 1.;
        }
        return;
    }
    for (i, &p) in prior.iter().enumerate() {
        if p == 0. {
            continue;
        }
        let mut best = 0.;
        let mut dest = i;
        for (j, v) in values.iter().enumerate() {
            let gain = (v[0] - values[i][0]).min(v[1] - values[i][1]);
            if gain > best {
                best = gain;
                dest = j;
            }
        }
        let moved = if rule == Rule::Overlap {
            p * prior[dest]
        } else {
            p
        };
        next[dest] += moved;
        next[i] += p - moved;
    }
}

#[test]
fn opposite_rankings_do_not_justify_moving_mass() {
    // Both donors prefer either nonzero decision over action 0. Only
    // donor A prefers action 1 over 2. Pooled can discard all of action 1.
    let prior = [0.5, 0.25, 0.25];
    let values = [[0., 0.], [4., 1.], [3., 3.]];
    let mut next = [0.; 3];
    move_mass(Rule::Pooled, &prior, &values, &mut next);
    assert_eq!(next, [0., 0., 1.]);
    move_mass(Rule::Dominant, &prior, &values, &mut next);
    assert_eq!(next, [0., 0.25, 0.75]);
    move_mass(Rule::Overlap, &prior, &values, &mut next);
    assert_eq!(next, [0.375, 0.25, 0.375]);
    move_mass(Rule::Overlap, &[1., 0., 0.], &values, &mut next);
    assert_eq!(next, [1., 0., 0.]);
}

struct Snapshot {
    base: Profile,
    q: Vec<Vec<f64>>,
    checks: Vec<Value>,
}

fn fit_pair(tree: &Tree, donors: [&Snapshot; 2], start: &Profile, rule: Rule) -> Result<Profile> {
    let mut plan = start.clone();
    // pending[z][c*k+a] accumulates changes at the next own decisions,
    // not the change in the probability of getting to them.
    let mut pending: Vec<_> = donors[0].q.iter().map(|v| vec![[0.; 2]; v.len()]).collect();
    let mut gains = vec![[0.; 2]; tree.seats];
    for (z, node) in tree.nodes.iter().enumerate().rev() {
        let Some(s) = node.actor else { continue };
        let mut parent = None;
        let mut cursor = z;
        while let Some((u, a)) = tree.nodes[cursor].parent {
            if tree.nodes[u].actor == Some(s) {
                parent = Some((u, a));
                break;
            }
            cursor = u;
        }
        let k = node.children.len();
        let (earlier, here) = pending.split_at_mut(z);
        for c in 0..169 {
            let values = &mut here[0][c * k..(c + 1) * k];
            for (j, donor) in donors.iter().enumerate() {
                let q = &donor.q[z][c * k..(c + 1) * k];
                let old: f64 = donor
                    .base
                    .row(tree, z, c)
                    .iter()
                    .zip(q)
                    .map(|(p, v)| p * v)
                    .sum();
                for (v, x) in values.iter_mut().zip(q) {
                    v[j] += x - old;
                }
            }
            let next = plan.row_mut(tree, z, c);
            move_mass(rule, start.row(tree, z, c), values, next);
            ensure!((next.iter().sum::<f64>() - 1.).abs() < 1e-9 && next.iter().all(|&x| x >= 0.));
            let target = if let Some((u, a)) = parent {
                &mut earlier[u][c * tree.nodes[u].children.len() + a]
            } else {
                &mut gains[s]
            };
            for (p, v) in next.iter().zip(values) {
                target[0] += p * v[0];
                target[1] += p * v[1];
            }
        }
    }
    // Independent forward pass, including changes to own reach.
    for (j, d) in donors.iter().enumerate() {
        let prior = price(tree, &d.base, start, &d.q, &d.checks)?;
        let actual = price(tree, &d.base, &plan, &d.q, &d.checks)?;
        for (s, pair) in gains.iter().enumerate() {
            ensure!((pair[j] - actual["total"][s].as_f64().unwrap()).abs() < 1e-8);
            if rule != Rule::Pooled {
                ensure!(pair[j] + 1e-8 >= prior["total"][s].as_f64().unwrap());
            }
        }
    }
    Ok(plan)
}

#[test]
#[ignore = "test transfer of two fixed-table corrections on a third saved snapshot"]
fn consensus_transfer() -> Result<()> {
    let path = |s| PathBuf::from(std::env::var_os(s).unwrap());
    let cfg = path("GAME_FILE");
    let game = super::super::game_from_config(&std::fs::read_to_string(&cfg)?, &cfg)?;
    ensure!(game.is_chip_ev());
    let tree = Tree::build_with(&game, FlopValues::CHECKDOWN)?;
    let cache = path("EQUITY_DIR");
    let tables = (
        HuShowdownTable::load_or_build(&cache)?,
        ThreeWayTable::load_or_build_dealt(&cache, 4096, 0, OpponentDeal::Disjoint)?,
    );
    let inputs = (&tables.0, &tables.1);
    let model = Model::new(
        &game,
        &inputs,
        super::super::EvaluationOptions {
            fold_cards: true,
            disjoint_hands: true,
            ..Default::default()
        },
    )?;
    ensure!(model.support.iter().all(|r| r.len() == 169));
    let load = |dir, reference| -> Result<Snapshot> {
        let dir = path(dir);
        let run = serde_json::from_slice(&std::fs::read(dir.join("run.json"))?)?;
        let base = read_profile(&tree, &path(reference))?;
        let mut q = read_values(&tree, &base, &dir, &run)?;
        let checks = recover(&tree, &model, &base, &mut q, &run, None)?;
        ensure!(checks.iter().all(|r| r["absent"] == 0));
        Ok(Snapshot { base, q, checks })
    };
    let a = load("RUN_DIR", "REFERENCE")?;
    let b = load("SECOND_RUN", "SECOND_REFERENCE")?;
    let start = read_profile(&tree, &path("START_PROFILE"))?;
    let mut plans = Vec::new();
    for (name, rule) in [
        ("pooled", Rule::Pooled),
        ("dominant", Rule::Dominant),
        ("overlap", Rule::Overlap),
    ] {
        plans.push((name, fit_pair(&tree, [&a, &b], &start, rule)?));
    }
    if let Some(dir) = std::env::var_os("FIT_OUT") {
        for (name, plan) in &plans {
            let file = Path::new(&dir).join(format!("{name}.json"));
            let mut writer = std::io::BufWriter::new(std::fs::File::create_new(file)?);
            serde_json::to_writer(&mut writer, &plan.export(&tree))?;
            writer.flush()?;
        }
    }
    // Only after fitting do we open the held-out action values.
    let c = load("HELD_RUN", "HELD_REFERENCE")?;
    let mut reports = Vec::new();
    for snapshot in [a, b, c] {
        let mut rows = json!({"checks": snapshot.checks, "start": price(&tree, &snapshot.base, &start, &snapshot.q, &snapshot.checks)?});
        for (name, plan) in &plans {
            rows[*name] = price(&tree, &snapshot.base, plan, &snapshot.q, &snapshot.checks)?;
        }
        reports.push(rows);
    }
    serde_json::to_writer(std::fs::File::create_new(path("REPORT"))?, &reports)?;
    Ok(())
}
