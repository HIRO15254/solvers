// Append to seat_price.rs, response_envelope.rs. No change to PF or to
// two-player play. Each selected seat has exactly one action on the path.
#[test]
#[ignore = "re-solve all three-way, single-raised flops on the saved ranges"]
fn flat_fit() -> Result<()> {
    use super::super::three::ThreeProvider;
    use std::collections::BTreeMap;
    let path = |k| PathBuf::from(std::env::var_os(k).unwrap());
    let cfg = path("GAME_FILE");
    let open = format!("raise-to:{}", std::env::var("OPEN_SIZE")?.parse::<u32>()?);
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
    let solve = SolveValues::build(&tree, SolveValueOptions::default())?;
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
    let run: Value = serde_json::from_reader(std::fs::File::open(folder.join("run.json"))?)?;
    let mut q = read_values(&tree, &profile, &folder, &run)?;
    let checks = recover(&tree, &model, &profile, &mut q, &run, None)?;
    ensure!(checks.iter().all(|x| x["absent"] == 0));
    let mut lines = BufReader::new(std::fs::File::open(path("FRESH_TABLES"))?).lines();
    let mut work = Vec::new();
    for &z in &solve.leaves {
        let mut r: Value = serde_json::from_str(&lines.next().context("short table bank")??)?;
        let h = tree.path(z);
        ensure!(r["node"] == z && r["path"] == json!(h));
        let Some(k) = h.iter().position(|s| s == &open) else {
            continue;
        };
        if h.len() != tree.seats
            || h[..k].iter().any(|s| s != "fold")
            || h[k + 1..]
                .iter()
                .any(|s| s != "fold" && !s.starts_with("call:"))
        {
            continue;
        }
        let leaf = tree.nodes[z].terminal.as_ref().unwrap();
        ensure!(r["active"] == json!(leaf.active) && r["table"]["excess"] != true);
        let old: ThreeTable = serde_json::from_value(r["table"].take())?;
        ensure!(
            old.active.len() == 3
                && old
                    .active
                    .iter()
                    .all(|row| row.len() == 169 && row.iter().all(Option::is_some))
        );
        work.push((z, old));
    }
    ensure!(!work.is_empty() && lines.next().is_none());
    let reach = solver_reaches(&tree, &profile, &model);
    let options = ThreeOptions {
        seed: std::env::var("FIT_SEED")?.parse()?,
        ..Default::default()
    };
    let boards = ThreeBoards::new(&options)?;
    let provider = ThreeProvider {
        boards: &boards,
        options: &options,
    };
    let start = Instant::now();
    let fresh: Vec<ThreeTable> = work
        .par_iter()
        .map(|&(z, _)| -> Result<_> {
            let leaf = tree.nodes[z].terminal.as_ref().unwrap();
            let ranges: Vec<_> = leaf
                .active
                .iter()
                .map(|&p| std::array::from_fn(|c| model.weights[p][c] * reach[z].pi(p, c)))
                .collect();
            let out = provider
                .value(&game, leaf, z, &ranges)?
                .context("no compatible ranges")?;
            ensure!(
                out.active.len() == 3
                    && out
                        .active
                        .iter()
                        .all(|row| row.len() == 169 && row.iter().all(Option::is_some))
            );
            eprintln!("FLAT_LEAF {z} {:.3}", start.elapsed().as_secs_f64());
            Ok(out)
        })
        .collect::<Result<_>>()?;
    let seconds = start.elapsed().as_secs_f64();
    drop(boards);
    let unit = ThreeTable {
        active: vec![vec![Some(1.); 169]; 3],
        ..Default::default()
    };
    solve.set_tables(vec![Some(unit); solve.leaves.len()])?;
    let mut sites: Vec<_> = work
        .iter()
        .map(|&(node, _)| Site {
            node,
            missing: false,
            risk: 0.,
            avoid: [[0.; 2]; 3],
            extra: Box::new([[[0.; 2]; 169]; 3]),
        })
        .collect();
    let mut mass = vec![[0.; 169]; tree.nodes.len()];
    let mut values = BTreeMap::<(usize, usize), [f64; 169]>::new();
    let mut ev = vec![0.; tree.seats];
    let mut breakdown = Vec::new();
    for s in 0..tree.seats {
        solve.apply(&tree, &model, &reach, s, [&mut mass]);
        for (i, &(z, ref old)) in work.iter().enumerate() {
            let t = tree.nodes[z].terminal.as_ref().unwrap();
            let Some(j) = t.active.iter().position(|&p| p == s) else {
                continue;
            };
            let mut u = z;
            let mut action = None;
            while let Some((v, a)) = tree.nodes[u].parent {
                if tree.nodes[v].actor == Some(s) {
                    ensure!(action.replace((v, a)).is_none());
                }
                u = v;
            }
            let (v, a) = action.context("no active action")?;
            let delta = values.entry((v, a)).or_insert([0.; 169]);
            let mut effect = 0.;
            let mut played_mass = 0.;
            for c in 0..169 {
                let prior = Classes::get().n(c) as f64 * model.weights[s][c] / model.normalizers[s];
                let p = reach[z].pi(s, c);
                let diff = fresh[i].active[j][c].unwrap() - old.active[j][c].unwrap();
                let change = diff * prior * mass[z][c];
                ensure!(
                    change.is_finite()
                        && mass[z][c] >= 0.
                        && (p - profile.row(&tree, v, c)[a]).abs() < 1e-10
                );
                delta[c] += change;
                played_mass += p * mass[z][c] * prior;
                effect += p * change;
                sites[i].extra[j][c] = [change; 2];
            }
            ev[s] += effect;
            sites[i].avoid[j] = [-effect; 2];
            breakdown.push(json!({"node":z,"seat":s,"decision":v,"path":tree.path(z),"mass":played_mass,"effect":effect}));
        }
    }
    drop(mass);
    let mut actions = Vec::new();
    let mut sums = vec![0.; tree.seats];
    for ((z, a), delta) in values {
        let n = &tree.nodes[z];
        let s = n.actor.unwrap();
        let f = n
            .labels
            .iter()
            .position(|v| v == "fold")
            .context("no fold")?;
        let mut rows = Vec::new();
        for (c, r) in q[z].chunks_exact(n.labels.len()).enumerate() {
            let p = profile.row(&tree, z, c);
            sums[s] += p[a] * delta[c];
            rows.push([p[f], p[a], r[a] - r[f], delta[c]]);
        }
        actions
            .push(json!({"node":z,"path":tree.path(z),"seat":s,"action":n.labels[a],"rows":rows}));
    }
    ensure!(ev.iter().zip(sums).all(|(&x, y)| (x - y).abs() < 1e-12));
    let curve = sweep_sites(&tree, &profile, &q, &checks, &sites)?;
    let changes = curve.last().unwrap();
    ensure!(changes.iter().all(|x| (x[0] - x[1]).abs() < 1e-10));
    let result = json!({"n":work.len(),"checks":checks,"ev":ev,"gain_change":changes,"seconds":seconds,"options":options,"actions":actions,"leaves":breakdown,"tables":fresh});
    serde_json::to_writer(
        std::io::BufWriter::new(std::fs::File::create_new(path("REPORT"))?),
        &result,
    )?;
    eprintln!("FLAT_FIT {} {seconds} {changes:?}", work.len());
    Ok(())
}
