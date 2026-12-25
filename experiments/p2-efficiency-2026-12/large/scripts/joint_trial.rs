//! Place under l0/joint in a disposable build. Count three-way deals without
//! changing the order of the 50 shared-card additions or the per-hand sums.
use super::{Classes, Sums, disjoint, hero};
use std::hint::black_box;
use std::time::Instant;

type Row = [f64; 169];
type Hands = [[f64; 169]; 2];

struct Plan {
    hole: [usize; 2],
    indices: [[u8; 3]; 50],
    runs: Vec<[u8; 4]>,
}

fn plan(c: usize) -> Plan {
    let classes = Classes::get();
    let [x, y] = hero(c);
    let mut live = (0..52).filter(|&v| v != x && v != y);
    let indices = std::array::from_fn(|_| {
        let v = live.next().unwrap();
        [
            v as u8,
            classes.hand_class(v, x) as u8,
            classes.hand_class(v, y) as u8,
        ]
    });
    let mut runs: Vec<[u8; 4]> = Vec::new();
    for [v, a, b] in indices {
        if let Some(last) = runs.last_mut()
            && last[0] / 4 == v / 4
            && last[1..3] == [a, b]
        {
            last[3] += 1;
        } else {
            runs.push([v, a, b, 1]);
        }
    }
    Plan {
        hole: [x, y],
        indices,
        runs,
    }
}

fn planned<const RUNS: bool>(a: &Sums, b: &Sums, both: &Sums, c: usize, map: &Plan) -> f64 {
    let [x, y] = map.hole;
    let left = |s: &Sums| s.total - s.cards[x] + s.weights[c] - s.cards[y];
    let mut shared = -left(both);
    let weight = |v: u8, i: u8, j: u8| {
        let available =
            |s: &Sums| s.cards[v as usize] - s.weights[i as usize] - s.weights[j as usize];
        available(a) * available(b)
    };
    if RUNS {
        for &[v, i, j, n] in &map.runs {
            let w = weight(v, i, j);
            for _ in 0..n {
                shared += w;
            }
        }
    } else {
        for &[v, i, j] in &map.indices {
            shared += weight(v, i, j);
        }
    }
    (left(a) * left(b) - shared).max(0.)
}

#[inline(never)]
fn compute<const METHOD: u8>(hands: &Hands, plans: &[Plan]) -> Row {
    let a = Sums::new(hands[0]);
    let b = Sums::new(hands[1]);
    let both = Sums::new(std::array::from_fn(|i| hands[0][i] * hands[1][i]));
    std::array::from_fn(|c| match METHOD {
        0 => disjoint(&a, &b, &both, c),
        1 => planned::<false>(&a, &b, &both, c, &plans[c]),
        2 => planned::<true>(&a, &b, &both, c, &plans[c]),
        _ => unreachable!(),
    })
}

pub(crate) fn measure(ranges: &[Hands]) -> serde_json::Value {
    let plans: Vec<_> = (0..169).map(plan).collect();
    let mut hash = blake3::Hasher::new();
    let one = |i| std::array::from_fn(|d| f64::from(i == d));
    let edges = [
        [[1.; 169]; 2],
        [[0.; 169]; 2],
        [one(0), one(168)],
        [one(1), one(1)],
        [
            std::array::from_fn(|d| if d % 4 == 0 { 1.0e-23 } else { 0. }),
            one(90),
        ],
    ];
    for sample in edges.iter().chain(ranges) {
        for s in sample {
            for row in Sums::new(*s).cards.chunks_exact(4) {
                assert!(row.iter().all(|v| v.to_bits() == row[0].to_bits()));
            }
        }
        let result = compute::<0>(sample, &plans).map(f64::to_bits);
        assert_eq!(result, compute::<1>(sample, &plans).map(f64::to_bits));
        assert_eq!(result, compute::<2>(sample, &plans).map(f64::to_bits));
        for z in result {
            hash.update(&z.to_le_bytes());
        }
    }
    assert!(!ranges.is_empty());
    let loops = 4096_usize.div_ceil(ranges.len());
    let mut rows = Vec::new();
    for method in [0, 1, 2, 2, 1, 0] {
        let f = [compute::<0>, compute::<1>, compute::<2>][method];
        let start = Instant::now();
        for _ in 0..loops {
            for hands in ranges {
                black_box(f(hands, &plans));
            }
        }
        rows.push(serde_json::json!([method, start.elapsed().as_secs_f64()]));
    }
    serde_json::json!({"cases":ranges.len(),"edges":edges.len(),"hash":hash.finalize().to_hex().to_string(),
        "runs":plans.iter().map(|p|p.runs.len()).sum::<usize>(),"loops":loops,"rows":rows})
}
