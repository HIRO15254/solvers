// The native showdown uses the range fit of *both* live seats. Use
// that same pair measure when the caller folds. Do not touch its T2
// payoff, the board tilt, or any pre-jam / postflop branch.
fn native_mass(
    tree: &Tree,
    reach: &mut [Reach],
    site: &Site,
    p: usize,
    q: usize,
    values: &mut [[f64; N]],
) -> Result<()> {
    let [f, a] = site.leaves;
    let fold_pay = tree.nodes[f].terminal.as_ref().unwrap().payoffs[0][p];
    let mut mass = [[0.; N]; 2];
    let fit = &reach[a]
        .cards
        .as_ref()
        .context("native HU fit missing")?
        .range;
    for (j, z) in [f, a].into_iter().enumerate() {
        // Removing a fixed representative removes all hands incident to
        // either of its cards, counting the representative itself once.
        let mut all = 0.;
        let mut incident = [0.; 13];
        for d in 0..N {
            let count = Classes::get().n(d) as f64 * reach[z].pi(q, d) * fit[d];
            all += count;
            incident[d / 13] += count * 0.25;
            incident[d % 13] += count * 0.25;
        }
        for c in 0..N {
            let mut weight = all - incident[c / 13] - incident[c % 13] + reach[z].pi(q, c) * fit[c];
            if weight < 1e-8 * all {
                weight = (0..N)
                    .map(|d| f64::from(Classes::get().k(c, d)) * reach[z].pi(q, d) * fit[d])
                    .sum();
            }
            mass[j][c] = weight * reach[a].folded(tree.seats, &site.seats, p, c);
        }
    }
    if p == site.seats[0] {
        ensure!(mass[0] == mass[1]);
    }
    for c in 0..N {
        values[f][c] = mass[0][c] * fold_pay;
        for (j, z) in [f, a].into_iter().enumerate() {
            set_mass(&mut reach[z], tree.seats, p, c, mass[j][c])?;
        }
    }
    Ok(())
}

fn set_mass(r: &mut Reach, seats: usize, p: usize, c: usize, mass: f64) -> Result<()> {
    let raw: f64 = (0..seats)
        .filter(|&s| s != p)
        .map(|s| r.mass(s, c))
        .product();
    let factor = if raw > 0. {
        mass / raw
    } else {
        ensure!(mass == 0.);
        0.
    };
    r.cards.as_mut().context("missing terminal factor")?.others[p][c] = factor;
    Ok(())
}
