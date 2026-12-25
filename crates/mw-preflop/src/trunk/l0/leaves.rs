use anyhow::{Result, ensure};
use nlh::{Card, rank_of};
use rand::{Rng, RngCore, SeedableRng};
use rand_chacha::ChaCha8Rng;
use rayon::prelude::*;
use rustc_hash::FxHashMap;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::{cell::RefCell, collections::BTreeMap, time::Instant};

use super::eval::{BoardGains, Reach};
use super::{Model, Terminal, Tree};
use crate::trunk::classes::{Classes, Ordering3};
use crate::trunk::scratch::Reused;

pub(crate) struct LeafValues {
    /// `[seat][node][class]`; empty for seats that are not heroes.
    pub values: Vec<Reused<Vec<[f64; 169]>>>,
    pub t2: f64,
    pub t3: f64,
    pub k4: f64,
}

#[derive(Clone)]
pub(crate) struct ThreeItem {
    pub(crate) node: usize,
    pub(crate) hero: usize,
    pub(crate) q: Vec<(usize, f64)>,
    pub(crate) r: Vec<(usize, f64)>,
    #[cfg(test)]
    pub(crate) payoffs: Vec<f64>,
    pub(crate) terms: ThreeTerms,
}

/// Hero's fractional share of a three-way pot, two pairwise pots, and a constant.
fn three_basis() -> [[f64; 13]; 4] {
    let mut basis = [[0.0; 13]; 4];
    for o in Ordering3::ALL {
        let [h, x, y] = o.ranks();
        let top = h.max(x).max(y);
        basis[0][o.index()] = if h == top {
            1.0 / [h, x, y].iter().filter(|&&r| r == top).count() as f64
        } else {
            0.0
        };
        for (k, other) in [(1, x), (2, y)] {
            basis[k][o.index()] = if h > other {
                1.0
            } else if h == other {
                0.5
            } else {
                0.0
            };
        }
        basis[3][o.index()] = 1.0;
    }
    basis
}

#[derive(Clone)]
pub(crate) struct ThreeTerms {
    weights: [f64; 4],
    residuals: [f64; 13],
    pub(crate) mask: u16,
}

impl ThreeTerms {
    pub(crate) fn new(u: &[f64]) -> Self {
        let at = |h, x, y| u[Ordering3::from_ranks(h, x, y).index()];
        let constant = at(1, 3, 2); // X > Y > hero
        let a2 = at(2, 3, 1) - constant;
        let a1 = at(2, 1, 3) - constant;
        let a3 = at(3, 2, 1) - a1 - a2 - constant;
        let weights = [a3, a1, a2, constant];
        let basis = three_basis();
        let tolerance = 1e-12 * (1.0 + u.iter().copied().map(f64::abs).fold(0.0, f64::max));
        let residuals = std::array::from_fn(|o| {
            let delta = u[o] - (0..4).map(|k| weights[k] * basis[k][o]).sum::<f64>();
            if delta.abs() <= tolerance { 0.0 } else { delta }
        });
        let mask = (0..13).fold(0, |mask, o| mask | (u16::from(residuals[o] != 0.0) << o));
        Self {
            weights,
            residuals,
            mask,
        }
    }
}

type Deferred = Vec<(usize, Option<ThreeItem>)>;
type ThreeOutput = (usize, usize, f64);
type ThreeBlock = [ThreeOutput; 16];
type ThreeOutputs = Vec<Vec<ThreeOutput>>;
const HU_LANES: usize = 8;
type HuStripe = [[f64; HU_LANES]; 3];

thread_local! {
    static VALUES: RefCell<Vec<Vec<[f64; 169]>>> = const { RefCell::new(Vec::new()) };
    static THREE: RefCell<Vec<Vec<ThreeItem>>> = const { RefCell::new(Vec::new()) };
    static DEFERRED: RefCell<Vec<Deferred>> = const { RefCell::new(Vec::new()) };
    static SAMPLED: RefCell<Vec<Vec<(usize, usize, usize)>>> = const { RefCell::new(Vec::new()) };
    static T2_SLAB: RefCell<Vec<Vec<[f64; 3]>>> = const { RefCell::new(Vec::new()) };
    static T2_STRIPES: RefCell<Vec<Vec<HuStripe>>> = const { RefCell::new(Vec::new()) };
    static RANDOM_WORDS: RefCell<Vec<Vec<[u32; 64]>>> = const { RefCell::new(Vec::new()) };
    /// `three_values`'s `[k][d][e]` slab (3.9 MB), kept per thread: allocated
    /// per hero class, it committed fresh zeroed pages for every class, seat
    /// and iteration.
    static THREE_SLAB: RefCell<Vec<Vec<f64>>> = const { RefCell::new(Vec::new()) };
    static THREE_SELECTED: RefCell<Vec<Vec<(usize, f64)>>> = const { RefCell::new(Vec::new()) };
    static THREE_OUTPUTS: RefCell<Vec<ThreeOutputs>> = const { RefCell::new(Vec::new()) };
    static THREE_BLOCKS: RefCell<Vec<Vec<ThreeBlock>>> = const { RefCell::new(Vec::new()) };
    static SAMPLE_SCRATCH: RefCell<Vec<SampleScratch>> = const { RefCell::new(Vec::new()) };
}

enum HuCounts {
    Pairs(Reused<Vec<[f64; 3]>>),
    Stripes(Reused<Vec<HuStripe>>),
}

impl HuCounts {
    fn load(model: &Model<'_>, support: &[usize], has_hu: bool) -> Result<Self> {
        if !has_hu {
            return Ok(Self::Pairs(Reused::empty()));
        }
        if !model.support.iter().all(|s| s.len() == 169) {
            let mut pairs = Reused::take(&T2_SLAB);
            pairs.resize(169 * 169, [0.0; 3]);
            for &c in support {
                for &d in support {
                    pairs[c * 169 + d] = model.tables.t2(c, d)?;
                }
            }
            return Ok(Self::Pairs(pairs));
        }
        let mut stripes = Reused::take(&T2_STRIPES);
        stripes.resize(169usize.div_ceil(HU_LANES) * 169, [[0.0; HU_LANES]; 3]);
        for c in 0..169 {
            let block = &mut stripes[(c / HU_LANES) * 169..][..169];
            for (d, stripe) in block.iter_mut().enumerate() {
                for (lane, count) in stripe.iter_mut().zip(model.tables.t2(c, d)?) {
                    lane[c % HU_LANES] = count;
                }
            }
        }
        Ok(Self::Stripes(stripes))
    }

    fn values(
        &self,
        row: &mut [f64; 169],
        support: &[usize],
        rho: &[(usize, f64)],
        payoff: &[f64],
    ) {
        match self {
            Self::Pairs(pairs) => {
                for &c in support {
                    let mut outcomes = [0.0; 3];
                    for &(d, r) in rho {
                        let t2 = pairs[c * 169 + d];
                        for o in 0..3 {
                            outcomes[o] += t2[o] * r;
                        }
                    }
                    row[c] = (0..3).map(|o| payoff[o] * outcomes[o]).sum();
                }
            }
            Self::Stripes(stripes) => {
                // Independent hero hands share the opponent scan. Do not
                // change the order of either floating-point reduction.
                for (block, out) in stripes.chunks_exact(169).zip(row.chunks_mut(HU_LANES)) {
                    let mut sums = [[0.0; HU_LANES]; 3];
                    for &(d, r) in rho {
                        for (sum, counts) in sums.iter_mut().zip(&block[d]) {
                            for i in 0..HU_LANES {
                                sum[i] += counts[i] * r;
                            }
                        }
                    }
                    for (i, v) in out.iter_mut().enumerate() {
                        *v = (0..3).map(|o| payoff[o] * sums[o][i]).sum();
                    }
                }
            }
        }
    }
}

type TerminalRows = [[f64; 16]; 169];

/// Each lane accumulates in the original order. Share the opponent's
/// 8 weights between two adjacent rows of the first opponent's support.
#[inline(always)]
fn add_pair(left: &mut [f64; 8], right: &mut [f64; 8], a: f64, b: f64, r: &[f64; 16], col: usize) {
    for j in 0..8 {
        let w = r[col + j];
        left[j] += a * w;
        right[j] += b * w;
    }
}

fn contract(
    matrix: &[f64],
    q: &TerminalRows,
    r: &TerminalRows,
    ds: &[usize],
    es: &[usize],
) -> [f64; 16] {
    let mut out = [0.0; 16];
    let mut chunks = ds.chunks_exact(2);
    for pair in &mut chunks {
        let [u, v] = [pair[0], pair[1]];
        let a: &[f64; 169] = matrix[u * 169..][..169].try_into().unwrap();
        let b: &[f64; 169] = matrix[v * 169..][..169].try_into().unwrap();
        for col in [0, 8] {
            let mut left = [0.0; 8];
            let mut right = [0.0; 8];
            if es.len() == 169 {
                for e in 0..169 {
                    add_pair(&mut left, &mut right, a[e], b[e], &r[e], col);
                }
            } else {
                for &e in es {
                    add_pair(&mut left, &mut right, a[e], b[e], &r[e], col);
                }
            }
            for j in 0..8 {
                out[col + j] += q[u][col + j] * left[j];
                out[col + j] += q[v][col + j] * right[j];
            }
        }
    }
    if let &[d] = chunks.remainder() {
        let mut inner = [0.0; 16];
        for &e in es {
            let value = matrix[d * 169 + e];
            for i in 0..16 {
                inner[i] += value * r[e][i];
            }
        }
        for i in 0..16 {
            out[i] += q[d][i] * inner[i];
        }
    }
    out
}

#[test]
fn paired_rows_match_scalar_order_for_sparse_and_full_support() {
    let slab: Vec<_> = (0..169 * 169)
        .map(|i| f64::from((i * 31) % 73) / 13.)
        .collect();
    let q: TerminalRows =
        std::array::from_fn(|d| std::array::from_fn(|i| ((d + i) % 13) as f64 / 9.));
    let r: TerminalRows =
        std::array::from_fn(|e| std::array::from_fn(|i| ((e * 2 + i) % 17) as f64 / 23.));
    let indices: Vec<_> = (0..169).collect();
    for stride in [1, 2, 7, 11] {
        let ds: Vec<_> = indices.iter().copied().step_by(stride).collect();
        for n in [0, 1, 2, 3, 8, 31, 168, 169] {
            let es = &indices[169 - n..];
            let result = contract(&slab, &q, &r, &ds, es);
            for (i, actual) in result.iter().enumerate() {
                let mut expected = 0.0;
                for &d in &ds {
                    let mut inner = 0.0;
                    for &e in es {
                        inner += slab[d * 169 + e] * r[e][i];
                    }
                    expected += q[d][i] * inner;
                }
                assert_eq!(actual.to_bits(), expected.to_bits(), "{stride}/{n}/{i}");
            }
        }
    }
}

/// Fixed-order bilinear forms, batched only with identical correction masks.
/// Independent item accumulators make grouping and class/thread order irrelevant.
fn three_values_into(
    c: usize,
    items: &[ThreeItem],
    tree: &Tree,
    model: &Model<'_>,
    reach: &[Reach],
    output: &mut Vec<(usize, usize, f64)>,
    unfinished: &AtomicUsize,
) -> Result<()> {
    output.clear();
    let mut selected = Reused::take(&THREE_SELECTED);
    selected.clear();
    selected.extend(items.iter().enumerate().filter_map(|(index, item)| {
        let terminal = tree.nodes[item.node].terminal.as_ref().unwrap();
        let mut folded = reach[item.node].folded(tree.seats, &terminal.active, item.hero, c);
        if model.joint.is_some() {
            let mut others = [0; 2];
            for (other, j) in others
                .iter_mut()
                .zip(terminal.active.iter().filter(|&&j| j != item.hero))
            {
                *other = *j;
            }
            folded *= model.joint_scale(c, &others);
        }
        (model.weights[item.hero][c] > 0.0
            && !item.q.is_empty()
            && !item.r.is_empty()
            && folded != 0.0)
            .then_some((index, folded))
    }));
    // A single nonzero side share makes its whole block evaluate that pair.
    // Cluster like payouts within each correction mask to avoid unused work.
    selected.sort_by_key(|&(index, _)| {
        let item = &items[index];
        let w = item.terms.weights;
        let sides = u8::from(w[1] != 0.0) | (u8::from(w[2] != 0.0) << 1);
        (item.terms.mask, sides, item.node, item.hero)
    });
    if selected.is_empty() {
        return Ok(());
    }
    let mut support = [0; 169];
    let mut count = 0;
    for d in 0..169 {
        if model.weights.iter().any(|w| w[d] > 0.0) {
            support[count] = d;
            count += 1;
        }
    }
    let support = &support[..count];
    let corrections = selected
        .iter()
        .fold(0, |mask, &(index, _)| mask | items[index].terms.mask);
    // Pair shares never enter the payout when everybody paid equally.
    let side_pots = selected.iter().any(|&(i, _)| {
        let w = items[i].terms.weights;
        w[1] != 0.0 || w[2] != 0.0
    });
    let basis = three_basis();
    let catalog = Classes::get();
    // Every entry read below is written first, so a reused slab is not cleared.
    let mut slab = Reused::take(&THREE_SLAB);
    slab.resize(17 * 169 * 169, 0.0);
    for &d in support {
        for &e in support {
            let p = model.tables.p3(c, d, e)?;
            let mut sums = [0.0; 4];
            // The model's deals of the two opponents, or with `disjoint_hands` those that
            // share no card (and a table of them).
            let deals = if model.joint.is_some() {
                f64::from(catalog.k3(c, d, e))
            } else {
                f64::from(catalog.k(c, d)) * f64::from(catalog.k(c, e))
            };
            for o in 0..13 {
                let value = deals * p[o];
                sums[0] += basis[0][o] * value;
                if side_pots {
                    sums[1] += basis[1][o] * value;
                    sums[2] += basis[2][o] * value;
                }
                sums[3] += value;
                if corrections & (1 << o) != 0 {
                    slab[((4 + o) * 169 + d) * 169 + e] = value;
                }
            }
            for k in 0..4 {
                slab[(k * 169 + d) * 169 + e] = sums[k];
            }
        }
    }
    output.reserve(selected.len());
    let mut remaining = selected.as_slice();
    while let Some(&(first, _)) = remaining.first() {
        let mask = items[first].terms.mask;
        let count = remaining.partition_point(|&(index, _)| items[index].terms.mask == mask);
        let (group, rest) = remaining.split_at(count);
        remaining = rest;
        // Blocks share only the support scan. Each item still visits its
        // nonzero classes in increasing order with a private accumulator.
        let mut blocks = Reused::take(&THREE_BLOCKS);
        let contract_block = |block: &[(usize, f64)]| {
            let mut q = [[0.0; 16]; 169];
            let mut r = [[0.0; 16]; 169];
            for (i, &(index, _)) in block.iter().enumerate() {
                let item = &items[index];
                for &(d, v) in &item.q {
                    q[d][i] = v;
                }
                for &(e, v) in &item.r {
                    r[e][i] = v;
                }
            }
            let mut ds = [0; 169];
            let mut count = 0;
            for &d in support {
                if q[d].iter().any(|&v| v != 0.0) {
                    ds[count] = d;
                    count += 1;
                }
            }
            let ds = &ds[..count];
            let mut es = [0; 169];
            let mut count = 0;
            for &d in support {
                if r[d].iter().any(|&v| v != 0.0) {
                    es[count] = d;
                    count += 1;
                }
            }
            let es = &es[..count];
            let mut total = [0.0; 16];
            for k in (0..4).chain((0..13).filter(|&o| mask & (1 << o) != 0).map(|o| 4 + o)) {
                if (k == 1 || k == 2)
                    && (!side_pots || block.iter().all(|&(i, _)| items[i].terms.weights[k] == 0.0))
                {
                    continue;
                }
                let outcome = contract(&slab[k * 169 * 169..][..169 * 169], &q, &r, ds, es);
                for (i, &(index, _)) in block.iter().enumerate() {
                    let item = &items[index];
                    let weight = if k < 4 {
                        item.terms.weights[k]
                    } else {
                        item.terms.residuals[k - 4]
                    };
                    total[i] += outcome[i] * weight;
                }
            }
            let mut results = [(0, 0, 0.0); 16];
            for (i, &(index, folded)) in block.iter().enumerate() {
                let item = &items[index];
                results[i] = (item.node, item.hero, folded * total[i]);
            }
            results
        };
        // Keep slab reuse local while enough hero-class jobs remain. Only the
        // tail exposes terminal blocks to idle workers. This scheduling choice
        // never changes block boundaries or any floating-point accumulator.
        if unfinished.load(Ordering::Relaxed) <= rayon::current_num_threads() {
            group
                .par_chunks(16)
                .map(contract_block)
                .collect_into_vec(&mut blocks);
        } else {
            blocks.clear();
            blocks.extend(group.chunks(16).map(contract_block));
        }
        for (block, results) in group.chunks(16).zip(blocks.iter()) {
            output.extend_from_slice(&results[..block.len()]);
        }
    }
    Ok(())
}

#[cfg(test)]
pub(crate) fn three_values(
    c: usize,
    items: &[ThreeItem],
    tree: &Tree,
    model: &Model<'_>,
    reach: &[Reach],
) -> Result<Vec<(usize, usize, f64)>> {
    let mut output = Vec::new();
    three_values_into(
        c,
        items,
        tree,
        model,
        reach,
        &mut output,
        &AtomicUsize::new(0),
    )?;
    // Exercise both scheduling branches with the same mask groups/blocks.
    let mut serial = Vec::new();
    three_values_into(
        c,
        items,
        tree,
        model,
        reach,
        &mut serial,
        &AtomicUsize::new(usize::MAX),
    )?;
    assert_eq!(output.len(), serial.len());
    for (&(z, p, v), &(sz, sp, sv)) in output.iter().zip(&serial) {
        assert_eq!((z, p, v.to_bits()), (sz, sp, sv.to_bits()));
    }
    Ok(output)
}

#[derive(Clone, Copy, Debug)]
pub(crate) struct K4Plan {
    pub samples: u64,
    pub min_samples: Option<u64>,
    pub seed: u64,
}

impl K4Plan {
    pub(crate) fn model(model: &Model<'_>) -> Self {
        Self {
            samples: model.options.k4_samples,
            min_samples: None,
            seed: model.options.seed,
        }
    }
    pub(crate) fn allocation(self, mass: f64, reference: f64) -> u64 {
        match self.min_samples {
            None => self.samples,
            Some(min) => {
                ((self.samples as f64 * mass / reference).ceil() as u64).clamp(min, self.samples)
            }
        }
    }
}

fn opponent_mass(reach: &Reach, seats: usize, hero: usize, c: usize) -> f64 {
    reach.others(seats, hero, c)
}

/// One [o][d][e] slab per hero class, shared by every seat and terminal.
/// Sixteen items form the innermost loop so the table is streamed once per
/// cache-sized block, with independent fixed-order accumulations per item.
#[cfg(test)]
pub(crate) fn three_values_reference(
    c: usize,
    items: &[ThreeItem],
    tree: &Tree,
    model: &Model<'_>,
    reach: &[Reach],
) -> Result<Vec<(usize, usize, f64)>> {
    let catalog = Classes::get();
    let support: Vec<_> = (0..169)
        .filter(|&d| model.weights.iter().any(|w| w[d] > 0.0))
        .collect();
    let mut slab = vec![0.0; 13 * 169 * 169];
    for &d in &support {
        for &e in &support {
            let p = model.tables.p3(c, d, e)?;
            for o in 0..13 {
                slab[(o * 169 + d) * 169 + e] =
                    f64::from(catalog.k(c, d)) * f64::from(catalog.k(c, e)) * p[o];
            }
        }
    }
    let selected: Vec<_> = items
        .iter()
        .filter(|item| {
            model.weights[item.hero][c] > 0.0 && !item.q.is_empty() && !item.r.is_empty()
        })
        .collect();
    let mut output = Vec::with_capacity(selected.len());
    for block in selected.chunks(16) {
        let mut q = [[0.0; 16]; 169];
        let mut r = [[0.0; 16]; 169];
        for (i, item) in block.iter().enumerate() {
            for &(d, v) in &item.q {
                q[d][i] = v;
            }
            for &(e, v) in &item.r {
                r[e][i] = v;
            }
        }
        let ds: Vec<_> = support
            .iter()
            .copied()
            .filter(|&d| q[d].iter().any(|&v| v != 0.0))
            .collect();
        let es: Vec<_> = support
            .iter()
            .copied()
            .filter(|&e| r[e].iter().any(|&v| v != 0.0))
            .collect();
        let mut total = [0.0; 16];
        for o in 0..13 {
            let mut outcome = [0.0; 16];
            for &d in &ds {
                let mut inner = [0.0; 16];
                for &e in &es {
                    let t = slab[(o * 169 + d) * 169 + e];
                    for i in 0..16 {
                        inner[i] += t * r[e][i];
                    }
                }
                for i in 0..16 {
                    outcome[i] += q[d][i] * inner[i];
                }
            }
            for (i, item) in block.iter().enumerate() {
                total[i] += outcome[i] * item.payoffs[o];
            }
        }
        for (i, item) in block.iter().enumerate() {
            let t = tree.nodes[item.node].terminal.as_ref().unwrap();
            let folded = reach[item.node].folded(tree.seats, &t.active, item.hero, c);
            output.push((item.node, item.hero, folded * total[i]));
        }
    }
    Ok(output)
}

fn sample_key(hero: usize, c: usize, active_mask: u64, seed: u64) -> [u8; 32] {
    let mut hasher = blake3::Hasher::new();
    hasher.update(b"solvers.p2.trunk.l0.k4.v1");
    for x in [seed, hero as u64, c as u64, active_mask] {
        hasher.update(&x.to_le_bytes());
    }
    *hasher.finalize().as_bytes()
}

/// Replay a shared prefix of an exact ChaCha8 sample stream. Rejection draws
/// can consume arbitrarily many words; the fallback resumes the original RNG
/// at the exact word position. This changes neither draws nor their order.
struct SampleRng<'a> {
    words: &'a [u32],
    position: usize,
    key: [u8; 32],
    stream: u64,
    tail: Option<ChaCha8Rng>,
}

impl RngCore for SampleRng<'_> {
    fn next_u32(&mut self) -> u32 {
        if self.position < self.words.len() {
            let word = self.words[self.position];
            self.position += 1;
            word
        } else {
            self.tail
                .get_or_insert_with(|| {
                    let mut rng = ChaCha8Rng::from_seed(self.key);
                    rng.set_stream(self.stream);
                    rng.set_word_pos(self.position as u128);
                    rng
                })
                .next_u32()
        }
    }
    fn next_u64(&mut self) -> u64 {
        u64::from(self.next_u32()) | (u64::from(self.next_u32()) << 32)
    }
    fn fill_bytes(&mut self, dest: &mut [u8]) {
        for chunk in dest.chunks_mut(4) {
            chunk.copy_from_slice(&self.next_u32().to_le_bytes()[..chunk.len()]);
        }
    }
    fn try_fill_bytes(&mut self, dest: &mut [u8]) -> Result<(), rand::Error> {
        self.fill_bytes(dest);
        Ok(())
    }
}

#[cfg(test)]
#[test]
fn shared_random_prefix_replays_chacha_including_tail_and_mixed_draws() {
    let key = sample_key(2, 14, 31, 92);
    for stream in [0, 1, 999] {
        let mut original = ChaCha8Rng::from_seed(key);
        original.set_stream(stream);
        let words: [u32; 7] = std::array::from_fn(|_| original.next_u32());
        original.set_word_pos(0);
        let mut replay = SampleRng {
            words: &words,
            position: 0,
            key,
            stream,
            tail: None,
        };
        for _ in 0..80 {
            assert_eq!(original.next_u32(), replay.next_u32());
            assert_eq!(original.next_u64(), replay.next_u64());
            assert_eq!(original.r#gen::<f64>(), replay.r#gen::<f64>());
            assert_eq!(original.gen_range(0..52_u8), replay.gen_range(0..52_u8));
            assert_eq!(
                original.gen_range(0..11_usize),
                replay.gen_range(0..11_usize)
            );
        }
    }
}

#[derive(Default)]
struct SampleScratch {
    others: Vec<usize>,
    cdfs: [Vec<(usize, f64)>; 8],
    cache: FxHashMap<u64, [f64; 9]>,
    new_entries: Vec<(u64, [f64; 9])>,
}

fn sample_value(
    t: &Terminal,
    hero: usize,
    c: usize,
    model: &Model<'_>,
    reach: &Reach,
    key: [u8; 32],
    random_words: &[[u32; 64]],
) -> Result<f64> {
    let mass = reach.others(model.weights.len(), hero, c);
    if mass == 0.0 {
        return Ok(0.0);
    }
    let catalog = Classes::get();
    let folded_hero = !t.active.contains(&hero);
    let ordered = reach.ordered();
    let h = catalog.representative(c);
    let mut scratch = Reused::take(&SAMPLE_SCRATCH);
    let SampleScratch {
        others,
        cdfs,
        cache,
        new_entries,
    } = &mut *scratch;
    others.clear();
    others.extend(t.active.iter().copied().filter(|&j| j != hero));
    for (a, &j) in others.iter().enumerate() {
        let cdf = &mut cdfs[a];
        cdf.clear();
        let mut sum = 0.0;
        // Ordered applies the joint likelihood after the board is drawn.
        for &d in &model.support[j] {
            let r = if ordered.is_some() {
                reach.pi(j, d)
            } else {
                reach.range(model, j, d)
            };
            if r > 0.0 {
                let count = if folded_hero {
                    catalog.n(d) as f64
                } else {
                    f64::from(catalog.k(c, d))
                };
                let w = count * r;
                if w != 0.0 {
                    sum += w;
                    cdf.push((d, sum));
                }
            }
        }
    }
    // The folded-card factors can leave a seat no class: the solver refreshes them once per
    // iteration, while the seats updated since move their ranges. The model's own masses
    // never do, as `mass` is positive here.
    if cdfs[..others.len()].iter().any(Vec::is_empty) {
        return Ok(0.0);
    }
    // With `disjoint_hands` the draws below are of each opponent's own range, and those where
    // two of them share a card count as zero.
    let mass = match &model.joint {
        Some(roots) if !folded_hero && ordered.is_none() => {
            reach.folded(model.weights.len(), &t.active, hero, c)
                * cdfs[..others.len()]
                    .iter()
                    .map(|cdf| cdf.last().unwrap().1)
                    .product::<f64>()
                * roots.scale(c, others)
        }
        _ => mass,
    };
    // These caches belong to one item: retaining capacity must never retain
    // terminal-specific payoffs or cumulative probabilities from a prior item.
    cache.clear();
    new_entries.clear();
    let mut total = 0.0;
    let mut dealt = 0_u64;
    let mut posterior = 0.;
    for (s, words) in random_words.iter().enumerate() {
        let mut rng = SampleRng {
            words,
            position: 0,
            key,
            stream: s as u64,
            tail: None,
        };
        let mut combos = [h; 9];
        let mut dead = if folded_hero {
            0
        } else {
            catalog.combo_mask(h)
        };
        let mut shared = false;
        for (a, cdf) in cdfs[..others.len()].iter().enumerate() {
            let draw = rng.r#gen::<f64>() * cdf.last().unwrap().1;
            let d = cdf[cdf
                .partition_point(|&(_, end)| end <= draw)
                .min(cdf.len() - 1)]
            .0;
            let live = if folded_hero {
                catalog.combos(d)
            } else {
                &model.live[c][d]
            };
            let v = live[rng.gen_range(0..live.len())];
            combos[others[a]] = v;
            shared |= dead & catalog.combo_mask(v) != 0;
            dead |= catalog.combo_mask(v);
        }
        if shared && model.joint.is_some() {
            continue;
        }
        dealt += 1;
        let board: [Card; 5] = std::array::from_fn(|_| {
            loop {
                let i = rng.gen_range(0..52_u8);
                let bit = 1_u64 << i;
                if dead & bit == 0 {
                    dead |= bit;
                    break Card::from_index(i);
                }
            }
        });
        let mut ranks = [0; 9];
        for (i, &j) in t.active.iter().enumerate() {
            ranks[i] = rank_of(board.into_iter().chain(catalog.cards(combos[j]))).0;
        }
        let mut pattern = 0_u64;
        for (i, &rank) in ranks[..t.active.len()].iter().enumerate() {
            let order = ranks[..t.active.len()]
                .iter()
                .filter(|&&r| r < rank)
                .count() as u64
                + 1;
            pattern |= order << (4 * i);
        }
        if let std::collections::hash_map::Entry::Vacant(entry) = cache.entry(pattern) {
            let shared = t
                .cache
                .read()
                .map_err(|_| anyhow::anyhow!("ordering cache poisoned"))?
                .get(&pattern)
                .copied();
            let payoff = if let Some(payoff) = shared {
                payoff
            } else {
                // The read guard is dropped before computing settlement.
                let ordering: Vec<_> = (0..t.active.len())
                    .map(|i| ((pattern >> (4 * i)) & 15) as u16)
                    .collect();
                let u = t.ranked(model.game(), &ordering)?;
                for (j, &utility) in u.iter().enumerate() {
                    if model.game().is_chip_ev() && !t.active.contains(&j) {
                        ensure!(
                            utility == t.payoffs[0][j],
                            "folded payoff depends on ordering"
                        );
                    }
                }
                let mut payoff = [0.0; 9];
                payoff[..u.len()].copy_from_slice(&u);
                new_entries.push((pattern, payoff));
                payoff
            };
            entry.insert(payoff);
        }
        if let Some(folds) = ordered {
            let probability = folds.probability(dead);
            posterior += probability;
            total += probability * cache[&pattern][hero];
        } else {
            total += cache[&pattern][hero];
        }
    }
    if !new_entries.is_empty() {
        let mut shared = t
            .cache
            .write()
            .map_err(|_| anyhow::anyhow!("ordering cache poisoned"))?;
        for (pattern, payoff) in new_entries.drain(..) {
            shared.entry(pattern).or_insert(payoff);
        }
    }
    Ok(if ordered.is_some() {
        // The counterfactual mass is already conditioned on the other
        // seats' lines. Estimate the conditional payout on those lines.
        if posterior > 0. {
            mass * (total / posterior)
        } else {
            0.
        }
    } else if folded_hero {
        // A mean over the deals: with `disjoint_hands` those where the seats left share no
        // card. The share of such deals is in the hero's reach (`fold_cards`).
        if dealt == 0 {
            0.0
        } else {
            total / dealt as f64
        }
    } else {
        mass * (total / random_words.len() as f64)
    })
}

/// Folded heroes retain counterfactual reach mass, but their cards do not
/// condition the active players' showdown distribution.
fn folded_values(t: &Terminal, model: &Model<'_>, reach: &Reach) -> Result<[f64; 9]> {
    if reach.cards.is_some() {
        return dealt_folded_values(t, model, reach);
    }
    let catalog = Classes::get();
    let weights: Vec<Vec<(usize, f64)>> = t
        .active
        .iter()
        .map(|&seat| {
            reach
                .rho(model, seat)
                .into_iter()
                .map(|(d, r)| (d, r * catalog.n(d) as f64))
                .filter(|&(_, w)| w != 0.0)
                .collect()
        })
        .collect();
    let normalizer: f64 = weights
        .iter()
        .map(|w| w.iter().map(|(_, r)| r).sum::<f64>())
        .product();
    if normalizer == 0.0 {
        return Ok([0.0; 9]);
    }
    let mut probabilities = [0.0; 13];
    for &(a, wa) in &weights[0] {
        for &(b, wb) in &weights[1] {
            if t.active.len() == 2 {
                let outcomes = model.tables.t2(a, b)?;
                let k = f64::from(catalog.k(a, b));
                for o in 0..3 {
                    probabilities[o] += wa * wb * outcomes[o] / k;
                }
            } else {
                for &(d, wd) in &weights[2] {
                    let outcomes = model.tables.p3(a, b, d)?;
                    for o in 0..13 {
                        probabilities[o] += wa * wb * wd * outcomes[o];
                    }
                }
            }
        }
    }
    let mut values = [0.0; 9];
    for (o, &probability) in probabilities.iter().enumerate().take(t.payoffs.len()) {
        for (seat, &payoff) in t.payoffs[o].iter().enumerate() {
            if !t.active.contains(&seat) {
                values[seat] += probability * payoff / normalizer;
            }
        }
    }
    Ok(values)
}

/// `folded_values` with `fold_cards`: the classes of the seats left carry the folded seats'
/// factors, and their hands are counted as the deals that share no card (prizes take
/// `fold_cards` with `disjoint_hands` only). These are the prizes given that the seats left
/// hold such hands, not next to the folded seat's own cards; how often they do is in that
/// seat's reach.
fn dealt_folded_values(t: &Terminal, model: &Model<'_>, reach: &Reach) -> Result<[f64; 9]> {
    let catalog = Classes::get();
    let ranges: Vec<Vec<(usize, f64)>> = t
        .active
        .iter()
        .map(|&seat| reach.active_rho(model, seat))
        .collect();
    let mut probabilities = [0.0; 13];
    let mut total = 0.0;
    // With `board_cards`: per rank and outcome, how much the outcome counts of two seats
    // move with the rank's chance to come on the board.
    let board = match (&model.board, &reach.cards) {
        (BoardGains::Pairs(pairs), Some(cards)) if t.active.len() == 2 => {
            Some((&cards.board, pairs))
        }
        _ => None,
    };
    let mut moved = [[0.0; 3]; 13];
    for &(a, ra) in &ranges[0] {
        let wa = ra * catalog.n(a) as f64;
        for &(b, rb) in &ranges[1] {
            if t.active.len() == 2 {
                // T2 sums to the count of the second seat's hands next to the first's.
                for (probability, outcome) in probabilities.iter_mut().zip(model.tables.t2(a, b)?) {
                    *probability += wa * rb * outcome;
                    total += wa * rb * outcome;
                }
                if let Some((_, pairs)) = board {
                    for (moved, gains) in moved.iter_mut().zip(&pairs[a * 169 + b]) {
                        for (moved, &gain) in moved.iter_mut().zip(gains) {
                            *moved += wa * rb * f64::from(gain);
                        }
                    }
                }
                continue;
            }
            for &(d, rd) in &ranges[2] {
                let weight = wa * rb * rd * f64::from(catalog.k3(a, b, d));
                if weight == 0.0 {
                    continue;
                }
                for (probability, outcome) in
                    probabilities.iter_mut().zip(model.tables.p3(a, b, d)?)
                {
                    *probability += weight * outcome;
                    total += weight * outcome;
                }
            }
        }
    }
    if let Some((board, _)) = board {
        for (tilt, moved) in board.iter().zip(&moved) {
            for (probability, moved) in probabilities.iter_mut().zip(moved) {
                *probability += tilt * moved;
                total += tilt * moved;
            }
        }
    }
    let mut values = [0.0; 9];
    if total == 0.0 {
        return Ok(values);
    }
    for (o, &probability) in probabilities.iter().enumerate().take(t.payoffs.len()) {
        for (seat, &payoff) in t.payoffs[o].iter().enumerate() {
            if !t.active.contains(&seat) {
                values[seat] += probability * payoff / total;
            }
        }
    }
    Ok(values)
}

/// Hero-conditioned terminal values, excluding the hero's own reach/weight.
/// Filtering heroes preserves each contraction and sample stream's order.
pub(crate) fn leaf_values(
    tree: &Tree,
    model: &Model<'_>,
    reach: &[Reach],
    heroes: &[usize],
    plan: K4Plan,
) -> Result<LeafValues> {
    training_leaves(tree, model, reach, heroes, plan, &[])
}

/// Only L1 training supplies a mask. It must apply the corresponding
/// three-way tables before propagating values to decision nodes.
pub(crate) fn training_leaves(
    tree: &Tree,
    model: &Model<'_>,
    reach: &[Reach],
    heroes: &[usize],
    plan: K4Plan,
    covered: &[u16],
) -> Result<LeafValues> {
    let n = tree.nodes.len();
    let mut leaves: Vec<_> = (0..tree.seats)
        .map(|p| {
            if heroes.contains(&p) {
                let mut values = Reused::take(&VALUES);
                values.resize(n, [0.0; 169]);
                values.fill([0.0; 169]);
                values
            } else {
                Reused::empty()
            }
        })
        .collect();
    let start = Instant::now();
    let mut three = Reused::take(&THREE);
    three.clear();
    let mut sampled = Reused::take(&SAMPLED);
    sampled.clear();
    let support: Vec<_> = (0..169)
        .filter(|&c| model.weights.iter().any(|w| w[c] > 0.0))
        .collect();
    let counts = HuCounts::load(model, &support, tree.terminal_counts()[2] > 0)?;
    // The ordering distribution depends on active seats and their reaches,
    // not on which folded seat is being evaluated. Contract it once per
    // terminal and reuse it for every requested folded hero.
    let folded = if model.game().is_chip_ev() {
        Vec::new()
    } else {
        tree.nodes
            .par_iter()
            .enumerate()
            .map(|(z, node)| {
                if let Some(t) = &node.terminal
                    && heroes.iter().any(|p| !t.active.contains(p))
                    && (t.active.len() == 2 || (t.active.len() == 3 && !model.sample_three_way()))
                {
                    folded_values(t, model, &reach[z])
                } else {
                    Ok([0.0; 9])
                }
            })
            .collect::<Result<Vec<_>>>()?
    };
    for (p, seat_leaves) in leaves.iter_mut().enumerate() {
        if !heroes.contains(&p) {
            continue;
        }
        // Terminals are independent: rows are written in parallel, and the
        // terminals left to T3 (`Some`) or K4 (`None`) collected in node order.
        let mut deferred = Reused::take(&DEFERRED);
        deferred.clear();
        deferred.par_extend(
            tree.nodes
                .par_iter()
                .zip(seat_leaves.par_iter_mut())
                .enumerate()
                .filter_map(|(z, (node, row))| {
                    let t = node.terminal.as_ref()?;
                    // L1 leaves keep their exact checkdown value: the L1 solver and
                    // evaluator replace it, or correct it with sampled boards.
                    if t.active.len() == 3
                        && t.active.contains(&p)
                        && !covered.is_empty()
                        && covered[z] & (1 << p) != 0
                    {
                        return None;
                    }
                    // A static T3 marginal cannot recover blockers of a specific
                    // complete deal. Use the same joint sampling as larger pots.
                    if (t.active.len() >= 4
                        || (t.active.len() == 3
                            && (model.sample_three_way() || reach[z].ordered().is_some())))
                        && (t.active.contains(&p) || !model.game().is_chip_ev())
                    {
                        return Some((z, None));
                    }
                    if t.active.len() == 3 && t.active.contains(&p) {
                        let others: Vec<_> = t.active.iter().copied().filter(|&j| j != p).collect();
                        return Some((
                            z,
                            Some(ThreeItem {
                                node: z,
                                hero: p,
                                q: reach[z].active_rho(model, others[0]),
                                r: reach[z].active_rho(model, others[1]),
                                terms: ThreeTerms::new(&t.hero_payoffs(p)),
                                #[cfg(test)]
                                payoffs: t.hero_payoffs(p),
                            }),
                        ));
                    }
                    if !model.game().is_chip_ev() && !t.active.contains(&p) && t.active.len() >= 2 {
                        return None;
                    }
                    if t.active.len() == 2 && t.active.contains(&p) {
                        let payoff = t.hero_payoffs(p);
                        let other = t.active.iter().copied().find(|&j| j != p).unwrap();
                        if reach[z].ordered().is_some() {
                            super::ordered::heads_up(model, &reach[z], other, &payoff, row);
                            return None;
                        }
                        let rho = reach[z].active_rho(model, other);
                        // With `board_cards`: per rank and outcome, the payoff times how
                        // much more likely the rank is to come on the board.
                        let tilt: Option<[[f32; 3]; 13]> = reach[z]
                            .cards
                            .as_ref()
                            .filter(|_| !matches!(model.board, BoardGains::Off))
                            .map(|cards| {
                                cards
                                    .board
                                    .map(|x| std::array::from_fn(|o| (x * payoff[o]) as f32))
                            });
                        counts.values(row, &model.support[p], &rho, &payoff);
                        if let Some(tilt) = &tilt {
                            model.board.adjust(row, &model.support[p], &rho, tilt);
                        }
                        for &c in &model.support[p] {
                            row[c] *= reach[z].folded(tree.seats, &t.active, p, c);
                        }
                    } else {
                        for &c in &model.support[p] {
                            row[c] = t.payoffs[0][p] * reach[z].others(tree.seats, p, c);
                        }
                    }
                    None
                }),
        );
        for (z, terminal) in deferred.drain(..) {
            match terminal {
                Some(item) => three.push(item),
                None => sampled.extend(model.support[p].iter().map(|&c| (z, p, c))),
            }
        }
        if !model.game().is_chip_ev() {
            for (z, node) in tree.nodes.iter().enumerate() {
                if let Some(t) = &node.terminal
                    && !t.active.contains(&p)
                    && (t.active.len() == 2 || (t.active.len() == 3 && !model.sample_three_way()))
                {
                    let value = folded[z][p];
                    for &c in &model.support[p] {
                        seat_leaves[z][c] = reach[z].others(tree.seats, p, c) * value;
                    }
                }
            }
        }
    }
    let t2_seconds = start.elapsed().as_secs_f64();
    let start = Instant::now();
    if !three.is_empty() {
        let classes = &support;
        let mut outputs = Reused::take(&THREE_OUTPUTS);
        outputs.resize_with(classes.len(), Vec::new);
        // Results stay in the caller's pool; workers return their slabs to
        // their own pools. Count unfinished classes only to schedule the tail.
        let remaining = AtomicUsize::new(classes.len());
        classes
            .par_iter()
            .zip(outputs.par_iter_mut())
            .with_max_len(1)
            .try_for_each(|(&c, output)| -> Result<()> {
                let result = three_values_into(c, &three, tree, model, reach, output, &remaining);
                remaining.fetch_sub(1, Ordering::Relaxed);
                result
            })?;
        for (&c, output) in classes.iter().zip(outputs.iter_mut()) {
            for (z, p, v) in output.drain(..) {
                leaves[p][z][c] = v;
            }
        }
    }
    let t3_seconds = start.elapsed().as_secs_f64();
    let start = Instant::now();
    let mut groups: BTreeMap<(usize, usize, u64), Vec<usize>> = BTreeMap::new();
    for (z, p, c) in sampled.drain(..) {
        if (0..tree.seats).any(|j| j != p && reach[z].mass(j, c) == 0.0) {
            continue;
        }
        let t = tree.nodes[z].terminal.as_ref().unwrap();
        let mask = t.active.iter().fold(0_u64, |mask, &j| mask | (1 << j));
        groups.entry((p, c, mask)).or_default().push(z);
    }
    let mut reference = vec![[0.0_f64; 169]; tree.seats];
    if plan.min_samples.is_some() {
        for (&(p, c, _), nodes) in &groups {
            for &z in nodes {
                reference[p][c] = reference[p][c].max(opponent_mass(&reach[z], tree.seats, p, c));
            }
        }
    }
    let mut groups: Vec<_> = groups.into_iter().collect();
    // Longest estimated sampling work first. Only independent output rows are
    // reordered; each item's RNG prefix and payoff sum remain unchanged.
    groups.sort_by_cached_key(|((p, c, _), nodes)| {
        std::cmp::Reverse(
            nodes
                .iter()
                .map(|&z| {
                    plan.allocation(
                        opponent_mass(&reach[z], tree.seats, *p, *c),
                        reference[*p][*c],
                    ) * tree.nodes[z].terminal.as_ref().unwrap().active.len() as u64
                })
                .sum::<u64>(),
        )
    });
    // Folded-hero draws do not depend on the hero class. A terminal/hero can
    // have several adaptive prefix lengths, each shared across its classes.
    let folded_samples: Vec<_> = if model.game().is_chip_ev() {
        Vec::new()
    } else {
        (0..tree.nodes.len() * tree.seats)
            .map(|_| std::sync::Mutex::new(Vec::<(u64, f64)>::new()))
            .collect()
    };
    let samples: Vec<_> = groups
        .par_iter()
        .map(|((p, c, mask), nodes)| {
            let key = sample_key(
                *p,
                if *mask & (1 << *p) == 0 { 0 } else { *c },
                *mask,
                plan.seed,
            );
            let mut random_words = Reused::take(&RANDOM_WORDS);
            random_words.clear();
            random_words.extend((0..plan.samples).map(|s| {
                let mut rng = ChaCha8Rng::from_seed(key);
                rng.set_stream(s);
                std::array::from_fn(|_| rng.next_u32())
            }));
            nodes
                .iter()
                .map(|&z| {
                    let mass = opponent_mass(&reach[z], tree.seats, *p, *c);
                    let count = plan.allocation(mass, reference[*p][*c]);
                    let terminal = tree.nodes[z].terminal.as_ref().unwrap();
                    if !model.game().is_chip_ev() && !terminal.active.contains(p) {
                        let mut cached = folded_samples[z * tree.seats + *p]
                            .lock()
                            .map_err(|_| anyhow::anyhow!("folded sample cache poisoned"))?;
                        if let Some((_, value)) = cached.iter().find(|(n, _)| *n == count) {
                            return Ok(mass * value);
                        }
                        let value = sample_value(
                            terminal,
                            *p,
                            *c,
                            model,
                            &reach[z],
                            key,
                            &random_words[..count as usize],
                        )?;
                        cached.push((count, value));
                        Ok(mass * value)
                    } else {
                        sample_value(
                            terminal,
                            *p,
                            *c,
                            model,
                            &reach[z],
                            key,
                            &random_words[..count as usize],
                        )
                    }
                })
                .collect::<Result<Vec<_>>>()
        })
        .collect::<Result<_>>()?;
    for (((p, c, _), nodes), values) in groups.into_iter().zip(samples) {
        for (z, v) in nodes.into_iter().zip(values) {
            leaves[p][z][c] = v;
        }
    }
    let k4_seconds = start.elapsed().as_secs_f64();
    Ok(LeafValues {
        values: leaves,
        t2: t2_seconds,
        t3: t3_seconds,
        k4: k4_seconds,
    })
}

#[cfg(test)]
fn sample_value_reference(
    t: &Terminal,
    hero: usize,
    c: usize,
    model: &Model<'_>,
    reach: &Reach,
    key: [u8; 32],
    random_words: &[[u32; 64]],
) -> Result<f64> {
    let mass = reach.others(model.weights.len(), hero, c);
    if mass == 0.0 {
        return Ok(0.0);
    }
    let catalog = Classes::get();
    let folded_hero = !t.active.contains(&hero);
    let h = catalog.representative(c);
    let others: Vec<_> = t.active.iter().copied().filter(|&j| j != hero).collect();
    let cdfs: Vec<_> = others
        .iter()
        .map(|&j| {
            let mut sum = 0.0;
            reach
                .active_rho(model, j)
                .into_iter()
                .filter_map(|(d, r)| {
                    let count = if folded_hero {
                        catalog.n(d) as f64
                    } else {
                        f64::from(catalog.k(c, d))
                    };
                    let w = count * r;
                    if w == 0.0 {
                        None
                    } else {
                        sum += w;
                        Some((d, sum))
                    }
                })
                .collect::<Vec<_>>()
        })
        .collect();
    // Item-local cache avoids serializing parallel sampling on a terminal lock.
    let mut cache = t
        .cache
        .read()
        .map_err(|_| anyhow::anyhow!("ordering cache poisoned"))?
        .clone();
    let mut total = 0.0;
    for (s, words) in random_words.iter().enumerate() {
        let mut rng = SampleRng {
            words,
            position: 0,
            key,
            stream: s as u64,
            tail: None,
        };
        let mut combos = [h; 9];
        let mut dead = if folded_hero {
            0
        } else {
            catalog.combo_mask(h)
        };
        for (a, cdf) in cdfs.iter().enumerate() {
            let draw = rng.r#gen::<f64>() * cdf.last().unwrap().1;
            let d = cdf[cdf
                .partition_point(|&(_, end)| end <= draw)
                .min(cdf.len() - 1)]
            .0;
            let live = if folded_hero {
                catalog.combos(d)
            } else {
                &model.live[c][d]
            };
            let v = live[rng.gen_range(0..live.len())];
            combos[others[a]] = v;
            dead |= catalog.combo_mask(v);
        }
        let board: [Card; 5] = std::array::from_fn(|_| {
            loop {
                let i = rng.gen_range(0..52_u8);
                let bit = 1_u64 << i;
                if dead & bit == 0 {
                    dead |= bit;
                    break Card::from_index(i);
                }
            }
        });
        let mut ranks = [0; 9];
        for (i, &j) in t.active.iter().enumerate() {
            ranks[i] = rank_of(board.into_iter().chain(catalog.cards(combos[j]))).0;
        }
        let mut pattern = 0_u64;
        for (i, &rank) in ranks[..t.active.len()].iter().enumerate() {
            let order = ranks[..t.active.len()]
                .iter()
                .filter(|&&r| r < rank)
                .count() as u64
                + 1;
            pattern |= order << (4 * i);
        }
        if let std::collections::hash_map::Entry::Vacant(entry) = cache.entry(pattern) {
            let ordering: Vec<_> = (0..t.active.len())
                .map(|i| ((pattern >> (4 * i)) & 15) as u16)
                .collect();
            let u = t.ranked(model.game(), &ordering)?;
            for (j, &utility) in u.iter().enumerate() {
                if model.game().is_chip_ev() && !t.active.contains(&j) {
                    ensure!(
                        utility == t.payoffs[0][j],
                        "folded payoff depends on ordering"
                    );
                }
            }
            let mut payoff = [0.0; 9];
            payoff[..u.len()].copy_from_slice(&u);
            entry.insert(payoff);
        }
        total += cache[&pattern][hero];
    }
    t.cache
        .write()
        .map_err(|_| anyhow::anyhow!("ordering cache poisoned"))?
        .extend(cache);
    // For the model-plan regression words.len() is exactly model K4 samples.
    Ok(mass * (total / random_words.len() as f64))
}

#[cfg(test)]
pub(crate) struct SampleReference {
    pub node: usize,
    pub hero: usize,
    pub class: usize,
    pub samples: u64,
    pub value: f64,
}

/// Independent item-by-item reference, without production groups or allocation.
/// A model plan runs exactly the original fixed-budget computation; scaled plans
/// independently select the stream prefix and its normalization.
#[cfg(test)]
pub(crate) fn k4_reference(
    tree: &Tree,
    model: &Model<'_>,
    reach: &[Reach],
    plan: K4Plan,
) -> Result<Vec<SampleReference>> {
    let mut output = Vec::new();
    for (z, node) in tree.nodes.iter().enumerate() {
        let Some(t) = &node.terminal else { continue };
        if t.active.len() < 4 {
            continue;
        }
        let mask = t.active.iter().fold(0, |mask, &j| mask | (1 << j));
        for p in (0..tree.seats).filter(|p| t.active.contains(p) || !model.game().is_chip_ev()) {
            for &c in &model.support[p] {
                let mass: f64 = (0..tree.seats)
                    .filter(|&j| j != p)
                    .map(|j| reach[z].mass(j, c))
                    .product();
                let samples = if let Some(min) = plan.min_samples {
                    let maximum = tree
                        .nodes
                        .iter()
                        .enumerate()
                        .filter(|(_, node)| {
                            node.terminal.as_ref().is_some_and(|t| {
                                t.active.len() >= 4
                                    && (t.active.contains(&p) || !model.game().is_chip_ev())
                            })
                        })
                        .map(|(node, _)| {
                            (0..tree.seats)
                                .filter(|&j| j != p)
                                .map(|j| reach[node].mass(j, c))
                                .product::<f64>()
                        })
                        .fold(0.0, f64::max);
                    ((plan.samples as f64 * mass / maximum).ceil() as u64).clamp(min, plan.samples)
                } else {
                    plan.samples
                };
                let key = sample_key(
                    p,
                    if t.active.contains(&p) { c } else { 0 },
                    mask,
                    plan.seed,
                );
                let words: Vec<_> = (0..samples)
                    .map(|sample| {
                        let mut rng = ChaCha8Rng::from_seed(key);
                        rng.set_stream(sample);
                        std::array::from_fn(|_| rng.next_u32())
                    })
                    .collect();
                output.push(SampleReference {
                    node: z,
                    hero: p,
                    class: c,
                    samples,
                    value: sample_value_reference(t, p, c, model, &reach[z], key, &words)?,
                });
            }
        }
    }
    Ok(output)
}
