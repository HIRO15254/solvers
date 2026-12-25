//! Ordered folded-card likelihoods for full-range cash games. Known cards are
//! removed *before* fitting the folds. Deal the most concentrated line first;
//! after each draw subtract its conditional card marginals from a fractional
//! deck. This is exact for one folder, not enumeration of multiple folders.
use super::joint::{Sums, disjoint};
use super::{Model, Reach, Tree};
use crate::trunk::classes::Classes;
use rustc_hash::FxHashMap;
use std::sync::{Arc, LazyLock, OnceLock};

const N: usize = 169;
const PAIRS: usize = N * (N + 1) / 2;
const HANDS: f64 = 1225.; // C(50, 2), the trunk's per-opponent mass unit

type Deck = [[f64; 4]; 13];

struct Draw {
    line: usize,
    weights: [f64; N],
    incidence: [f64; 13],
    off: [[f64; 13]; 13],
    delta: [[f64; 13]; 13],
    total: f64,
    effective: f64,
    max: f64,
}

impl Draw {
    fn new(line: usize, weights: [f64; N]) -> Self {
        let mut incidence = [0.; 13];
        let mut total = 0.;
        let mut squares = 0.;
        let mut max = 0.0_f64;
        for (c, &w) in weights.iter().enumerate() {
            let mass = Classes::get().n(c) as f64 * w;
            total += mass;
            squares += mass * w;
            max = max.max(w);
            incidence[12 - c / 13] += mass * 0.25;
            incidence[12 - c % 13] += mass * 0.25;
        }
        let mut off = [[0.; 13]; 13];
        let mut delta = off;
        for r in 0..13 {
            for s in 0..13 {
                let high = 12 - r.max(s);
                let low = 12 - r.min(s);
                off[r][s] = weights[low * 13 + high];
                delta[r][s] = if r == s {
                    -off[r][s]
                } else {
                    weights[high * 13 + low] - off[r][s]
                };
            }
        }
        Self {
            line,
            weights,
            incidence,
            off,
            delta,
            total,
            effective: total * total / squares,
            max,
        }
    }

    // With a single draw no posterior deck is needed. Subtract incident
    // edges once, adding back pairs where both cards were excluded.
    fn single(&self, mut dead: u64) -> f64 {
        let known = dead;
        let mut left = self.total;
        while dead != 0 {
            let i = dead.trailing_zeros() as usize;
            dead &= dead - 1;
            left -= self.incidence[i / 4];
            let mut rest = dead;
            while rest != 0 {
                let j = rest.trailing_zeros() as usize;
                rest &= rest - 1;
                left += self.weights[Classes::get().hand_class(i, j)];
            }
        }
        if left < self.total * 1e-9 {
            left = 0.;
            for (c, &w) in self.weights.iter().enumerate().filter(|&(_, w)| *w != 0.) {
                for &h in Classes::get().combos(c) {
                    if Classes::get().combo_mask(h) & known == 0 {
                        left += w;
                    }
                }
            }
        }
        let n = (52 - known.count_ones()) as f64;
        2. * left / (n * (n - 1.))
    }

    fn advance(&self, deck: &mut Deck, counts: &mut [f64; 13], size: f64) -> f64 {
        let mut hits = [[0.; 4]; 13];
        let mut sum = 0.;
        let mut square = 0.;
        for r in 0..13 {
            let mut same = [0.; 4];
            let mut common = 0.;
            for s in 0..13 {
                common += self.off[r][s] * counts[s];
                for (x, &p) in same.iter_mut().zip(&deck[s]) {
                    *x += self.delta[r][s] * p;
                }
            }
            for j in 0..4 {
                let x = deck[r][j];
                square += x * x;
                hits[r][j] = x * (common + same[j]).max(0.);
                sum += hits[r][j];
            }
        }
        if sum == 0. {
            return 0.;
        }
        // Exclude drawing a card twice even when its remaining mass is fractional.
        let probability = sum / (size * size - square);
        for r in 0..13 {
            counts[r] = 0.;
            for j in 0..4 {
                deck[r][j] = (deck[r][j] - 2. * hits[r][j] / sum).max(0.);
                counts[r] += deck[r][j];
            }
        }
        probability
    }
}

pub(crate) struct Ordered {
    draws: Vec<Draw>,
    constant: f64,
    prior: f64,
    // One packed upper triangle, shared between all terminals with these folds.
    hu: OnceLock<Vec<[f64; 3]>>,
}

impl Ordered {
    pub(crate) fn new(lines: &[[f64; N]]) -> Self {
        let mut draws = Vec::new();
        let mut constant = 1.;
        for (i, line) in lines.iter().enumerate() {
            if line.iter().all(|&x| x == line[0]) {
                constant *= line[0];
            } else {
                draws.push(Draw::new(i, *line));
            }
        }
        draws.sort_by(|a, b| a.effective.total_cmp(&b.effective));
        let mut this = Self {
            draws,
            constant,
            prior: 0.,
            hu: OnceLock::new(),
        };
        this.prior = this.probability(0);
        this
    }

    pub(crate) fn is_uniform(&self) -> bool {
        self.draws.is_empty() || self.constant == 0.
    }

    pub(crate) fn probability(&self, dead: u64) -> f64 {
        if self.is_uniform() {
            return self.constant;
        }
        if let [d] = &self.draws[..] {
            return self.constant * d.single(dead);
        }
        self.walk(dead).0
    }

    // The weighted numerator can only shrink. The denominator is at least
    // C(size,2), since every fractional card probability is <= 1.
    pub(crate) fn upper_bound(&self, known: usize) -> f64 {
        self.draws
            .iter()
            .enumerate()
            .fold(self.constant, |p, (i, d)| {
                let n = (52 - known - 2 * i) as f64;
                p * d.max.min(2. * d.total / (n * (n - 1.)))
            })
    }

    fn walk(&self, dead: u64) -> (f64, [f64; 13]) {
        let mut deck: Deck = std::array::from_fn(|r| {
            std::array::from_fn(|s| f64::from(dead & (1 << (4 * r + s)) == 0))
        });
        let mut counts = deck.map(|x| x.iter().sum());
        let initial = counts;
        let mut p = self.constant;
        let mut size = (52 - dead.count_ones()) as f64;
        for d in &self.draws {
            p *= d.advance(&mut deck, &mut counts, size);
            if p == 0. {
                return (0., [0.; 13]);
            }
            // Clamping a concentrated posterior can leave more fractional
            // mass than size - 2. Normalize the next draw on the actual deck.
            size = counts.iter().sum();
        }
        (p, std::array::from_fn(|r| p * (initial[r] - counts[r])))
    }

    fn pairs(&self, source: &[Pair]) -> &[[f64; 3]] {
        self.hu.get_or_init(|| {
            // One walk for each suit orbit of the four known cards; distinct
            // partitions into two hands still have distinct T2/rank gains.
            let orbits: Vec<_> = ORBITS.masks.iter().map(|&m| self.walk(m)).collect();
            let mut result = Vec::with_capacity(PAIRS);
            // A five-card board sampled without replacement from the 48
            // unseen cards has finite-population correction (48-5)/(48-1).
            let tilt = -(48. * 47.) / (43. * (48 - 2 * self.draws.len()) as f64);
            for (i, pair) in source.iter().enumerate() {
                let mut mass = 0.;
                let mut removed = [0.; 13];
                for &id in &ORBITS.members[ORBITS.offsets[i]..ORBITS.offsets[i + 1]] {
                    let (p, dead) = &orbits[id as usize];
                    mass += p;
                    for (v, &x) in removed.iter_mut().zip(dead) {
                        *v += x;
                    }
                }
                let mass = mass / pair.count;
                let mut outcome = pair.base.map(|x| x * mass);
                for (gain, weight) in pair.gains.iter().zip(removed) {
                    for (v, &g) in outcome.iter_mut().zip(gain) {
                        *v += g * tilt * weight / pair.count;
                    }
                }
                // The first-order rank model can leave the simplex on very
                // narrow lines. Project only the conditional outcomes, never
                // increase a hand pair's reach to compensate.
                if mass > 0. {
                    outcome = outcome.map(|p| p.max(0.));
                    let norm = mass / outcome.iter().sum::<f64>();
                    outcome = outcome.map(|x| x * norm);
                }
                result.push(outcome);
            }
            result
        })
    }
}

struct Orbits {
    masks: Vec<u64>,
    offsets: Vec<usize>,
    members: Vec<u16>,
}

static ORBITS: LazyLock<Orbits> = LazyLock::new(|| {
    let cat = Classes::get();
    let mut masks = Vec::new();
    let mut index = FxHashMap::default();
    let mut members = Vec::new();
    let mut offsets = Vec::with_capacity(PAIRS + 1);
    for c in 0..N {
        let h = cat.combo_mask(cat.representative(c));
        for d in c..N {
            offsets.push(members.len());
            for &v in cat.combos(d) {
                let k = cat.combo_mask(v);
                if k & h != 0 {
                    continue;
                }
                let mut suits =
                    std::array::from_fn::<_, 4, _>(|s| ((h | k) >> s) & 0x0001_1111_1111_1111);
                suits.sort_unstable();
                let id = index.entry(suits).or_insert_with(|| {
                    let id = u16::try_from(masks.len()).unwrap();
                    masks.push(h | k);
                    id
                });
                members.push(*id);
            }
        }
    }
    offsets.push(members.len());
    debug_assert_eq!(masks.len(), 16432);
    Orbits {
        masks,
        offsets,
        members,
    }
});

pub(super) struct Pair {
    count: f64,
    base: [f64; 3],
    gains: [[f64; 3]; 13],
}

pub(super) fn tables(tables: &dyn super::Tables) -> anyhow::Result<Vec<Pair>> {
    let cat = Classes::get();
    let mut rows = Vec::with_capacity(PAIRS);
    for c in 0..N {
        for d in c..N {
            let count = f64::from(cat.k(c, d));
            let base = tables.t2(c, d)?.map(|x| x / count);
            let ranks = tables
                .board_ranks(c, d)?
                .ok_or_else(|| anyhow::anyhow!("ordered requires board-rank counts"))?;
            let mut left = [4.; 13];
            for k in [c, d] {
                left[12 - k / 13] -= 1.;
                left[12 - k % 13] -= 1.;
            }
            let gains = std::array::from_fn(|r| {
                if left[r] == 0. {
                    [0.; 3]
                } else {
                    ranks[r].map(|x| x / (count * left[r]))
                }
            });
            rows.push(Pair { count, base, gains });
        }
    }
    Ok(rows)
}

fn row(pairs: &[[f64; 3]], c: usize, d: usize) -> [f64; 3] {
    let a = c.min(d);
    let mut v = pairs[a * (2 * N - a + 1) / 2 + c.abs_diff(d)];
    if d < c {
        v.reverse();
    }
    v
}

pub(super) fn heads_up(
    model: &Model<'_>,
    reach: &Reach,
    other: usize,
    pay: &[f64],
    output: &mut [f64; N],
) {
    let pairs = reach.ordered().unwrap().pairs(&model.ordered_pairs);
    let cat = Classes::get();
    let factor = HANDS.powi(model.weights.len() as i32 - 2);
    for (c, value) in output.iter_mut().enumerate() {
        let mut sum = 0.;
        for d in 0..N {
            let w = reach.pi(other, d);
            if w == 0. {
                continue;
            }
            let [win, tie, lose] = row(pairs, c, d);
            sum += w * f64::from(cat.k(c, d)) * (win * pay[0] + tie * pay[1] + lose * pay[2]);
        }
        *value = sum * factor;
    }
}

pub(super) struct Context {
    background: Arc<Ordered>,
    last_folder: Option<usize>,
}

// A fold ending the hand and the corresponding call must use the same
// background. Treat the last folder as a live hand for this integration,
// multiplying its line only when evaluating the winner (not the folder).
pub(super) fn contexts(tree: &Tree, reach: &[Reach]) -> Vec<Option<Context>> {
    let mut cache = FxHashMap::default();
    let mut edges = Vec::new();
    tree.nodes
        .iter()
        .enumerate()
        .map(|(z, node)| {
            let terminal = node.terminal.as_ref()?;
            edges.clear();
            let mut child = z;
            while let Some((parent, a)) = tree.nodes[child].parent {
                if tree.nodes[parent].labels[a] == "fold" {
                    edges.push((child, tree.nodes[parent].actor.unwrap()));
                }
                child = parent;
            }
            edges.reverse();
            let last_folder = if terminal.active.len() == 1 {
                edges.pop().map(|e| e.1)
            } else {
                None
            };
            if edges.is_empty() {
                return None;
            }
            let background = cache.entry(edges.clone()).or_insert_with(|| {
                // Alternating updates change only one seat. Keep the whole
                // four-card contraction if none of its fold lines changed.
                if let Some(previous) = reach[z].cards.as_ref().and_then(|f| f.ordered.as_ref())
                    && previous.draws.len() == edges.len()
                    && previous.draws.iter().all(|d| {
                        let seat = edges[d.line].1;
                        d.weights
                            .iter()
                            .enumerate()
                            .all(|(c, &w)| reach[z].pi(seat, c) == w)
                    })
                {
                    return Arc::clone(previous);
                }
                let lines: Vec<_> = edges
                    .iter()
                    .map(|&(_, s)| std::array::from_fn(|c| reach[z].pi(s, c)))
                    .collect();
                Arc::new(Ordered::new(&lines))
            });
            // Constant folds reveal nothing. In particular the exact disjoint T3
            // and regular postflop fast paths need no change of measure.
            if background.is_uniform() {
                return None;
            }
            Some(Context {
                background: Arc::clone(background),
                last_folder,
            })
        })
        .collect()
}

pub(super) fn factors(
    model: &Model<'_>,
    reach: &Reach,
    t: &super::Terminal,
    ctx: &Context,
) -> Box<super::fold_cards::FoldCards> {
    let cat = Classes::get();
    let seats = model.weights.len();
    let background = &ctx.background;
    let hero_mask = |c| cat.combo_mask(cat.representative(c));
    let scale = HANDS.powi((seats - t.active.len()) as i32);
    let mut cards = Box::new(super::fold_cards::FoldCards {
        ordered: Some(Arc::clone(background)),
        folded: [0.; N],
        range: [0.; N],
        fit: Vec::new(),
        others: vec![[0.; N]; seats],
        board: [0.; 13],
    });
    // Single-hand fit for mapping relative buckets. Deal weights instead
    // use the joint posterior and raw lines, never multiply both fits.
    for c in 0..N {
        let prob = background.probability(hero_mask(c));
        cards.range[c] = if background.prior > 0. {
            prob / background.prior
        } else {
            0.
        };
        cards.folded[c] = scale * prob;
    }
    let pair = match *t.active.as_slice() {
        [a, b] => Some([a, b]),
        [a] => ctx.last_folder.map(|b| [a, b]),
        _ => None,
    };
    if let Some(live) = pair {
        let pairs = background.pairs(&model.ordered_pairs);
        let factor = HANDS.powi(seats as i32 - 2);
        for (p, q) in [(live[0], live[1]), (live[1], live[0])] {
            for (c, other) in cards.others[p].iter_mut().enumerate() {
                let mut mass = 0.;
                for d in 0..N {
                    let weight = reach.pi(q, d);
                    if weight != 0. {
                        mass +=
                            weight * f64::from(cat.k(c, d)) * row(pairs, c, d).iter().sum::<f64>();
                    }
                }
                *other = factor * mass;
            }
        }
        if ctx.last_folder.is_some() {
            cards.folded = cards.others[live[0]];
        }
    }
    // For each remaining hero, integrate every other line, including
    // active opponents, on the same deck. Never condition on hero's pi.
    let mut lines = Vec::with_capacity(seats - 1);
    for (p, other) in cards.others.iter_mut().enumerate().take(seats) {
        if pair.is_some_and(|two| two.contains(&p)) {
            continue;
        }
        lines.clear();
        for q in 0..seats {
            if q != p {
                lines.push(std::array::from_fn(|c| reach.pi(q, c)));
            }
        }
        if let [a, b] = lines.as_slice() {
            // The two remaining lines can be integrated exactly, including
            // the case where the hero folded before either opponent acted.
            let both = Sums::new(std::array::from_fn(|c| a[c] * b[c]));
            let (a, b) = (Sums::new(*a), Sums::new(*b));
            *other = std::array::from_fn(|c| disjoint(&a, &b, &both, c) * HANDS / 1128.);
        } else {
            let others = Ordered::new(&lines);
            let factor = HANDS.powi(seats as i32 - 1);
            *other = std::array::from_fn(|c| others.probability(hero_mask(c)) * factor);
        }
    }
    cards
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ordered_likelihood_matches_independent_card_enumeration() {
        let cat = Classes::get();
        let weights: [f64; 169] = std::array::from_fn(|c| ((c * 37 + 6) % 103) as f64 / 103.);
        let folds = Ordered::new(&[weights, [0.125; 169]]);
        for dead in [
            0,
            0x8000_0000_0001,
            0x000c_02a2_9001_0180,
            0x000f_0000_0000_0000,
        ] {
            let mut total = 0.;
            let mut count = 0.;
            for h in 0..1326 {
                if cat.combo_mask(h) & dead == 0 {
                    total += weights[nlh::class_of_combo(h)];
                    count += 1.;
                }
            }
            let target = 0.125 * total / count;
            let p = folds.probability(dead);
            assert!((p - target).abs() < 1e-13);
            assert!((folds.walk(dead).0 - target).abs() < 1e-13);
            assert!(p <= folds.upper_bound(dead.count_ones() as usize) + 1e-14);
        }
    }

    #[test]
    fn ordered_showdown_removes_blocked_pairs_and_tilts_board_once() {
        let mut aa = [0.; N];
        aa[0] = 1.;
        let likelihood = Ordered::new(&[aa]);
        let mut rows = Vec::with_capacity(PAIRS);
        for c in 0..N {
            for d in c..N {
                let mut gains = [[0.; 3]; 13];
                gains[12] = [0.01, 0., -0.01];
                gains[9] = [-0.01, 0., 0.01];
                rows.push(Pair {
                    count: f64::from(Classes::get().k(c, d)),
                    base: [0.55, 0.1, 0.35],
                    gains,
                });
            }
        }
        let p = likelihood.pairs(&rows);
        assert_eq!(row(p, 0, 0), [0.; 3]);
        let [win, tie, loss] = row(p, 14, 28); // KK vs QQ: all six AA combos available
        let mass = 6. / 1128.;
        assert!((win / mass - (0.55 - 2. * 0.01 * 48. * 47. / (46. * 43.))).abs() < 1e-12);
        assert!((tie / mass - 0.1).abs() < 1e-12);
        assert!((win + tie + loss - mass).abs() < 1e-14);
        assert_eq!(row(p, 28, 14), [loss, tie, win]);
    }

    #[test]
    fn ordered_informative_first_blocks_forced_pair_before_broad_range() {
        let mut aces = [0.; 169];
        aces[0] = 1.;
        let broad = std::array::from_fn(|c| if c % 13 == 0 || c < 13 { 0.1 } else { 0.6 });
        let (a, b) = (Ordered::new(&[aces, broad]), Ordered::new(&[broad, aces]));
        let dead = Classes::get().combo_mask(Classes::get().representative(0));
        // Two known aces mean the only possible AA draws both other
        // aces; every subsequent hand then has weight 0.6.
        for folds in [a, b] {
            assert!((folds.probability(dead) - 0.6 / 1225.).abs() < 1e-14);
            assert_eq!(folds.probability(15u64 << 48), 0.);
        }
    }
}
