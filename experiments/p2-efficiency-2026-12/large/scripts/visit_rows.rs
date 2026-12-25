// Copy next to pass.rs in the visit-clock experiment. Keep the generic path
// for arbitrary bet menus; specialize the few common row widths at the call.
#[derive(Clone, Copy)]
pub struct Weights {
    pub positive: f64,
    pub negative: f64,
    pub average: f64,
}

#[inline(always)]
pub fn update(
    regrets: &mut [f64],
    sums: &mut [f64],
    change: &[f64],
    adds: &[f64],
    width: usize,
    weights: Weights,
) {
    let n = change.len();
    assert!(regrets.len() == n && sums.len() == n && adds.len() == n && n.is_multiple_of(width));
    for (((r, s), delta), a) in regrets
        .chunks_exact_mut(width)
        .zip(sums.chunks_exact_mut(width))
        .zip(change.chunks_exact(width))
        .zip(adds.chunks_exact(width))
    {
        let idle = delta.iter().fold(true, |zero, &d| zero & (d == 0.));
        let neg = if idle {
            weights.positive
        } else {
            weights.negative
        };
        for j in 0..width {
            let v = r[j] + delta[j];
            r[j] = v * if v > 0. { weights.positive } else { neg };
            s[j] += weights.average * a[j];
        }
    }
}
