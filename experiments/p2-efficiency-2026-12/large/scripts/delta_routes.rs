// Part of the detached Study232 replay, not a product solve path.
// Hero's own probability never enters an action's counterfactual mass.
fn folded_subtree(
    tree: &Tree,
    reach: &[Reach],
    z: usize,
    hero: usize,
    classes: &[usize],
    native: &mut [f64],
    payoff: &mut Option<f64>,
) -> Result<()> {
    let node = &tree.nodes[z];
    if let Some(t) = &node.terminal {
        ensure!(!t.active.contains(&hero));
        let value = t.payoffs[0][hero];
        ensure!(
            *payoff.get_or_insert(value) == value,
            "nonconstant cash fold"
        );
        for (sum, &c) in native.iter_mut().zip(classes) {
            *sum += reach[z].others(tree.seats, hero, c) / UNIT;
        }
    } else {
        ensure!(node.actor != Some(hero));
        for &child in &node.children {
            folded_subtree(tree, reach, child, hero, classes, native, payoff)?;
        }
    }
    Ok(())
}

#[allow(clippy::too_many_arguments)]
fn price_cash(
    tree: &Tree,
    model: &Model<'_>,
    reach: &[Reach],
    values: &[[f64; 169]],
    saved: Option<&[bool]>,
    id: usize,
    z: usize,
    p: usize,
    classes: &[usize],
    seeds: &[u64],
    draws: usize,
) -> Result<Vec<u8>> {
    let r = &reach[z];
    let mut out = Vec::new();
    let (par, action) = tree.nodes[z].parent.unwrap();
    let previous = &tree.nodes[par];
    if previous.actor == Some(p) && previous.labels[action] == "fold" {
        // A cash fold fixes the payoff. Sum native masses over the original
        // descendants (their approximation need not conserve probability),
        // but integrate physical deals only up to the decision to fold.
        let mut native = vec![0.; classes.len()];
        let mut payoff = None;
        folded_subtree(tree, reach, z, p, classes, &mut native, &mut payoff)?;
        let value = payoff.unwrap();
        let rows: Vec<_> = (0..tree.seats)
            .filter(|&q| q != p)
            .map(|q| std::array::from_fn(|c| r.pi(q, c)))
            .collect();
        let prefix = Folds::new(&rows);
        for (&c, mass) in classes.iter().zip(native) {
            let dead = mask(Classes::get().representative(c));
            let panels: Vec<_> = seeds
                .iter()
                .map(|&seed| {
                    let mut rng = ChaCha8Rng::seed_from_u64(
                        seed ^ ((z as u64) << 32) ^ ((c as u64) << 16) ^ 0x615b,
                    );
                    let w = (0..draws)
                        .map(|_| prefix.weight(dead, &mut rng))
                        .sum::<f64>()
                        / draws as f64;
                    [w, w * value, mass * value, w]
                })
                .collect();
            writeln!(
                out,
                "{}",
                json!({"id":id,"c":c,"q":tree.seats,"mass":mass,"pi":r.pi(p,c),"kind":"hero_fold","panels":panels})
            )?;
        }
    } else {
        let t = tree.nodes[z].terminal.as_ref().unwrap();
        ensure!(t.active.contains(&p) && t.active.len() >= 3);
        for &c in classes {
            // After provider.apply this includes any low-SPR excess over checkdown.
            let mass = r.others(tree.seats, p, c);
            let fixed = (saved.is_some_and(|v| v[c]) && mass > 0.).then(|| values[z][c] / mass);
            let panels = cash_delta(
                tree,
                model,
                reach,
                z,
                p,
                c,
                values[z][c] / UNIT,
                fixed,
                seeds,
                draws,
            )?;
            let kind = if fixed.is_some() {
                "saved_three"
            } else {
                "multi_showdown"
            };
            writeln!(
                out,
                "{}",
                json!({"id":id,"c":c,"q":tree.seats,"mass":r.others(tree.seats,p,c)/UNIT,"pi":r.pi(p,c),"kind":kind,"panels":panels})
            )?;
        }
    }
    Ok(out)
}
