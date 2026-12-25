// Append to seat_price.rs in the scratch test module. Each seat can optimize
// its different first decisions independently; later decisions belong to
// exactly one of those first decisions. Do not multiply by opponent reach twice.
#[test]
#[ignore = "partition best-response gain by the number of leading folds"]
fn suffix_price() -> Result<()> {
    let path = |k| PathBuf::from(std::env::var_os(k).unwrap());
    let cfg = path("GAME_FILE");
    let game = super::super::game_from_config(&std::fs::read_to_string(&cfg)?, &cfg)?;
    ensure!(game.is_chip_ev());
    let tree = Tree::build_with(&game, FlopValues::CHECKDOWN)?;
    let base = read_profile(&tree, &path("REFERENCE"))?;
    let folder = path("RUN_DIR");
    let run: Value = serde_json::from_slice(&std::fs::read(folder.join("run.json"))?)?;
    let mut q = read_values(&tree, &base, &folder, &run)?;
    let cache = path("EQUITY_DIR");
    let tables = (
        HuShowdownTable::load_or_build(&cache)?,
        ThreeWayTable::load_or_build_dealt(&cache, 4096, 0, OpponentDeal::Disjoint)?,
    );
    let tables = (&tables.0, &tables.1);
    let model = Model::new(
        &game,
        &tables,
        super::super::EvaluationOptions {
            fold_cards: true,
            disjoint_hands: true,
            ..Default::default()
        },
    )?;
    ensure!(model.weights.iter().flatten().all(|&x| x == 1.));
    let checks = recover(&tree, &model, &base, &mut q, &run, None)?;
    ensure!(checks.iter().all(|r| r["absent"] == 0));
    let n = tree.seats;
    let mut gains = vec![vec![0.; n]; n];
    let mut first = vec![vec![0usize; n]; n];
    let mut decisions = vec![0usize; n];
    let mut terminals = vec![vec![0usize; n + 1]; n];
    let mut stack = vec![(0, 0usize, true, 0usize)];
    while let Some((z, folds, unopened, acted)) = stack.pop() {
        let node = &tree.nodes[z];
        if let Some(t) = &node.terminal {
            terminals[folds][t.active.len()] += 1;
            continue;
        }
        decisions[folds] += 1;
        let seat = node.actor.unwrap();
        if acted & (1 << seat) == 0 {
            first[folds][seat] += 1;
            let plan = EntryPlan {
                tree: &tree,
                base: &base,
                alt: &base,
                q: &q,
                seat,
            };
            for c in 0..169 {
                let [same, best] = plan.below(z, c);
                ensure!(same == 0. && best >= -1e-12);
                gains[folds][seat] += best;
            }
        }
        for (a, &child) in node.children.iter().enumerate() {
            let next = unopened && node.labels[a] == "fold";
            stack.push((child, folds + usize::from(next), next, acted | (1 << seat)));
        }
    }
    for (seat, check) in checks.iter().enumerate() {
        let total: f64 = gains.iter().map(|row| row[seat]).sum();
        ensure!((total - check["gain"].as_f64().unwrap()).abs() < 1e-10);
    }
    ensure!(
        decisions.iter().sum::<usize>() + terminals.iter().flatten().sum::<usize>()
            == tree.nodes.len()
    );
    let out = json!({"checks":checks,"gains":gains,"first":first,"decisions":decisions,"terminals":terminals});
    serde_json::to_writer(std::fs::File::create_new(path("REPORT"))?, &out)?;
    Ok(())
}
