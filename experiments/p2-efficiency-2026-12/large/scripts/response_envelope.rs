// Append to seat_price.rs in a benchmark build. Full-support cash, one chip per BB.
// Enclose best-response changes when replacing selected 3-way values. The
// endpoints relax feasibility between classes/seats, but not hero decisions.
use super::super::leaves::{ThreeItem, ThreeTerms, three_values};
use std::io::BufRead;

type Interval = [f64; 2];

struct Site {
    node: usize,
    missing: bool,
    risk: f64,
    // Constant for avoiding the site; extra if the pure response enters it.
    avoid: [Interval; 3],
    extra: Box<[[Interval; 169]; 3]>,
}

fn endpoints(p: f64, low: f64, high: f64) -> (Interval, Interval) {
    let avoid = [-p * high, -p * low];
    let extra = [(1. - p) * low - avoid[0], (1. - p) * high - avoid[1]];
    (avoid, extra)
}

#[test]
fn nested_envelope_matches_all_payoff_corners() {
    // Two mutually exclusive actions with different price intervals and a
    // third action reaching neither site. Compensation must include unvisited sites.
    for p in [0., 0.2, 0.7, 1.] {
        let q = (1. - p) * 0.7;
        let (a, x) = endpoints(p, -3., 2.);
        let (b, y) = endpoints(q, -1., 5.);
        let mut exact = f64::NEG_INFINITY;
        for u in [-3., 2.] {
            for v in [-1., 5.] {
                exact = exact.max((u - 0.5_f64).max(v - 3.).max(0.) - p * u - q * v);
            }
        }
        let bound = |i: usize| a[i] + b[i] + (x[i] - 0.5).max(y[i] - 3.).max(0.);
        assert!((bound(1) - exact).abs() < 1e-12 && bound(0) <= 0.);
    }
}

fn read_sites(tree: &Tree, solve: &SolveValues, file: &Path) -> Result<Vec<Option<ThreeTable>>> {
    let mut rows = Vec::new();
    for line in BufReader::new(std::fs::File::open(file)?).lines() {
        let mut item: Value = serde_json::from_str(&line?)?;
        let z = *solve.leaves.get(rows.len()).context("extra history")?;
        let t = tree.nodes[z].terminal.as_ref().unwrap();
        ensure!(
            item["node"] == z
                && item["active"] == json!(t.active)
                && item["path"] == json!(tree.path(z))
        );
        let mut tab = item["table"].take();
        // Relative corrections are not absolute payoffs. Keep these sites fixed.
        let relative = tab["excess"] == true;
        if relative {
            tab.as_object_mut().unwrap().remove("excess");
        }
        let mut parsed: Option<ThreeTable> = serde_json::from_value(tab)?;
        if let Some(v) = &mut parsed {
            ensure!(
                v.active.len() == 3
                    && v.active
                        .iter()
                        .all(|r| r.len() == 169 && r.iter().all(Option::is_some))
            );
            if relative {
                v.active.clear();
            }
        }
        rows.push(parsed);
    }
    ensure!(rows.len() == solve.leaves.len());
    Ok(rows)
}

fn bounds_at_sites(
    tree: &Tree,
    model: &Model<'_>,
    base: &Profile,
    stack: f64,
    solve: &SolveValues,
    old: &[Option<ThreeTable>],
    test: Option<&[Option<ThreeTable>]>,
) -> Result<Vec<Site>> {
    let unit = ThreeTable {
        active: vec![vec![Some(1.); 169]; 3],
        ..Default::default()
    };
    solve.set_tables(vec![Some(unit); solve.leaves.len()])?;
    let reach = solver_reaches(tree, base, model);
    let mut active = Vec::new();
    let mut items = Vec::new();
    let mut sites = Vec::new();
    for (i, &z) in solve.leaves.iter().enumerate() {
        if old[i].as_ref().is_some_and(|t| t.active.is_empty()) {
            continue;
        }
        let leaf = tree.nodes[z].terminal.as_ref().unwrap();
        if old[i].is_none() {
            for &s in &leaf.active {
                let others: Vec<_> = leaf.active.iter().copied().filter(|&j| j != s).collect();
                let payoffs = leaf.hero_payoffs(s);
                items.push(ThreeItem {
                    node: z,
                    hero: s,
                    q: reach[z].active_rho(model, others[0]),
                    r: reach[z].active_rho(model, others[1]),
                    terms: ThreeTerms::new(&payoffs),
                    payoffs,
                });
            }
        }
        active.push(i);
        sites.push(Site {
            node: z,
            missing: old[i].is_none(),
            risk: 0.,
            avoid: [[0.; 2]; 3],
            extra: Box::new([[[0.; 2]; 169]; 3]),
        });
    }
    // Recompute only the missing checkdowns, not HU or the other 3-way sites.
    let mut check = std::collections::HashMap::new();
    if !items.is_empty() {
        for item in &items {
            check.insert((item.node, item.hero), [0.; 169]);
        }
        for c in 0..169 {
            for (z, s, x) in three_values(c, &items, tree, model, &reach)? {
                check.get_mut(&(z, s)).unwrap()[c] = x;
            }
        }
    }
    let mut mass = vec![[0.; 169]; tree.nodes.len()];
    for s in 0..tree.seats {
        solve.apply(tree, model, &reach, s, [&mut mass]);
        for (&i, site) in active.iter().zip(&mut sites) {
            let z = site.node;
            let leaf = tree.nodes[z].terminal.as_ref().unwrap();
            let Some(j) = leaf.active.iter().position(|&p| p == s) else {
                continue;
            };
            let folded = leaf
                .state
                .seats
                .iter()
                .enumerate()
                .filter(|(p, _)| !leaf.active.contains(p))
                .map(|(_, state)| state.total_committed().0 as f64)
                .sum::<f64>();
            for c in 0..169 {
                let p = reach[z].pi(s, c);
                let m = mass[z][c];
                let prior = Classes::get().n(c) as f64 * model.weights[s][c] / model.normalizers[s];
                ensure!((0.0..=1.00000001).contains(&p) && m.is_finite() && m >= 0.);
                let current = match &old[i] {
                    Some(tab) => m * tab.active[j][c].unwrap(),
                    None => check[&(z, s)][c],
                };
                let mut low = (-stack * m - current) * prior;
                let mut high = ((2. * stack + folded) * m - current) * prior;
                ensure!(
                    low <= 1e-12 && high >= -1e-12,
                    "invalid reference cash value at {z}:{s}:{c}"
                );
                low = low.min(0.);
                high = high.max(0.);
                if let Some(tables) = test {
                    let replacement = tables[i].as_ref().context("missing validation value")?;
                    ensure!(replacement.active.len() == 3);
                    let change = (m * replacement.active[j][c].unwrap() - current) * prior;
                    ensure!(change >= low - 1e-12 && change <= high + 1e-12);
                    low = change;
                    high = change;
                }
                site.risk += p.max(1. - p) * low.abs().max(high.abs());
                let (avoid, extra) = endpoints(p, low, high);
                for (a, v) in site.avoid[j].iter_mut().zip(avoid) {
                    *a += v;
                }
                site.extra[j][c] = extra;
            }
        }
    }
    Ok(sites)
}

// Store the best continuation of each action relative to that decision's
// optimum on the incoming edge. Every optimum has slack zero, even when tied.
fn price_edges(
    tree: &Tree,
    base: &Profile,
    q: &[Vec<f64>],
    seat: usize,
    edges: &mut [[f64; 169]],
) -> f64 {
    for (z, n) in tree.nodes.iter().enumerate().rev() {
        let Some(actor) = n.actor else {
            edges[z].fill(0.);
            continue;
        };
        let k = n.children.len();
        for c in 0..169 {
            if actor != seat {
                edges[z][c] = n.children.iter().map(|&v| edges[v][c]).sum();
                for &v in &n.children {
                    edges[v][c] = 0.;
                }
            } else {
                let mut best = f64::NEG_INFINITY;
                let mut prior = 0.;
                for ((&v, &x), &p) in n
                    .children
                    .iter()
                    .zip(&q[z][c * k..(c + 1) * k])
                    .zip(base.row(tree, z, c))
                {
                    edges[v][c] += x;
                    best = best.max(edges[v][c]);
                    prior += p * x;
                }
                for &v in &n.children {
                    edges[v][c] -= best;
                }
                edges[z][c] = best - prior;
            }
        }
    }
    edges[0].iter().sum()
}

fn sweep_sites(
    tree: &Tree,
    base: &Profile,
    q: &[Vec<f64>],
    checks: &[Value],
    sites: &[Site],
) -> Result<Vec<Vec<Interval>>> {
    let mut curve = vec![vec![[0.; 2]; tree.seats]; sites.len()];
    let mut edges = vec![[0.; 169]; tree.nodes.len()];
    let mut delta = vec![[[0.; 2]; 169]; tree.nodes.len()];
    for s in 0..tree.seats {
        let initial = price_edges(tree, base, q, s, &mut edges);
        ensure!((initial - checks[s]["gain"].as_f64().unwrap()).abs() < 1e-10);
        delta.fill([[0.; 2]; 169]);
        let mut constant = [0.; 2];
        let mut last = [0.; 2];
        for (site, row) in sites.iter().zip(&mut curve) {
            let mut z = site.node;
            if let Some(j) = tree.nodes[z]
                .terminal
                .as_ref()
                .unwrap()
                .active
                .iter()
                .position(|&p| p == s)
            {
                for (a, v) in constant.iter_mut().zip(site.avoid[j]) {
                    *a += v;
                }
                delta[z] = site.extra[j];
                while let Some((parent, _)) = tree.nodes[z].parent {
                    let n = &tree.nodes[parent];
                    for c in 0..169 {
                        for k in 0..2 {
                            let values = n.children.iter().map(|&v| edges[v][c] + delta[v][c][k]);
                            delta[parent][c][k] = if n.actor == Some(s) {
                                values.fold(f64::NEG_INFINITY, f64::max)
                            } else {
                                values.sum()
                            };
                        }
                    }
                    z = parent;
                }
                last = std::array::from_fn(|k| {
                    constant[k] + delta[0].iter().map(|r| r[k]).sum::<f64>()
                });
                last[0] = last[0].max(-initial);
                ensure!(last[0] <= last[1] + 1e-9);
            }
            row[s] = last;
        }
    }
    Ok(curve)
}

#[test]
#[ignore = "fixed cash evaluation with missing or uncertain three-way payoffs"]
fn cash_envelope() -> Result<()> {
    let path = |k| PathBuf::from(std::env::var_os(k).unwrap());
    let cfg = path("GAME_FILE");
    let text = std::fs::read_to_string(&cfg)?;
    let input: toml::Value = toml::from_str(&text)?;
    let stack = input["table"]["stack"]
        .as_integer()
        .context("expected equal cash stacks")? as f64;
    ensure!(
        stack > 0.
            && input["table"]["bb_chips"].as_integer() == Some(1)
            && input["solver"]["bunching"].as_bool() == Some(true)
    );
    let game = super::super::game_from_config(&text, &cfg)?;
    ensure!(game.is_chip_ev());
    let tree = Tree::build_with(
        &game,
        FlopValues {
            three_way: FlopProvider::Solve,
            ..FlopValues::CHECKDOWN
        },
    )?;
    let solve = SolveValues::build(&tree, SolveValueOptions::default())?;
    let old = read_sites(&tree, &solve, &path("FRESH_TABLES"))?;
    let test = std::env::var_os("SUBSTITUTE")
        .map(|p| read_sites(&tree, &solve, Path::new(&p)))
        .transpose()?;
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
    ensure!(model.support.iter().all(|v| v.len() == 169) && !model.sample_three_way());
    let folder = path("RUN_DIR");
    let run: Value = serde_json::from_slice(&std::fs::read(folder.join("run.json"))?)?;
    let mut q = read_values(&tree, &profile, &folder, &run)?;
    let checks = recover(&tree, &model, &profile, &mut q, &run, None)?;
    ensure!(checks.iter().all(|r| r["absent"] == 0));
    let mut sites = bounds_at_sites(
        &tree,
        &model,
        &profile,
        stack,
        &solve,
        &old,
        test.as_deref(),
    )?;
    sites.sort_by(|a, b| {
        b.missing
            .cmp(&a.missing)
            .then(a.risk.total_cmp(&b.risk))
            .then(a.node.cmp(&b.node))
    });
    let curve = sweep_sites(&tree, &profile, &q, &checks, &sites)?;
    let mut total = 0.;
    let mut previous = 0.;
    let mut rows = Vec::new();
    for (site, e) in sites.iter().zip(curve) {
        total += site.risk / tree.seats as f64;
        let bound = e.iter().map(|&[a, b]| a.abs().max(b.abs())).sum::<f64>() / tree.seats as f64;
        ensure!(bound <= total + 1e-8);
        if test.is_none() {
            ensure!(bound >= previous - 1e-8 && e.iter().all(|&[a, b]| a <= 1e-8 && b >= -1e-8));
        } else {
            ensure!(e.iter().all(|&[a, b]| (a - b).abs() < 1e-8));
        }
        previous = bound;
        rows.push(json!({"node":site.node,"naive":total,"bound":bound,"changes":e}));
    }
    let missing = sites.iter().filter(|x| x.missing).count();
    let mut file = std::io::BufWriter::new(std::fs::File::create_new(path("REPORT"))?);
    serde_json::to_writer(
        &mut file,
        &json!({"count":old.len(),"checks":checks,"missing":missing,"exact":test.is_some(),"rows":rows}),
    )?;
    file.flush()?;
    eprintln!("CASH_ENVELOPE {} {} {missing}", old.len(), sites.len());
    Ok(())
}
