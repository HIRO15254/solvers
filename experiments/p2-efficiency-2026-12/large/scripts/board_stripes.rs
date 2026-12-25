//! Standalone throughput screen. Synthetic finite inputs, not a solver estimate.
use std::hint::black_box;
use std::time::Instant;
const N: usize = 169;
const W: usize = 8;
type Gains = [[f32; 3]; 13];
type Weights = [(usize, f64)];
struct Stripe([[f32; W]; 39]);

fn pack(board: &[Gains]) -> Vec<Stripe> {
    let mut out = Vec::with_capacity(N.div_ceil(W) * N);
    for start in (0..N).step_by(W) {
        for d in 0..N {
            let mut tile = Stripe([[0.; W]; 39]);
            for c in start..(start + W).min(N) {
                for (row, &v) in tile.0.iter_mut().zip(board[c * N + d].as_flattened()) {
                    row[c - start] = v;
                }
            }
            out.push(tile);
        }
    }
    out
}

#[inline(never)]
fn scalar(out: &mut [f64; N], board: &[Gains], tilt: &Gains, opp: &Weights) {
    for (c, x) in out.iter_mut().enumerate() {
        for &(d, r) in opp {
            let moved: f32 = tilt
                .as_flattened()
                .iter()
                .zip(board[c * N + d].as_flattened())
                .map(|(a, b)| a * b)
                .sum();
            *x += r * f64::from(moved);
        }
    }
}

#[inline(never)]
fn lanes(out: &mut [f64; N], packed: &[Stripe], tilt: &Gains, opp: &Weights) {
    for (dst, tiles) in out.chunks_mut(W).zip(packed.chunks_exact(N)) {
        let mut total = [0.; W];
        total[..dst.len()].copy_from_slice(dst);
        for &(d, r) in opp {
            let mut moved = [-0.0f32; W];
            for (&a, block) in tilt.as_flattened().iter().zip(&tiles[d].0) {
                for j in 0..W {
                    moved[j] += a * block[j];
                }
            }
            for j in 0..W {
                total[j] += r * f64::from(moved[j]);
            }
        }
        dst.copy_from_slice(&total[..dst.len()]);
    }
}

fn main() {
    let mut seed = 245927u64;
    let mut draw = || {
        seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1);
        ((seed >> 32) as i32) as f32 / 2147483648.
    };
    let table: Vec<Gains> = (0..N * N)
        .map(|_| std::array::from_fn(|_| std::array::from_fn(|_| draw())))
        .collect();
    let time = Instant::now();
    let tiled = pack(&table);
    println!(
        "STRIPE_PACK {} {}",
        tiled.len() * size_of::<Stripe>(),
        time.elapsed().as_secs_f64()
    );
    for step in [1, 4, 16, 169, 0] {
        let indices = (0..N).step_by(step.max(1)).filter(|_| step != 0);
        let opp: Vec<_> = indices.map(|j| (j, f64::from(draw().abs()))).collect();
        let mut bits = 0u64;
        for i in 0..32 {
            let input = std::array::from_fn(|_| f64::from(draw()));
            let mut a = input;
            let mut b = input;
            let gains = if i == 0 { [[0.; 3]; 13] } else { table[i] };
            scalar(&mut a, &table, &gains, &opp);
            lanes(&mut b, &tiled, &gains, &opp);
            assert_eq!(a.map(f64::to_bits), b.map(f64::to_bits));
            for value in b {
                bits = bits.rotate_left(9) ^ value.to_bits();
            }
        }
        println!("STRIPE_EXACT {} {} {:016x}", opp.len(), N * 32, bits);
        if step == 0 {
            continue;
        }
        let count = 1640usize.div_ceil(opp.len()).max(30);
        for arm in [0, 1, 1, 0, 0, 1, 1, 0] {
            let t = Instant::now();
            for i in 0..count {
                let mut result = [0.375; N];
                let tilt = black_box(&table[i]);
                if arm == 0 {
                    scalar(&mut result, &table, tilt, &opp);
                } else {
                    lanes(&mut result, &tiled, tilt, &opp);
                }
                black_box(result);
            }
            println!(
                "STRIPE_TIMING {} {} {} {}",
                opp.len(),
                arm,
                count,
                t.elapsed().as_secs_f64()
            );
        }
    }
}
