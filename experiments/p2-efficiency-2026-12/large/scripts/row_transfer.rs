// Append to seat_price.rs. Only a ranked list of row IDs and pure choices
// crosses the boundary between source and evaluation tables.
mod row_transfer {
    use super::*;

    #[derive(Clone, Copy)]
    struct Pick {
        key: (usize, usize),
        action: usize,
        gain: f64,
    }

    const LIMITS: [usize; 9] = [1, 2, 4, 8, 16, 32, 64, 128, 256];

    fn rank(tree: &Tree, base: &Profile, q: &[Vec<f64>]) -> Vec<Vec<Pick>> {
        let mut reach = vec![1.; tree.nodes.len()];
        let mut out = vec![Vec::new(); tree.seats];
        let last = *LIMITS.last().unwrap();
        let order = |x: &Pick, y: &Pick| y.gain.total_cmp(&x.gain).then(x.key.cmp(&y.key));
        for c in 0..169 {
            for (z, n) in tree.nodes.iter().enumerate() {
                let Some(s) = n.actor else { continue };
                let mut cursor = z;
                while let Some((u, a)) = tree.nodes[cursor].parent {
                    if tree.nodes[u].actor == Some(s) {
                        assert!(u < z);
                        reach[z] = reach[u] * base.row(tree, u, c)[a];
                        break;
                    }
                    cursor = u;
                }
                if reach[z] == 0. {
                    continue;
                }
                let p = base.row(tree, z, c);
                let row = &q[z][c * p.len()..(c + 1) * p.len()];
                let (action, &best) = row
                    .iter()
                    .enumerate()
                    .max_by(|x, y| x.1.total_cmp(y.1))
                    .unwrap();
                let old: f64 = row.iter().zip(p).map(|(v, w)| v * w).sum();
                let gain = reach[z] * (best - old);
                if gain > 0. && p[action] < 1. {
                    out[s].push(Pick {
                        key: (z, c),
                        action,
                        gain,
                    });
                }
            }
            for list in &mut out {
                if list.len() > last {
                    list.select_nth_unstable_by(last, order);
                    list.truncate(last);
                }
            }
        }
        for list in &mut out {
            list.sort_unstable_by(order);
        }
        out
    }

    // If a decision is not selected, only the gain downstream of its
    // original mixed strategy passes through. Stop at a selected ancestor.
    fn evaluate(tree: &Tree, base: &Profile, q: &[Vec<f64>], selected: &[Pick]) -> [f64; 2] {
        let mut picks = selected.to_vec();
        picks.sort_unstable_by_key(|r| r.key);
        let mut later: Vec<_> = picks
            .iter()
            .map(|r| vec![[0.; 2]; tree.nodes[r.key.0].children.len()])
            .collect();
        let mut result = [0.; 2];
        for (i, pick) in picks.iter().enumerate().rev() {
            let (z, c) = pick.key;
            let p = base.row(tree, z, c);
            let row = &q[z][c * p.len()..(c + 1) * p.len()];
            let old: f64 = row.iter().zip(p).map(|(v, w)| v * w).sum();
            let best = row
                .iter()
                .zip(&later[i])
                .map(|(v, d)| v + d[1])
                .fold(f64::NEG_INFINITY, f64::max);
            let mut delta = [
                row[pick.action] + later[i][pick.action][0] - old,
                best - old,
            ];
            let mut cursor = z;
            let dest = loop {
                let Some((u, a)) = tree.nodes[cursor].parent else {
                    break &mut result;
                };
                if tree.nodes[u].actor == tree.nodes[z].actor {
                    if let Ok(j) = picks[..i].binary_search_by_key(&(u, c), |x| x.key) {
                        break &mut later[j][a];
                    }
                    let w = base.row(tree, u, c)[a];
                    delta[0] *= w;
                    delta[1] *= w;
                }
                cursor = u;
            };
            dest[0] += delta[0];
            dest[1] += delta[1];
        }
        result
    }

    fn score(
        tree: &Tree,
        base: &Profile,
        q: &[Vec<f64>],
        checks: &[Value],
        source: &[Vec<Pick>],
        current: &[Vec<Pick>],
    ) -> Result<Value> {
        let mut seats = Vec::new();
        for (s, choices) in source.iter().enumerate() {
            let mut rows = Vec::new();
            let mut prev = 0.;
            let max = checks[s]["gain"].as_f64().unwrap();
            for limit in LIMITS {
                let selected = &choices[..choices.len().min(limit)];
                let [copy, refit] = evaluate(tree, base, q, selected);
                ensure!(
                    copy.is_finite()
                        && refit.is_finite()
                        && copy <= refit + 1e-12
                        && prev <= refit + 1e-12
                        && refit <= max + 1e-9
                );
                prev = refit;
                let lookup = &current[s][..current[s].len().min(limit)];
                let mut overlap = 0;
                let mut agree = 0;
                for pick in selected {
                    if let Some(other) = lookup.iter().find(|v| v.key == pick.key) {
                        overlap += 1;
                        agree += usize::from(other.action == pick.action);
                    }
                }
                rows.push(json!({"selected":selected.len(),"overlap":overlap,"agree":agree,"copy":copy,"refit":refit}));
            }
            seats.push(rows);
        }
        Ok(json!(seats))
    }

    fn load(
        tree: &Tree,
        model: &Model<'_>,
        bank: &[PathBuf; 2],
    ) -> Result<(Profile, Vec<Vec<f64>>, Vec<Value>)> {
        let [folder, path] = bank;
        let base = read_profile(tree, path)?;
        let run: Value = serde_json::from_slice(&std::fs::read(folder.join("run.json"))?)?;
        let mut q = read_values(tree, &base, folder, &run)?;
        let checks = recover(tree, model, &base, &mut q, &run, None)?;
        ensure!(checks.iter().all(|r| r["absent"] == 0));
        Ok((base, q, checks))
    }

    #[test]
    #[ignore = "choose rows before opening the held cash solution"]
    fn shortlist_transfer() -> Result<()> {
        let path = |s| PathBuf::from(std::env::var_os(s).unwrap());
        let cfg = path("GAME_FILE");
        let cache = path("EQUITY_DIR");
        let banks: Vec<[PathBuf; 2]> = serde_json::from_slice(&std::fs::read(path("BANKS"))?)?;
        ensure!(banks.len() >= 2);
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
        let mut lists = Vec::new();
        let mut results = Vec::new();
        for bank in banks {
            let (base, q, checks) = load(&tree, &model, &bank)?;
            let current = rank(&tree, &base, &q);
            let mut scores = Vec::new();
            for choices in lists.iter().chain(std::iter::once(&current)) {
                scores.push(score(&tree, &base, &q, &checks, choices, &current)?);
            }
            for (s, choices) in current.iter().enumerate() {
                let single = &scores.last().unwrap()[s][0];
                let best = choices.first().map_or(0., |x| x.gain);
                ensure!(
                    (single["refit"].as_f64().unwrap() - best).abs() < 1e-10
                        && (single["copy"].as_f64().unwrap() - best).abs() < 1e-10
                );
            }
            lists.push(current);
            results.push(json!({"checks":checks,"scores":scores}));
        }
        serde_json::to_writer(
            std::fs::File::create_new(path("REPORT"))?,
            &json!({"limits":LIMITS,"results":results}),
        )?;
        Ok(())
    }
}
