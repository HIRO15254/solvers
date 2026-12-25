// Append to seat_price.rs. Each bank fixes its own opponents, board sample,
// continuation, and folded-card factors. A player can change all PF choices.
mod consensus {
    use super::*;
    use std::time::Instant;

    // Edge of the previous decision of the same player, and the first decision.
    fn path(tree: &Tree, z: usize, s: usize) -> (Option<usize>, usize) {
        let mut prev = None;
        let mut root = z;
        let mut v = z;
        while let Some((u, _)) = tree.nodes[v].parent {
            if tree.nodes[u].actor == Some(s) {
                prev.get_or_insert(v);
                root = u;
            }
            v = u;
        }
        (prev, root)
    }

    // Convert each bank's Q from its own later policy to the common incumbent.
    // Also return the gain of replacing an entire private plan below each root.
    fn compare(
        tree: &Tree,
        original: &Profile,
        incumbent: &Profile,
        next: &Profile,
        q: &mut [Vec<f64>],
        allow: &mut [[bool; 169]],
        plan: &mut [[bool; 169]],
    ) -> Vec<f64> {
        let mut future = vec![[[0.; 2]; 169]; tree.nodes.len()];
        let mut seats = vec![0.; tree.seats];
        for (z, node) in tree.nodes.iter().enumerate().rev() {
            let Some(s) = node.actor else { continue };
            let (prev, _) = path(tree, z, s);
            let k = node.children.len();
            for (c, row) in q[z].chunks_exact_mut(k).enumerate() {
                let initial = original.row(tree, z, c);
                let base = incumbent.row(tree, z, c);
                let new = next.row(tree, z, c);
                let mut rebase = 0.;
                let mut direct = 0.;
                let mut later = 0.;
                for (a, &v) in node.children.iter().enumerate() {
                    let [shift, gain] = future[v][c];
                    rebase += (base[a] - initial[a]) * row[a] + base[a] * shift;
                    row[a] += shift;
                    direct += (new[a] - base[a]) * row[a];
                    later += new[a] * gain;
                }
                allow[z][c] &= direct >= 0.;
                if let Some(v) = prev {
                    future[v][c][0] += rebase;
                    future[v][c][1] += direct + later;
                } else {
                    plan[z][c] &= direct + later >= 0.;
                    seats[s] += direct + later;
                }
            }
        }
        seats
    }

    #[test]
    #[ignore = "test a PF correction on multiple saved cash opponents"]
    fn screen_saved_banks() -> Result<()> {
        let start = Instant::now();
        let path_var = |key| PathBuf::from(std::env::var_os(key).unwrap());
        let cfg = path_var("GAME_FILE");
        let cache = path_var("EQUITY_DIR");
        let out = path_var("FIT_OUT");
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
        let incumbent = read_profile(&tree, &path_var("REFERENCE"))?;
        let next = read_profile(&tree, &path_var("CANDIDATE"))?;
        let banks: Vec<(PathBuf, PathBuf)> =
            serde_json::from_slice(&std::fs::read(path_var("BANKS"))?)?;
        let fit: usize = std::env::var("FIT_COUNT")?.parse()?;
        ensure!((1..=banks.len()).contains(&fit));
        let mut allow = vec![[true; 169]; tree.nodes.len()];
        let mut plan = allow.clone();
        let mut evidence = Vec::new();
        for (i, (folder, profile)) in banks.iter().enumerate() {
            let original = read_profile(&tree, profile)?;
            let run = serde_json::from_slice(&std::fs::read(folder.join("run.json"))?)?;
            let mut q = read_values(&tree, &original, folder, &run)?;
            let checks = recover(&tree, &model, &original, &mut q, &run, None)?;
            ensure!(checks.iter().all(|r| r["absent"] == 0));
            let base = price(&tree, &original, &incumbent, &q, &checks)?;
            let trial = price(&tree, &original, &next, &q, &checks)?;
            let gain = if i < fit {
                compare(
                    &tree, &original, &incumbent, &next, &mut q, &mut allow, &mut plan,
                )
            } else {
                let mut skip = vec![[true; 169]; tree.nodes.len()];
                let mut roots = skip.clone();
                compare(
                    &tree, &original, &incumbent, &next, &mut q, &mut skip, &mut roots,
                )
            };
            for (s, &v) in gain.iter().enumerate() {
                let expected =
                    trial["total"][s].as_f64().unwrap() - base["total"][s].as_f64().unwrap();
                ensure!((v - expected).abs() < 1e-10);
            }
            evidence.push(json!({"checks":checks,"gain":gain}));
            eprintln!("AGREEMENT_BANK {i} {}", start.elapsed().as_secs_f64());
        }
        let mut counts = Vec::new();
        let mut candidates = Vec::new();
        for kind in ["row", "plan", "hybrid"] {
            let mut accepted = incumbent.clone();
            let mut changed = vec![0usize; tree.seats];
            for (z, node) in tree.nodes.iter().enumerate() {
                let Some(s) = node.actor else { continue };
                let (_, root) = path(&tree, z, s);
                for c in 0..169 {
                    // Hybrid takes the whole plan if possible, otherwise only
                    // favorable rows. Never mix the two inside an accepted plan.
                    if (kind != "row" && plan[root][c]) || (kind != "plan" && allow[z][c]) {
                        let row = next.row(&tree, z, c);
                        changed[s] += usize::from(row != incumbent.row(&tree, z, c));
                        accepted.row_mut(&tree, z, c).copy_from_slice(row);
                    }
                }
            }
            let mut writer = std::io::BufWriter::new(std::fs::File::create_new(
                out.join(format!("{kind}.json")),
            )?);
            serde_json::to_writer(&mut writer, &accepted.export(&tree))?;
            writer.flush()?;
            candidates.push(accepted);
            counts.push(changed);
        }
        // Independent forward accounting with the *original* bank Q, before
        // re-basing. Include banks excluded from selection without filtering.
        for (i, (folder, profile)) in banks.iter().enumerate() {
            let original = read_profile(&tree, profile)?;
            let run = serde_json::from_slice(&std::fs::read(folder.join("run.json"))?)?;
            let mut q = read_values(&tree, &original, folder, &run)?;
            let checks = recover(&tree, &model, &original, &mut q, &run, None)?;
            let base = price(&tree, &original, &incumbent, &q, &checks)?;
            let mut rows = Vec::new();
            for p in &candidates {
                let next = price(&tree, &original, p, &q, &checks)?;
                let gains: Vec<_> = (0..tree.seats)
                    .map(|s| {
                        next["total"][s].as_f64().unwrap() - base["total"][s].as_f64().unwrap()
                    })
                    .collect();
                ensure!(i >= fit || gains.iter().all(|v| *v >= -1e-10));
                rows.push(gains);
            }
            evidence[i]["accepted"] = json!(rows);
            eprintln!("AGREEMENT_CHECK {i} {}", start.elapsed().as_secs_f64());
        }
        serde_json::to_writer(
            std::fs::File::create_new(out.join("audit.json"))?,
            &json!({"fit":fit,"counts":counts,"banks":evidence,"seconds":start.elapsed().as_secs_f64()}),
        )?;
        Ok(())
    }
}
