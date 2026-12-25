// Four known cards form 16,432 suit orbits. Different partitions into
// callers and jammers share a walk, but retain their own board gains.
use rayon::prelude::*;
use std::sync::Arc;

type Deck = [Four; 13];
type Weights = [Four; N];
type Matrix = Vec<[f64; 3]>;

struct Orbit {
    start: Deck,
    count: [f64; 13],
    probability: f64,
    removed: [f64; 13],
}

struct Ordered {
    orbits: Vec<Orbit>,
    offsets: Vec<usize>,
    members: Vec<(usize, f64)>,
}

struct Draw {
    off: [[f64; 13]; 13],
    delta: [[f64; 13]; 13],
    uniform: Option<f64>,
    ecc: f64,
}

impl Draw {
    fn new(w: &Weights, seat: usize) -> Self {
        let mut off = [[0.; 13]; 13];
        let mut delta = off;
        for r in 0..13 {
            for s in 0..13 {
                let o = w[r.max(s) * 13 + r.min(s)][seat];
                off[r][s] = o;
                // Same card cannot be drawn twice, even from a fractional deck.
                delta[r][s] = if r == s {
                    -o
                } else {
                    w[r.min(s) * 13 + r.max(s)][seat] - o
                };
            }
        }
        let uniform = w
            .iter()
            .all(|v| v[seat] == w[0][seat])
            .then_some(w[0][seat]);
        let (mut sum, mut sq) = (0., 0.);
        for (c, row) in w.iter().enumerate() {
            let n = Classes::get().n(c) as f64;
            sum += n * row[seat];
            sq += n * row[seat] * row[seat];
        }
        Self {
            off,
            delta,
            uniform,
            ecc: if sq > 0. { sum * sum / sq } else { 0. },
        }
    }

    #[inline]
    fn advance(&self, deck: &mut Deck, counts: &mut [f64; 13], size: f64) -> f64 {
        let mut hits = [[0.; 4]; 13];
        let mut sum = 0.;
        let mut square = 0.;
        if let Some(weight) = self.uniform {
            if weight == 0. {
                return 0.;
            }
            for (x, h) in deck.iter().zip(&mut hits) {
                for j in 0..4 {
                    h[j] = x[j] * (size - x[j]);
                    sum += h[j];
                }
            }
        } else {
            // Incidence of a card is an offsuit rank sum plus four
            // same-suit adjustments, not a scan over 1326 combos.
            for r in 0..13 {
                let mut common = 0.;
                let mut same = [0.; 4];
                for s in 0..13 {
                    common += self.off[r][s] * counts[s];
                    let d = self.delta[r][s];
                    for j in 0..4 {
                        same[j] += d * deck[s][j];
                    }
                }
                for j in 0..4 {
                    let x = deck[r][j];
                    square += x * x;
                    hits[r][j] = x * (common + same[j]);
                    sum += hits[r][j];
                }
            }
        }
        if sum == 0. {
            return 0.;
        }
        let f = 2. / sum;
        for r in 0..13 {
            counts[r] = 0.;
            for j in 0..4 {
                deck[r][j] = (deck[r][j] - f * hits[r][j]).max(0.);
                counts[r] += deck[r][j];
            }
        }
        self.uniform.unwrap_or(sum / (size * size - square))
    }
}

impl Ordered {
    fn new(rows: &[Entry]) -> Self {
        let cat = Classes::get();
        let mut orbits = Vec::new();
        let mut index = rustc_hash::FxHashMap::default();
        let mut offsets = Vec::with_capacity(rows.len() + 1);
        let mut members = Vec::new();
        for row in rows {
            let h = cat.cards(cat.representative(row.a));
            let begin = members.len();
            offsets.push(begin);
            let weight = 1. / f64::from(cat.k(row.a, row.b));
            for &i in cat.combos(row.b) {
                let v = cat.cards(i);
                if v.iter().any(|x| h.contains(x)) {
                    continue;
                }
                let mut masks = [0u16; 4];
                for c in h.into_iter().chain(v) {
                    masks[c.suit() as usize] |= 1 << (12 - c.rank() as usize);
                }
                masks.sort_unstable();
                let slot = *index.entry(masks).or_insert_with(|| {
                    let start: Deck =
                        std::array::from_fn(|r| masks.map(|m| f64::from(m & (1 << r) == 0)));
                    orbits.push(Orbit {
                        start,
                        count: start.map(|r| r.iter().sum()),
                        probability: 0.,
                        removed: [0.; 13],
                    });
                    orbits.len() - 1
                });
                if let Some((_, p)) = members[begin..].iter_mut().find(|(id, _)| *id == slot) {
                    *p += weight;
                } else {
                    members.push((slot, weight));
                }
            }
        }
        offsets.push(members.len());
        assert_eq!(orbits.len(), 16432);
        Self {
            orbits,
            offsets,
            members,
        }
    }

    fn update(&mut self, rows: &[Entry], w: &Weights, n: usize, out: &mut Matrix) {
        let mut draws: Vec<_> = (0..n).map(|j| Draw::new(w, j)).collect();
        draws.sort_by(|a, b| a.ecc.total_cmp(&b.ecc));
        if draws.iter().all(|d| d.uniform.is_some()) {
            let prob = draws.iter().map(|d| d.uniform.unwrap()).product();
            for (r, x) in rows.iter().zip(out) {
                *x = [prob, r.base[0], r.base[1]];
            }
            return;
        }
        self.orbits.par_iter_mut().with_min_len(192).for_each(|o| {
            let mut deck = o.start;
            let mut counts = o.count;
            let mut prob = 1.;
            for (j, draw) in draws.iter().enumerate() {
                prob *= draw.advance(&mut deck, &mut counts, (48 - 2 * j) as f64);
                if prob == 0. {
                    break;
                }
            }
            o.probability = prob;
            for r in 0..13 {
                o.removed[r] = prob * (o.count[r] - counts[r]);
            }
        });
        // Each rank gain has zero sum, so using removed rather than
        // remaining cards needs only the 46/(48-2*n) scaling of Rank.
        let scale = 46. / (48 - 2 * n) as f64;
        out.par_iter_mut()
            .enumerate()
            .with_min_len(192)
            .for_each(|(i, x)| {
                let mut sum = 0.;
                let mut dead = [0.; 13];
                for &(id, f) in &self.members[self.offsets[i]..self.offsets[i + 1]] {
                    let o = &self.orbits[id];
                    sum += o.probability * f;
                    for r in 0..13 {
                        dead[r] += f * o.removed[r];
                    }
                }
                *x = [sum, 0., 0.];
                if sum > 0. {
                    for k in 0..2 {
                        let shift: f64 =
                            dead.iter().zip(&rows[i].gain[k]).map(|(n, g)| n * g).sum();
                        x[k + 1] = rows[i].base[k] + (scale / sum) * shift;
                    }
                }
            });
    }
}

struct SavedMatrix {
    inputs: Box<Weights>,
    matrix: Arc<Matrix>,
}

struct Walks {
    kernel: Ordered,
    saved: Vec<SavedMatrix>,
    used: usize,
    step: usize,
    stride: usize,
    share: bool,
    counts: [usize; 3],
}

impl Walks {
    fn begin(&mut self) {
        self.step += 1;
        self.used = 0;
    }

    fn apply(&mut self, rows: &[Entry], site: &mut Site, w: &Weights, n: usize) {
        // Never reuse a positive matrix for an empty line or vice versa.
        let support = (0..n).all(|j| w.iter().any(|x| x[j] > 0.));
        if !self.share {
            site.matrix.resize(rows.len(), [0.; 3]);
            self.kernel.update(rows, w, n, &mut site.matrix);
            self.counts[0] += 1;
            return;
        }
        if self.step > 4 && !(self.step - 1).is_multiple_of(self.stride) && site.support == support
        {
            self.counts[2] += 1;
            return;
        }
        site.support = support;
        if let Some(s) = self.saved[..self.used]
            .iter()
            .find(|s| s.inputs.as_ref() == w)
        {
            site.shared = Some(Arc::clone(&s.matrix));
            self.counts[1] += 1;
            return;
        }
        if self.used == self.saved.len() {
            self.saved.push(SavedMatrix {
                inputs: Box::new(*w),
                matrix: Arc::new(Vec::new()),
            });
        }
        let target = &mut self.saved[self.used];
        self.used += 1;
        *target.inputs = *w;
        if Arc::get_mut(&mut target.matrix).is_none() {
            target.matrix = Arc::new(Vec::new());
        }
        let result = Arc::get_mut(&mut target.matrix).unwrap();
        result.resize(rows.len(), [0.; 3]);
        self.kernel.update(rows, w, n, result);
        site.shared = Some(Arc::clone(&target.matrix));
        self.counts[0] += 1;
    }
}
