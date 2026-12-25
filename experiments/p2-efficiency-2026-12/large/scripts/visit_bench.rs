//! Standalone update microbenchmark. Real solver throughput is separate.
mod visit_rows;
use std::hint::black_box;
use std::time::Instant;
use visit_rows::{Weights, update};

#[inline(never)]
fn reference(r: &mut [f64], s: &mut [f64], d: &[f64], a: &[f64], k: usize, w: Weights) {
    for first in (0..r.len()).step_by(k) {
        let idle = d[first..first + k].iter().all(|&v| v == 0.);
        for i in first..first + k {
            let v = r[i] + d[i];
            r[i] = v * if idle || v > 0. {
                w.positive
            } else {
                w.negative
            };
            s[i] += w.average * a[i];
        }
    }
}

#[inline(never)]
fn grouped(r: &mut [f64], s: &mut [f64], d: &[f64], a: &[f64], k: usize, w: Weights) {
    match k {
        2 => update(r, s, d, a, 2, w),
        3 => update(r, s, d, a, 3, w),
        4 => update(r, s, d, a, 4, w),
        _ => update(r, s, d, a, k, w),
    }
}

fn main() {
    let mut state = 4129867_u64;
    let mut sample = || {
        state = state.wrapping_mul(6364136223846793005).wrapping_add(1);
        (state >> 11) as f64 / (1u64 << 53) as f64
    };
    for k in [2, 3, 4, 5] {
        for odds in [0., 0.8, 1.] {
            let n = 32768 * k;
            let mut d = Vec::with_capacity(n);
            for i in 0..n / k {
                let idle = sample() < odds;
                for j in 0..k {
                    d.push(if idle || (i + j) % 9 == 0 {
                        if i % 2 == 0 { -0. } else { 0. }
                    } else {
                        sample() - 0.5
                    });
                }
            }
            let a: Vec<_> = (0..n).map(|_| sample()).collect();
            let start: Vec<_> = (0..n)
                .map(|i| {
                    if i % 13 == 0 {
                        -d[i]
                    } else {
                        sample() * 2. - 1.
                    }
                })
                .collect();
            let w = Weights {
                positive: 0.998713,
                negative: 0.5,
                average: 4096.,
            };
            let mut times = [Vec::new(), Vec::new()];
            for rev in [false, true, false, true] {
                let mut answer: Option<(Vec<f64>, Vec<f64>)> = None;
                for pass in 0..=1 {
                    let id = pass ^ usize::from(rev);
                    let f = if id == 0 { reference } else { grouped };
                    let mut r = start.clone();
                    let mut s = vec![0.; n];
                    f(&mut r, &mut s, &d, &a, k, w);
                    let clock = Instant::now();
                    for _ in 0..10 {
                        f(black_box(&mut r), black_box(&mut s), &d, &a, k, w);
                    }
                    times[id].push(clock.elapsed().as_secs_f64() * 1e9 / (10 * n) as f64);
                    if let Some((x, y)) = &answer {
                        assert!(
                            x.iter()
                                .chain(y)
                                .zip(r.iter().chain(&s))
                                .all(|(&x, &y)| x.to_bits() == y.to_bits())
                        );
                    } else {
                        answer = Some((r, s));
                    }
                }
            }
            println!("{{\"width\":{k},\"idle\":{odds},\"slots\":{n},\"ns\":{times:?}}}");
        }
    }
}
