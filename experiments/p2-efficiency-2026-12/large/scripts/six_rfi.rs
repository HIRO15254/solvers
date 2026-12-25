//! Inserted only in a detached study219 build. All output is one JSON record per line.
use super::*;
use crate::trunk::{
    l0::{
        leaves::{K4Plan, leaf_values},
        reaches,
    },
    l1::State,
};
use serde_json::json;

type Row = [f64; 169];

fn first_in(tree: &Tree) -> Vec<usize> {
    let mut z = 0;
    (0..tree.seats - 2)
        .map(|_| {
            let node = &tree.nodes[z];
            assert!(
                node.labels.len() == 2
                    && node.labels[0] == "fold"
                    && node.labels[1] == "raise-to:3"
            );
            let root = z;
            z = node.children[0];
            root
        })
        .collect()
}

fn mass(tree: &Tree, model: &Model, pf: &Profile, reach: &[Reach], p: usize, open: usize) -> Row {
    let mut values = vec![[0.; 169]; tree.nodes.len()];
    for (z, n) in tree.nodes.iter().enumerate() {
        if n.terminal.is_some() {
            values[z] = std::array::from_fn(|c| reach[z].others(tree.seats, p, c));
        }
    }
    backward_values(tree, pf, &model.support[p], p, &mut values);
    values[open]
}

pub(super) fn record_turn(
    tree: &Tree,
    model: &Model,
    pf: &Profile,
    reach: &[Reach],
    p: usize,
    values: &[Row],
    t: u64,
) -> Result<()> {
    for z in first_in(tree) {
        let n = &tree.nodes[z];
        if n.actor != Some(p) {
            continue;
        }
        let open = n.children[1];
        let denom = mass(tree, model, pf, reach, p, open);
        let ev: Vec<_> = (0..169)
            .map(|c| {
                assert_eq!(values[n.children[0]][c], 0.);
                values[open][c] / denom[c]
            })
            .collect();
        ensure!(ev.iter().all(|x| x.is_finite()));
        println!(
            "{}",
            json!({"turn":t,"p":p,"ev":ev,"freq":(0..169).map(|c|pf.row(tree,z,c)[1]).collect::<Vec<_>>() })
        );
    }
    Ok(())
}

// Only these HU leaves contribute to the opening decision. The same class
// weights, relative buckets and utility kernel serve all three estimators.
fn below(tree: &Tree, mut z: usize, root: usize) -> bool {
    while z > root {
        z = tree.nodes[z].parent.unwrap().0;
    }
    z == root
}

fn panel(
    tree: &Tree,
    model: &Model,
    state: &State,
    pf: &Profile,
    reach: &[Reach],
    boards: &[Board],
    avg_hu: bool,
    tag: &str,
) -> Result<()> {
    let roots = first_in(tree);
    let heroes = roots
        .iter()
        .map(|&z| tree.nodes[z].actor.unwrap())
        .collect::<Vec<_>>();
    let base = leaf_values(tree, model, reach, &heroes, K4Plan::model(model))?;
    for (&p, &z) in heroes.iter().zip(&roots) {
        let open = tree.nodes[z].children[1];
        let denom = mass(tree, model, pf, reach, p, open);
        let mut slabs: [Vec<Row>; 6] = std::array::from_fn(|_| base.values[p].to_vec());
        let rows: Vec<_> = state
            .postflop
            .leaves
            .par_iter()
            .enumerate()
            .filter_map(|(i, leaf)| {
                let k = leaf.terminal;
                let terminal = tree.nodes[k].terminal.as_ref().unwrap();
                if !below(tree, k, open) || !terminal.active.contains(&p) {
                    return None;
                }
                let (opponent, own, scale) = inputs(tree, model, &reach[k], k, p);
                if !opponent.iter().any(|&x| x != 0.) {
                    return None;
                }
                let sub = terminal.joint().unwrap();
                let strategy = leaf.profile(sub, avg_hu);
                let past = &state.regression[i * tree.seats + p];
                let mut work = scratch();
                let mut sums = [[[0.; 169]; 4]; 2];
                for (j, board) in boards.iter().enumerate() {
                    work.pass(
                        &Pass {
                            tree: sub,
                            storage: leaf,
                            rows: &strategy,
                            board,
                            hero: p,
                            opponent: &opponent,
                            own: &own,
                            scale: &scale,
                            auxiliary: false,
                            mapping: None,
                        },
                        None,
                    );
                    let y = class_values(&work.values, &scale);
                    let x = work.checkdown(board, terminal, p, &opponent, &scale);
                    let s = &mut sums[j % 2];
                    for c in 0..169 {
                        let d = y[c] - x[c];
                        s[0][c] += x[c];
                        s[1][c] += x[c] * x[c];
                        s[2][c] += d;
                        s[3][c] += d * x[c];
                    }
                }
                let mut out = [[0.; 169]; 6];
                for (h, s) in sums.iter().enumerate() {
                    for c in 0..169 {
                        let a = base.values[p][k][c];
                        let [x, xx, d, dx] = s.each_ref().map(|r| r[c] / (boards.len() / 2) as f64);
                        let v = xx - x * x;
                        let fit = if v > 1e-12 * xx.max(a * a) {
                            (dx - d * x) / v
                        } else {
                            0.
                        };
                        let history = if past.weight > 0. {
                            let [u, uu, r, ru] = past.sums.each_ref().map(|b| b[c] / past.weight);
                            if uu - u * u > 1e-12 * uu {
                                (ru - r * u) / (uu - u * u)
                            } else {
                                0.
                            }
                        } else {
                            0.
                        };
                        out[h][c] = a + d - fit * (x - a);
                        out[2 + h][c] = a + d - history * (x - a);
                        out[4 + h][c] = a + d;
                    }
                }
                Some((k, out))
            })
            .collect();
        for (k, out) in rows {
            for (slab, row) in slabs.iter_mut().zip(out) {
                slab[k] = row;
            }
        }
        let mut result = Vec::new();
        for slab in &mut slabs {
            tree.solve_values()
                .unwrap()
                .apply(tree, model, reach, p, [slab]);
            backward_values(tree, pf, &model.support[p], p, slab);
            result.push(
                (0..169)
                    .map(|c| slab[open][c] / denom[c])
                    .collect::<Vec<_>>(),
            );
        }
        ensure!(result.iter().flatten().all(|v| v.is_finite()));
        if tag == "saved" {
            for c in 0..169 {
                let expected = state
                    .action_values
                    .as_ref()
                    .ok_or_else(|| anyhow::anyhow!("missing stored action EV"))?
                    .row(tree, z, c);
                ensure!(
                    expected[0] == 0.
                        && ((result[0][c] + result[1][c]) * 0.5) as f32 == expected[1],
                    "EV mismatch seat {p} class {c}"
                );
            }
        }
        println!(
            "{}",
            json!({"panel":tag,"p":p,"n":boards.len(),"values":result})
        );
    }
    Ok(())
}

// Change only the cached three-way boundary. HU cancels at fixed strategy.
fn three(tree: &Tree, model: &Model, pf: &Profile, sums: &Profile, reach: &[Reach]) -> Result<()> {
    let solve = tree.solve_values().unwrap();
    let frozen = solve.encode_state()?;
    let roots = first_in(tree);
    let heroes = roots
        .iter()
        .map(|&z| tree.nodes[z].actor.unwrap())
        .collect::<Vec<_>>();
    let base = leaf_values(tree, model, reach, &heroes, K4Plan::model(model))?;
    let values = || {
        let mut out = Vec::new();
        for (&p, &z) in heroes.iter().zip(&roots) {
            let open = tree.nodes[z].children[1];
            let denom = mass(tree, model, pf, reach, p, open);
            let mut slab = base.values[p].to_vec();
            solve.apply(tree, model, reach, p, [&mut slab]);
            for (row, raw) in slab.iter_mut().zip(base.values[p].iter()) {
                for (x, y) in row.iter_mut().zip(raw) {
                    *x -= y;
                }
            }
            backward_values(tree, pf, &model.support[p], p, &mut slab);
            out.push(
                (0..169)
                    .map(|c| slab[open][c] / denom[c])
                    .collect::<Vec<_>>(),
            );
        }
        out
    };
    let old = values();
    println!("{}", json!({"three":"old","value":old,"heroes":heroes}));
    // The iteration is a scheduling gate only. Use the actual 5000 sums.
    let refresh = solve
        .refresh_if_due(tree, model, sums, reach, 1000, || false)?
        .unwrap();
    ensure!(!refresh.interrupted);
    println!(
        "{}",
        json!({"three":"fresh","value":values(),"heroes":heroes,"stats":refresh})
    );
    solve.set_tables(solve.decode_state(&frozen)?)?;
    ensure!(solve.encode_state()? == frozen);
    Ok(())
}

pub(crate) fn probe_rfi(
    tree: &Tree,
    model: &Model,
    source: &dyn BucketSource,
    mut opt: Options,
    state: State,
) -> Result<()> {
    ensure!(state.iteration() == 5000 && tree.seats == 6 && tree.nodes.len() == 5719);
    ensure!(opt.l1_eval_boards == 1024 && opt.l1_boards == 32 && opt.l1_eval_seed == 0);
    let cr = reaches(tree, &state.profile, model);
    ensure!(
        state.action_values.is_some(),
        "requires final checkpoint with action EV"
    );
    let avg = state.average(tree, model);
    let ar = reaches(tree, &avg, model);
    let sums = state.sums.clone();
    if std::env::var_os("RFI_PAIRED").is_none() {
        let saved = evaluation_boards(source, &opt);
        panel(tree, model, &state, &avg, &ar, &saved, true, "saved")?;
        // No update or change of mapping between panels: only the board stream changes.
        let mut boards = saved;
        panel(
            tree,
            model,
            &state,
            &state.profile,
            &cr,
            &boards,
            false,
            "current1024",
        )?;
        boards.clear();
        let mut train = Vec::new();
        for t in 5001..=5032 {
            prepare_boards(source, opt, t, &mut train);
            boards.append(&mut train);
        }
        ensure!(boards.len() == 1024);
        panel(
            tree,
            model,
            &state,
            &state.profile,
            &cr,
            &boards,
            false,
            "rotated1024",
        )?;
        drop(boards);
        drop(cr);
        opt.trunk.iterations = 5004;
        let end = solve_with_state(tree, model, source, opt, Some(state), |_| Ok(()))?;
        ensure!(end.iterations == 5004);
        drop(end);
        three(tree, model, &avg, &sums, &ar)?;
        println!("{}", json!({"complete":true}));
        return Ok(());
    }
    let mut train = Vec::new();
    prepare_boards(source, opt, 5001, &mut train);
    panel(
        tree,
        model,
        &state,
        &state.profile,
        &cr,
        &train,
        false,
        "next",
    )?;
    let other = evaluation_boards(
        source,
        &Options {
            l1_eval_seed: 22001,
            l1_eval_boards: 256,
            ..opt
        },
    );
    for (pf, reach, hu, tag) in [
        (&avg, &ar, true, "AA"),
        (&state.profile, &cr, true, "CA"),
        (&avg, &ar, false, "AC"),
        (&state.profile, &cr, false, "CC"),
    ] {
        panel(tree, model, &state, pf, reach, &other, hu, tag)?;
    }
    Ok(())
}
