// Per live seat, not per hand pair. Preserve the current distribution of
// opponent folds/calls even on a step without an Ordered matrix contraction.
struct Residual {
    ratio: [[f64; N]; 2],
    delta: [f64; N],
}

impl Residual {
    fn calibrate(&mut self, high: &[[f64; N]; 2], called: &[f64; N]) {
        for c in 0..N {
            let lo = self.ratio[1][c];
            self.delta[c] = if high[1][c] > 0. && lo > 0. {
                called[c] / high[1][c] - self.delta[c] / lo
            } else {
                0.
            };
            for j in 0..2 {
                let low = self.ratio[j][c];
                // A zero ratio is not a price estimate. It is reusable only
                // while neither arm has any reach on this branch.
                self.ratio[j][c] = if low > 0. {
                    high[j][c] / low
                } else if high[j][c] == 0. {
                    0.
                } else {
                    f64::NAN
                };
            }
        }
    }

    fn transfer(&self, now: &mut Self, bounds: [f64; 3]) -> bool {
        let min = bounds.into_iter().fold(f64::INFINITY, f64::min);
        let max = bounds.into_iter().fold(f64::NEG_INFINITY, f64::max);
        for c in 0..N {
            for j in 0..2 {
                let fit = self.ratio[j][c];
                if !fit.is_finite() || (fit == 0.) != (now.ratio[j][c] == 0.) {
                    return false;
                }
            }
            if now.ratio[1][c] > 0. {
                let price = now.delta[c] / now.ratio[1][c] + self.delta[c];
                // Do not clip a stale prediction outside the payoff envelope.
                if !(min..=max).contains(&price) {
                    return false;
                }
                now.delta[c] = price;
            } else {
                now.delta[c] = 0.;
            }
            for j in 0..2 {
                now.ratio[j][c] *= self.ratio[j][c];
            }
        }
        true
    }
}

struct Corrections {
    interval: usize,
    snapshots: Vec<[Option<Box<Residual>>; 2]>,
    refreshed: usize,
    unsupported: usize,
}

impl Corrections {
    fn new(sites: usize, interval: usize) -> Self {
        Self {
            interval,
            snapshots: (0..sites).map(|_| [None, None]).collect(),
            refreshed: 0,
            unsupported: 0,
        }
    }

    fn refresh(&self, t: usize) -> bool {
        t <= 4 || (t - 1).is_multiple_of(self.interval)
    }
}

#[cfg(test)]
mod transfer_checks {
    use super::*;
    #[test]
    fn correction_transports_a_changed_opponent_and_detects_lost_support() {
        let mut fit = Residual {
            ratio: [[4.; N], [2.; N]],
            delta: [6.; N],
        };
        fit.calibrate(&[[2.; N], [3.; N]], &[15.; N]);
        let now = || Residual {
            ratio: [[8.; N], [4.; N]],
            delta: [16.; N],
        };
        let mut v = now();
        assert!(fit.transfer(&mut v, [10., 1., -8.]));
        assert_eq!([v.ratio[0][0], v.ratio[1][0], v.delta[0]], [4., 6., 6.]);
        assert!(!fit.transfer(&mut now(), [5., 1., -8.]));
        let mut blocked = now();
        blocked.ratio[0][1] = 0.;
        assert!(!fit.transfer(&mut blocked, [10., 1., -8.]));
        let mut empty = Residual {
            ratio: [[0.; N]; 2],
            delta: [0.; N],
        };
        empty.calibrate(&[[0.; N]; 2], &[0.; N]);
        assert!(!empty.transfer(&mut now(), [10., 1., -8.]));
    }
}
