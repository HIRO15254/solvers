// Append to seat_price.rs in a build with covered-three.patch. Cash only.
#[test]
#[ignore = "time complete-row elimination with common fixed reaches"]
fn priced_replay() -> Result<()> {
    use super::super::leaves::{K4Plan, training_leaves};
    use std::io::BufRead;
    let path = |key| PathBuf::from(std::env::var_os(key).unwrap());
    let cfg = path("GAME_FILE");
    let cache = path("EQUITY_DIR");
    let game = super::super::game_from_config(&std::fs::read_to_string(&cfg)?, &cfg)?;
    ensure!(game.is_chip_ev());
    let tree = Tree::build_with(
        &game,
        FlopValues {
            three_way: FlopProvider::Solve,
            ..FlopValues::CHECKDOWN
        },
    )?;
    let profile = read_profile(&tree, &path("REFERENCE"))?;
    let solve = SolveValues::build(&tree, SolveValueOptions::default())?;
    let input = BufReader::new(std::fs::File::open(path("TABLES"))?);
    let mut rows = Vec::new();
    let mut absolute = 0;
    let mut excess = 0;
    for line in input.lines() {
        let mut record: Value = serde_json::from_str(&line?)?;
        let z = solve.leaves[rows.len()];
        let t = tree.nodes[z].terminal.as_ref().unwrap();
        ensure!(record["node"] == z && record["active"] == json!(t.active));
        ensure!(record["path"] == json!(tree.path(z)));
        let table = match record["table"]["excess"].as_bool() {
            // Difference tables need the original checkdown. Keep that work
            // in both arms, without applying any experimental premium here.
            Some(true) => {
                excess += 1;
                None
            }
            Some(false) => {
                absolute += 1;
                Some(serde_json::from_value::<ThreeTable>(
                    record["table"].take(),
                )?)
            }
            None => {
                ensure!(record["table"].is_null());
                None
            }
        };
        rows.push(table);
    }
    ensure!(absolute > 0 && rows.len() == solve.leaves.len());
    let mut covered = Vec::new();
    // A hole in just one class must restore the entire seat's contraction.
    let pos = rows.iter().position(Option::is_some).unwrap();
    let z = solve.leaves[pos];
    let seat = tree.nodes[z].terminal.as_ref().unwrap().active[0];
    let previous = rows[pos].as_mut().unwrap().active[0][0].take().unwrap();
    solve.set_tables(rows)?;
    solve.mark_complete(&tree, &mut covered);
    ensure!(covered[z].count_ones() == 2 && covered[z] & (1 << seat) == 0);
    solve.tables.lock().unwrap()[pos].as_mut().unwrap().active[0][0] = Some(previous);
    solve.mark_complete(&tree, &mut covered);
    let accepted = covered
        .iter()
        .map(|m| m.count_ones() as usize)
        .sum::<usize>();
    ensure!(accepted == absolute * 3);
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
    let reach = solver_reaches(&tree, &profile, &model);
    let mut timings = Vec::new();
    for s in 0..tree.seats {
        let run = |skip| -> Result<_> {
            // T3 is exact. The unrelated K4 kernel needs only a common
            // prefix to check that the two implementations agree elsewhere.
            let plan = K4Plan {
                samples: 2,
                min_samples: None,
                seed: 12861,
            };
            let mut e = training_leaves(
                &tree,
                &model,
                &reach,
                &[s],
                plan,
                if skip { &covered } else { &[] },
            )?;
            solve.apply(&tree, &model, &reach, s, [&mut e.values[s]]);
            Ok(e)
        };
        let first = s % 2 == 1;
        let a = run(first)?;
        let b = run(!first)?;
        let (full, reduced) = if first { (b, a) } else { (a, b) };
        for (x, y) in full.values[s]
            .iter()
            .flatten()
            .zip(reduced.values[s].iter().flatten())
        {
            ensure!(x.is_finite() && x.to_bits() == y.to_bits());
        }
        timings.push([full.t3, reduced.t3]);
        eprintln!("PRICED_REPLAY {s} {} {}", full.t3, reduced.t3);
    }
    solve.reset();
    solve.mark_complete(&tree, &mut covered);
    ensure!(covered.iter().all(|&m| m == 0));
    let report = json!({"absolute":absolute, "excess":excess, "locations":solve.leaves.len(),
        "rows":accepted, "t3":timings, "checked":tree.nodes.len()*169*tree.seats});
    serde_json::to_writer(std::fs::File::create_new(path("REPORT"))?, &report)?;
    Ok(())
}
