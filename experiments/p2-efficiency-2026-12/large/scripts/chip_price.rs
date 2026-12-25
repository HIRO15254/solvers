// Append after seat_price.rs and response_envelope.rs in the pre-experiment
// test build. Include the same single_chip() verifier as in half-chip.patch
// in the parent values module. Do not install the training switch here.
#[test]
#[ignore = "fixed policy reprice and perfect-information improvement limit"]
fn chip_price() -> Result<()> {
    use crate::trunk::classes::Ordering3;
    use nlh::SeatId;
    let path = |k| PathBuf::from(std::env::var_os(k).unwrap());
    let cfg = path("GAME_FILE");
    let text = std::fs::read_to_string(&cfg)?;
    let input: toml::Value = toml::from_str(&text)?;
    ensure!(
        input["table"]["bb_chips"].as_integer() == Some(1)
            && input["solver"]["bunching"].as_bool() == Some(true)
    );
    let game = super::super::game_from_config(&text, &cfg)?;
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
    let run: Value = serde_json::from_slice(&std::fs::read(folder.join("run.json"))?)?;
    let mut q = read_values(&tree, &profile, &folder, &run)?;
    let checks = recover(&tree, &model, &profile, &mut q, &run, None)?;
    ensure!(checks.iter().all(|r| r["absent"] == 0));
    let reach = solver_reaches(&tree, &profile, &model);
    let unit = ThreeTable {
        active: vec![vec![Some(1.); 169]; 3],
        ..Default::default()
    };
    solve.set_tables(vec![Some(unit); solve.leaves.len()])?;
    let mut old = Vec::new();
    let mut items = Vec::new();
    let mut sites = Vec::new();
    let mut lookup = vec![None; tree.nodes.len()];
    let mut counts = [0; 3];
    let mut lines = BufReader::new(std::fs::File::open(path("FRESH_TABLES"))?).lines();
    for &z in &solve.leaves {
        let mut r: Value = serde_json::from_str(&lines.next().context("missing row")??)?;
        let leaf = tree.nodes[z].terminal.as_ref().unwrap();
        ensure!(
            r["node"] == z && r["active"] == json!(leaf.active) && r["path"] == json!(tree.path(z))
        );
        let Some(_verified) = single_chip(&game, leaf)? else {
            continue;
        };
        let mut field = r["table"].take();
        let relative = field["excess"] == true;
        if relative {
            field.as_object_mut().unwrap().remove("excess");
        }
        let table: Option<ThreeTable> = serde_json::from_value(field)?;
        if let Some(tab) = &table {
            ensure!(
                tab.active.len() == 3
                    && tab
                        .active
                        .iter()
                        .all(|r| r.len() == 169 && r.iter().all(Option::is_some))
            );
        }
        counts[if table.is_none() {
            0
        } else if relative {
            1
        } else {
            2
        }] += 1;
        // An absolute old table needs the entire new showdown; a relative
        // one already has today's main pot, including on missing rows.
        for &s in &leaf.active {
            let others: Vec<_> = leaf.active.iter().copied().filter(|&p| p != s).collect();
            let remaining = |p: usize| leaf.state.seats[SeatId(p as u8)].remaining.raw();
            let mut payoffs = if !relative && table.is_some() {
                leaf.hero_payoffs(s)
            } else {
                vec![0.; 13]
            };
            if remaining(s) == 1 {
                let side = 1 + others
                    .iter()
                    .position(|&p| remaining(p) == 1)
                    .context("second covering seat")?;
                for o in Ordering3::ALL {
                    let rank = o.ranks();
                    payoffs[o.index()] += match rank[0].cmp(&rank[side]) {
                        std::cmp::Ordering::Less => -0.5,
                        std::cmp::Ordering::Greater => 0.5,
                        std::cmp::Ordering::Equal => 0.,
                    };
                }
            }
            if payoffs.iter().all(|&x| x == 0.) {
                continue;
            }
            items.push(ThreeItem {
                node: z,
                hero: s,
                q: reach[z].active_rho(&model, others[0]),
                r: reach[z].active_rho(&model, others[1]),
                terms: ThreeTerms::new(&payoffs),
                payoffs,
            });
        }
        lookup[z] = Some(sites.len());
        sites.push(Site {
            node: z,
            missing: table.is_none(),
            risk: 0.,
            avoid: [[0.; 2]; 3],
            extra: Box::new([[[0.; 2]; 169]; 3]),
        });
        old.push(table);
    }
    ensure!(!sites.is_empty() && lines.next().is_none());
    let rows: Vec<_> = (0..169usize)
        .into_par_iter()
        .map(|c| three_values(c, &items, &tree, &model, &reach))
        .collect::<Result<_>>()?;
    for (c, row) in rows.into_iter().enumerate() {
        for (z, s, x) in row {
            let j = tree.nodes[z]
                .terminal
                .as_ref()
                .unwrap()
                .active
                .iter()
                .position(|&p| p == s)
                .unwrap();
            sites[lookup[z].unwrap()].extra[j][c][0] = x;
        }
    }
    let mut mass = vec![[0.; 169]; tree.nodes.len()];
    let mut ev = vec![0.; tree.seats];
    let mut fee = vec![0.; tree.seats];
    for s in 0..tree.seats {
        solve.apply(&tree, &model, &reach, s, [&mut mass]);
        for (site, tab) in sites.iter_mut().zip(&old) {
            let z = site.node;
            let leaf = tree.nodes[z].terminal.as_ref().unwrap();
            let Some(j) = leaf.active.iter().position(|&p| p == s) else {
                continue;
            };
            let cover = leaf.state.seats[SeatId(s as u8)].remaining.raw() == 1;
            for c in 0..169 {
                let p = reach[z].pi(s, c);
                let m = mass[z][c];
                let prior = Classes::get().n(c) as f64 * model.weights[s][c] / model.normalizers[s];
                let old = tab.as_ref().map_or(0., |a| a.active[j][c].unwrap());
                let change = (site.extra[j][c][0] - old * m) * prior;
                let allowance = if cover { 0.5 * m * prior } else { 0. };
                ensure!(m >= 0. && change.is_finite() && (0.0..=1.00000001).contains(&p));
                ev[s] += p * change;
                fee[s] += p * allowance;
                // Current play always uses the same new value. Only a deviator
                // taking this line can improve on the new continuation.
                for v in &mut site.avoid[j] {
                    *v -= p * change;
                }
                site.extra[j][c] = [change, change + allowance];
            }
        }
    }
    let curve = sweep_sites(&tree, &profile, &q, &checks, &sites)?;
    let change = curve.last().unwrap();
    let report = json!({"checks":checks,"tables":solve.leaves.len(),"count":sites.len(),"missing_relative_absolute":counts,"ev":ev,"on_path":fee,"gain_change":change});
    serde_json::to_writer(std::fs::File::create_new(path("REPORT"))?, &report)?;
    eprintln!("CHIP_PRICE {} {counts:?} {change:?}", sites.len());
    Ok(())
}
