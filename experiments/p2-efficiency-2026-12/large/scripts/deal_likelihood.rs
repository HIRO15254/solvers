use rand::distributions::{Distribution, Uniform};
use std::sync::LazyLock;

const CARDS: usize = 52;
const COMBOS: usize = CARDS * (CARDS - 1) / 2;
const INV_HANDS: [f64; CARDS + 1] = {
    let mut inverse = [0.0; CARDS + 1];
    let mut n = 2;
    while n <= CARDS {
        inverse[n] = 2.0 / (n * (n - 1)) as f64;
        n += 1;
    }
    inverse
};

static COMBO_CARDS: LazyLock<[[u8; 3]; COMBOS]> = LazyLock::new(|| {
    std::array::from_fn(|h| {
        let (a, b) = nlh::combo_cards(h);
        [a.index() as u8, b.index() as u8, nlh::class_of_combo(h) as u8]
    })
});

pub(super) struct Folds {
    constant: f64,
    rows: Vec<Row>,
}

impl Folds {
    pub(super) fn new(rows: &[[f64; 169]]) -> Self {
        if rows.iter().any(|row| row.iter().all(|&p| p == 0.0)) {
            return Self { constant: 0.0, rows: Vec::new() };
        }
        let mut folds = Self { constant: 1.0, rows: Vec::new() };
        for row in rows {
            // Unobserved uniform hands can be dealt after all informative hands.
            if row.iter().all(|&p| p == row[0]) {
                folds.constant *= row[0];
            } else {
                folds.rows.push(Row::new(row, &COMBO_CARDS));
            }
        }
        // Sample concentrated rows before broader ones consume their support.
        folds.rows.sort_unstable_by(|a, b| a.effective_support.total_cmp(&b.effective_support));
        if let Some((_, sampled)) = folds.rows.split_last_mut() {
            for row in sampled {
                row.alias = Some(Alias::new(&row.support, row.total));
            }
        }
        folds
    }

    /// Estimate the mean product for a uniform deal of disjoint hands.
    /// Drawing from p(h)/mass instead of 1/C(n,2) replaces each sampled p(h)
    /// with mass/C(n,2). For the final hand this factor is its exact mean.
    pub(super) fn weight(&self, mut used: u64, rng: &mut impl rand::Rng) -> f64 {
        let mut weight = self.constant;
        let mut remaining = CARDS - used.count_ones() as usize;
        for row in &self.rows {
            let mass = row.available_mass(used);
            if mass == 0.0 {
                return 0.0;
            }
            weight *= mass * INV_HANDS[remaining];
            if let Some(alias) = &row.alias {
                used |= row.draw(alias, used, mass, rng);
                remaining -= 2;
            }
        }
        weight
    }
}

/// The same SIS proposal as for folds, but sample every hand and retain its
/// identity for showdown. Output hands are in the original row order.
pub(super) struct Live(Vec<(usize, Row)>);

impl Live {
    pub(super) fn new(rows: &[[f64; 169]]) -> Self {
        let mut rows: Vec<_> = rows
            .iter()
            .enumerate()
            .map(|(i, pi)| {
                let mut row = Row::new(pi, &COMBO_CARDS);
                if row.total > 0.0 {
                    row.alias = Some(Alias::new(&row.support, row.total));
                }
                (i, row)
            })
            .collect();
        rows.sort_unstable_by(|a, b| a.1.effective_support.total_cmp(&b.1.effective_support));
        Self(rows)
    }

    pub(super) fn draw(
        &self,
        mut used: u64,
        hands: &mut [u64],
        rng: &mut impl rand::Rng,
    ) -> Option<(u64, f64)> {
        let mut weight = 1.0;
        for (i, row) in &self.0 {
            let mass = row.available_mass(used);
            if mass == 0.0 {
                return None;
            }
            weight *= mass * INV_HANDS[CARDS - used.count_ones() as usize];
            let hand = row.draw(row.alias.as_ref().unwrap(), used, mass, rng);
            hands[*i] = hand;
            used |= hand;
        }
        Some((used, weight))
    }
}

#[derive(Clone, Copy)]
struct Hand {
    mask: u64,
    weight: f64,
}

struct Row {
    support: Vec<Hand>,
    total: f64,
    incident: [f64; CARDS],
    pairs: Box<[f64]>,
    effective_support: f64,
    alias: Option<Alias>,
}

impl Row {
    fn new(row: &[f64; 169], combos: &[[u8; 3]; COMBOS]) -> Self {
        let mut support = Vec::new();
        let mut pairs = vec![0.0; COMBOS].into_boxed_slice();
        let mut incident = [0.0; CARDS];
        let mut total = 0.0;
        let mut squares = 0.0;
        let scale = row.iter().copied().fold(0.0_f64, f64::max);
        for (h, &[a, b, class]) in combos.iter().enumerate() {
            let p = row[class as usize];
            if p > 0.0 {
                support.push(Hand { mask: (1 << a) | (1 << b), weight: p });
                pairs[h] = p;
                incident[a as usize] += p;
                incident[b as usize] += p;
                total += p;
                squares += (p / scale).powi(2);
            }
        }
        // Inverse Simpson effective number of physical combos, independent of scale.
        let effective_support = if squares > 0.0 {
            (total / scale).powi(2) / squares
        } else {
            0.0
        };
        Self { support, total, incident, pairs, effective_support, alias: None }
    }

    fn available(&self, used: u64) -> impl Iterator<Item = &Hand> {
        self.support.iter().filter(move |hand| hand.mask & used == 0)
    }

    fn direct_mass(&self, used: u64) -> f64 {
        self.available(used).map(|hand| hand.weight).sum()
    }

    fn available_mass(&self, mut used: u64) -> f64 {
        if self.support.len() <= 32 {
            return self.direct_mass(used);
        }
        let original = used;
        let mut mass = self.total;
        // A hand with both cards blocked is subtracted twice, so add it back once.
        while used != 0 {
            let hi = 63 - used.leading_zeros() as usize;
            used ^= 1 << hi;
            mass -= self.incident[hi];
            let base = hi * hi.saturating_sub(1) / 2;
            let mut lower = used;
            while lower != 0 {
                let lo = lower.trailing_zeros() as usize;
                lower &= lower - 1;
                mass += self.pairs[base + lo];
            }
        }
        // Re-sum small surviving mass rather than treating cancellation as zero
        // (or confusing an empty support with positive roundoff).
        if mass <= self.total / 1024.0 { self.direct_mass(original) } else { mass }
    }

    fn draw(&self, alias: &Alias, used: u64, mass: f64, rng: &mut impl rand::Rng) -> u64 {
        if mass >= self.total / 16.0 {
            for _ in 0..8 {
                let mask = alias.sample(rng);
                if mask & used == 0 {
                    return mask;
                }
            }
        }
        // The fallback draws from the same conditional distribution as rejection;
        // capping the number of rejections therefore does not alter the proposal.
        let target = rng.r#gen::<f64>() * self.direct_mass(used);
        let mut sum = 0.0;
        let mut last = 0;
        for hand in self.available(used) {
            last = hand.mask;
            sum += hand.weight;
            if target < sum {
                return last;
            }
        }
        // A positive mass guarantees a survivor; rounding can put target at sum.
        debug_assert_ne!(last, 0);
        last
    }
}

struct Alias {
    column: Uniform<usize>,
    entries: Vec<AliasEntry>,
}

struct AliasEntry {
    primary: u64,
    alternate: u64,
    cutoff: f64,
}

impl Alias {
    fn new(support: &[Hand], total: f64) -> Self {
        let len = support.len();
        let mut entries = Vec::with_capacity(len);
        let mut scaled = Vec::with_capacity(len);
        let mut small = Vec::new();
        let mut large = Vec::new();
        for (i, &hand) in support.iter().enumerate() {
            let p = hand.weight / total * len as f64;
            scaled.push(p);
            entries.push(AliasEntry { primary: hand.mask, alternate: hand.mask, cutoff: 1.0 });
            if p < 1.0 { small.push(i) } else { large.push(i) }
        }
        while !small.is_empty() && !large.is_empty() {
            let s = small.pop().unwrap();
            let l = large.pop().unwrap();
            entries[s].cutoff = scaled[s];
            entries[s].alternate = entries[l].primary;
            scaled[l] -= 1.0 - scaled[s];
            if scaled[l] < 1.0 { small.push(l) } else { large.push(l) }
        }
        Self { column: Uniform::new(0, len), entries }
    }

    fn sample(&self, rng: &mut impl rand::Rng) -> u64 {
        let entry = &self.entries[self.column.sample(rng)];
        if entry.cutoff == 1.0 || rng.r#gen::<f64>() < entry.cutoff {
            entry.primary
        } else {
            entry.alternate
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use rand::{Rng, SeedableRng, rngs::StdRng};

    fn mask(cards: &[usize]) -> u64 {
        cards.iter().fold(0, |used, &card| used | (1 << card))
    }

    fn combos() -> Vec<(u64, usize)> {
        (0..COMBOS)
            .map(|h| {
                let (a, b) = nlh::combo_cards(h);
                (mask(&[a.index(), b.index()]), nlh::class_of_combo(h))
            })
            .collect()
    }

    fn hand_count(n: usize) -> f64 {
        (n * (n - 1) / 2) as f64
    }

    fn moments(samples: usize, mut draw: impl FnMut() -> f64) -> (f64, f64) {
        let mut mean = 0.0;
        let mut m2 = 0.0;
        for i in 1..=samples {
            let w = draw();
            let delta = w - mean;
            mean += delta / i as f64;
            m2 += delta * (w - mean);
        }
        (mean, m2 / (samples * (samples - 1)) as f64)
    }

    fn near(actual: f64, expected: f64, error: f64) {
        let tolerance = 6.0 * error + 2e-12 * expected.abs();
        assert!((actual - expected).abs() <= tolerance, "{actual} vs {expected} (± {tolerance})");
    }

    #[test]
    fn constant_rows_are_analytic() {
        let folds = Folds::new(&[[0.21; 169], [0.72; 169], [0.51; 169], [0.93; 169]]);
        let mut rng = StdRng::seed_from_u64(39);
        for n in [2, 4, 9] {
            near(folds.weight((1 << n) - 1, &mut rng), 0.21 * 0.72 * 0.51 * 0.93, 0.0);
        }
    }

    #[test]
    fn sparse_tied_support_can_be_impossible() {
        let mut rows = [[0.0; 169]; 4];
        for row in &mut rows {
            row[0] = 0.37; // AA only; at most two disjoint hands.
        }
        let folds = Folds::new(&rows);
        let mut rng = StdRng::seed_from_u64(125);
        let used = mask(&[0, 1]);
        for _ in 0..64 {
            assert_eq!(folds.weight(used, &mut rng), 0.0);
        }
        rows[2] = [0.5; 169];
        rows[3] = [0.8; 169];
        near(
            Folds::new(&rows).weight(used, &mut rng),
            6.0 * 0.37 * 0.37 * 0.5 * 0.8 / (hand_count(50) * hand_count(48)),
            0.0,
        );
        rows[3] = [0.0; 169];
        assert_eq!(Folds::new(&rows).weight(used, &mut rng), 0.0);
    }

    fn brute_two(rows: &[[f64; 169]; 4], used: u64, combos: &[(u64, usize)]) -> f64 {
        let mut sum = 0.0;
        for &(a, i) in combos {
            if a & used == 0 && rows[0][i] > 0.0 {
                let mut next = 0.0;
                for &(b, j) in combos {
                    if b & (used | a) == 0 {
                        next += rows[2][j];
                    }
                }
                sum += rows[0][i] * next;
            }
        }
        let n = CARDS - used.count_ones() as usize;
        sum * rows[1][0] * rows[3][0] / (hand_count(n) * hand_count(n - 2))
    }

    #[test]
    fn one_and_two_informative_rows_match_brute_force() {
        let mut rng = StdRng::seed_from_u64(50);
        let combos = combos();
        let used = mask(&[0, 8, 11, 14, 30, 35, 40, 49, 51]);
        let mut rows = [[0.61; 169]; 4];
        rows[2] = std::array::from_fn(|i| ((i * 13 + 31) % 61) as f64 / 61.0);
        let folds = Folds::new(&rows);
        let mean = combos.iter().filter(|&&(h, _)| h & used == 0)
            .map(|&(_, c)| rows[2][c]).sum::<f64>() / hand_count(43);
        near(folds.weight(used, &mut rng), 0.61_f64.powi(3) * mean, 0.0);

        rows[0] = std::array::from_fn(|i| ((i * 11 + 12) % 23) as f64 / 23.0);
        let folds = Folds::new(&rows);
        let (sample, var) = moments(30_000, || folds.weight(used, &mut rng));
        near(sample, brute_two(&rows, used, &combos), var.sqrt());
    }

    #[test]
    fn tiny_surviving_mass_uses_conditional_draw() {
        let combos = combos();
        let aces = combos.iter().filter(|&&(_, c)| c == 0).fold(0, |a, &(h, _)| a | h);
        let class_at = |h: usize| combos[h].1;
        let mut rows = [[0.61; 169]; 4];
        rows[0] = [0.0; 169];
        for &(h, c) in &combos {
            if h & aces != 0 {
                rows[0][c] = 0.97;
            }
        }
        let mut rng = StdRng::seed_from_u64(105);
        assert_eq!(Folds::new(&rows).weight(aces, &mut rng), 0.0);
        rows[0][class_at(0)] = 1e-18;
        rows[0][class_at(6)] = 3e-18;
        rows[2] = [0.9; 169];
        rows[2][class_at(0)] = 0.0;
        let folds = Folds::new(&rows);
        let (sample, var) = moments(30_000, || folds.weight(aces, &mut rng));
        near(sample, brute_two(&rows, aces, &combos), var.sqrt());
    }

    #[test]
    fn live_hands_preserve_seats_and_block_card_collisions() {
        // Support sorting moves AA before the unconstrained seat. Two AA
        // opponents exhaust all aces and a third must have zero mass.
        let mut rows = [[0.0; 169]; 5];
        rows[0] = [1.0; 169];
        for row in &mut rows[1..] {
            row[0] = 1.0;
        }
        let aces = combos().into_iter().filter(|&(_, c)| c == 0)
            .fold(0, |used, (h, _)| used | h);
        let dead = mask(&[0, 1]);
        let mut rng = StdRng::seed_from_u64(901);
        let mut hands = [0; 5];
        let live = Live::new(&rows[..3]);
        for _ in 0..32 {
            let (used, w) = live.draw(dead, &mut hands[..3], &mut rng).unwrap();
            assert_eq!(used.count_ones(), 8);
            assert_eq!(hands[1] | hands[2], aces);
            assert_eq!(hands[0] & aces, 0);
            near(w, 6.0 / (hand_count(50) * hand_count(48)), 0.0);
        }
        assert!(Live::new(&rows).draw(dead, &mut hands, &mut rng).is_none());
        assert_eq!(Folds::new(&rows).weight(dead, &mut rng), 0.0);
    }

    #[test]
    fn four_folds_match_independent_uniform_deals() {
        let rows: [_; 4] = std::array::from_fn(|s| {
            std::array::from_fn(|c| ((c * (17 + 12 * s) + 23 * s) % 127) as f64 / 126.0)
        });
        let folds = Folds::new(&rows);
        let used = mask(&[2, 3, 5, 11, 20, 26, 37, 41, 47]);
        let mut deck: Vec<_> = (0..CARDS as u8).filter(|&i| used & (1 << i) == 0)
            .map(nlh::Card::from_index).collect();
        let mut oracle = StdRng::seed_from_u64(305);
        let mut proposal = StdRng::seed_from_u64(670);
        let mut direct = || {
            for i in 0..8 {
                let j = oracle.gen_range(i..deck.len());
                deck.swap(i, j);
            }
            rows.iter().zip(deck[..8].chunks_exact(2)).map(|(row, cards)| {
                row[nlh::class_of_combo(nlh::combo_index(cards[0], cards[1]))]
            }).product::<f64>()
        };
        let (truth, direct_var) = moments(120_000, &mut direct);
        let (estimate, proposal_var) = moments(120_000, || folds.weight(used, &mut proposal));
        near(estimate, truth, (direct_var + proposal_var).sqrt());
        assert!(proposal_var * 20.0 < direct_var);
    }
}
