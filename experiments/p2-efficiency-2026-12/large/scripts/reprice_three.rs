// Include in the seat_price test module. Cash, equal starting stacks, unit BB,
// absolute values only. The same solver reach factors are used on both sides.
struct Entry {
    node: usize,
    risk: f64,
    ordinary: f64,
    observed: f64,
    delta: [[f64; 169]; 3],
    value: [f64; 3],
}

fn read_absolute(tree: &Tree, nodes: &[usize], path: &Path) -> Result<Vec<Option<ThreeTable>>> {
    use std::io::BufRead;
    let mut rows = Vec::new();
    for line in BufReader::new(std::fs::File::open(path)?).lines() {
        let mut r: Value = serde_json::from_str(&line?)?;
        let z = *nodes.get(rows.len()).context("too many table rows")?;
        let leaf = tree.nodes[z].terminal.as_ref().unwrap();
        ensure!(
            r["node"] == z && r["active"] == json!(leaf.active) && r["path"] == json!(tree.path(z))
        );
        let tab = r["table"].take();
        ensure!(tab["excess"].as_bool() != Some(true), "not absolute values");
        let parsed: Option<ThreeTable> = serde_json::from_value(tab)?;
        if let Some(t) = &parsed {
            ensure!(t.active.len() == 3 && t.active.iter().all(|v| v.len() == 169));
        }
        rows.push(parsed);
    }
    ensure!(rows.len() == nodes.len());
    Ok(rows)
}

// A constant continuation of one gives exactly the coefficient used by
// SolveValues::apply, including the joint-card normalization and folded cards.
fn exposures(
    tree: &Tree,
    model: &Model<'_>,
    base: &Profile,
    stack: f64,
    old: &[Option<ThreeTable>],
    fresh: &[Option<ThreeTable>],
) -> Result<Vec<Entry>> {
    let solve = SolveValues::build(tree, SolveValueOptions::default())?;
    let unit = ThreeTable {
        active: vec![vec![Some(1.); 169]; 3],
        ..Default::default()
    };
    solve.set_tables(vec![Some(unit); solve.leaves.len()])?;
    let reach = solver_reaches(tree, base, model);
    let mut rows: Vec<_> = solve
        .leaves
        .iter()
        .map(|&node| Entry {
            node,
            risk: 0.,
            ordinary: 0.,
            observed: 0.,
            delta: [[0.; 169]; 3],
            value: [0.; 3],
        })
        .collect();
    let mut mass = vec![[0.; 169]; tree.nodes.len()];
    for s in 0..tree.seats {
        solve.apply(tree, model, &reach, s, [&mut mass]);
        for (i, e) in rows.iter_mut().enumerate() {
            let z = e.node;
            let leaf = tree.nodes[z].terminal.as_ref().unwrap();
            let Some(j) = leaf.active.iter().position(|&v| v == s) else {
                continue;
            };
            // Missing tables or classes use a separate checkdown evaluator.
            // Force those sites to refresh; do not assign a zero utility.
            let (Some(a), Some(b)) = (&old[i], &fresh[i]) else {
                continue;
            };
            let mut pot = 0.;
            let mut folded = 0.;
            for (seat, state) in leaf.state.seats.iter().enumerate() {
                let contributed = state.total_committed().0 as f64;
                pot += contributed;
                if !leaf.active.contains(&seat) {
                    folded += contributed;
                }
            }
            for c in 0..169 {
                let (Some(x), Some(y)) = (a.active[j][c], b.active[j][c]) else {
                    continue;
                };
                let hi = 2. * stack + folded;
                ensure!(
                    x >= -stack - 1e-7 && x <= hi + 1e-7 && y >= -stack - 1e-7 && y <= hi + 1e-7
                );
                let p = reach[z].pi(s, c);
                let w = mass[z][c] * Classes::get().n(c) as f64 * model.weights[s][c]
                    / model.normalizers[s];
                ensure!(w >= 0. && w.is_finite() && (0.0..=1.00000001).contains(&p));
                let scale = w * p.max(1. - p) / tree.seats as f64;
                e.risk += scale * (x + stack).max(hi - x);
                e.ordinary += w * p * pot / 3.;
                e.observed += scale * (x - y).abs();
                e.delta[j][c] = w * (x - y);
                e.value[j] += p * e.delta[j][c];
            }
        }
    }
    let complete = |v: &Option<ThreeTable>| {
        v.as_ref()
            .is_some_and(|t| t.active.iter().flatten().all(Option::is_some))
    };
    let mut i = 0;
    rows.retain(|_| {
        let used = complete(&old[i]) && complete(&fresh[i]);
        i += 1;
        used
    });
    Ok(rows)
}

// Q is the *original* weighted value of an action including its original
// continuation. Add the best new continuation relative to that old policy.
fn substitute(
    tree: &Tree,
    base: &Profile,
    q: &[Vec<f64>],
    checks: &[Value],
    chosen: &[Entry],
    data: &mut [[f64; 169]],
) -> Result<Value> {
    let mut ev = vec![0.; tree.seats];
    let mut gain = Vec::new();
    for s in 0..tree.seats {
        for row in chosen {
            let leaf = tree.nodes[row.node].terminal.as_ref().unwrap();
            if let Some(j) = leaf.active.iter().position(|&v| v == s) {
                data[row.node] = row.delta[j];
                ev[s] += row.value[j];
            }
        }
        for (z, n) in tree.nodes.iter().enumerate().rev() {
            let Some(actor) = n.actor else { continue };
            if actor == s {
                let k = n.children.len();
                for c in 0..169 {
                    let old = &q[z][c * k..(c + 1) * k];
                    let prior = old
                        .iter()
                        .zip(base.row(tree, z, c))
                        .map(|(v, p)| v * p)
                        .sum::<f64>();
                    data[z][c] = n
                        .children
                        .iter()
                        .zip(old)
                        .map(|(&child, v)| data[child][c] + v)
                        .fold(f64::NEG_INFINITY, f64::max)
                        - prior;
                }
            } else {
                let (parents, children) = data.split_at_mut(z + 1);
                parents[z].fill(0.);
                for &u in &n.children {
                    for (out, &v) in parents[z].iter_mut().zip(&children[u - z - 1]) {
                        *out += v;
                    }
                }
            }
        }
        let base_gain = checks[s]["gain"].as_f64().unwrap();
        let new_gain = data[0].iter().sum::<f64>() - ev[s];
        ensure!(new_gain >= -1e-9);
        gain.push(new_gain - base_gain);
        for row in chosen {
            data[row.node].fill(0.);
        }
    }
    let mean = gain.iter().sum::<f64>() / tree.seats as f64;
    let bound = chosen.iter().map(|e| e.risk).sum::<f64>();
    let observed = chosen.iter().map(|e| e.observed).sum::<f64>();
    let absolute = gain.iter().map(|v| v.abs()).sum::<f64>() / tree.seats as f64;
    ensure!(absolute <= observed + 1e-9 && observed <= bound + 1e-9);
    Ok(
        json!({"n":chosen.len(),"mean":mean,"absolute":absolute,"risk":bound,"observed":observed,
              "ev_delta":ev,"gain_delta":gain,"nodes":chosen.iter().map(|e|e.node).collect::<Vec<_>>()}),
    )
}

#[test]
#[ignore = "evaluate fixed-policy continuations on paired, trusted cash outputs"]
fn three_replay() -> Result<()> {
    let path = |key| PathBuf::from(std::env::var_os(key).unwrap());
    let cfg = path("GAME_FILE");
    let text = std::fs::read_to_string(&cfg)?;
    let input: toml::Value = toml::from_str(&text)?;
    let stack = input["table"]["stack"]
        .as_integer()
        .context("equal integer stacks required")? as f64;
    ensure!(stack > 0. && input["table"]["bb_chips"].as_integer() == Some(1));
    ensure!(input["solver"]["bunching"].as_bool() == Some(true));
    let game = super::super::game_from_config(&text, &cfg)?;
    ensure!(game.is_chip_ev());
    let tree = Tree::build_with(
        &game,
        FlopValues {
            three_way: FlopProvider::Solve,
            ..FlopValues::CHECKDOWN
        },
    )?;
    let nodes = SolveValues::build(&tree, SolveValueOptions::default())?.leaves;
    ensure!(!nodes.is_empty());
    let old = read_absolute(&tree, &nodes, &path("OLD_TABLES"))?;
    let profile = read_profile(&tree, &path("REFERENCE"))?;
    let cache = path("EQUITY_DIR");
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
    if std::env::var_os("PLAN_ONLY").is_some() {
        // Never open later tables, saved action values or a later strategy.
        let earlier = exposures(&tree, &model, &profile, stack, &old, &old)?;
        let scores: Vec<_> = earlier
            .iter()
            .map(|e| {
                ensure!(e.observed == 0. && e.risk.is_finite() && e.ordinary.is_finite());
                Ok(json!([e.node, e.risk, e.ordinary]))
            })
            .collect::<Result<_>>()?;
        let mut out = std::io::BufWriter::new(std::fs::File::create_new(path("REPORT"))?);
        serde_json::to_writer(&mut out, &json!({"total":nodes.len(),"scores":scores}))?;
        out.flush()?;
        return Ok(());
    }
    let fresh = read_absolute(&tree, &nodes, &path("FRESH_TABLES"))?;
    let folder = path("RUN_DIR");
    let run: Value = serde_json::from_slice(&std::fs::read(folder.join("run.json"))?)?;
    let mut q = read_values(&tree, &profile, &folder, &run)?;
    let checks = recover(&tree, &model, &profile, &mut q, &run, None)?;
    ensure!(checks.iter().all(|r| r["absent"] == 0));
    let mut rows = exposures(&tree, &model, &profile, stack, &old, &fresh)?;
    ensure!(!rows.is_empty());
    rows.sort_by(|a, b| a.risk.total_cmp(&b.risk).then(a.node.cmp(&b.node)));
    let mut counts = vec![
        0,
        rows.len() / 10,
        rows.len() / 4,
        rows.len() / 2,
        rows.len(),
    ];
    let mut budgets = Vec::new();
    for limit in [0.0001, 0.001, 0.01] {
        let mut sum = 0.;
        let n = rows
            .iter()
            .take_while(|e| {
                sum += e.risk;
                sum <= limit
            })
            .count();
        counts.push(n);
        budgets.push(json!({"limit":limit,"n":n}));
    }
    counts.sort_unstable();
    counts.dedup();
    let mut data = vec![[0.; 169]; tree.nodes.len()];
    let mut tests = Vec::new();
    for order in ["risk", "ordinary"] {
        if order == "ordinary" {
            rows.sort_by(|a, b| a.ordinary.total_cmp(&b.ordinary).then(a.node.cmp(&b.node)));
        }
        for &n in &counts {
            let mut result = substitute(&tree, &profile, &q, &checks, &rows[..n], &mut data)?;
            eprintln!(
                "REPRICE {order} {n} {} {} {}",
                result["mean"], result["absolute"], result["risk"]
            );
            result["order"] = json!(order);
            tests.push(result);
        }
    }
    if let Some(plan) = std::env::var_os("FIXED_PLAN") {
        let chosen: Vec<(String, Vec<usize>)> =
            serde_json::from_reader(BufReader::new(std::fs::File::open(plan)?))?;
        let mut index = vec![usize::MAX; tree.nodes.len()];
        for (i, e) in rows.iter().enumerate() {
            index[e.node] = i;
        }
        for (order, mut keys) in chosen {
            ensure!(!order.is_empty() && tests.iter().all(|t| t["order"] != order));
            keys.sort_unstable();
            ensure!(keys.windows(2).all(|k| k[0] < k[1]));
            let mut used = Vec::with_capacity(keys.len());
            for z in keys {
                let i = *index.get(z).context("selected terminal outside tree")?;
                ensure!(
                    i != usize::MAX,
                    "selected terminal {z} lacks a paired table"
                );
                used.push(i);
            }
            // Move each selected row to the prefix once, without copying its 507 values.
            used.sort_unstable();
            for (to, &from) in used.iter().enumerate() {
                rows.swap(to, from);
                index[rows[to].node] = to;
                index[rows[from].node] = from;
            }
            let mut result =
                substitute(&tree, &profile, &q, &checks, &rows[..used.len()], &mut data)?;
            result["order"] = json!(order);
            tests.push(result);
        }
    }
    let mut f = std::io::BufWriter::new(std::fs::File::create_new(path("REPORT"))?);
    serde_json::to_writer(
        &mut f,
        &json!({"total":nodes.len(),"eligible":rows.len(),"checks":checks,"budgets":budgets,"tests":tests}),
    )?;
    f.flush()?;
    Ok(())
}
