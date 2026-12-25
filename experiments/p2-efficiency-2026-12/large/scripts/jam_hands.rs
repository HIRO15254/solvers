// Append to the jam_step test and call after read_profile when HAND_LIMIT is set.
fn jam_hands(
    tree: &Tree,
    model: &Model<'_>,
    base: &Profile,
    sites: &[JamSite],
    limit: usize,
) -> Result<()> {
    use super::super::fold_cards::closing_counts;
    use super::super::leaves::{K4Plan, selected_leaves};
    let path = |k| PathBuf::from(std::env::var_os(k).unwrap());
    let folder = path("OUT_DIR");
    let report: Value = serde_json::from_reader(BufReader::new(std::fs::File::open(
        folder.join("report.json"),
    )?))?;
    let rows = report["sites"].as_array().unwrap();
    ensure!(rows.len() == sites.len() && limit > 0);
    let mut ids: Vec<_> = (0..sites.len()).collect();
    ids.sort_by(|&a, &b| {
        rows[b]["gain"]
            .as_f64()
            .unwrap()
            .total_cmp(&rows[a]["gain"].as_f64().unwrap())
    });
    ids.truncate(limit);
    let start = Instant::now();
    let mut chosen = vec![false; tree.nodes.len()];
    for &i in &ids {
        let r = &sites[i];
        ensure!(rows[i]["z"] == r.z && rows[i]["path"] == json!(tree.path(r.z)));
        for &u in &tree.nodes[r.z].children {
            chosen[u] = true;
        }
    }
    let reach = solver_reaches(tree, base, model);
    let heroes: Vec<_> = (0..tree.seats).collect();
    let leaves = selected_leaves(tree, model, &reach, &heroes, K4Plan::model(model), &chosen)?;
    let prior = |s: usize, c: usize| Classes::get().n(c) as f64 / model.normalizers[s];
    let mut t2 = Vec::with_capacity(169 * 169);
    for c in 0..169 {
        for d in 0..169 {
            t2.push(model.tables.t2(c, d)?);
        }
    }
    let mut out = std::io::BufWriter::new(std::fs::File::create_new(folder.join("hands.jsonl"))?);
    let mut err = 0f64;
    for &i in &ids {
        let site = &sites[i];
        let (z, p, s) = (site.z, site.actor, site.other);
        let f = tree.nodes[z].children[0];
        let t = tree.nodes[z].children[1];
        let win = tree.nodes[f].terminal.as_ref().unwrap().payoffs[0][s];
        let show = tree.nodes[t].terminal.as_ref().unwrap();
        let pay = show.hero_payoffs(s);
        let cards = reach[t].cards.as_ref().unwrap();
        let tilt: [[f32; 3]; 13] = cards
            .board
            .map(|x| std::array::from_fn(|o| (x * pay[o]) as f32));
        let mut kernel = closing_counts(tree, model, &reach, z);
        let mut opponent = vec![0.; 169];
        let mut gain = vec![0.; 169];
        let mut calls = vec![0.; 169];
        let mut change = [0.; 169];
        for d in 0..169 {
            let delta = rows[i]["target"][d].as_f64().unwrap() - base.row(tree, z, d)[1];
            change[d] = delta;
            let weight = reach[z].pi(p, d) * prior(p, d);
            gain[d] = delta * weight * (leaves.values[p][t][d] - leaves.values[p][f][d]);
            calls[d] = delta * weight * reach[t].others(tree.seats, p, d);
        }
        for c in 0..169 {
            let mass = reach[t].folded(tree.seats, &show.active, s, c) * prior(s, c);
            let mut stayed = [0.; 2];
            for d in 0..169 {
                let k = c * 169 + d;
                let show_value = (0..3).map(|o| pay[o] * t2[k][o]).sum::<f64>();
                let tilt_value: f32 = tilt
                    .as_flattened()
                    .iter()
                    .zip(model.board[k].as_flattened())
                    .map(|(a, b)| a * b)
                    .sum();
                let a = win * kernel[c][d] * mass;
                let b = (show_value + f64::from(tilt_value)) * cards.range[d] * mass;
                stayed[0] += a * reach[f].pi(p, d);
                stayed[1] += b * reach[t].pi(p, d);
                let v = (b - a) * change[d] * reach[z].pi(p, d);
                kernel[c][d] = v;
                opponent[d] += v * reach[z].pi(s, c);
            }
            for (a, u) in [f, t].into_iter().enumerate() {
                err = err.max((stayed[a] - leaves.values[s][u][c] * prior(s, c)).abs());
            }
        }
        for (k, x) in [("gain", &gain), ("opponent", &opponent), ("calls", &calls)] {
            err = err.max((rows[i][k].as_f64().unwrap() - x.iter().sum::<f64>()).abs());
        }
        ensure!(err < 1e-10, "jam hand derivative error {err} at {i}");
        let matrix: Vec<_> = kernel.iter().map(|row| &row[..]).collect();
        serde_json::to_writer(
            &mut out,
            &json!({"site":i,"matrix":matrix,"gain":gain,"opponent":opponent,"calls":calls,"error":err}),
        )?;
        writeln!(out)?;
    }
    out.flush()?;
    eprintln!(
        "JAM_HANDS {} {err} {:.3}",
        ids.len(),
        start.elapsed().as_secs_f64()
    );
    Ok(())
}
