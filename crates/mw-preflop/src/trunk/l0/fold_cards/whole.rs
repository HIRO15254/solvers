//! Cash with whole starting ranges. For a group of hero classes the same
//! actions visit the same combos; the deck probabilities differ by class.
//! The innermost loop is over independent hands, never a horizontal sum.
use rayon::prelude::*;

use super::{COMBOS, Classes, FoldRows, Reach, Tree};

pub(super) struct Batch<'a> {
    pub tree: &'a Tree,
    pub reach: &'a [Reach],
    pub classes: &'a [u8; COMBOS],
    pub order: &'a [usize],
    pub edge: &'a [usize],
    pub edges: usize,
}

type Deck<const N: usize> = [[f64; N]; 52];

impl Batch<'_> {
    pub(super) fn run<const N: usize>(&self, rows: &mut [FoldRows]) {
        let catalog = Classes::get();
        rows.par_chunks_mut(N).enumerate().for_each(|(chunk, out)| {
            let first = chunk * N;
            let mut deck = [[1.0; N]; 52];
            for (i, entry) in out.iter_mut().enumerate() {
                for card in catalog.cards(catalog.representative(first + i)) {
                    deck[card.index()][i] = 0.0;
                }
                entry.0.resize(self.edges, [0.0; 4]);
            }
            let counts = std::array::from_fn(|d| {
                std::array::from_fn(|i| f64::from(catalog.k(first + i, d)))
            });
            let mut walk = Walk {
                batch: self,
                counts,
                out,
                draws: Vec::new(),
            };
            walk.visit(0, &deck, [[1.0; 3]; N], 0, &[]);
        });
    }
}

struct Draw<const N: usize> {
    seat: usize,
    deck: Deck<N>,
    others: [f64; N],
}

struct Walk<'a, const N: usize> {
    batch: &'a Batch<'a>,
    counts: [[f64; N]; 169],
    out: &'a mut [FoldRows],
    draws: Vec<Draw<N>>,
}

// Keep high-card order and low-card order identical to the count-and-remove
// walk. Only the independent hero lanes are free to run simultaneously.
// Four pairs at a time keeps this sum fast without the per-card updates.
#[inline(never)]
fn last_draw<const N: usize>(
    deck: &Deck<N>,
    classes: &[u8; COMBOS],
    line: &[f64],
) -> ([f64; N], [f64; N]) {
    let mut total = [0.; N];
    let mut taken = [0.; N];
    let mut cur = 0;
    for hi in 1..52 {
        let high = deck[hi];
        let mut lo = 0;
        while lo + 4 <= hi {
            for offset in 0..4 {
                let weight = line[usize::from(classes[cur])];
                cur += 1;
                for i in 0..N {
                    let free = high[i] * deck[lo + offset][i];
                    total[i] += free;
                    taken[i] += free * weight;
                }
            }
            lo += 4;
        }
        for low in &deck[lo..hi] {
            let weight = line[usize::from(classes[cur])];
            cur += 1;
            for i in 0..N {
                let free = high[i] * low[i];
                total[i] += free;
                taken[i] += free * weight;
            }
        }
    }
    (total, taken)
}

impl<const N: usize> Walk<'_, N> {
    // When there is no further draw from this deck, retain the exact scalar
    // sums but do not count or remove the individual cards.
    fn step<const ADVANCE: bool>(
        &self,
        deck: &mut Deck<N>,
        node: usize,
        seat: usize,
    ) -> [[f64; 3]; N] {
        let line = &self.batch.reach[node].pi[seat * 169..(seat + 1) * 169];
        let mut mass = [0.0; N];
        for (&weight, counts) in line.iter().zip(&self.counts) {
            for i in 0..N {
                mass[i] += counts[i] * weight;
            }
        }
        if mass.iter().all(|&x| x == 0.0) {
            return [[0.0; 3]; N];
        }
        let mut used = [[0.0; N]; 52];
        let (total, taken) = if ADVANCE {
            let mut total = [0.0; N];
            let mut taken = [0.0; N];
            let mut cursor = 0;
            for hi in 1..52 {
                let mut row = [0.0; N];
                let high = deck[hi];
                for lo in 0..hi {
                    let weight = line[usize::from(self.batch.classes[cursor])];
                    cursor += 1;
                    for i in 0..N {
                        let free = high[i] * deck[lo][i];
                        total[i] += free;
                        let x = free * weight;
                        taken[i] += x;
                        row[i] += x;
                        used[lo][i] += x;
                    }
                }
                used[hi] = row;
            }
            (total, taken)
        } else {
            last_draw(deck, self.batch.classes, line)
        };
        std::array::from_fn(|i| {
            if mass[i] == 0.0 {
                return [0.0; 3];
            }
            if taken[i] == 0.0 {
                return [0.0, 0.0, total[i]];
            }
            if ADVANCE {
                for (card, row) in deck.iter_mut().zip(&used) {
                    card[i] = (card[i] - row[i] / taken[i]).max(0.0);
                }
            }
            let chance = taken[i] / total[i];
            // Every lane removes a hero hand, leaving 50 choose 2 pairs.
            [chance, chance / (mass[i] / 1225.0), total[i]]
        })
    }

    fn visit(
        &mut self,
        node: usize,
        deck: &Deck<N>,
        state: [[f64; 3]; N],
        acted: u32,
        prior: &[usize],
    ) {
        let tree = self.batch.tree;
        let Some(actor) = tree.nodes[node].actor else {
            return;
        };
        // Only the current actor's reach can differ at a non-fold child.
        // Keep indices into a stack shared by all paths in this hero batch.
        let base = self.draws.len();
        let mut prefix = [0; nlh::MAX_SEATS];
        let mut len = 0;
        for &child in &tree.nodes[node].children {
            let index = self.batch.edge[child];
            if index == usize::MAX {
                self.visit(child, deck, state, acted | 1 << actor, &prefix[..len]);
                continue;
            }
            // For the folding seat itself, only seats still in the hand
            // that have already acted can affect its reach in cash.
            let mut others = state.map(|s| s[1]);
            let mut left = *deck;
            let mut remaining = acted & !(1 << actor);
            // A seat mismatch changes every later draw, even if the
            // subsequent seats happen to match again.
            for (&seat, &slot) in self
                .batch
                .order
                .iter()
                .filter(|&&s| (acted & !(1 << actor)) & (1 << s) != 0)
                .zip(prior)
            {
                let draw = &self.draws[slot];
                if draw.seat != seat {
                    break;
                }
                prefix[len] = slot;
                len += 1;
                remaining &= !(1 << seat);
            }
            if len > 0 {
                let draw = &self.draws[prefix[len - 1]];
                others = draw.others;
                left = draw.deck;
            }
            for &seat in self.batch.order {
                if remaining & (1 << seat) == 0 {
                    continue;
                }
                if others.iter().all(|&x| x == 0.0) {
                    break;
                }
                remaining &= !(1 << seat);
                let step = if remaining == 0 {
                    self.step::<false>(&mut left, child, seat)
                } else {
                    self.step::<true>(&mut left, child, seat)
                };
                for i in 0..N {
                    if others[i] > 0.0 {
                        others[i] *= step[i][1];
                    }
                }
                if remaining != 0 {
                    prefix[len] = self.draws.len();
                    self.draws.push(Draw {
                        seat,
                        deck: left,
                        others,
                    });
                    len += 1;
                }
            }
            let mut left = *deck;
            let step = if tree.nodes[child].actor.is_some() {
                self.step::<true>(&mut left, child, actor)
            } else {
                self.step::<false>(&mut left, child, actor)
            };
            let mut next = [[0.0; 3]; N];
            for i in 0..N {
                if state[i][0] == 0.0 {
                    continue;
                }
                next[i] = std::array::from_fn(|j| state[i][j] * step[i][j]);
                self.out[i].0[index] = [next[i][0], next[i][1], others[i], next[i][2]];
            }
            if next.iter().any(|v| v[0] > 0.0) {
                self.visit(child, &left, next, acted & !(1 << actor), &[]);
            }
        }
        self.draws.truncate(base);
    }
}
