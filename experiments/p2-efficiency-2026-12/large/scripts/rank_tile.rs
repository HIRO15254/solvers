//! Standalone HU terminal microbenchmark. The same multiplication and
//! summation order for each hero; vectorize across independent hero hands.
use std::hint::black_box;
use std::io::{self, Read};
use std::time::Instant;

const C: usize = 169;
const K: usize = 39;
struct Trial {
    rho: Vec<(usize, f64)>,
    tilt: [f32; K],
}

type Table = Vec<[f32; K]>;
type Tile<const N: usize> = Vec<[[f32; N]; K]>;

fn make<const N: usize>(table: &Table) -> Tile<N> {
    let mut out = vec![[[0.; N]; K]; C.div_ceil(N) * C];
    for c in 0..C {
        for d in 0..C {
            for (i, &x) in table[c * C + d].iter().enumerate() {
                out[c / N * C + d][i][c % N] = x;
            }
        }
    }
    out
}

fn original(table: &Table, task: &Trial) -> [f64; C] {
    std::array::from_fn(|c| {
        let mut v = 0.;
        for &(d, r) in &task.rho {
            let moved: f32 = task
                .tilt
                .iter()
                .zip(&table[c * C + d])
                .map(|(a, b)| a * b)
                .sum();
            v += r * f64::from(moved);
        }
        v
    })
}

fn tiled<const N: usize>(table: &Tile<N>, task: &Trial) -> [f64; C] {
    let mut result = [0.; C];
    for (block, rows) in result.chunks_mut(N).enumerate() {
        let mut totals = [0.; N];
        for &(d, r) in &task.rho {
            let mut subtotal = [0.0_f32; N];
            for (&tilt, gains) in task.tilt.iter().zip(&table[block * C + d]) {
                for i in 0..N {
                    subtotal[i] += tilt * gains[i];
                }
            }
            for i in 0..N {
                totals[i] += r * f64::from(subtotal[i]);
            }
        }
        rows.copy_from_slice(&totals[..rows.len()]);
    }
    result
}

fn time(tasks: &[&Trial], op: impl Fn(&Trial) -> [f64; C]) -> u128 {
    let start = Instant::now();
    for task in tasks {
        black_box(op(black_box(task)));
    }
    start.elapsed().as_nanos()
}

fn take<const N: usize>(buf: &mut &[u8]) -> [u8; N] {
    let (head, tail) = buf.split_first_chunk::<N>().unwrap();
    *buf = tail;
    *head
}

fn main() -> io::Result<()> {
    let mut bytes = Vec::new();
    io::stdin().read_to_end(&mut bytes)?;
    let mut buf = bytes.as_slice();
    let table: Table = (0..C * C)
        .map(|_| std::array::from_fn(|_| f32::from_le_bytes(take(&mut buf))))
        .collect();
    let mut tasks = Vec::new();
    while !buf.is_empty() {
        let tilt = std::array::from_fn(|_| f32::from_le_bytes(take(&mut buf)));
        let mut rho = Vec::new();
        for d in 0..C {
            let r = f64::from_le_bytes(take(&mut buf));
            assert!(r.is_finite() && r >= 0.);
            if r > 0. {
                rho.push((d, r));
            }
        }
        assert!(!rho.is_empty());
        tasks.push(Trial { rho, tilt });
    }
    drop(bytes);
    assert!(!tasks.is_empty());
    let start = Instant::now();
    let tile = make::<8>(&table);
    let micros = start.elapsed().as_micros();
    let mut values = Vec::new();
    for t in &tasks {
        let expected = original(&table, t);
        let observed = tiled(&tile, t);
        assert_eq!(expected.map(f64::to_bits), observed.map(f64::to_bits));
        values.extend_from_slice(&observed);
    }
    println!(
        "{} {} {}",
        tasks.len(),
        micros,
        std::mem::size_of_val(tile.as_slice())
    );
    for chunk in values.chunks_exact(C) {
        println!("{chunk:?}");
    }
    for group in [false, true] {
        let dense = tasks
            .iter()
            .filter(|t| (t.rho.len() == C) == group)
            .collect::<Vec<_>>();
        if dense.is_empty() {
            continue;
        }
        for i in 0..12 {
            let a = || time(&dense, |t| original(&table, t));
            let b = || time(&dense, |t| tiled(&tile, t));
            let (left, right) = if i % 2 == 0 {
                (a(), b())
            } else {
                let second = b();
                (a(), second)
            };
            println!("{} {left} {right}", if group { "dense" } else { "sparse" });
        }
    }
    Ok(())
}
