//! The seats left in the hand hold hands that share no card.
//!
//! The trunk model deals every other seat independently given only the hero's cards, so two
//! opponents may hold the same card. With `EvaluationOptions::disjoint_hands` a terminal
//! with two or more opponents left counts only the deals where no two of them share one:
//! three-way values use `Classes::k3` and a table of disjoint hands, sampled values drop
//! the other deals, and both are scaled by the share of such deals in the starting ranges.
//!
//! Two opponents are counted exactly. With three or more, sampled values are exact when all
//! of them start with every hand, and narrower starting ranges use an estimate of that share
//! made once per model (`sampled_share`). The reach of such a terminal, a diagnostic, uses
//! the product over the pairs of opponents.
use crate::trunk::classes::Classes;
use nlh::NUM_COMBOS;
use nlh::class_of_combo as class;
use rand::{Rng, SeedableRng};
use rand_chacha::ChaCha8Rng;
use rayon::prelude::*;
use rustc_hash::FxHashMap;
use std::sync::LazyLock;

fn hero(c: usize) -> [usize; 2] {
    let catalog = Classes::get();
    catalog
        .cards(catalog.representative(c))
        .map(|card| card.index())
}

/// Card-level sums of a range given by one weight per class.
pub(crate) struct Sums {
    weights: [f64; 169],
    total: f64,
    cards: [f64; 52],
}

impl Sums {
    pub(crate) fn new(weights: [f64; 169]) -> Self {
        // In class order every suit of a rank sees the very same additions.
        // Keep their order, including repeated additions rather than n * w.
        static RANKS: LazyLock<[[usize; 3]; 169]> = LazyLock::new(|| {
            std::array::from_fn(|c| {
                let [a, b] = hero(c);
                [a / 4, b / 4, Classes::get().n(c)]
            })
        });
        let mut ranks = [0.0; 13];
        let mut total = 0.0;
        for (&w, &[a, b, n]) in weights.iter().zip(&*RANKS) {
            if w == 0.0 {
                continue;
            }
            for _ in 0..n {
                total += w;
            }
            // One combo per card if suited, three if offsuit or paired.
            for _ in 0..if n == 4 { 1 } else { 3 } {
                ranks[a] += w;
                if a != b {
                    ranks[b] += w;
                }
            }
        }
        Self {
            weights,
            total,
            cards: std::array::from_fn(|i| ranks[i / 4]),
        }
    }

    /// The weight of the hands that hold none of `cards`.
    fn avoiding(&self, cards: &[usize]) -> f64 {
        let catalog = Classes::get();
        let mut weight = self.total;
        for (i, &a) in cards.iter().enumerate() {
            weight -= self.cards[a];
            // A hand of two of the cards was taken off twice.
            for &b in &cards[i + 1..] {
                weight += self.weights[catalog.hand_class(a, b)];
            }
        }
        weight
    }

    /// The weight of the hands that avoid the representative of `c`.
    pub(crate) fn left(&self, c: usize) -> f64 {
        self.avoiding(&hero(c))
    }
}

/// The weight of the pairs of a hand of `a` and a hand of `b` that share no card with each
/// other or with the representative of `c`. `both` sums the product of the two ranges.
pub(crate) fn disjoint(a: &Sums, b: &Sums, both: &Sums, c: usize) -> f64 {
    let catalog = Classes::get();
    let [x, y] = hero(c);
    // Per card, the pairs that both hold it: this counts a pair of the same hand twice.
    let mut shared = -both.left(c);
    for card in 0..52 {
        if card != x && card != y {
            let (dx, dy) = (catalog.hand_class(card, x), catalog.hand_class(card, y));
            shared += (a.cards[card] - a.weights[dx] - a.weights[dy])
                * (b.cards[card] - b.weights[dx] - b.weights[dy]);
        }
    }
    (a.left(c) * b.left(c) - shared).max(0.0)
}

/// Replace full-class ranges with `Ranges::share` for every active seat.
/// Each pair contributes to every other seat, in the scalar product order.
pub(super) fn all_shares(rows: &mut [[f64; 169]]) {
    // Card and two excluded classes for each of the 50 possible shared
    // cards. Use the same representative and card order as `disjoint`.
    static SHARED: LazyLock<[[[u8; 3]; 50]; 169]> = LazyLock::new(|| {
        let catalog = Classes::get();
        std::array::from_fn(|c| {
            let [x, y] = hero(c);
            let mut live = (0..52).filter(|&v| v != x && v != y);
            std::array::from_fn(|_| {
                let v = live.next().unwrap();
                [
                    v as u8,
                    catalog.hand_class(v, x) as u8,
                    catalog.hand_class(v, y) as u8,
                ]
            })
        })
    });
    let sums: Vec<_> = rows.iter().copied().map(Sums::new).collect();
    rows.fill([1.0; 169]);
    for (i, a) in sums.iter().enumerate() {
        for (j, b) in sums.iter().enumerate().skip(i + 1) {
            let both = Sums::new(std::array::from_fn(|d| a.weights[d] * b.weights[d]));
            // Adjacent lanes for the two seats. Pad for direct u8 indexing.
            let mut weights = [[0.0; 2]; 256];
            let mut held = [[0.0; 2]; 256];
            for (d, w) in weights[..169].iter_mut().enumerate() {
                *w = [a.weights[d], b.weights[d]];
            }
            for (v, h) in held[..52].iter_mut().enumerate() {
                *h = [a.cards[v], b.cards[v]];
            }
            let mut pair = [0.0; 169];
            for (c, cards) in SHARED.iter().enumerate() {
                let total = a.left(c) * b.left(c);
                if total > 0.0 {
                    let mut shared = -both.left(c);
                    for &[v, x, y] in cards {
                        let h = held[v as usize];
                        let p = weights[x as usize];
                        let q = weights[y as usize];
                        shared += (h[0] - p[0] - q[0]) * (h[1] - p[1] - q[1]);
                    }
                    pair[c] = (total - shared).max(0.0) / total;
                }
            }
            for (seat, row) in rows.iter_mut().enumerate() {
                if seat != i && seat != j {
                    for (v, factor) in row.iter_mut().zip(&pair) {
                        *v *= factor;
                    }
                }
            }
        }
    }
}

/// Several ranges, and the sums of every pair of them.
pub(crate) struct Ranges {
    sums: Vec<Sums>,
    /// The product of two ranges, by `i * len + j` for `i < j`.
    both: Vec<Option<Sums>>,
}

impl Ranges {
    pub(crate) fn new(weights: &[[f64; 169]]) -> Self {
        let n = weights.len();
        Self {
            sums: weights.iter().map(|w| Sums::new(*w)).collect(),
            both: (0..n * n)
                .map(|x| {
                    let (i, j) = (x / n, x % n);
                    (i < j)
                        .then(|| Sums::new(std::array::from_fn(|d| weights[i][d] * weights[j][d])))
                })
                .collect(),
        }
    }

    /// Next to the hero's class, the share of the deals of ranges `i < j` where the two
    /// hands share no card. Zero when either range has no hand left.
    fn pair(&self, i: usize, j: usize, c: usize) -> f64 {
        let all = self.sums[i].left(c) * self.sums[j].left(c);
        if all > 0.0 {
            let both = self.both[i * self.sums.len() + j].as_ref().unwrap();
            disjoint(&self.sums[i], &self.sums[j], both, c) / all
        } else {
            0.0
        }
    }

    /// Next to the hero's class, the share of the deals of all ranges but `hero`'s where no
    /// two hands share a card: exact for two ranges, the product over their pairs for more.
    pub(crate) fn share(&self, hero: usize, c: usize) -> f64 {
        let n = self.sums.len();
        let mut share = 1.0;
        for i in (0..n).filter(|&i| i != hero) {
            for j in (i + 1..n).filter(|&j| j != hero) {
                share *= self.pair(i, j, c);
            }
        }
        share
    }
}

/// Draws of `sampled_share` per hero class and set of seats.
const DRAWS: usize = 4096;

/// Next to the hero's class, the share of the model's deals of the starting ranges of
/// `others` (three or more seats, `set` as a bit mask) where no two hands share a card.
///
/// Seat after seat, the chance that its hand avoids the hands before it is counted, and a
/// hand that does is drawn: the mean of the product of these chances is the share. Only the
/// hands before the last seat vary, so the error is small.
fn sampled_share(
    weights: &[[f64; 169]],
    sums: &[Sums],
    others: &[usize],
    set: u32,
    c: usize,
) -> f64 {
    let catalog = Classes::get();
    let dead = catalog.combo_mask(catalog.representative(c));
    let totals: Vec<f64> = others.iter().map(|&j| sums[j].left(c)).collect();
    if totals.iter().any(|&total| total <= 0.0) {
        return 0.0;
    }
    // The hands of every seat but the last, by cumulative weight.
    let hands: Vec<Vec<(usize, f64)>> = others[..others.len() - 1]
        .iter()
        .map(|&j| {
            let mut end = 0.0;
            (0..NUM_COMBOS)
                .filter_map(|v| {
                    let w = weights[j][class(v)];
                    (w > 0.0 && catalog.combo_mask(v) & dead == 0).then(|| {
                        end += w;
                        (v, end)
                    })
                })
                .collect()
        })
        .collect();
    let mut hash = blake3::Hasher::new();
    hash.update(b"solvers.p2.trunk.joint.v1");
    hash.update(&set.to_le_bytes());
    hash.update(&(c as u32).to_le_bytes());
    let mut rng = ChaCha8Rng::from_seed(*hash.finalize().as_bytes());
    let mut sum = 0.0;
    let mut cards = Vec::with_capacity(2 * others.len());
    'draws: for _ in 0..DRAWS {
        cards.clear();
        cards.extend(hero(c));
        let mut taken = dead;
        let mut share = 1.0;
        for (i, &j) in others.iter().enumerate() {
            if i > 0 {
                let free = sums[j].avoiding(&cards) / totals[i];
                // Rounding of a seat without a hand left.
                if free <= 1e-12 {
                    continue 'draws;
                }
                share *= free;
            }
            let Some(hands) = hands.get(i) else { break };
            let v = loop {
                let draw = rng.gen_range(0.0..hands[hands.len() - 1].1);
                let v = hands[hands
                    .partition_point(|&(_, end)| end <= draw)
                    .min(hands.len() - 1)]
                .0;
                if catalog.combo_mask(v) & taken == 0 {
                    break v;
                }
            };
            taken |= catalog.combo_mask(v);
            cards.extend(catalog.cards(v).map(|card| card.index()));
        }
        sum += share;
    }
    sum / DRAWS as f64
}

/// The starting ranges: the share of the model's deals of two or more seats, next to the
/// hero's class, where no two hands share a card.
pub(crate) struct Roots {
    seats: usize,
    /// Per seat pair and hero class, counted.
    free: Vec<[f64; 169]>,
    /// Per set of three or more seats that do not all start with every hand, as a bit
    /// mask, and hero class: `sampled_share`.
    sampled: FxHashMap<u32, Box<[f64; 169]>>,
}

impl Roots {
    pub(crate) fn new(weights: &[[f64; 169]]) -> Self {
        let seats = weights.len();
        let ranges = Ranges::new(weights);
        let mut free = vec![[0.0; 169]; seats * seats];
        for i in 0..seats {
            for j in i + 1..seats {
                let row = std::array::from_fn(|c| ranges.pair(i, j, c));
                free[i * seats + j] = row;
                free[j * seats + i] = row;
            }
        }
        let full: Vec<bool> = weights
            .iter()
            .map(|w| w.iter().all(|&x| x == 1.0))
            .collect();
        let sets: Vec<u32> = (0..1_u32 << seats)
            .filter(|set| {
                (3..seats).contains(&(set.count_ones() as usize))
                    && (0..seats).any(|j| set >> j & 1 == 1 && !full[j])
            })
            .collect();
        let sampled = sets
            .into_par_iter()
            .map(|set| {
                let others: Vec<usize> = (0..seats).filter(|&j| set >> j & 1 == 1).collect();
                let mut row = Box::new([0.0; 169]);
                for (c, share) in row.iter_mut().enumerate() {
                    // The hero is a seat outside the set that holds the class.
                    if (0..seats).any(|p| set >> p & 1 == 0 && weights[p][c] > 0.0) {
                        *share = sampled_share(weights, &ranges.sums, &others, set, c);
                    }
                }
                (set, row)
            })
            .collect();
        Self {
            seats,
            free,
            sampled,
        }
    }

    /// Next to the hero's class, the product over the pairs of `others` of the share of
    /// their starting deals that share no card.
    pub(crate) fn share(&self, c: usize, others: &[usize]) -> f64 {
        let mut share = 1.0;
        for (i, &a) in others.iter().enumerate() {
            for &b in &others[i + 1..] {
                share *= self.free[a * self.seats + b][c];
            }
        }
        share
    }

    /// The model's deals of the starting ranges of `others` next to the hero's class, over
    /// those where no two of them share a card. Zero when there is no such deal.
    pub(crate) fn scale(&self, c: usize, others: &[usize]) -> f64 {
        let share = match others {
            [] | [_] => return 1.0,
            &[a, b] => self.free[a * self.seats + b][c],
            _ => {
                let set = others.iter().fold(0_u32, |set, &j| set | 1 << j);
                match self.sampled.get(&set) {
                    Some(row) => row[c],
                    // Every hand: seat after seat, two cards fewer are left of the fifty.
                    None => (1..others.len())
                        .map(|i| {
                            let left = (50 - 2 * i) as f64;
                            left * (left - 1.0) / 2.0 / 1225.0
                        })
                        .product(),
                }
            }
        };
        if share > 0.0 { 1.0 / share } else { 0.0 }
    }
}
