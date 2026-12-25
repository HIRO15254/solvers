// Append to seat_price.rs; run on the reaches in fold_cash after refresh.
mod mass_blocks {
    use super::*;
    use crate::trunk::classes::Classes;
    use crate::trunk::l0::eval::Reach;
    use std::hint::black_box;
    use std::sync::LazyLock;
    type Row = [f64; 169];

    static COUNT64: LazyLock<Vec<Row>> = LazyLock::new(|| {
        let cat = Classes::get();
        (0..169)
            .map(|d| std::array::from_fn(|c| f64::from(cat.k(c, d))))
            .collect()
    });
    static COUNT32: LazyLock<Vec<[f32; 169]>> = LazyLock::new(|| {
        let cat = Classes::get();
        (0..169)
            .map(|d| std::array::from_fn(|c| f32::from(cat.k(c, d))))
            .collect()
    });
    static COUNT8: LazyLock<Vec<[u8; 169]>> = LazyLock::new(|| {
        let cat = Classes::get();
        (0..169)
            .map(|d| std::array::from_fn(|c| cat.k(c, d)))
            .collect()
    });

    #[inline(never)]
    fn blocked<T: Copy + Into<f64>, const BLOCK: bool>(
        counts: &[[T; 169]],
        r: &Reach,
        m: &Model<'_>,
        s: usize,
        fit: Option<&Row>,
    ) -> Row {
        let mut out = [std::iter::empty::<f64>().sum::<f64>(); 169];
        let mut staged = [(&counts[0], 0., 0.); 4];
        let mut n = 0;
        for &d in &m.support[s] {
            let w = m.weights[s][d] * r.pi(s, d);
            if w <= 0. {
                continue;
            }
            let f = fit.map_or(1., |v| v[d]);
            if !BLOCK {
                for (v, &k) in out.iter_mut().zip(&counts[d]) {
                    *v += k.into() * w * f;
                }
                continue;
            }
            staged[n] = (&counts[d], w, f);
            n += 1;
            if n == 4 {
                let [(a, x, h), (b, y, i), (c, z, j), (e, t, l)] = staged;
                for (k, v) in out.iter_mut().enumerate() {
                    *v += a[k].into() * x * h;
                    *v += b[k].into() * y * i;
                    *v += c[k].into() * z * j;
                    *v += e[k].into() * t * l;
                }
                n = 0;
            }
        }
        for &(line, w, f) in &staged[..n] {
            for (v, &k) in out.iter_mut().zip(line) {
                *v += k.into() * w * f;
            }
        }
        out
    }

    fn method(k: u8, r: &Reach, model: &Model<'_>, s: usize, fit: Option<&Row>) -> Row {
        match k {
            0 => r.class_masses(model, s, &model.support[s], fit),
            1 => blocked::<_, false>(&COUNT32, r, model, s, fit),
            2 => blocked::<_, false>(&COUNT64, r, model, s, fit),
            3 => blocked::<_, true>(&COUNT8, r, model, s, fit),
            4 => blocked::<_, true>(&COUNT32, r, model, s, fit),
            5 => blocked::<_, true>(&COUNT64, r, model, s, fit),
            _ => unreachable!(),
        }
    }

    pub(super) fn run(tree: &Tree, m: &Model<'_>, reach: &[Reach]) -> Result<serde_json::Value> {
        let mut rows = Vec::new();
        for (z, n) in tree.nodes.iter().enumerate() {
            if let Some(t) = &n.terminal {
                for &s in &t.active {
                    rows.push((z, s));
                }
            }
        }
        let mut reports = Vec::new();
        for weighted in [false, true] {
            let count = rows.len().min(1200);
            let inputs: Vec<_> = (0..count)
                .map(|i| {
                    let (z, s) = rows[i * rows.len() / count];
                    let r = &reach[z];
                    (r, s, weighted.then(|| &r.cards.as_ref().unwrap().range))
                })
                .collect();
            let mut hash = blake3::Hasher::new();
            let mut live = 0;
            for &(r, s, f) in &inputs {
                live += (0..169).filter(|&d| r.pi(s, d) > 0.).count();
                let expected = method(0, r, m, s, f).map(f64::to_bits);
                for v in expected {
                    hash.update(&v.to_le_bytes());
                }
                for k in 1..=5 {
                    ensure!(expected == method(k, r, m, s, f).map(f64::to_bits));
                }
            }
            let loops = (1800 / count).max(1);
            let mut samples = Vec::new();
            for k in [
                0, 1, 2, 3, 4, 5, 5, 4, 3, 2, 1, 0, 3, 1, 5, 0, 4, 2, 2, 4, 0, 5, 1, 3,
            ] {
                let start = std::time::Instant::now();
                for _ in 0..loops {
                    for &(r, s, f) in &inputs {
                        black_box(method(k, black_box(r), m, s, f));
                    }
                }
                samples.push((k, start.elapsed().as_secs_f64()));
            }
            eprintln!("MASS_TIMED {weighted} {count} {loops} {live}");
            reports.push(json!({"weighted":weighted,"count":count,"live":live,"loops":loops,"samples":samples,"hash":hash.finalize().to_hex().to_string()}));
        }
        Ok(json!(reports))
    }
}
