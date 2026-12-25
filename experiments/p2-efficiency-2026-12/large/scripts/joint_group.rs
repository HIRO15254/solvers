// Append to joint_trial.rs after joint-packed.patch. The share for a
// given pair is independent of which third player is conditioning on c.
#[inline(never)]
fn group<const METHOD: u8>(input: &[Row], plans: &[Plan], out: &mut [Row]) {
    let n = input.len();
    if METHOD == 0 {
        let ranges = super::Ranges::new(input);
        for (seat, row) in out.iter_mut().enumerate() {
            *row = std::array::from_fn(|c| ranges.share(seat, c));
        }
        return;
    }
    out.fill([1.; 169]);
    let sums: Vec<_> = input
        .iter()
        .map(|s| {
            if METHOD >= 2 {
                compact(*s)
            } else {
                Sums::new(*s)
            }
        })
        .collect();
    for (i, a) in sums.iter().enumerate() {
        for (j, b) in sums.iter().enumerate().skip(i + 1) {
            let product = std::array::from_fn(|d| input[i][d] * input[j][d]);
            let both = if METHOD >= 2 {
                compact(product)
            } else {
                Sums::new(product)
            };
            let mut pair = if METHOD >= 2 {
                packed(a, b, &both, plans)
            } else {
                std::array::from_fn(|c| disjoint(a, b, &both, c))
            };
            for (c, v) in pair.iter_mut().enumerate() {
                let total = a.left(c) * b.left(c);
                *v = if total > 0. { *v / total } else { 0. };
            }
            for (p, row) in out.iter_mut().enumerate() {
                if p != i && p != j {
                    for c in 0..169 {
                        row[c] *= pair[c];
                    }
                }
            }
        }
    }
}

pub(crate) fn group_measure(samples: &[Vec<Row>]) -> serde_json::Value {
    use serde_json::json;
    let plans: Vec<_> = (0..169).map(plan).collect();
    let mut reports = Vec::new();
    for n in 3..=9 {
        let cases: Vec<_> = samples.iter().filter(|x| x.len() == n).collect();
        let mut expected = vec![[0.; 169]; n];
        let mut actual = expected.clone();
        let mut hash = blake3::Hasher::new();
        let edge: Vec<_> = (0..n)
            .map(|s| {
                std::array::from_fn(|d| match s {
                    0 => f64::from(d == 0),
                    1 => {
                        if d % 13 == 0 {
                            1e-23
                        } else {
                            0.
                        }
                    }
                    2 => 1.,
                    _ => f64::from(d % 17 == s),
                })
            })
            .collect();
        let mut corners = vec![vec![[1.; 169]; n], edge.clone(), vec![[0.; 169]; n]];
        let mut sparse = edge;
        sparse[0] = [0.; 169];
        corners.push(sparse);
        for x in corners.iter().chain(cases.iter().copied()) {
            group::<0>(x, &plans, &mut expected);
            for v in expected.iter().flatten() {
                assert!(v.is_finite());
                hash.update(&v.to_le_bytes());
            }
            for method in [1, 2] {
                match method {
                    1 => group::<1>(x, &plans, &mut actual),
                    _ => group::<2>(x, &plans, &mut actual),
                }
                for (a, b) in expected.iter().flatten().zip(actual.iter().flatten()) {
                    assert_eq!(a.to_bits(), b.to_bits());
                }
            }
        }
        let mut rounds = Vec::new();
        let loops = if cases.is_empty() {
            0
        } else {
            (2500 / (n * n * cases.len())).clamp(1, 24)
        };
        if loops > 0 {
            let count = (4000 / (n * n)).clamp(16, 400);
            let take = cases.len().min(count);
            let subset: Vec<_> = (0..take).map(|i| cases[i * cases.len() / take]).collect();
            for method in [0, 1, 2, 2, 1, 0, 1, 2, 0, 0, 2, 1] {
                let start = Instant::now();
                for _ in 0..loops {
                    for x in &subset {
                        let arg = black_box(*x);
                        match method {
                            0 => group::<0>(arg, &plans, &mut actual),
                            1 => group::<1>(arg, &plans, &mut actual),
                            _ => group::<2>(arg, &plans, &mut actual),
                        }
                        black_box(&actual);
                    }
                }
                rounds.push(json!([method, start.elapsed().as_secs_f64()]));
            }
            eprintln!("GROUP_TIMED {n} {} {take} {loops}", cases.len());
            reports.push(json!({"active":n,"sites":cases.len(),"chosen":take,"loops":loops,"rounds":rounds,"hash":hash.finalize().to_hex().to_string()}));
        }
    }
    json!(reports)
}
