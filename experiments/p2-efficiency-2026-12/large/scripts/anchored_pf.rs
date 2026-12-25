// Append to seat_price.rs. Research-only local response model, not an
// evaluator. A held-out, fully trained postflop must grade every candidate.
mod anchored_pf {
    use super::super::super::leaves::{K4Plan, leaf_values};
    use super::*;
    use std::time::Instant;

    // An edge is the last action before the next decision of the same seat.
    // Its immediate value includes only paths that end before that decision.
    // Thus distinct terminal histories map to exactly one edge per acting seat.
    fn edge(tree: &Tree, mut z: usize, s: usize) -> Option<usize> {
        while let Some((parent, _)) = tree.nodes[z].parent {
            if tree.nodes[parent].actor == Some(s) {
                return Some(z);
            }
            z = parent;
        }
        None
    }

    #[derive(Clone, Copy, Default)]
    struct Pay {
        value: f64,
        mass: f64,
        post: f64,
    }

    type Edges = Vec<[Pay; 169]>;

    fn settle(tree: &Tree, model: &Model<'_>, p: &Profile) -> Result<Edges> {
        let reach = solver_reaches(tree, p, model);
        let seats: Vec<_> = (0..tree.seats).collect();
        let leaves = leaf_values(tree, model, &reach, &seats, K4Plan::model(model))?;
        let mut payoff = vec![[Pay::default(); 169]; tree.nodes.len()];
        for (z, node) in tree.nodes.iter().enumerate() {
            let Some(t) = &node.terminal else { continue };
            for &s in &seats {
                let Some(v) = edge(tree, z, s) else { continue };
                let post = t.provider.is_some() && t.active.len() <= 3 && t.active.contains(&s);
                for (c, x) in payoff[v].iter_mut().enumerate() {
                    let mass = reach[z].others(tree.seats, s, c);
                    x.mass += mass;
                    x.value += leaves.values[s][z][c];
                    if post {
                        x.post += mass;
                    }
                }
            }
        }
        Ok(payoff)
    }

    // Convert the saved full action values to immediate rewards by removing
    // the original mixed utilities of the first later decisions. The residual
    // over checkdown is identifiable per *group*, not for individual runouts.
    fn fit(
        tree: &Tree,
        model: &Model<'_>,
        base: &Profile,
        q: &[Vec<f64>],
        cd: &Edges,
    ) -> Vec<[f64; 169]> {
        let mut residual = vec![[0.; 169]; tree.nodes.len()];
        for (z, node) in tree.nodes.iter().enumerate() {
            let Some(s) = node.actor else { continue };
            let dest = edge(tree, z, s);
            for c in 0..169 {
                let prior = Classes::get().n(c) as f64 * model.weights[s][c] / model.normalizers[s];
                let p = base.row(tree, z, c);
                let mut old = 0.;
                for (a, &child) in node.children.iter().enumerate() {
                    let value = q[z][c * p.len() + a] / prior;
                    residual[child][c] = value - cd[child][c].value;
                    old += value * p[a];
                }
                if let Some(v) = dest {
                    residual[v][c] -= old;
                }
            }
        }
        residual
    }

    struct Anchor<'a> {
        tree: &'a Tree,
        model: &'a Model<'a>,
        cd: Edges,
        residual: Vec<[f64; 169]>,
    }

    impl Anchor<'_> {
        fn evaluate(&self, p: &Profile, mut immediate: Edges) -> Result<(Edges, Vec<f64>)> {
            let tree = self.tree;
            for (z, row) in immediate.iter_mut().enumerate() {
                for (c, x) in row.iter_mut().enumerate() {
                    let old = self.cd[z][c];
                    // Freeze the mean continuation premium on paths with
                    // postflop play. On paths with none, preserve just the
                    // calibration error at the anchor (including f32 rounding).
                    let ratio = if old.post > 0. {
                        x.post / old.post
                    } else if old.mass > 0. {
                        x.mass / old.mass
                    } else {
                        1.
                    };
                    x.value += self.residual[z][c] * ratio;
                }
            }
            let mut best = vec![[0.; 169]; tree.nodes.len()];
            let mut gaps = vec![0.; tree.seats];
            for (z, node) in tree.nodes.iter().enumerate().rev() {
                let Some(s) = node.actor else { continue };
                let dest = edge(tree, z, s);
                for c in 0..169 {
                    let mut value = 0.;
                    let mut mass = 0.;
                    let mut br = f64::NEG_INFINITY;
                    for (&v, &w) in node.children.iter().zip(p.row(tree, z, c)) {
                        let x = immediate[v][c];
                        value += x.value * w;
                        mass += x.mass * w;
                        br = br.max(x.value + best[v][c]);
                    }
                    ensure!(br.is_finite() && value.is_finite() && mass > 0.);
                    if let Some(v) = dest {
                        immediate[v][c].value += value;
                        immediate[v][c].mass += mass;
                        best[v][c] += br - value;
                    } else {
                        gaps[s] +=
                            (br - value) * Classes::get().n(c) as f64 * self.model.weights[s][c]
                                / self.model.normalizers[s];
                    }
                }
            }
            Ok((immediate, gaps))
        }
    }

    // KL step centered on p. A common denominator preserves the ranking of
    // counterfactual values. Use evaluation strategy e for centering only.
    fn step(tree: &Tree, p: &Profile, e: &Profile, values: &Edges, eta: f64) -> Result<Profile> {
        let mut out = p.clone();
        for (z, node) in tree.nodes.iter().enumerate() {
            if node.actor.is_none() {
                continue;
            }
            for c in 0..169 {
                let mut mean = 0.;
                let mut mass = 0.;
                for (&v, &w) in node.children.iter().zip(e.row(tree, z, c)) {
                    mean += w * values[v][c].value;
                    mass += w * values[v][c].mass;
                }
                ensure!(mass > 0.);
                let row = out.row_mut(tree, z, c);
                let mut total = 0.;
                for (&v, x) in node.children.iter().zip(row.iter_mut()) {
                    *x *= (eta * (values[v][c].value - mean) / mass)
                        .clamp(-0.4, 0.4)
                        .exp();
                    total += *x;
                }
                for (x, old) in row.iter_mut().zip(p.row(tree, z, c)) {
                    *x /= total;
                    ensure!(x.is_finite() && (*x > 0.) == (*old > 0.));
                }
            }
        }
        Ok(out)
    }

    #[test]
    #[ignore = "local cash refinement with a calibrated checkdown model"]
    fn local_refinement() -> Result<()> {
        let start = Instant::now();
        let path = |s| PathBuf::from(std::env::var_os(s).unwrap());
        let cfg = path("GAME_FILE");
        let cache = path("EQUITY_DIR");
        let folder = path("RUN_DIR");
        let out = path("FIT_OUT");
        let game = super::super::super::game_from_config(&std::fs::read_to_string(&cfg)?, &cfg)?;
        ensure!(game.is_chip_ev());
        let tree = Tree::build_with(&game, FlopValues::CHECKDOWN)?;
        let tables = (
            HuShowdownTable::load_or_build(&cache)?,
            ThreeWayTable::load_or_build_dealt(&cache, 4096, 0, OpponentDeal::Disjoint)?,
        );
        let refs = (&tables.0, &tables.1);
        let model = Model::new(
            &game,
            &refs,
            super::super::super::EvaluationOptions {
                fold_cards: true,
                disjoint_hands: true,
                ..Default::default()
            },
        )?;
        ensure!(model.support.iter().all(|v| v.len() == 169));
        let base = read_profile(&tree, &path("REFERENCE"))?;
        let run = serde_json::from_slice(&std::fs::read(folder.join("run.json"))?)?;
        let mut q = read_values(&tree, &base, &folder, &run)?;
        let checks = recover(&tree, &model, &base, &mut q, &run, None)?;
        ensure!(checks.iter().all(|r| r["absent"] == 0));
        let cd = settle(&tree, &model, &base)?;
        let residual = fit(&tree, &model, &base, &q, &cd);
        let anchor = Anchor {
            tree: &tree,
            model: &model,
            cd,
            residual,
        };
        let (mut values, gaps) = anchor.evaluate(&base, anchor.cd.clone())?;
        let mut error = 0f64;
        for (z, node) in tree.nodes.iter().enumerate() {
            let Some(s) = node.actor else { continue };
            for c in 0..169 {
                let prior = Classes::get().n(c) as f64 * model.weights[s][c] / model.normalizers[s];
                for (a, &v) in node.children.iter().enumerate() {
                    error = error.max(
                        (values[v][c].value * prior - q[z][c * node.children.len() + a]).abs(),
                    );
                }
            }
        }
        ensure!(
            error < 1e-10
                && checks
                    .iter()
                    .zip(&gaps)
                    .all(|(r, v)| (r["gain"].as_f64().unwrap() - v).abs() < 1e-9)
        );
        if let Some(paths) = std::env::var_os("PREDICT_PF") {
            // Compare to the actual change in held-out all-seat scores.
            // At fixed terminal masses, each seat is playing on its own
            // against the original opponents; check this by forward replay.
            drop(values);
            let mut reports = Vec::new();
            for path in std::env::split_paths(&paths) {
                let next = read_profile(&tree, &path)?;
                let fixed = anchor.evaluate(&next, anchor.cd.clone())?.1;
                let changed = price(&tree, &base, &next, &q, &checks)?;
                for (s, v) in fixed.iter().enumerate() {
                    let earned = changed["total"][s].as_f64().unwrap();
                    ensure!((gaps[s] - earned - v).abs() < 1e-9);
                }
                let predicted = anchor.evaluate(&next, settle(&tree, &model, &next)?)?.1;
                reports.push(json!({"fixed":fixed,"predicted":predicted,
                    "seconds":start.elapsed().as_secs_f64()}));
                eprintln!("ANCHOR_TRANSFER {}", reports.last().unwrap());
            }
            ensure!(!reports.is_empty());
            serde_json::to_writer(
                std::fs::File::create_new(out.join("predicted.json"))?,
                &json!({"checks":checks,"error":error,"gaps":gaps,"targets":reports}),
            )?;
            return Ok(());
        }
        drop(q);
        let save = |name: &str, p: &Profile| -> Result<()> {
            let mut writer = std::io::BufWriter::new(std::fs::File::create_new(
                out.join(format!("{name}.json")),
            )?);
            serde_json::to_writer(&mut writer, &p.export(&tree))?;
            writer.flush()?;
            Ok(())
        };
        let mut point = base.clone();
        let mut trials = Vec::new();
        let eta = 0.125;
        for i in 1..=16 {
            let probe = step(&tree, &point, &point, &values, eta)?;
            let (second, naive) = anchor.evaluate(&probe, settle(&tree, &model, &probe)?)?;
            if i == 1 {
                save("naive", &probe)?;
            }
            point = step(&tree, &point, &probe, &second, eta)?;
            let (next, gain) = anchor.evaluate(&point, settle(&tree, &model, &point)?)?;
            values = next;
            if [1, 4, 16].contains(&i) {
                save(&format!("extra{i}"), &point)?;
            }
            trials.push(
                json!({"t":i,"seconds":start.elapsed().as_secs_f64(),"naive":naive,"gain":gain}),
            );
        }
        serde_json::to_writer(
            std::fs::File::create_new(out.join("audit.json"))?,
            &json!({"eta":eta,"checks":checks,"error":error,"gaps":gaps,"steps":trials}),
        )?;
        Ok(())
    }
}
