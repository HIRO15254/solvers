// Evaluate fixed policies immediately before the sweep and at the actual turn.
// Never feed the independent price back to the solver. Use the exact training
// K4 plan, fold factors, mask, reach, table, sampling and past coefficients.
pub(super) fn shadow(
    tree: &Tree,
    model: &Model,
    pf: &Profile,
    reach: &[Reach],
    hu: &Strategies,
    history: &[Moments],
    root: usize,
    train: &[Board],
    other: &[Board],
    options: SolveOptions,
    t: u64,
    covered: &[u16],
    before: bool,
) -> Result<()> {
    let p = tree.nodes[root].actor.unwrap();
    let open = tree.nodes[root].children[1];
    let denom = mass(tree, model, pf, reach, p, open);
    let raw = training_leaves(tree, model, reach, &[p], options.k4_plan(model, t), covered)?;
    let mut slabs = [raw.values[p].to_vec(), raw.values[p].to_vec()];
    let output: Vec<_> = hu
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
            if opponent.iter().all(|x| *x == 0.) {
                return None;
            }
            let sub = terminal.joint().unwrap();
            let rows = leaf.profile(sub, false);
            let past = &history[i * tree.seats + p];
            let mut work = scratch();
            let values = [train, other].map(|boards| {
                let mut x = [0.; 169];
                let mut d = [0.; 169];
                let n = boards.len() as f64;
                for board in boards {
                    work.pass(
                        &Pass {
                            tree: sub,
                            storage: leaf,
                            rows: &rows,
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
                    let v = class_values(&work.values, &scale);
                    let check = work.checkdown(board, terminal, p, &opponent, &scale);
                    for c in 0..169 {
                        x[c] += check[c];
                        d[c] += (v[c] - check[c]) / n;
                    }
                }
                for c in 0..169 {
                    let base = raw.values[p][k][c];
                    if past.weight > 0. {
                        let [u, uu, r, ru] = past.sums.each_ref().map(|v| v[c] / past.weight);
                        if uu - u * u > 1e-12 * uu {
                            d[c] -= (ru - r * u) / (uu - u * u) * (x[c] / n - base);
                        }
                    }
                    d[c] += base;
                }
                d
            });
            Some((k, values))
        })
        .collect();
    for (k, [same, independent]) in output {
        slabs[0][k] = same;
        slabs[1][k] = independent;
    }
    let [a, b] = &mut slabs;
    tree.solve_values()
        .unwrap()
        .apply(tree, model, reach, p, [a, b]);
    let result = slabs.map(|mut slab| {
        backward_values(tree, pf, &model.support[p], p, &mut slab);
        (0..169)
            .map(|c| slab[open][c] / denom[c])
            .collect::<Vec<_>>()
    });
    ensure!(result.iter().flatten().all(|x| x.is_finite()));
    println!(
        "{}",
        json!({"sweep":t,"p":p,"before":before,"prices":result})
    );
    Ok(())
}
