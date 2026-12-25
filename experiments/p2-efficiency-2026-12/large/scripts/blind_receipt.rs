// Append to the scratch seat_price.rs. Recover both sides of each HU pot
// after folds to SB. Cash, 1/1 with BB ante 1, no other dead money.
mod blind_receipt {
    use super::*;

    #[test]
    #[ignore = "requires a matched .mwsol, run and full precision profile"]
    fn blind_receipts() -> Result<()> {
        let path = |s| PathBuf::from(std::env::var_os(s).unwrap());
        let cfg = path("GAME_FILE");
        let folder = path("RUN_DIR");
        let cache = path("EQUITY_DIR");
        let run: Value = serde_json::from_slice(&std::fs::read(folder.join("run.json"))?)?;
        let game = super::super::super::game_from_config(&std::fs::read_to_string(&cfg)?, &cfg)?;
        ensure!(game.is_chip_ev());
        let tree = Tree::build_with(&game, FlopValues::CHECKDOWN)?;
        let p = read_profile(&tree, &path("REFERENCE"))?;
        let mut q = read_values(&tree, &p, &folder, &run)?;
        let t2 = HuShowdownTable::load_or_build(&cache)?;
        let t3 = ThreeWayTable::load_or_build_dealt(&cache, 4096, 0, OpponentDeal::Disjoint)?;
        let tables = (&t2, &t3);
        let model = Model::new(
            &game,
            &tables,
            super::super::super::EvaluationOptions {
                fold_cards: true,
                disjoint_hands: true,
                ..Default::default()
            },
        )?;
        let checks = recover(&tree, &model, &p, &mut q, &run, None)?;
        let reach = solver_reaches(&tree, &p, &model);
        let mut root = 0;
        for _ in 2..tree.seats {
            let n = &tree.nodes[root];
            let i = n
                .labels
                .iter()
                .position(|label| label == "fold")
                .context("no fold")?;
            root = n.children[i];
        }
        ensure!(tree.nodes[root].actor == Some(1));
        let mut result = Vec::new();
        let mut pending = vec![root];
        while let Some(z) = pending.pop() {
            let n = &tree.nodes[z];
            let Some(t) = &n.terminal else {
                ensure!(matches!(n.actor, Some(1 | 2)));
                pending.extend(n.children.iter().rev().copied());
                continue;
            };
            if t.active.len() == 1 {
                continue;
            }
            ensure!(t.active == [1, 2]);
            let mut history = Vec::new();
            let mut cursor = z;
            while cursor != root {
                let (parent, a) = tree.nodes[cursor].parent.context("missing parent")?;
                history.push((parent, a));
                cursor = parent;
            }
            history.reverse();
            let labels: Vec<_> = history
                .iter()
                .map(|&(u, a)| &tree.nodes[u].labels[a])
                .collect();
            let mut sides = Vec::new();
            for s in [1, 2] {
                let own: Vec<_> = history
                    .iter()
                    .copied()
                    .filter(|&(u, _)| tree.nodes[u].actor == Some(s))
                    .collect();
                let &(u, a) = own.last().context("both blinds must have acted")?;
                let child = tree.nodes[u].children[a];
                let mut weight = 0.;
                let mut utility = 0.;
                let mut volume = 0.;
                let mut subtotal = 0.;
                for c in 0..169 {
                    let prior =
                        Classes::get().n(c) as f64 * model.weights[s][c] / model.normalizers[s];
                    let chance = own
                        .iter()
                        .map(|&(v, j)| p.row(&tree, v, c)[j])
                        .product::<f64>();
                    let amount = chance * prior * reach[z].others(tree.seats, s, c);
                    weight += amount;
                    let mut value = chance * q[u][c * tree.nodes[u].children.len() + a];
                    subtotal += value;
                    volume += value.abs();
                    if child != z {
                        let reply = &tree.nodes[child];
                        ensure!(reply.actor == Some(3 - s) && reply.children.contains(&z));
                        // One check/call closes action. A fold fixes our profit;
                        // every other reply returns to us with its own full EV.
                        for &other in &reply.children {
                            if other == z {
                                continue;
                            }
                            let next = &tree.nodes[other];
                            let remove = if let Some(end) = &next.terminal {
                                ensure!(end.active == [s] && end.payoffs.len() == 1);
                                prior * reach[other].others(tree.seats, s, c) * end.payoffs[0][s]
                            } else {
                                ensure!(next.actor == Some(s));
                                let row = p.row(&tree, other, c);
                                row.iter()
                                    .zip(&q[other][c * row.len()..])
                                    .map(|(w, x)| w * x)
                                    .sum()
                            };
                            value -= chance * remove;
                            volume += chance * remove.abs();
                        }
                    }
                    utility += value;
                }
                ensure!(weight > 0. && utility.is_finite());
                sides.push(json!({"seat":s,"weight":weight,"value":utility/weight,
                                  "per_deal":utility,"before_split":subtotal,"volume":volume/weight}));
            }
            let floor = -t.payoffs[0].iter().sum::<f64>();
            ensure!(
                t.payoffs
                    .iter()
                    .all(|p| (p.iter().sum::<f64>() + floor).abs() < 1e-9)
            );
            result.push(json!({"line":labels,"floor":floor,"sides":sides}));
        }
        ensure!(!result.is_empty());
        let out = std::fs::File::create_new(path("REPORT"))?;
        serde_json::to_writer(
            out,
            &json!({"config":run["configHash"],"checks":checks,"rows":result}),
        )?;
        Ok(())
    }
}
