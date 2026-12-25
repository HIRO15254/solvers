//! Six-max HU all-ins: contract the first-order dead-rank model without a
//! third-class tensor. The response of each folded seat is a vector lane.
use nlh::{Card, class_of_combo, combo_cards};
use std::io::{self, Read, Write};
use std::time::Instant;

const N: usize = 169;
type Four = [f64; 4];
type Moments = [Four; 14]; // 13 rank counts and total mass

struct Entry {
    a: usize,
    b: usize,
    same: [f64; 4],
    base: [f64; 2],
    gain: [[f64; 13]; 2],
}

fn cards(i: usize) -> [Card; 2] {
    let (a, b) = combo_cards(i);
    [a, b]
}

fn prepare(data: &mut impl Iterator<Item = f64>) -> Vec<Entry> {
    let mut hands = vec![Vec::new(); N];
    for i in 0..1326 {
        hands[class_of_combo(i)].push(cards(i));
    }
    let mut rows = Vec::with_capacity(N * (N + 1) / 2);
    for a in 0..N {
        let h = hands[a][0];
        for (b, choices) in hands.iter().enumerate().skip(a) {
            let mut count = 0.;
            let mut same = [0.; 4];
            for v in choices {
                if v.iter().any(|c| h.contains(c)) {
                    continue;
                }
                count += 1.;
                for (i, x) in h.iter().enumerate() {
                    for (j, y) in v.iter().enumerate() {
                        // Index by the order of the two ranks in the class
                        // grid, not by combo_index (which orders by card).
                        let slot = |c: usize, r: Card, k| {
                            if c / 13 == c % 13 {
                                k
                            } else {
                                usize::from(12 - r.rank() as usize != c / 13)
                            }
                        };
                        let k = 2 * slot(a, *x, i) + slot(b, *y, j);
                        same[k] += f64::from(x.suit() == y.suit());
                    }
                }
            }
            rows.push(Entry {
                a,
                b,
                same: same.map(|p| p / count),
                base: std::array::from_fn(|_| data.next().unwrap()),
                gain: std::array::from_fn(|_| std::array::from_fn(|_| data.next().unwrap())),
            });
        }
    }
    rows
}

fn rank(c: usize) -> [usize; 2] {
    [c / 13, c % 13]
}

// If blockers remove nearly all mass, subtracting incident sums loses
// significant digits. Count only compatible combos in that lane instead.
fn positive_moments(a: usize, b: usize, w: &[Four], i: usize) -> [f64; 14] {
    let h = cards((0..1326).find(|&u| class_of_combo(u) == a).unwrap());
    let mut count = 0.;
    let mut z = [0.; 14];
    for u in (0..1326).filter(|&u| class_of_combo(u) == b) {
        let v = cards(u);
        if v.iter().any(|c| h.contains(c)) {
            continue;
        }
        count += 1.;
        for t in 0..1326 {
            if cards(t).iter().any(|c| h.contains(c) || v.contains(c)) {
                continue;
            }
            let k = class_of_combo(t);
            let [x, y] = rank(k);
            z[x] += w[k][i];
            z[y] += w[k][i];
            z[13] += w[k][i];
        }
    }
    z.map(|v| v / count)
}

fn update(rows: &[Entry], w: &[Four], output: &mut [[f64; 3]]) {
    let mut all = [[0.; 4]; 14];
    let mut on_card = [[[0.; 4]; 14]; 13];
    for (c, weights) in w.iter().enumerate() {
        let [x, y] = rank(c);
        let n = if x == y {
            6.
        } else if x < y {
            4.
        } else {
            12.
        };
        for j in [x, y, 13] {
            for i in 0..4 {
                let z = weights[i] * n;
                all[j][i] += z;
                on_card[x][j][i] += z * 0.25;
                on_card[y][j][i] += z * 0.25;
            }
        }
    }
    // Store half of the all-card sum on each side. Remove both incident
    // sets, adding the live pair itself back once as their intersection.
    let half: [Moments; N] = std::array::from_fn(|c| {
        let [x, y] = rank(c);
        let mut out: Moments = std::array::from_fn(|j| {
            std::array::from_fn(|i| 0.5 * all[j][i] - on_card[x][j][i] - on_card[y][j][i])
        });
        for j in [x, y, 13] {
            for i in 0..4 {
                out[j][i] += w[c][i];
            }
        }
        out
    });
    for (entry, result) in rows.iter().zip(output) {
        let mut z: Moments = std::array::from_fn(|j| {
            std::array::from_fn(|i| half[entry.a][j][i] + half[entry.b][j][i])
        });
        for (j, x) in rank(entry.a).into_iter().enumerate() {
            for (k, y) in rank(entry.b).into_iter().enumerate() {
                let suited = w[x.min(y) * 13 + x.max(y)];
                let off = w[x.max(y) * 13 + x.min(y)];
                let s = entry.same[2 * j + k];
                for i in 0..4 {
                    let add = off[i] + s * (suited[i] - off[i]);
                    z[x][i] += add;
                    z[y][i] += add;
                    z[13][i] += add;
                }
            }
        }
        for i in 0..4 {
            if z[13][i] < 1e-3 * all[13][i] {
                let clean = positive_moments(entry.a, entry.b, w, i);
                for j in 0..14 {
                    z[j][i] = clean[j];
                }
            }
        }
        let total = z[13];
        // A sparse folded range may be fully blocked by this live pair.
        // There is no conditional showdown; clear even a reused output row.
        if total.contains(&0.) {
            *result = [0.; 3];
            continue;
        }
        assert!(total.iter().all(|x| *x > 0.));
        result[0] = total.iter().product::<f64>() / 1128f64.powi(4);
        let mut sums = [[0.; 4]; 2];
        for (j, r) in z[..13].iter().enumerate() {
            for (s, g) in sums.iter_mut().zip(&entry.gain) {
                for i in 0..4 {
                    s[i] += r[i] * g[j];
                }
            }
        }
        for (k, s) in sums.iter().enumerate() {
            result[k + 1] = entry.base[k] + (0..4).map(|i| s[i] / total[i]).sum::<f64>();
        }
    }
}

fn main() -> io::Result<()> {
    let mut raw = Vec::new();
    io::stdin().read_to_end(&mut raw)?;
    assert!(raw.len().is_multiple_of(8));
    let mut data = raw
        .chunks_exact(8)
        .map(|x| f64::from_le_bytes(x.try_into().unwrap()));
    let start = Instant::now();
    let rows = prepare(&mut data);
    let setup = start.elapsed().as_secs_f64();
    let mut result = vec![[0.; 3]; rows.len()];
    let mut times = Vec::new();
    let mut out = io::BufWriter::new(io::stdout().lock());
    while data.len() > 0 {
        let w: [Four; N] = std::array::from_fn(|_| std::array::from_fn(|_| data.next().unwrap()));
        let t = Instant::now();
        update(&rows, &w, &mut result);
        times.push(t.elapsed().as_secs_f64());
        for v in result.iter().flatten() {
            out.write_all(&v.to_le_bytes())?;
        }
    }
    times.sort_by(f64::total_cmp);
    eprintln!(
        "{} {} {}",
        setup,
        times[times.len() / 2],
        std::mem::size_of_val(rows.as_slice())
    );
    out.flush()
}
