// Append to seat_price.rs and response_envelope.rs after jam-leaves.patch.
// Cash and full ranges only. Change the call to a final all-in only if both
// children end preflop, the call is HU and neither child needs a flop solve.
struct JamSite {
    z: usize,
    actor: usize,
    other: usize,
    previous: Vec<[[f64; 169]; 2]>,
    response: [f64; 169],
    gain: f64,
    opponent: f64,
    mass: f64,
    extra: f64,
}

fn jam_sites(tree: &Tree) -> Vec<JamSite> {
    let mut result = Vec::new();
    for (z, n) in tree.nodes.iter().enumerate() {
        let Some(actor) = n.actor else { continue };
        if n.labels.len() != 2 || n.labels[0] != "fold" || !n.labels[1].starts_with("call:") {
            continue;
        }
        let (Some(f), Some(t)) = (
            &tree.nodes[n.children[0]].terminal,
            &tree.nodes[n.children[1]].terminal,
        ) else {
            continue;
        };
        if t.active.len() != 2
            || f.active.len() != 1
            || f.active[0] == actor
            || !t.active.contains(&actor)
            || !t.active.contains(&f.active[0])
        {
            continue;
        }
        if !tree
            .path(z)
            .iter()
            .any(|a| a.starts_with("raise-to:") && a.ends_with(":all-in"))
        {
            continue;
        }
        assert!(t.joint().is_none() && t.three_root.is_none());
        result.push(JamSite {
            z,
            actor,
            other: f.active[0],
            previous: Vec::new(),
            response: [0.; 169],
            gain: 0.,
            opponent: 0.,
            mass: 0.,
            extra: 0.,
        });
    }
    result
}

fn jam_prices(
    tree: &Tree,
    model: &Model<'_>,
    base: &Profile,
    target: &mut Profile,
    sites: &mut [JamSite],
    q: &[Vec<f64>],
) -> Result<Value> {
    use super::super::leaves::{K4Plan, selected_leaves};
    let mut selected = vec![false; tree.nodes.len()];
    for site in &*sites {
        for &v in &tree.nodes[site.z].children {
            selected[v] = true
        }
    }
    let heroes: Vec<_> = (0..tree.seats).collect();
    let prior = |p: usize, c: usize| Classes::get().n(c) as f64 / model.normalizers[p];
    let mut drift = 0f64;
    let mut folded = 0f64;
    let start = Instant::now();
    for phase in 0..2 {
        let reach = solver_reaches(tree, if phase == 0 { base } else { target }, model);
        let leaves = selected_leaves(
            tree,
            model,
            &reach,
            &heroes,
            K4Plan::model(model),
            &selected,
        )?;
        for site in sites.iter_mut() {
            let z = site.z;
            let n = &tree.nodes[z];
            let p = site.actor;
            let opp = site.other;
            let row = |s: usize| -> [[f64; 169]; 2] {
                std::array::from_fn(|a| {
                    std::array::from_fn(|c| leaves.values[s][n.children[a]][c] * prior(s, c))
                })
            };
            if phase == 0 {
                site.previous = heroes.iter().map(|&s| row(s)).collect();
                for c in 0..169 {
                    let saved = &q[z][2 * c..2 * c + 2];
                    for (a, &v) in saved.iter().enumerate() {
                        drift = drift.max((v - site.previous[p][a][c]).abs());
                    }
                    let adv = site.previous[p][1][c] - site.previous[p][0][c];
                    let call = base.row(tree, z, c)[1];
                    let next = if adv > 0. {
                        1.
                    } else if adv < 0. {
                        0.
                    } else {
                        call
                    };
                    target
                        .row_mut(tree, z, c)
                        .copy_from_slice(&[1. - next, next]);
                    let d = next - call;
                    let pi = reach[z].pi(p, c);
                    site.gain += d * adv * pi;
                    let w = prior(p, c) * pi * reach[n.children[1]].others(tree.seats, p, c);
                    site.mass += w * d.abs();
                    site.extra += w * d;
                }
            } else {
                for &s in &heroes {
                    let now = row(s);
                    let old = &site.previous[s];
                    for c in 0..169 {
                        let d = (now[0][c] - old[0][c]) + (now[1][c] - old[1][c]);
                        if s == p {
                            for a in 0..2 {
                                ensure!((now[a][c] - old[a][c]).abs() < 1e-12);
                            }
                        } else if s == opp {
                            site.response[c] = d;
                            site.opponent += d * reach[z].pi(s, c);
                        } else {
                            folded += d.abs();
                        }
                    }
                }
                site.previous = Vec::new();
            }
        }
        eprintln!(
            "JAM_PRICED {phase} {:.4} {drift} {folded}",
            start.elapsed().as_secs_f64()
        );
    }
    ensure!(drift < 1e-6 && folded < 1e-10);
    Ok(json!({"drift":drift,"folded_error":folded,"seconds":start.elapsed().as_secs_f64()}))
}

// A closed response cannot affect any other changed node's incoming reach.
// For the caller its best response is unchanged. For the shover the terminal
// delta is affine because the fold history before the call is fixed and the
// caller's last fold is weighted from that fixed deck. Re-maximize up to root.
fn jam_curve(
    tree: &Tree,
    base: &Profile,
    sites: &[JamSite],
    q: &[Vec<f64>],
    checks: &[Value],
    prices: &[f64],
) -> Result<Vec<Vec<f64>>> {
    let n = tree.nodes.len();
    let mut scores = vec![vec![0.; tree.seats]; prices.len()];
    let mut edges = vec![[0.; 169]; n];
    let mut index = vec![usize::MAX; n];
    let mut chain = Vec::new();
    for site in sites {
        let mut v = Some(site.z);
        while let Some(z) = v {
            if index[z] != usize::MAX {
                break;
            }
            index[z] = chain.len();
            chain.push(z);
            v = tree.nodes[z].parent.map(|p| p.0);
        }
    }
    chain.sort_unstable_by(|a, b| b.cmp(a));
    let mut delta = vec![[0.; 169]; chain.len()];
    let mut site_at = vec![None; n];
    for site in sites {
        site_at[site.z] = Some(site);
    }
    let zero = [0.; 169];
    for s in 0..tree.seats {
        let initial = price_edges(tree, base, q, s, &mut edges);
        ensure!((initial - checks[s]["gain"].as_f64().unwrap()).abs() < 1e-10);
        let value: f64 = sites
            .iter()
            .map(|x| {
                if s == x.actor {
                    x.gain
                } else if s == x.other {
                    x.opponent
                } else {
                    0.
                }
            })
            .sum();
        for (out, &step) in scores.iter_mut().zip(prices) {
            for &z in &chain {
                let node = &tree.nodes[z];
                let choose = node.actor == Some(s);
                let mut change = if choose {
                    [f64::NEG_INFINITY; 169]
                } else {
                    zero
                };
                if let Some(site) = site_at[z] {
                    change = if site.other == s {
                        site.response.map(|x| x * step)
                    } else {
                        zero
                    };
                } else {
                    for &u in &node.children {
                        let d = delta.get(index[u]).unwrap_or(&zero);
                        if choose {
                            for c in 0..169 {
                                change[c] = change[c].max(edges[u][c] + d[c]);
                            }
                        } else if index[u] != usize::MAX {
                            for c in 0..169 {
                                change[c] += d[c];
                            }
                        }
                    }
                }
                delta[index[z]] = change;
            }
            out[s] = initial + delta[index[0]].iter().sum::<f64>() - step * value;
            ensure!(out[s] >= -1e-6 && out[s].is_finite());
        }
    }
    Ok(scores)
}

#[test]
#[ignore = "sweep all heads-up jam calls against every seat's best response"]
fn jam_step() -> Result<()> {
    use crate::trunk::tables::BoardRankTable;
    let path = |k| PathBuf::from(std::env::var_os(k).unwrap());
    let start = Instant::now();
    let cfg = path("GAME_FILE");
    let text = std::fs::read_to_string(&cfg)?;
    let input: toml::Value = toml::from_str(&text)?;
    ensure!(
        input["table"]["bb_chips"].as_integer() == Some(1)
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
    let mut sites = jam_sites(&tree);
    ensure!(!sites.is_empty());
    let cache = path("EQUITY_DIR");
    let t2 = HuShowdownTable::load_or_build(&cache)?;
    let t3 = ThreeWayTable::load_or_build_dealt(&cache, 4096, 0, OpponentDeal::Disjoint)?;
    let ranks = BoardRankTable::load_or_build(&cache, &t2)?;
    let tables = (&t2, &t3, Some(&ranks));
    let model = Model::new(
        &game,
        &tables,
        super::super::EvaluationOptions {
            fold_cards: true,
            board_cards: true,
            disjoint_hands: true,
            ..Default::default()
        },
    )?;
    ensure!(model.weights.iter().flatten().all(|&v| v == 1.));
    let base = read_profile(&tree, &path("REFERENCE"))?;
    let folder = path("RUN_DIR");
    let run: Value = serde_json::from_reader(std::fs::File::open(folder.join("run.json"))?)?;
    let mut q = read_values(&tree, &base, &folder, &run)?;
    let checks = recover(&tree, &model, &base, &mut q, &run, None)?;
    ensure!(checks.iter().all(|r| r["absent"] == 0));
    let mut target = base.clone();
    let diagnostics = jam_prices(&tree, &model, &base, &mut target, &mut sites, &q)?;
    let steps: Vec<_> = (0..=16).map(|x| x as f64 / 16.).collect();
    let scores = jam_curve(&tree, &base, &sites, &q, &checks, &steps)?;
    let sum = |x: &Vec<f64>| x.iter().sum::<f64>();
    let best = (0..steps.len())
        .min_by(|&a, &b| sum(&scores[a]).total_cmp(&sum(&scores[b])))
        .unwrap();
    ensure!(
        scores
            .windows(3)
            .all(|r| (0..tree.seats).all(|s| r[0][s] + r[2][s] >= 2. * r[1][s] - 1e-10))
    );
    let rows: Vec<_> = sites
        .iter()
        .map(|r| {
            let call: Vec<_> = (0..169).map(|c| target.row(&tree, r.z, c)[1]).collect();
            json!({"z":r.z,"path":tree.path(r.z),"actor":r.actor,"other":r.other,
               "gain":r.gain,"opponent":r.opponent,"moved":r.mass,"calls":r.extra,"target":call})
        })
        .collect();
    eprintln!(
        "JAM_CHOSEN {} {} {:?} {:?} {:?}",
        rows.len(),
        best,
        scores[0],
        scores[best],
        scores[16]
    );
    let report = json!({"checks":checks,"steps":steps,"scores":scores,"best":best,"sites":rows,"diagnostics":diagnostics,"seconds":start.elapsed().as_secs_f64()});
    drop(q);
    let output = path("OUT_DIR");
    std::fs::create_dir(&output)?;
    serde_json::to_writer(
        std::fs::File::create_new(output.join("report.json"))?,
        &report,
    )?;
    Ok(())
}
