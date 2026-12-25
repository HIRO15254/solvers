// rustc --edition=2024 -C opt-level=3 [-C target-cpu=native] contract_rows.rs
// For each opponent class, accumulate 16 independent terminal histories in order.
use std::hint::black_box;
use std::time::Instant;
const N: usize = 169;
type Rows = [[f64; 16]; N];
struct Block {
    q: Rows,
    r: Rows,
    ds: Vec<usize>,
    es: Vec<usize>,
}

#[inline(never)]
fn original(p: &[f64], b: &Block) -> [f64; 16] {
    let mut out = [0.; 16];
    for &d in &b.ds {
        let mut inner = [0.; 16];
        for &e in &b.es {
            let value = p[d * N + e];
            for i in 0..16 {
                inner[i] += value * b.r[e][i];
            }
        }
        for i in 0..16 {
            out[i] += b.q[d][i] * inner[i];
        }
    }
    out
}

#[inline(always)]
fn add<const D: usize, const W: usize>(
    inner: &mut [[f64; W]; D],
    rows: &[&[f64; N]; D],
    e: usize,
    r: &[f64; 16],
    col: usize,
) {
    for j in 0..D {
        let value = rows[j][e];
        for i in 0..W {
            inner[j][i] += value * r[col + i];
        }
    }
}

#[inline(never)]
fn tile<const D: usize, const W: usize>(p: &[f64], b: &Block) -> [f64; 16] {
    let mut out = [0.; 16];
    let mut chunks = b.ds.chunks_exact(D);
    for ds in &mut chunks {
        let rows: [&[f64; N]; D] = std::array::from_fn(|j| p[ds[j] * N..][..N].try_into().unwrap());
        for lane in 0..16 / W {
            let col = lane * W;
            let mut inner = [[0.; W]; D];
            if b.es.len() == N {
                for (e, r) in b.r.iter().enumerate() {
                    add(&mut inner, &rows, e, r, col);
                }
            } else {
                for &e in &b.es {
                    add(&mut inner, &rows, e, &b.r[e], col);
                }
            }
            for j in 0..D {
                let q = &b.q[ds[j]];
                for i in 0..W {
                    out[col + i] += q[col + i] * inner[j][i];
                }
            }
        }
    }
    for &d in chunks.remainder() {
        let mut inner = [0.; 16];
        for &e in &b.es {
            let value = p[d * N + e];
            for i in 0..16 {
                inner[i] += value * b.r[e][i];
            }
        }
        for i in 0..16 {
            out[i] += b.q[d][i] * inner[i];
        }
    }
    out
}

type Run = fn(&[f64], &Block) -> [f64; 16];
fn main() {
    let mut seed = 7838209103u64;
    let mut f = || {
        seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1);
        (seed >> 11) as f64 / 9007199254740992.
    };
    let slab = (0..N * N).map(|_| f() * 120.).collect::<Vec<_>>();
    let mut b = Block {
        q: std::array::from_fn(|_| std::array::from_fn(|_| f())),
        r: std::array::from_fn(|_| std::array::from_fn(|_| f())),
        ds: vec![],
        es: vec![],
    };
    let tests: [(&str, Run); 9] = [
        ("ref", original),
        ("1x16", tile::<1, 16>),
        ("2x16", tile::<2, 16>),
        ("3x16", tile::<3, 16>),
        ("2x8", tile::<2, 8>),
        ("3x8", tile::<3, 8>),
        ("4x8", tile::<4, 8>),
        ("4x4", tile::<4, 4>),
        ("6x4", tile::<6, 4>),
    ];
    for n in [0, 1, 2, 7, 23, 81, 168, 169] {
        b.ds = (0..n).map(|x| x * 61 % N).collect();
        b.es = (0..n).map(|x| x * 31 % N).collect();
        b.ds.sort();
        b.es.sort();
        let answer = original(&slab, &b).map(f64::to_bits);
        for &(name, run) in &tests {
            assert_eq!(answer, run(&slab, &b).map(f64::to_bits), "{n} {name}");
        }
        if !matches!(n, 23 | 81 | 169) {
            continue;
        }
        let reps = 1_200_000 / (n * n);
        for turn in 0..6 {
            for k in 0..tests.len() {
                let j = if turn % 2 == 0 {
                    k
                } else {
                    tests.len() - 1 - k
                };
                let (name, run) = tests[j];
                let t = Instant::now();
                for _ in 0..reps {
                    black_box(run(black_box(&slab), black_box(&b)));
                }
                println!(
                    "{n} {turn} {name} {:.4}",
                    t.elapsed().as_secs_f64() * 1e6 / reps as f64
                );
            }
        }
    }
}
