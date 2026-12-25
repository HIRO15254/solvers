//! Dense three-way deals: both opponent weights are read together.
use crate::trunk::classes::Classes;
use std::sync::LazyLock;

type Row = [f64; 169];
struct Blockers {
    ranks: [usize; 2],
    size: usize,
    shared: [[u8; 3]; 50],
}

static BLOCKERS: LazyLock<[Blockers; 169]> = LazyLock::new(|| {
    let catalog = Classes::get();
    std::array::from_fn(|c| {
        let [x, y] = catalog.cards(catalog.representative(c)).map(|v| v.index());
        let mut live = (0..52).filter(|&v| v != x && v != y);
        Blockers {
            ranks: [x / 4, y / 4],
            size: catalog.n(c),
            shared: std::array::from_fn(|_| {
                let v = live.next().unwrap();
                [
                    (v / 4) as u8,
                    catalog.hand_class(v, x) as u8,
                    catalog.hand_class(v, y) as u8,
                ]
            }),
        }
    })
});

/// Every suit of one rank receives precisely the same sequence of
/// additions. Do not multiply a weight by the number of occurrences.
fn totals(weights: &Row, plan: &[Blockers; 169]) -> (f64, [f64; 13]) {
    let mut total = 0.;
    let mut ranks = [0.; 13];
    for (&v, b) in weights.iter().zip(plan) {
        if v == 0. {
            continue;
        }
        for _ in 0..b.size {
            total += v;
        }
        let [x, y] = b.ranks;
        let add = |out: &mut f64| {
            *out += v;
            if b.size != 4 {
                *out += v;
                *out += v;
            }
        };
        add(&mut ranks[x]);
        if x != y {
            add(&mut ranks[y]);
        }
    }
    (total, ranks)
}

pub(super) fn deals(weights: &[Row; 2]) -> Row {
    let plan = &*BLOCKERS;
    let both = std::array::from_fn(|d| weights[0][d] * weights[1][d]);
    let (a, x) = totals(&weights[0], plan);
    let (b, y) = totals(&weights[1], plan);
    let (pair, z) = totals(&both, plan);
    // Every index in the lookup is a byte. Padding avoids a bounds check
    // on every gather and keeps the two opponents adjacent in memory.
    let mut w = [[0.; 2]; 256];
    let mut holds = [[0.; 2]; 256];
    for (d, row) in w[..169].iter_mut().enumerate() {
        *row = [weights[0][d], weights[1][d]];
    }
    for (r, row) in holds[..13].iter_mut().enumerate() {
        *row = [x[r], y[r]];
    }
    std::array::from_fn(|c| {
        let [i, j] = plan[c].ranks;
        let left = a - x[i] + weights[0][c] - x[j];
        let right = b - y[i] + weights[1][c] - y[j];
        let mut shared = -(pair - z[i] + both[c] - z[j]);
        for &[v, first, second] in &plan[c].shared {
            let h = holds[v as usize];
            let u = w[first as usize];
            let t = w[second as usize];
            shared += (h[0] - u[0] - t[0]) * (h[1] - u[1] - t[1]);
        }
        (left * right - shared).max(0.)
    })
}
