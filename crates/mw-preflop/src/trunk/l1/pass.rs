use super::{
    Board, BucketSource, Subtree,
    cards::{Q, Strength},
    tree::StreetBoundary,
};
use crate::input::invalid;
use crate::trunk::scratch::Reused;
use crate::trunk::{
    classes::Classes,
    l0::{Model, Terminal, Tree, eval::Reach, ordered::Ordered, solve::Discounts},
};
#[cfg(any(test, feature = "research"))]
use anyhow::Context;
use anyhow::{Result, ensure};
use nlh::NUM_COMBOS;
use nlh::class_of_combo as class;
#[cfg(any(test, feature = "research"))]
use rayon::prelude::*;
use std::cell::RefCell;
#[cfg(any(test, feature = "research"))]
use std::io::{BufReader, BufWriter, Read, Write};

mod ordered;
pub(super) use ordered::Matchups;

/// The strategy layout is too large to represent or allocate.
#[derive(Debug, thiserror::Error)]
#[error("{0}")]
pub struct LayoutOverflow(pub(crate) &'static str);

thread_local! {
    static SCRATCH: RefCell<Vec<Scratch>> = const { RefCell::new(Vec::new()) };
    static ROWS: RefCell<Vec<Vec<f64>>> = const { RefCell::new(Vec::new()) };
    static INPUTS: RefCell<Vec<Combos>> = const { RefCell::new(Vec::new()) };
}

pub(crate) fn scratch() -> Reused<Scratch> {
    Reused::take(&SCRATCH)
}

#[derive(Clone, Debug)]
pub struct LeafStrategy {
    pub terminal: usize,
    /// The leaf's card mapping (`BucketSource::leaf_variant`; 0 = the source's).
    pub variant: usize,
    pub offsets: Vec<usize>,
    pub regrets: Vec<f64>,
    pub sums: Vec<f64>,
}

#[derive(Clone, Debug)]
pub struct Strategies {
    pub leaves: Vec<LeafStrategy>,
    pub nodes: usize,
    pub slots: usize,
}

/// The sizes of a full `Strategies` layout (`Strategies::layout`).
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Layout {
    /// Postflop decision nodes over all leaves.
    pub decisions: usize,
    pub slots: usize,
    /// Each leaf's slots, in trunk terminal order.
    pub leaf_slots: Vec<usize>,
    /// Larger of the two players' update arenas, in the same terminal order.
    pub leaf_update_slots: Vec<usize>,
}

impl Layout {
    pub fn leaves(&self) -> usize {
        self.leaf_slots.len()
    }

    /// The summed slots of the `n` largest leaves.
    pub fn largest_leaves(&self, n: usize) -> usize {
        let mut slots = self.leaf_slots.clone();
        slots.sort_unstable_by(|a, b| b.cmp(a));
        slots.iter().take(n).sum()
    }

    /// Evaluation keeps each active leaf's chunk results until reduction.
    /// Each chunk holds two halves of sigma, beta and four moments, or
    /// folded-seat values and sums.
    pub(crate) fn evaluation_buffer_bytes(&self, threads: usize, seats: usize, boards: u32) -> u64 {
        let active = self.leaves().min(threads) as u64;
        let row = size_of::<[f64; 169]>();
        let chunk = (12 * row).max(2 * (seats * row + size_of::<FoldedSums>()));
        active
            .saturating_mul((boards as usize).div_ceil(CHUNK) as u64)
            .saturating_mul(chunk as u64)
    }

    /// The f64 slots of the training buffers `threads` workers hold at once
    /// with `boards` boards per leaf. A worker trains one leaf at a time: it
    /// keeps two hero-only buffers per chunk until reduction, and full
    /// profiles for both seats. Bound the two maxima independently.
    pub fn training_buffer_slots(&self, threads: usize, boards: usize) -> usize {
        let mut updates = self.leaf_update_slots.clone();
        updates.sort_unstable_by(|a, b| b.cmp(a));
        let largest: usize = updates.iter().take(threads).sum();
        boards
            .div_ceil(CHUNK)
            .saturating_mul(2)
            .saturating_mul(largest)
            .saturating_add(LEAF_POOL.saturating_mul(self.largest_leaves(threads)))
    }
}

#[cfg(any(test, feature = "research"))]
fn leaf_layout(leaf: &LeafStrategy) -> [u8; 32] {
    let mut hash = blake3::Hasher::new();
    for offset in &leaf.offsets {
        hash.update(&(*offset as u64).to_le_bytes());
    }
    *hash.finalize().as_bytes()
}

impl Strategies {
    pub fn new(tree: &Tree, source: &dyn BucketSource) -> Self {
        Self::new_for(tree, source, None)
    }

    /// `new` with accumulators only at the leaves in `keep` (trunk terminal
    /// ids; `None` = every leaf). The other leaves keep their layout but hold
    /// no accumulators: they cannot be trained or played, `slots` counts only
    /// the kept leaves, and a saved average records them with no sums.
    pub fn new_for(tree: &Tree, source: &dyn BucketSource, keep: Option<&[usize]>) -> Self {
        Self::try_new_for(tree, source, keep).expect("invalid L1 strategy layout")
    }

    pub(super) fn try_new_for(
        tree: &Tree,
        source: &dyn BucketSource,
        keep: Option<&[usize]>,
    ) -> Result<Self> {
        let mut leaves = Vec::new();
        let layout = Self::plan(tree, source, Some(&mut leaves))?;
        let mut slots = 0;
        for (leaf, size) in leaves.iter_mut().zip(layout.leaf_slots) {
            if keep.is_none_or(|k| k.contains(&leaf.terminal)) {
                slots += size;
                leaf.regrets.resize(size, 0.0);
                leaf.sums.resize(size, 0.0);
            }
        }
        Ok(Self {
            leaves,
            nodes: layout.decisions,
            slots,
        })
    }

    /// The sizes of `new`'s full layout, without allocating it.
    pub fn layout(tree: &Tree, source: &dyn BucketSource) -> Result<Layout> {
        Self::plan(tree, source, None)
    }

    /// Preflight and allocation use the same checked offsets. No accumulators
    /// are allocated until every leaf and the combined size have passed.
    fn plan(
        tree: &Tree,
        source: &dyn BucketSource,
        mut leaves: Option<&mut Vec<LeafStrategy>>,
    ) -> Result<Layout> {
        super::spec::validate_counts(source)?;
        let mut layout = Layout::default();
        for (terminal, n) in tree.nodes.iter().enumerate() {
            let Some(t) = n.terminal.as_ref().and_then(|t| t.joint()) else {
                continue;
            };
            let variant = source.leaf_variant(terminal);
            let source: &dyn BucketSource = if variant > 0 {
                &source.variants()[variant - 1]
            } else {
                source
            };
            let mut offsets = Vec::with_capacity(if leaves.is_some() { t.nodes.len() } else { 0 });
            let mut leaf_slots = 0usize;
            let mut actor_slots = [0usize; 2];
            for n in &t.nodes {
                if leaves.is_some() {
                    offsets.push(leaf_slots);
                }
                if let Some(actor) = n.actor {
                    layout.decisions += 1;
                    let count = source.count(n.street);
                    ensure!(
                        count > 0,
                        invalid(
                            "solver.leaves",
                            format!("invalid L1 bucket count at leaf {terminal}")
                        )
                    );
                    leaf_slots = count
                        .checked_mul(n.children.len())
                        .and_then(|slots| leaf_slots.checked_add(slots))
                        .ok_or(LayoutOverflow("L1 leaf layout overflow"))?;
                    actor_slots[actor] += count * n.children.len();
                }
            }
            ensure!(
                leaf_slots <= isize::MAX as usize / size_of::<f64>(),
                LayoutOverflow("L1 leaf storage size overflow")
            );
            layout.slots = layout
                .slots
                .checked_add(leaf_slots)
                .ok_or(LayoutOverflow("L1 layout overflow"))?;
            layout.leaf_slots.push(leaf_slots);
            layout
                .leaf_update_slots
                .push(actor_slots[0].max(actor_slots[1]));
            if let Some(leaves) = &mut leaves {
                leaves.push(LeafStrategy {
                    terminal,
                    variant,
                    offsets,
                    regrets: Vec::new(),
                    sums: Vec::new(),
                });
            }
        }
        Ok(layout)
    }
}

#[cfg(any(test, feature = "research"))]
impl Strategies {
    /// Save only the average accumulators, with a checksum over the header and payload.
    pub fn write_average(&self, tree: &Tree, out: &mut impl Write) -> Result<()> {
        let mut out = BufWriter::new(out);
        let mut hash = blake3::Hasher::new();
        let mut write = |bytes: &[u8]| -> Result<()> {
            out.write_all(bytes)?;
            hash.update(bytes);
            Ok(())
        };
        write(b"P2L1AVG2")?;
        write(&tree.game_fingerprint)?;
        write(&(self.leaves.len() as u64).to_le_bytes())?;
        write(&(self.slots as u64).to_le_bytes())?;
        for leaf in &self.leaves {
            write(&(leaf.terminal as u64).to_le_bytes())?;
            write(&(leaf.sums.len() as u64).to_le_bytes())?;
            write(&leaf_layout(leaf))?;
        }
        for leaf in &self.leaves {
            for value in &leaf.sums {
                write(&value.to_le_bytes())?;
            }
        }
        out.write_all(hash.finalize().as_bytes())?;
        out.flush()?;
        Ok(())
    }

    /// Load into storage built for the same tree and bucket source. Failed
    /// validation leaves all accumulators unchanged; regrets are never modified.
    pub fn read_average(&mut self, tree: &Tree, input: &mut impl Read) -> Result<()> {
        self.read_average_of(tree, None, input)
    }

    /// `read_average` of only leaf `terminal`, into storage built by `new_for`
    /// with that leaf kept. The saved average's other leaves may hold sums or
    /// none (an average of `new_for` storage); they are checked and skipped.
    #[cfg(any(test, feature = "research"))]
    pub fn read_average_leaf(
        &mut self,
        tree: &Tree,
        terminal: usize,
        input: &mut impl Read,
    ) -> Result<()> {
        ensure!(
            self.leaves.iter().any(|l| l.terminal == terminal),
            "node {terminal} is not an L1 leaf"
        );
        self.read_average_of(tree, Some(terminal), input)
    }

    fn read_average_of(
        &mut self,
        tree: &Tree,
        only: Option<usize>,
        input: &mut impl Read,
    ) -> Result<()> {
        fn read<const N: usize>(
            input: &mut impl Read,
            hash: &mut blake3::Hasher,
        ) -> Result<[u8; N]> {
            let mut bytes = [0; N];
            input
                .read_exact(&mut bytes)
                .context("truncated L1 average or read error")?;
            hash.update(&bytes);
            Ok(bytes)
        }
        let mut input = BufReader::new(input);
        let mut hash = blake3::Hasher::new();
        ensure!(
            &read::<8>(&mut input, &mut hash)? == b"P2L1AVG2",
            "wrong L1 average magic"
        );
        ensure!(
            read::<32>(&mut input, &mut hash)? == tree.game_fingerprint,
            "L1 average game fingerprint mismatch"
        );
        ensure!(
            u64::from_le_bytes(read(&mut input, &mut hash)?) == self.leaves.len() as u64,
            "L1 average leaf count mismatch"
        );
        let slots = u64::from_le_bytes(read(&mut input, &mut hash)?);
        ensure!(
            only.is_some() || slots == self.slots as u64,
            "L1 average slots mismatch"
        );
        let mut lengths = Vec::with_capacity(self.leaves.len());
        for (i, leaf) in self.leaves.iter().enumerate() {
            ensure!(
                u64::from_le_bytes(read(&mut input, &mut hash)?) == leaf.terminal as u64,
                "L1 average leaf {i} terminal mismatch"
            );
            let length = u64::from_le_bytes(read(&mut input, &mut hash)?);
            let layout = read::<32>(&mut input, &mut hash)?;
            ensure!(
                only.is_some_and(|z| z != leaf.terminal) || layout == leaf_layout(leaf),
                "L1 average leaf {i} layout mismatch"
            );
            ensure!(
                only.is_some_and(|z| z != leaf.terminal) || length == leaf.sums.len() as u64,
                "L1 average leaf {i} sums length mismatch"
            );
            lengths.push(length);
        }
        ensure!(
            lengths.iter().sum::<u64>() == slots,
            "L1 average slots mismatch"
        );
        // Stage only decoded sums, rather than a second copy of the binary file.
        let mut sums = Vec::with_capacity(self.leaves.len());
        for (leaf, &length) in self.leaves.iter().zip(&lengths) {
            let keep = only.is_none_or(|z| z == leaf.terminal);
            let mut values = Vec::with_capacity(if keep { leaf.sums.len() } else { 0 });
            for _ in 0..length {
                let value = f64::from_le_bytes(read(&mut input, &mut hash)?);
                if keep {
                    values.push(value);
                }
            }
            sums.push(keep.then_some(values));
        }
        let mut checksum = [0; 32];
        input
            .read_exact(&mut checksum)
            .context("truncated L1 average checksum")?;
        ensure!(
            checksum == *hash.finalize().as_bytes(),
            "L1 average hash mismatch"
        );
        ensure!(
            input.read(&mut [0; 1])? == 0,
            "trailing bytes in L1 average"
        );
        for (leaf, values) in self.leaves.iter_mut().zip(sums) {
            if let Some(values) = values {
                leaf.sums = values;
            }
        }
        Ok(())
    }

    /// Copy a saved average whose only difference from one of `tree` is the
    /// game fingerprint (a tree written under an older fingerprint scheme),
    /// stamping `tree`'s fingerprint and a new checksum. Everything else is
    /// validated as in `read_average`; an error may leave `out` partial.
    /// Returns the replaced fingerprint. The caller must establish that the
    /// trees are equal: the leaf and slot layout is the only check here.
    pub fn rebind_average(
        &self,
        tree: &Tree,
        input: &mut impl Read,
        out: &mut impl Write,
    ) -> Result<[u8; 32]> {
        let mut input = BufReader::new(input);
        let mut out = BufWriter::new(out);
        let mut old_hash = blake3::Hasher::new();
        let mut new_hash = blake3::Hasher::new();
        let mut copy = |bytes: &[u8], written: &[u8]| -> Result<()> {
            old_hash.update(bytes);
            new_hash.update(written);
            out.write_all(written)?;
            Ok(())
        };
        let mut header = vec![0; 56 + 48 * self.leaves.len()];
        input
            .read_exact(&mut header)
            .context("truncated L1 average or read error")?;
        ensure!(&header[..8] == b"P2L1AVG2", "wrong L1 average magic");
        let old: [u8; 32] = header[8..40].try_into().unwrap();
        let word = |at: usize| u64::from_le_bytes(header[at..at + 8].try_into().unwrap());
        ensure!(
            word(40) == self.leaves.len() as u64,
            "L1 average leaf count mismatch"
        );
        ensure!(word(48) == self.slots as u64, "L1 average slots mismatch");
        for (i, leaf) in self.leaves.iter().enumerate() {
            ensure!(
                word(56 + 48 * i) == leaf.terminal as u64,
                "L1 average leaf {i} terminal mismatch"
            );
            ensure!(
                word(64 + 48 * i) == leaf.sums.len() as u64,
                "L1 average leaf {i} sums length mismatch"
            );
            ensure!(
                header[72 + 48 * i..104 + 48 * i] == leaf_layout(leaf),
                "L1 average leaf {i} layout mismatch"
            );
        }
        let mut stamped = header.clone();
        stamped[8..40].copy_from_slice(&tree.game_fingerprint);
        copy(&header, &stamped)?;
        let mut left = self.slots * 8;
        let mut chunk = vec![0; left.min(1 << 20)];
        while left > 0 {
            let n = left.min(chunk.len());
            input
                .read_exact(&mut chunk[..n])
                .context("truncated L1 average or read error")?;
            copy(&chunk[..n], &chunk[..n])?;
            left -= n;
        }
        let mut checksum = [0; 32];
        input
            .read_exact(&mut checksum)
            .context("truncated L1 average checksum")?;
        ensure!(
            checksum == *old_hash.finalize().as_bytes(),
            "L1 average hash mismatch"
        );
        ensure!(
            input.read(&mut [0; 1])? == 0,
            "trailing bytes in L1 average"
        );
        out.write_all(new_hash.finalize().as_bytes())?;
        out.flush()?;
        Ok(old)
    }

    pub fn storage_bytes(&self) -> usize {
        self.slots * 16
    }
}

impl LeafStrategy {
    /// A pass reads the full strategy, but only writes the updating player's rows.
    /// Keep the full offsets (and checkpoint layout) independent of this scratch map.
    pub(super) fn update_offsets(&self, tree: &Subtree, hero: usize) -> (Vec<usize>, usize) {
        let mut slots = 0;
        let offsets = tree
            .nodes
            .iter()
            .enumerate()
            .map(|(z, node)| {
                let start = slots;
                if node.actor.map(|i| tree.active[i]) == Some(hero) {
                    slots += self
                        .offsets
                        .get(z + 1)
                        .copied()
                        .unwrap_or(self.regrets.len())
                        - self.offsets[z];
                }
                start
            })
            .collect();
        (offsets, slots)
    }

    pub(crate) fn profile(&self, tree: &Subtree, average: bool) -> Reused<Vec<f64>> {
        let mut rows = Reused::take_bounded(&ROWS, LEAF_POOL, Vec::new);
        rows.resize(self.regrets.len(), 0.0);
        let source = if average { &self.sums } else { &self.regrets };
        for (z, n) in tree.nodes.iter().enumerate() {
            if n.actor.is_none() {
                continue;
            }
            let start = self.offsets[z];
            let end = self.offsets.get(z + 1).copied().unwrap_or(rows.len());
            let out = &mut rows[start..end];
            if !tree.plays_street(n.street) {
                out.fill(0.0);
                continue;
            }
            let input = &source[start..end];
            match n.children.len() {
                2 => normalize_rows(input, out, 2),
                3 => normalize_rows(input, out, 3),
                4 => normalize_rows(input, out, 4),
                k => normalize_rows(input, out, k),
            }
        }
        rows
    }
}

#[inline(always)]
fn normalize_rows(source: &[f64], rows: &mut [f64], width: usize) {
    let uniform = 1.0 / width as f64;
    for (out, input) in rows.chunks_exact_mut(width).zip(source.chunks_exact(width)) {
        let sum: f64 = input.iter().map(|&r| r.max(0.0)).sum();
        if sum > 0.0 {
            for (a, &r) in out.iter_mut().zip(input) {
                *a = r.max(0.0) / sum;
            }
        } else {
            out.fill(uniform);
        }
    }
}

/// Boards per parallel task. Chunks are fixed and summed in order, so results
/// do not depend on the thread count; up to one chunk keeps the sequential
/// summation order.
pub(crate) const CHUNK: usize = 8;

/// Values a worker's pool keeps of the buffers sized like a leaf's strategy.
pub(crate) const LEAF_POOL: usize = 2;

/// Per-depth slabs, grown to the deepest leaf tree and reused across boards and
/// leaves and jobs via a thread-local pool. A pass walks the tree depth first,
/// so it only touches the slabs along one path: a few hundred KB instead of every node's
/// combo arrays, which kept the pass waiting on memory.
#[derive(Default)]
pub(crate) struct Scratch {
    /// The opponent's and hero's reach per depth, `[depth][combo]`.
    opponent: Vec<f64>,
    own: Vec<f64>,
    /// Optional mapping reaches, with the same depth offsets and sharing.
    map_opponent: Vec<f64>,
    map_own: Vec<f64>,
    /// Values per depth and action, `[depth][action][combo]`: a node's
    /// children leave theirs one depth below it. The root's are the first
    /// `NUM_COMBOS`, which is all callers read.
    pub(crate) values: Vec<f64>,
    pub(crate) best: Vec<f64>,
    checkdown: Vec<f64>,
    /// The opponent's total mass per depth, valid while `fresh`: terminals
    /// that share an opponent slab (a hero's fold and call, say) sum it once.
    totals: Vec<Mass>,
    fresh: Vec<bool>,
    matchups: Matchups,
    ordered_totals: Vec<[f64; 3]>,
    compact_opponent: Vec<f64>,
    /// Relative buckets per depth, `[depth][combo]`, for the node being visited.
    mapped: Vec<u32>,
}

/// Buckets each live combo by the mid-point of its equal-strength group in the
/// actor's reach-weighted strength distribution (with no reach, by position),
/// crossed with the combo's class.
#[cfg(test)]
pub(crate) fn relative_buckets(strength: &Strength, reach: &[f64], out: &mut [u32]) {
    relative_leaf_buckets(strength, 0, reach, None, out);
}

/// `relative_buckets` at a leaf with this card variant
/// (`LeafStrategy::variant`). Where the street has opponent levels
/// (`Strength::opponent`), `opponent` is the reach of the actor's opponent
/// at the node, and each combo's level is its showdown equity against it.
pub(crate) fn relative_leaf_buckets(
    strength: &Strength,
    variant: usize,
    reach: &[f64],
    opponent: Option<&[f64]>,
    out: &mut [u32],
) {
    if let Some(levels) = &strength.opponent {
        let opponent = opponent.expect("opponent levels need the opponent's reach at the node");
        if levels.showdown.is_none() {
            equity_levels::<true>(strength, levels, variant, reach, opponent, out);
        } else {
            percentile_buckets(strength, variant, reach, out);
            equity_levels::<false>(strength, levels, variant, reach, opponent, out);
        }
    } else {
        percentile_buckets(strength, variant, reach, out);
    }
}

/// Replaces each live combo's strength level by equal ranges of its showdown
/// equity on the board so far (ties half) against `opponent`, among the
/// opponent combos sharing no card with it, with the variant's number of
/// levels; a combo no opponent combo can meet keeps its strength-table level
/// on that scale.
fn equity_levels<const RANK: bool>(
    strength: &Strength,
    levels: &super::cards::OpponentLevels,
    variant: usize,
    reach: &[f64],
    opponent: &[f64],
    out: &mut [u32],
) {
    // In the product's default mapping the level is a bit field. Choose its
    // decoder once per sweep, not once per combo. Other class layouts keep the
    // same integer division as before.
    if levels.levels.is_power_of_two() && levels.stride.is_power_of_two() {
        equity_level_sweep::<true, RANK>(strength, levels, variant, reach, opponent, out, None);
    } else {
        equity_level_sweep::<false, RANK>(strength, levels, variant, reach, opponent, out, None);
    }
}

// Two-action updates use the same arithmetic whether the values come from
// child planes or directly from the river classification sweep.
#[inline]
fn update_pair(
    [p, q]: [f64; 2],
    [left, right]: [f64; 2],
    regret: &mut [f64; 2],
    sum: &mut [f64; 2],
    cf: f64,
    avg: f64,
) -> f64 {
    let value = (0.0 + left * p) + right * q;
    regret[0] += cf * (left - value);
    regret[1] += cf * (right - value);
    sum[0] += avg * p;
    sum[1] += avg * q;
    value
}

struct RiverPair<'a> {
    rows: &'a [[f64; 2]],
    regrets: &'a mut [[f64; 2]],
    sums: &'a mut [[f64; 2]],
    scale: &'a [f64],
    dest: &'a mut [f64],
    weight: f64,
    fold: f64,
    win: f64,
    tie: f64,
    lose: f64,
}

// On the river the two ranks have identical tie groups. Sum the actor's
// percentile weights in the same order as percentile_buckets, alongside the
// opponent's compatible mass, and write each complete bucket only once.
fn equity_level_sweep<const PACKED: bool, const RANK: bool>(
    strength: &Strength,
    levels: &super::cards::OpponentLevels,
    variant: usize,
    reach: &[f64],
    opponent: &[f64],
    out: &mut [u32],
    mut pair: Option<RiverPair<'_>>,
) {
    debug_assert!(pair.is_none() || RANK);
    let n = if variant > 0 {
        levels.variants[variant - 1]
    } else {
        levels.levels
    };
    let catalog = Classes::get();
    let base = levels.levels;
    let stride = levels.stride;
    let stride_shift = stride.trailing_zeros();
    // A variant divides the base level count, so both are powers of two here.
    let variant_shift = if PACKED {
        base.trailing_zeros() - n.trailing_zeros()
    } else {
        0
    };
    let (order, groups) = levels
        .showdown
        .as_ref()
        .map_or((&strength.order, &strength.groups), |(order, groups)| {
            (order, groups)
        });
    let (count, classes, shift) = percentile_layout(strength, variant);
    let mut total = 0.;
    let mut all = Mass::default();
    for &h in order {
        all.add(catalog, h, opponent[h]);
        if RANK {
            total += reach[h];
        }
    }
    let live = order.len() as f64;
    let prior = strength.prior / live;
    let mut cumulative = 0.;
    let mut below = Mass::default();
    for &(start, end) in groups {
        let mut tie = Mass::default();
        let mut group = 0.;
        for &h in &order[start..end] {
            tie.add(catalog, h, opponent[h]);
            if RANK {
                group += reach[h] + prior;
            }
        }
        let bucket = if RANK {
            let x = if total > 0. {
                (cumulative + 0.5 * group) / (total + strength.prior)
            } else {
                (start + end) as f64 * 0.5 / live
            };
            cumulative += group;
            ((x * count as f64) as usize).min(count - 1) * classes
        } else {
            0
        };
        for &h in &order[start..end] {
            // `disjoint` removes the combo's own weight twice; add it back
            // where the sum holds it.
            let met = all.disjoint(catalog, h) + opponent[h];
            let class = strength.class[h] as usize;
            let old = if PACKED {
                (class >> stride_shift) & (base - 1)
            } else {
                class / stride % base
            };
            let won = below.disjoint(catalog, h);
            let tied = tie.disjoint(catalog, h) + opponent[h];
            let level = if met > 0.0 {
                let equity = (won + 0.5 * tied) / met;
                ((equity * n as f64) as usize).min(n - 1)
            } else if PACKED {
                old >> variant_shift
            } else {
                old * n / base
            };
            // A variant's intermediate may leave the u32 range; the result does not.
            let initial = if RANK {
                (bucket + class).wrapping_add_signed(shift) as u32
            } else {
                out[h]
            };
            let mapped = initial
                .wrapping_add((level * stride) as u32)
                .wrapping_sub((old * stride) as u32);
            if let Some(pair) = &mut pair {
                let i = mapped as usize;
                let fold = met * pair.fold;
                let call = pair.win * won + pair.tie * tied + pair.lose * (met - won - tied);
                pair.dest[h] = update_pair(
                    pair.rows[i],
                    [fold, call],
                    &mut pair.regrets[i],
                    &mut pair.sums[i],
                    pair.weight * pair.scale[h],
                    pair.weight * reach[h],
                );
            } else {
                out[h] = mapped;
            }
        }
        below.absorb(&tie);
    }
}

fn percentile_layout(strength: &Strength, variant: usize) -> (usize, usize, isize) {
    if variant > 0 {
        strength.variants[variant - 1]
    } else {
        (strength.count, strength.classes, 0)
    }
}

fn percentile_buckets(strength: &Strength, variant: usize, reach: &[f64], out: &mut [u32]) {
    let (n, classes, shift) = percentile_layout(strength, variant);
    let class = &strength.class;
    let total: f64 = strength.order.iter().map(|&h| reach[h]).sum();
    let count = n as f64;
    let live = strength.order.len() as f64;
    let mass = strength.prior;
    if mass > 0.0 && total > 0.0 {
        let prior = mass / live;
        let total = total + mass;
        let mut below = 0.0;
        for &(start, end) in &strength.groups {
            let group: f64 = strength.order[start..end]
                .iter()
                .map(|&h| reach[h] + prior)
                .sum();
            let x = (below + 0.5 * group) / total;
            let bucket = ((x * count) as usize).min(n - 1) * classes;
            for &h in &strength.order[start..end] {
                out[h] = (bucket + class[h] as usize).wrapping_add_signed(shift) as u32;
            }
            below += group;
        }
        return;
    }
    // Keep the original arithmetic at prior 0. With zero reach, the uniform
    // prior has exactly these positional mid-points; avoid rounding their sums.
    let mut below = 0.0;
    for &(start, end) in &strength.groups {
        let group: f64 = strength.order[start..end].iter().map(|&h| reach[h]).sum();
        let x = if total > 0.0 {
            (below + 0.5 * group) / total
        } else {
            (start + end) as f64 * 0.5 / live
        };
        let bucket = ((x * count) as usize).min(n - 1) * classes;
        for &h in &strength.order[start..end] {
            out[h] = (bucket + class[h] as usize).wrapping_add_signed(shift) as u32;
        }
        below += group;
    }
}

/// One pass's inputs and its slab layout.
struct Walk<'p, 'a> {
    pass: &'p Pass<'a>,
    update_offsets: &'p [usize],
    local: usize,
    payoff_seat: usize,
    /// The most actions at any node of the tree: the stride of a depth's values.
    width: usize,
}

/// The opponent's reach summed over combos, in total and per card. Plain sums:
/// a compensated sum chains about four dependent operations per combo, and
/// over a board's 1,081 combos the rounding error of a plain sum is far below
/// what the Monte Carlo boards resolve.
#[derive(Clone, Copy)]
struct Mass {
    total: f64,
    cards: [f64; 52],
}

impl Default for Mass {
    fn default() -> Self {
        Self {
            total: 0.0,
            cards: [0.0; 52],
        }
    }
}

impl Mass {
    /// The opponent's reach summed over the board's live combos.
    fn of(board: &Board, catalog: &Classes, opponent: &[f64]) -> Self {
        let mut total = Self::default();
        for &h in &board.sorted {
            total.add(catalog, h, opponent[h]);
        }
        total
    }
    fn add(&mut self, catalog: &Classes, h: usize, value: f64) {
        self.total += value;
        for c in catalog.cards(h) {
            self.cards[c.index()] += value;
        }
    }
    fn disjoint(&self, catalog: &Classes, h: usize) -> f64 {
        let [a, b] = catalog.cards(h);
        self.total - self.cards[a.index()] - self.cards[b.index()]
    }
    fn absorb(&mut self, other: &Mass) {
        self.total += other.total;
        for (a, b) in self.cards.iter_mut().zip(&other.cards) {
            *a += b;
        }
    }
}

pub(crate) fn terminal_values(
    board: &Board,
    opponent: &[f64],
    payoffs: &[Vec<f64>],
    hero: usize,
    local: usize,
    output: &mut [f64],
) {
    let catalog = Classes::get();
    let total = Mass::of(board, catalog, opponent);
    settle(
        board, catalog, &total, opponent, payoffs, hero, local, output,
    );
}

/// [`terminal_values`] given the opponent's total mass.
#[allow(clippy::too_many_arguments)]
fn settle(
    board: &Board,
    catalog: &Classes,
    total: &Mass,
    opponent: &[f64],
    payoffs: &[Vec<f64>],
    hero: usize,
    local: usize,
    output: &mut [f64],
) {
    output.fill(0.0);
    if payoffs.len() == 1 {
        for &h in &board.sorted {
            output[h] = (total.disjoint(catalog, h) + opponent[h]) * payoffs[0][hero];
        }
        return;
    }
    let win = payoffs[if local == 0 { 0 } else { 2 }][hero];
    let tie = payoffs[1][hero];
    let lose = payoffs[if local == 0 { 2 } else { 0 }][hero];
    let mut lower = Mass::default();
    for &(start, end) in &board.groups {
        let mut equal = Mass::default();
        for &h in &board.sorted[start..end] {
            equal.add(catalog, h, opponent[h]);
        }
        for &h in &board.sorted[start..end] {
            let w = lower.disjoint(catalog, h);
            let t = equal.disjoint(catalog, h) + opponent[h];
            let l = total.disjoint(catalog, h) + opponent[h] - w - t;
            output[h] = win * w + tie * t + lose * l;
        }
        lower.total += equal.total;
        for (sum, &value) in lower.cards.iter_mut().zip(&equal.cards) {
            *sum += value;
        }
    }
}

/// Evaluates an entered decision on one sampled board. `cards` contains the
/// betting state, the public cards *before* the next card is dealt, and the
/// sampled runout. Reaches are (hero, opponent), in combo index order, and
/// include entries and action probabilities before the boundary. Only combos
/// in `board.tracked(entered.street.index() - 2)` have valid reaches. Informed
/// best response supplies no hero reach because it chooses hero actions
/// bottom-up. `seats` contains the active hero and the seat whose utility is
/// being measured (normally the same).
///
/// For each hero combo write the sum of continuation utility (chips or prize
/// utility) times the reach of each compatible opponent combo, excluding
/// collisions with the hero or sampled board. The continuation utility
/// averages over actions strictly below the boundary. Write zero for hero
/// combos colliding with the sampled board. Do not multiply by the hero
/// reach, divide by opponent mass or board probability, or apply folded-seat
/// weights or combo/class scaling. If `best` is present, also write values in
/// the same units for the hero's best response knowing the sampled runout.
pub(super) type StreetValues = fn(
    tree: &Subtree,
    boundary: &StreetBoundary,
    cards: (&nlh::betting::BettingState, &[nlh::Card], &Board),
    reach: (Option<&[f64]>, &[f64]),
    seats: [usize; 2],
    values: &mut [f64],
    best: Option<&mut [f64]>,
);

#[cfg(test)]
pub(super) fn checkdown_boundary_values(
    tree: &Subtree,
    boundary: &StreetBoundary,
    (_, _, board): (&nlh::betting::BettingState, &[nlh::Card], &Board),
    (_, opponent): (Option<&[f64]>, &[f64]),
    [hero, payoff_seat]: [usize; 2],
    values: &mut [f64],
    best: Option<&mut [f64]>,
) {
    terminal_values(
        board,
        opponent,
        &tree.nodes[boundary.terminal].payoffs,
        payoff_seat,
        usize::from(tree.active[0] != hero),
        values,
    );
    if let Some(best) = best {
        best.copy_from_slice(values);
    }
}

pub(crate) struct Pass<'a> {
    pub tree: &'a Subtree,
    pub storage: &'a LeafStrategy,
    pub rows: &'a [f64],
    pub board: &'a Board,
    pub hero: usize,
    pub opponent: &'a [f64; NUM_COMBOS],
    pub own: &'a [f64; NUM_COMBOS],
    pub scale: &'a [f64; NUM_COMBOS],
    pub auxiliary: bool,
    pub mapping: Option<Mapping<'a>>,
    /// Nonconstant folds require a joint, board-conditioned contraction.
    pub ordered: Option<&'a Ordered>,
}

pub(crate) struct Mapping<'a> {
    pub opponent: &'a [f64; NUM_COMBOS],
    pub own: &'a [f64; NUM_COMBOS],
    pub rows: &'a [f64],
}

impl Scratch {
    /// Class values of the leaf's checkdown line on one board: the control
    /// variate whose mean over all boards is the exact L0 (T2) value.
    pub(crate) fn checkdown(
        &mut self,
        board: &Board,
        terminal: &Terminal,
        hero: usize,
        opponent: &[f64; NUM_COMBOS],
        scale: &[f64; NUM_COMBOS],
    ) -> [f64; 169] {
        self.checkdown.resize(NUM_COMBOS, 0.0);
        terminal_values(
            board,
            opponent,
            &terminal.payoffs,
            hero,
            usize::from(terminal.active[0] != hero),
            &mut self.checkdown,
        );
        class_values(&self.checkdown, scale)
    }

    pub(crate) fn pass(&mut self, pass: &Pass<'_>, updates: Option<(&mut [f64], &mut [f64], f64)>) {
        self.pass_with_offsets(pass, updates, &pass.storage.offsets);
    }

    pub(super) fn pass_with_offsets(
        &mut self,
        pass: &Pass<'_>,
        updates: Option<(&mut [f64], &mut [f64], f64)>,
        offsets: &[usize],
    ) {
        if pass.mapping.is_some() {
            self.run::<true, false>(pass, updates, pass.hero, offsets);
        } else {
            self.run::<false, false>(pass, updates, pass.hero, offsets);
        }
    }

    /// Before the first update every bucket of a decision plays the same
    /// uniform row. Evaluation reads no bucket-specific updates or mapping.
    pub(super) fn uniform_evaluation(&mut self, pass: &Pass<'_>) {
        debug_assert!(pass.mapping.is_none());
        self.run::<false, true>(pass, None, pass.hero, &pass.storage.offsets);
    }

    /// Evaluate another seat's utility while retaining the active hero's
    /// strategy and relative bucket mapping.
    #[cfg(test)]
    pub(crate) fn pass_for_payoff(&mut self, pass: &Pass<'_>, payoff_seat: usize) {
        if pass.mapping.is_some() {
            self.run::<true, false>(pass, None, payoff_seat, &pass.storage.offsets);
        } else {
            self.run::<false, false>(pass, None, payoff_seat, &pass.storage.offsets);
        }
    }

    fn run<const MAPPING: bool, const UNIFORM: bool>(
        &mut self,
        pass: &Pass<'_>,
        mut updates: Option<(&mut [f64], &mut [f64], f64)>,
        payoff_seat: usize,
        update_offsets: &[usize],
    ) {
        let walk = Walk {
            pass,
            update_offsets,
            local: usize::from(pass.tree.active[0] != pass.hero),
            payoff_seat,
            width: pass
                .tree
                .nodes
                .iter()
                .map(|n| n.children.len())
                .max()
                .unwrap_or(0)
                .max(1),
        };
        // Roots are copied, child reaches and values are written before
        // recursion/reduction, and Mass reads only board.sorted. A node's
        // reaches are written for the combos its street tracks
        // (`Board::tracked`), which include those of every later street.
        // Blocked root values are cleared below; other slab entries are unused.
        self.grow::<MAPPING>(&walk, 0);
        self.opponent[..NUM_COMBOS].copy_from_slice(pass.opponent);
        self.own[..NUM_COMBOS].copy_from_slice(pass.own);
        if MAPPING {
            let mapping = pass.mapping.as_ref().unwrap();
            self.map_opponent[..NUM_COMBOS].copy_from_slice(mapping.opponent);
            self.map_own[..NUM_COMBOS].copy_from_slice(mapping.own);
        }
        self.fresh[0] = false;
        if let Some(folds) = pass.ordered {
            self.matchups.prepare(pass.board, folds, pass.opponent);
        }
        self.visit::<MAPPING, UNIFORM>(&walk, &mut updates, 0, 0, [0; 2], 0);
        // Overlapping hero combos contribute zero even when scratch was reused.
        for h in 0..NUM_COMBOS {
            if pass.board.ranks[h] == 0 {
                self.values[h] = 0.0;
                if pass.auxiliary {
                    self.best[h] = 0.0;
                }
            }
        }
    }

    /// Makes room for a node at `depth` and its children's values.
    fn grow<const MAPPING: bool>(&mut self, walk: &Walk<'_, '_>, depth: usize) {
        let reach = (depth + 1) * NUM_COMBOS;
        if self.opponent.len() < reach {
            self.opponent.resize(reach, 0.0);
            self.own.resize(reach, 0.0);
        }
        if self.fresh.len() <= depth {
            self.totals.resize(depth + 1, Mass::default());
            self.fresh.resize(depth + 1, false);
        }
        if walk.pass.ordered.is_some() && self.ordered_totals.len() < reach {
            self.ordered_totals.resize(reach, [0.0; 3]);
        }
        if walk.pass.board.relative.is_some() && self.mapped.len() < reach {
            self.mapped.resize(reach, 0);
        }
        if MAPPING && self.map_opponent.len() < reach {
            self.map_opponent.resize(reach, 0.0);
            self.map_own.resize(reach, 0.0);
        }
        let values = (depth + 2) * walk.width * NUM_COMBOS;
        if self.values.len() < values {
            self.values.resize(values, 0.0);
        }
        if walk.pass.auxiliary && self.best.len() < values {
            self.best.resize(values, 0.0);
        }
    }

    /// Writes node `z`'s values at `out`, given the opponent's and hero's reach
    /// at the offsets `[opponent, own]`. An action leaves the other player's
    /// reach unchanged, so the child shares that slab instead of multiplying
    /// it by 1; a slab at `depth` is only rewritten after the subtrees that
    /// read it. The arithmetic and the order of every sum match a pass over
    /// all nodes at once, so results are bit-identical to it.
    fn visit<const MAPPING: bool, const UNIFORM: bool>(
        &mut self,
        walk: &Walk<'_, '_>,
        updates: &mut Option<(&mut [f64], &mut [f64], f64)>,
        z: usize,
        depth: usize,
        [opponent, own]: [usize; 2],
        out: usize,
    ) {
        let &Pass {
            tree,
            storage,
            rows,
            board,
            scale,
            auxiliary,
            ref mapping,
            ..
        } = walk.pass;
        let local = walk.local;
        let n = &tree.nodes[z];
        if n.actor.is_none() {
            self.settle_at(walk, opponent, &n.payoffs, out);
            return;
        }
        self.grow::<MAPPING>(walk, depth + 1);
        let mine = n.actor == Some(local);
        let k = n.children.len();
        let street = n.street.index() - 1;
        let tracked = board.tracked(street);
        let at = depth * NUM_COMBOS;
        let relative = if !UNIFORM && let Some(strength) = &board.relative {
            let (own_slab, opponent_slab) = if MAPPING {
                (&self.map_own, &self.map_opponent)
            } else {
                (&self.own, &self.opponent)
            };
            // The actor's and the opponent's reach at the node.
            let (reach, other) = if mine {
                (
                    &own_slab[own..own + NUM_COMBOS],
                    &opponent_slab[opponent..opponent + NUM_COMBOS],
                )
            } else {
                (
                    &opponent_slab[opponent..opponent + NUM_COMBOS],
                    &own_slab[own..own + NUM_COMBOS],
                )
            };
            // On a river fold/call, both children see the same opponent as
            // the classifier. Settle and update in rank order without writing
            // a bucket plane or visiting either terminal a second time.
            if mine
                && !MAPPING
                && !auxiliary
                && walk.pass.ordered.is_none()
                && street == 2
                && let [fold, call] = n.children.as_slice()
                && tree.nodes[*fold].actor.is_none()
                && tree.nodes[*call].actor.is_none()
                && tree.nodes[*fold].payoffs.len() == 1
                && tree.nodes[*call].payoffs.len() == 3
                && tree.boundary(*fold).is_none()
                && tree.boundary(*call).is_none()
                && let Some(levels) = &strength[street].opponent
                && levels.showdown.is_none()
                && levels.levels.is_power_of_two()
                && levels.stride.is_power_of_two()
                && let Some((regrets, sums, weight)) = updates.as_mut()
            {
                let rank = &strength[street];
                debug_assert_eq!(rank.order, board.sorted);
                debug_assert_eq!(rank.groups, board.groups);
                let seat = walk.payoff_seat;
                let pay = &tree.nodes[*call].payoffs;
                let start = walk.update_offsets[z];
                let pair = RiverPair {
                    rows: rows[storage.offsets[z]..].as_chunks::<2>().0,
                    regrets: regrets[start..].as_chunks_mut::<2>().0,
                    sums: sums[start..].as_chunks_mut::<2>().0,
                    scale,
                    dest: &mut self.values[out..out + NUM_COMBOS],
                    weight: *weight,
                    fold: tree.nodes[*fold].payoffs[0][seat],
                    win: pay[2 * local][seat],
                    tie: pay[1][seat],
                    lose: pay[2 - 2 * local][seat],
                };
                equity_level_sweep::<true, true>(
                    rank,
                    levels,
                    storage.variant,
                    reach,
                    other,
                    &mut [],
                    Some(pair),
                );
                return;
            }
            relative_leaf_buckets(
                &strength[street],
                storage.variant,
                reach,
                Some(other),
                &mut self.mapped[at..at + NUM_COMBOS],
            );
            true
        } else {
            false
        };
        let buckets = if UNIFORM {
            &[0; NUM_COMBOS]
        } else {
            &board.buckets[street]
        };
        let offset = storage.offsets[z];
        let next = (depth + 1) * NUM_COMBOS;
        let children = (depth + 1) * walk.width * NUM_COMBOS;
        // If the actor still reads an earlier plane, this depth's plane
        // is idle. Park the second reach there while visiting the first.
        // Descendants only write at their own depth or below.
        let from = if mine { own } else { opponent };
        let paired = !MAPPING
            && !UNIFORM
            && k == 2
            && from < at
            && (!mine
                || n.children
                    .iter()
                    .all(|&v| tree.nodes[v].actor.is_some() || tree.boundary(v).is_some()));
        if paired {
            let slab = if mine {
                &mut self.own
            } else {
                &mut self.opponent
            };
            let (inputs, outputs) = slab.split_at_mut(at);
            let src = &inputs[from..from + NUM_COMBOS];
            let (second, first) = outputs[..2 * NUM_COMBOS].split_at_mut(NUM_COMBOS);
            let map = if relative {
                &self.mapped[at..at + NUM_COMBOS]
            } else {
                &buckets[..]
            };
            let pairs = rows[offset..].as_chunks::<2>().0;
            for &h in tracked {
                let [p, q] = pairs[map[h] as usize];
                first[h] = src[h] * p;
                second[h] = src[h] * q;
            }
        }
        for (a, &child) in n.children.iter().enumerate() {
            let out = children + a * NUM_COMBOS;
            // A terminal consumes only the opponent's reach; no bucket or
            // downstream average is computed for the hero after this action.
            if mine && tree.nodes[child].actor.is_none() && tree.boundary(child).is_none() {
                self.visit::<MAPPING, UNIFORM>(
                    walk,
                    updates,
                    child,
                    depth + 1,
                    [opponent, own],
                    out,
                );
                continue;
            }
            let next = if paired && a == 1 { at } else { next };
            if !paired {
                let map = if relative {
                    &self.mapped[at..at + NUM_COMBOS]
                } else {
                    &buckets[..]
                };
                let slab = if mine {
                    &mut self.own
                } else {
                    &mut self.opponent
                };
                for &h in tracked {
                    slab[next + h] = slab[from + h] * rows[offset + map[h] as usize * k + a];
                }
                if MAPPING {
                    let mapping_rows = mapping.as_ref().unwrap().rows;
                    let slab = if mine {
                        &mut self.map_own
                    } else {
                        &mut self.map_opponent
                    };
                    for &h in tracked {
                        slab[next + h] =
                            slab[from + h] * mapping_rows[offset + map[h] as usize * k + a];
                    }
                }
            }
            if !mine {
                self.fresh[next / NUM_COMBOS] = false;
            }
            let reach = if mine { [opponent, next] } else { [next, own] };
            if let Some(boundary) = tree.boundary(child) {
                let [opponent, own] = reach;
                if walk.pass.ordered.is_some() {
                    // Checkdown boundaries use the designated terminal's utility.
                    self.settle_at(walk, opponent, &tree.nodes[boundary.terminal].payoffs, out);
                } else {
                    let range = out..out + NUM_COMBOS;
                    boundary.value(
                        tree,
                        board,
                        (
                            Some(&self.own[own..own + NUM_COMBOS]),
                            &self.opponent[opponent..opponent + NUM_COMBOS],
                        ),
                        [walk.pass.hero, walk.payoff_seat],
                        &mut self.values[range.clone()],
                        auxiliary.then(|| &mut self.best[range]),
                    );
                }
            } else {
                self.visit::<MAPPING, UNIFORM>(walk, updates, child, depth + 1, reach, out);
            }
        }
        let map = if relative {
            &self.mapped[at..at + NUM_COMBOS]
        } else {
            &buckets[..]
        };
        if !mine {
            // Child reaches already include the opponent's action weights.
            // Dead entries are never read by a parent; run clears them at root.
            let sum = |slab: &mut [f64]| {
                let (parent, child) = slab.split_at_mut(children);
                let dest = &mut parent[out..out + NUM_COMBOS];
                dest.fill(0.0);
                for src in child.as_chunks::<NUM_COMBOS>().0.iter().take(k) {
                    for (d, s) in dest.iter_mut().zip(src) {
                        *d += s;
                    }
                }
            };
            sum(&mut self.values);
            if auxiliary {
                sum(&mut self.best);
            }
            return;
        }
        let update_offset = walk.update_offsets[z];
        if k == 2
            && !auxiliary
            && let Some((regrets, sums, weight)) = updates.as_mut()
        {
            // The strategy and update slabs can have different starting offsets.
            // A pair is contiguous in either slab, but actions use separate
            // combo planes. Keep the board's order for all bucket reductions.
            let rows = rows[offset..].as_chunks::<2>().0;
            let regrets = regrets[update_offset..].as_chunks_mut::<2>().0;
            let sums = sums[update_offset..].as_chunks_mut::<2>().0;
            let (parent, child) = self.values.split_at_mut(children);
            let dest = &mut parent[out..out + NUM_COMBOS];
            let (left, right) = child[..2 * NUM_COMBOS].split_at(NUM_COMBOS);
            let own = &self.own[own..own + NUM_COMBOS];
            for &h in &board.sorted {
                let bucket = map[h] as usize;
                dest[h] = update_pair(
                    rows[bucket],
                    [left[h], right[h]],
                    &mut regrets[bucket],
                    &mut sums[bucket],
                    *weight * scale[h],
                    *weight * own[h],
                );
            }
            return;
        }
        let mut combine = |width: usize| {
            for &h in &board.sorted {
                let bucket = map[h] as usize * width;
                let row = offset + bucket;
                let mut value = 0.0;
                let mut best = f64::NEG_INFINITY;
                for a in 0..width {
                    let child = children + a * NUM_COMBOS + h;
                    value += self.values[child] * rows[row + a];
                    if auxiliary {
                        best = best.max(self.best[child]);
                    }
                }
                self.values[out + h] = value;
                if auxiliary {
                    self.best[out + h] = best;
                }
                if let Some((regrets, sums, weight)) = updates.as_mut() {
                    for a in 0..width {
                        let to = update_offset + bucket + a;
                        regrets[to] += *weight
                            * scale[h]
                            * (self.values[children + a * NUM_COMBOS + h] - value);
                        sums[to] += *weight * self.own[own + h] * rows[row + a];
                    }
                }
            }
        };
        match k {
            2 => combine(2),
            3 => combine(3),
            4 => combine(4),
            _ => combine(k),
        }
    }

    fn ordered_totals(&mut self, board: &Board, opponent: usize) {
        let d = opponent / NUM_COMBOS;
        if !self.fresh[d] {
            let range = opponent..opponent + NUM_COMBOS;
            self.matchups.outcomes(
                board,
                &self.opponent[range.clone()],
                &mut self.compact_opponent,
                &mut self.ordered_totals[range],
            );
            self.fresh[d] = true;
        }
    }

    fn settle_at(
        &mut self,
        walk: &Walk<'_, '_>,
        opponent: usize,
        payoffs: &[Vec<f64>],
        out: usize,
    ) {
        let board = walk.pass.board;
        let reach = opponent..opponent + NUM_COMBOS;
        let dest = out..out + NUM_COMBOS;
        if walk.pass.ordered.is_some() {
            self.ordered_totals(board, opponent);
            settle_ordered(
                board,
                &self.ordered_totals[reach],
                payoffs,
                walk.payoff_seat,
                walk.local,
                &mut self.values[dest.clone()],
            );
        } else {
            let catalog = Classes::get();
            let slab = &self.opponent[reach];
            let d = opponent / NUM_COMBOS;
            if !self.fresh[d] {
                self.totals[d] = Mass::of(board, catalog, slab);
                self.fresh[d] = true;
            }
            settle(
                board,
                catalog,
                &self.totals[d],
                slab,
                payoffs,
                walk.payoff_seat,
                walk.local,
                &mut self.values[dest.clone()],
            );
        }
        if walk.pass.auxiliary {
            self.best[dest.clone()].copy_from_slice(&self.values[dest]);
        }
    }

    /// Diagnostic checkdown/mass after running this pass on the same board.
    #[cfg(any(test, feature = "research"))]
    pub(super) fn settle_root(&mut self, pass: &Pass<'_>, payoffs: &[Vec<f64>], out: &mut [f64]) {
        let local = usize::from(pass.tree.active[0] != pass.hero);
        if pass.ordered.is_some() {
            self.ordered_totals(pass.board, 0);
            settle_ordered(
                pass.board,
                &self.ordered_totals,
                payoffs,
                pass.hero,
                local,
                out,
            );
        } else {
            terminal_values(pass.board, pass.opponent, payoffs, pass.hero, local, out);
        }
    }
}

fn settle_ordered(
    board: &Board,
    totals: &[[f64; 3]],
    payoffs: &[Vec<f64>],
    hero: usize,
    local: usize,
    output: &mut [f64],
) {
    output.fill(0.0);
    if payoffs.len() == 1 {
        for &h in &board.sorted {
            let [w, t, l] = totals[h];
            output[h] = (w + t + l) * payoffs[0][hero];
        }
    } else {
        let [win, tie, lose] = [
            payoffs[2 * local][hero],
            payoffs[1][hero],
            payoffs[2 - 2 * local][hero],
        ];
        for &h in &board.sorted {
            let [w, t, l] = totals[h];
            output[h] = win * w + tie * t + lose * l;
        }
    }
}

/// A per-combo array on the heap. Callers hold these across nested parallel
/// loops, where rayon may stack several leaves' frames on one worker thread.
pub(crate) type Combos = Box<[f64; NUM_COMBOS]>;

/// The opponent's and hero's combo weights and the folded seats' mass per
/// combo.
pub(crate) fn inputs(
    tree: &Tree,
    model: &Model<'_>,
    reach: &Reach,
    terminal: usize,
    hero: usize,
) -> (Reused<Combos>, Reused<Combos>, Reused<Combos>) {
    let active = &tree.nodes[terminal].terminal.as_ref().unwrap().active;
    let opponent = *active.iter().find(|&&s| s != hero).unwrap();
    let mut scale = Reused::take_with(&INPUTS, || Box::new([0.0; NUM_COMBOS]));
    let (other, own) = if reach.ordered().is_some() {
        scale.fill(1225_f64.powi((tree.seats - 2) as i32) / Q);
        let raw = |seat: usize, c: usize| model.weights[seat][c] * reach.pi(seat, c);
        (combo_reach(raw, opponent), combo_reach(raw, hero))
    } else {
        let folded: [f64; 169] =
            std::array::from_fn(|c| reach.folded(tree.seats, active, hero, c) / Q);
        for h in 0..NUM_COMBOS {
            scale[h] = folded[class(h)];
        }
        mapping_inputs(model, reach, active, hero)
    };
    (other, own, scale)
}

/// Fixed preflop marginals for relative bucket decisions. In Ordered the
/// actual matchup weights instead use raw action reaches and both hands plus
/// the sampled board; they must never feed back into these information sets.
pub(super) fn mapping_inputs(
    model: &Model<'_>,
    reach: &Reach,
    active: &[usize],
    hero: usize,
) -> (Reused<Combos>, Reused<Combos>) {
    let other = active[usize::from(active[0] == hero)];
    let marginal = |seat, c| reach.range(model, seat, c);
    (combo_reach(marginal, other), combo_reach(marginal, hero))
}

fn combo_reach(rho: impl Fn(usize, usize) -> f64, seat: usize) -> Reused<Combos> {
    let mut combos = Reused::take_with(&INPUTS, || Box::new([0.0; NUM_COMBOS]));
    for h in 0..NUM_COMBOS {
        combos[h] = rho(seat, class(h));
    }
    combos
}

/// What `folded_expectations` sums over the hands of the two seats left on one board.
#[derive(Clone, Copy, Default)]
pub(crate) struct FoldedSums {
    /// Per seat, its payoff times the mass of the hands.
    pub(crate) payoffs: [f64; nlh::MAX_SEATS],
    /// The mass of the hands.
    pub(crate) mass: f64,
}

impl FoldedSums {
    /// Adds `other` as one of `boards` boards.
    pub(crate) fn add(&mut self, other: &Self, boards: f64) {
        for (sum, value) in self.payoffs.iter_mut().zip(other.payoffs) {
            *sum += value / boards;
        }
        self.mass += other.mass / boards;
    }
}

/// Joint active-hand expectation for every seat, before folded reach scaling.
/// Both active reaches follow the strategy to each terminal, so the three
/// disjoint-hand outcome masses can be shared by all folded seats.
pub(crate) fn folded_expectations(
    tree: &Tree,
    model: &Model<'_>,
    reach: &Reach,
    storage: &LeafStrategy,
    rows: &[f64],
    board: &Board,
    scratch: &mut Scratch,
) -> FoldedSums {
    let subtree = tree.nodes[storage.terminal]
        .terminal
        .as_ref()
        .unwrap()
        .joint()
        .unwrap();
    let (opponent, own, scale) = inputs(tree, model, reach, storage.terminal, subtree.active[0]);
    let pass = Pass {
        tree: subtree,
        storage,
        rows,
        board,
        hero: subtree.active[0],
        opponent: &opponent,
        own: &own,
        scale: &scale,
        auxiliary: false,
        mapping: None,
        ordered: None,
    };
    let walk = Walk {
        pass: &pass,
        update_offsets: &storage.offsets,
        local: 0,
        payoff_seat: subtree.active[0],
        width: 1,
    };
    scratch.grow::<false>(&walk, 0);
    scratch.opponent[..NUM_COMBOS].copy_from_slice(&opponent[..]);
    scratch.own[..NUM_COMBOS].copy_from_slice(&own[..]);
    scratch.fresh[0] = false;
    let mut result = FoldedSums::default();
    scratch.folded_visit(&walk, 0, 0, [0, 0], &mut result);
    for value in &mut result.payoffs {
        *value /= Q;
    }
    result.mass /= Q;
    result
}

impl Scratch {
    fn folded_visit(
        &mut self,
        walk: &Walk<'_, '_>,
        z: usize,
        depth: usize,
        [opponent, own]: [usize; 2],
        result: &mut FoldedSums,
    ) {
        let pass = walk.pass;
        let node = &pass.tree.nodes[z];
        let board = pass.board;
        if node.actor.is_none() {
            self.folded_terminal(board, [opponent, own], &node.payoffs, result);
            return;
        }
        self.grow::<false>(walk, depth + 1);
        let mine = node.actor == Some(0);
        let street = node.street.index() - 1;
        let at = depth * NUM_COMBOS;
        let relative = if let Some(strength) = &board.relative {
            let (actor, other) = if mine {
                (
                    &self.own[own..own + NUM_COMBOS],
                    &self.opponent[opponent..opponent + NUM_COMBOS],
                )
            } else {
                (
                    &self.opponent[opponent..opponent + NUM_COMBOS],
                    &self.own[own..own + NUM_COMBOS],
                )
            };
            relative_leaf_buckets(
                &strength[street],
                pass.storage.variant,
                actor,
                Some(other),
                &mut self.mapped[at..at + NUM_COMBOS],
            );
            true
        } else {
            false
        };
        let next = (depth + 1) * NUM_COMBOS;
        let k = node.children.len();
        let offset = pass.storage.offsets[z];
        for (a, &child) in node.children.iter().enumerate() {
            let map = if relative {
                &self.mapped[at..at + NUM_COMBOS]
            } else {
                &board.buckets[street][..]
            };
            let (slab, from) = if mine {
                (&mut self.own, own)
            } else {
                (&mut self.opponent, opponent)
            };
            for &h in board.tracked(street) {
                slab[next + h] = slab[from + h] * pass.rows[offset + map[h] as usize * k + a];
            }
            if !mine {
                self.fresh[depth + 1] = false;
            }
            let reach = if mine { [opponent, next] } else { [next, own] };
            if let Some(boundary) = pass.tree.boundary(child) {
                self.folded_terminal(
                    board,
                    reach,
                    &pass.tree.nodes[boundary.terminal].payoffs,
                    result,
                );
            } else {
                self.folded_visit(walk, child, depth + 1, reach, result);
            }
        }
    }

    fn folded_terminal(
        &mut self,
        board: &Board,
        [opponent, own]: [usize; 2],
        payoffs: &[Vec<f64>],
        result: &mut FoldedSums,
    ) {
        let catalog = Classes::get();
        let slab = &self.opponent[opponent..opponent + NUM_COMBOS];
        let d = opponent / NUM_COMBOS;
        if !self.fresh[d] {
            self.totals[d] = Mass::of(board, catalog, slab);
            self.fresh[d] = true;
        }
        let total = &self.totals[d];
        let mut outcomes = [0.0; 3];
        if payoffs.len() == 1 {
            for &h in &board.sorted {
                outcomes[0] += self.own[own + h] * (total.disjoint(catalog, h) + slab[h]);
            }
        } else {
            let mut lower = Mass::default();
            for &(start, end) in &board.groups {
                let mut equal = Mass::default();
                for &h in &board.sorted[start..end] {
                    equal.add(catalog, h, slab[h]);
                }
                for &h in &board.sorted[start..end] {
                    let w = lower.disjoint(catalog, h);
                    let t = equal.disjoint(catalog, h) + slab[h];
                    let l = total.disjoint(catalog, h) + slab[h] - w - t;
                    let weight = self.own[own + h];
                    outcomes[0] += weight * w;
                    outcomes[1] += weight * t;
                    outcomes[2] += weight * l;
                }
                lower.absorb(&equal);
            }
        }
        for (outcome, payoff) in outcomes.iter().zip(payoffs) {
            result.mass += outcome;
            for (value, utility) in result.payoffs.iter_mut().zip(payoff) {
                *value += outcome * utility;
            }
        }
    }
}

/// A folded seat's class values in the plain model. `weighted` is its payoff summed over the
/// hands of the seats left times their mass, so only the other folded seats' reach is missing.
fn folded_class_values(
    tree: &Tree,
    model: &Model<'_>,
    reach: &Reach,
    terminal: usize,
    hero: usize,
    weighted: f64,
) -> [f64; 169] {
    let active = &tree.nodes[terminal].terminal.as_ref().unwrap().active;
    std::array::from_fn(|c| {
        if model.weights[hero][c] == 0.0 {
            return 0.0;
        }
        weighted
            * (0..tree.seats)
                .filter(|&s| s != hero && !active.contains(&s))
                .map(|s| reach.mass(s, c))
                .product::<f64>()
    })
}

/// A folded seat's class values at a leaf, from the sums over its boards.
pub(crate) fn folded_seat_values(
    tree: &Tree,
    model: &Model<'_>,
    reach: &Reach,
    terminal: usize,
    hero: usize,
    sums: &FoldedSums,
) -> [f64; 169] {
    if reach.cards.is_none() {
        return folded_class_values(tree, model, reach, terminal, hero, sums.payoffs[hero]);
    }
    // With `fold_cards` the reach holds the folded seat's factors for every other seat, the
    // two left among them (`fold_cards::folded_seat`), as at a showdown without a flop
    // (`l0::leaves::dealt_folded_values`): the payoff is the mean over the hands of the two.
    let payoff = if sums.mass > 0.0 {
        sums.payoffs[hero] / sums.mass
    } else {
        0.0
    };
    std::array::from_fn(|c| {
        if model.weights[hero][c] == 0.0 {
            return 0.0;
        }
        payoff * reach.others(tree.seats, hero, c)
    })
}

pub(crate) fn folded_values_all(
    tree: &Tree,
    model: &Model<'_>,
    reach: &Reach,
    storage: &LeafStrategy,
    rows: &[f64],
    board: &Board,
    scratch: &mut Scratch,
) -> Vec<[f64; 169]> {
    let sums = folded_expectations(tree, model, reach, storage, rows, board, scratch);
    let active = &tree.nodes[storage.terminal]
        .terminal
        .as_ref()
        .unwrap()
        .active;
    (0..tree.seats)
        .map(|s| {
            if active.contains(&s) {
                [0.0; 169]
            } else {
                folded_seat_values(tree, model, reach, storage.terminal, s, &sums)
            }
        })
        .collect()
}

/// Folded-seat expectation: the folded hero's cards block neither the board
/// nor the active hands. Active hands still block each other.
#[allow(clippy::too_many_arguments)]
#[cfg(test)]
pub(crate) fn folded_values(
    tree: &Tree,
    model: &Model<'_>,
    reach: &Reach,
    storage: &LeafStrategy,
    rows: &[f64],
    board: &Board,
    hero: usize,
    scratch: &mut Scratch,
) -> [f64; 169] {
    let z = storage.terminal;
    let subtree = tree.nodes[z].terminal.as_ref().unwrap().joint().unwrap();
    let active = subtree.active[0];
    let (opponent, own, scale) = inputs(tree, model, reach, z, active);
    let pass = Pass {
        tree: subtree,
        storage,
        rows,
        board,
        hero: active,
        opponent: &opponent,
        own: &own,
        scale: &scale,
        auxiliary: false,
        mapping: None,
        ordered: None,
    };
    scratch.pass_for_payoff(&pass, hero);
    let expected = board
        .sorted
        .iter()
        .map(|&h| own[h] * scratch.values[h])
        .sum::<f64>()
        / Q;
    std::array::from_fn(|c| {
        if model.weights[hero][c] == 0.0 {
            return 0.0;
        }
        expected
            * (0..tree.seats)
                .filter(|&s| s != hero && !subtree.active.contains(&s))
                .map(|s| reach.mass(s, c))
                .product::<f64>()
    })
}

/// The hero's best response to the saved opponent strategy on one flop's
/// `boards`, per combo and summed over the boards, unscaled like the pass's
/// values. Unlike the pass's auxiliary `best`, which picks every action
/// knowing the whole runout, a flop decision sees only the flop and a turn
/// decision only the turn: the action maximises the value summed over the
/// boards that share those cards. River decisions and terminals are per board.
#[cfg(any(test, feature = "research"))]
pub(crate) fn informed_best_response(
    tree: &Subtree,
    storage: &LeafStrategy,
    rows: &[f64],
    boards: &[Board],
    hero: usize,
    opponent: &[f64; NUM_COMBOS],
    ordered: Option<(&Ordered, &[f64; NUM_COMBOS])>,
) -> Vec<f64> {
    let matchups = ordered.map(|(folds, _)| {
        boards
            .iter()
            .map(|board| {
                let mut matchups = Matchups::default();
                matchups.prepare(board, folds, opponent);
                matchups
            })
            .collect::<Vec<_>>()
    });
    let fitted = ordered.map(|(_, fitted)| fitted);
    let walk = Informed {
        tree,
        storage,
        rows,
        boards,
        hero,
        local: usize::from(tree.active[0] != hero),
        matchups: matchups.as_deref(),
    };
    let group: Vec<usize> = (0..boards.len()).collect();
    let reach: Vec<_> = group
        .iter()
        .map(|_| InformedReach {
            raw: opponent.to_vec(),
            fitted: fitted.map(|f| f.to_vec()),
        })
        .collect();
    walk.value(0, &group, &reach)
}

#[cfg(any(test, feature = "research"))]
struct Informed<'a> {
    tree: &'a Subtree,
    storage: &'a LeafStrategy,
    rows: &'a [f64],
    boards: &'a [Board],
    hero: usize,
    local: usize,
    matchups: Option<&'a [Matchups]>,
}

#[cfg(any(test, feature = "research"))]
#[derive(Clone)]
struct InformedReach {
    raw: Vec<f64>,
    fitted: Option<Vec<f64>>,
}

#[cfg(any(test, feature = "research"))]
impl Informed<'_> {
    /// The cards a decision at `z` sees: 3 on the flop, 4 on the turn and the
    /// whole board on the river and at terminals.
    fn seen(&self, z: usize) -> usize {
        let n = &self.tree.nodes[z];
        if n.actor.is_none() {
            5
        } else {
            2 + n.street.index()
        }
    }

    fn terminal(&self, b: usize, opponent: &[f64], payoffs: &[Vec<f64>], values: &mut [f64]) {
        let board = &self.boards[b];
        if let Some(matchups) = self.matchups {
            let mut worker = scratch();
            let scratch = &mut *worker;
            scratch.ordered_totals.resize(NUM_COMBOS, [0.0; 3]);
            matchups[b].outcomes(
                board,
                opponent,
                &mut scratch.compact_opponent,
                &mut scratch.ordered_totals,
            );
            settle_ordered(
                board,
                &scratch.ordered_totals,
                payoffs,
                self.hero,
                self.local,
                values,
            );
        } else {
            terminal_values(board, opponent, payoffs, self.hero, self.local, values);
        }
    }

    /// Node `z`'s value summed over `group`, boards that agree on the cards
    /// `z` sees, with the opponent's reach per board in `reach`.
    fn value(&self, z: usize, group: &[usize], reach: &[InformedReach]) -> Vec<f64> {
        let n = &self.tree.nodes[z];
        let mut out = vec![0.0; NUM_COMBOS];
        if n.actor.is_none() {
            let mut values = vec![0.0; NUM_COMBOS];
            for (&b, slab) in group.iter().zip(reach) {
                self.terminal(b, &slab.raw, &n.payoffs, &mut values);
                for &h in &self.boards[b].sorted {
                    out[h] += values[h];
                }
            }
            return out;
        }
        let mine = n.actor == Some(self.local);
        let k = n.children.len();
        let street = n.street.index() - 1;
        let offset = self.storage.offsets[z];
        let maps: Vec<Vec<u32>> = if mine {
            Vec::new()
        } else {
            group
                .iter()
                .zip(reach)
                .map(|(&b, slab)| {
                    let board = &self.boards[b];
                    match &board.relative {
                        Some(strength) => {
                            let mut map = vec![0; NUM_COMBOS];
                            // `leaf_informed_best_response` rejects opponent
                            // levels: the hero's reach is not tracked here.
                            relative_leaf_buckets(
                                &strength[street],
                                self.storage.variant,
                                slab.fitted.as_deref().unwrap_or(&slab.raw),
                                None,
                                &mut map,
                            );
                            map
                        }
                        None => board.buckets[street].to_vec(),
                    }
                })
                .collect()
        };
        let children: Vec<Vec<f64>> = n
            .children
            .par_iter()
            .enumerate()
            .map(|(a, &child)| {
                let next;
                let child_reach = if mine {
                    reach
                } else {
                    next = group
                        .iter()
                        .zip(reach)
                        .zip(&maps)
                        .map(|((&b, slab), map)| {
                            let mut raw = vec![0.0; NUM_COMBOS];
                            let mut fitted = slab.fitted.as_ref().map(|_| vec![0.0; NUM_COMBOS]);
                            for &h in self.boards[b].tracked(street) {
                                let p = self.rows[offset + map[h] as usize * k + a];
                                raw[h] = slab.raw[h] * p;
                                if let (Some(next), Some(prev)) = (&mut fitted, &slab.fitted) {
                                    next[h] = prev[h] * p;
                                }
                            }
                            InformedReach { raw, fitted }
                        })
                        .collect::<Vec<_>>();
                    &next
                };
                if let Some(boundary) = self.tree.boundary(child) {
                    let mut values = vec![0.0; NUM_COMBOS];
                    let mut out = vec![0.0; NUM_COMBOS];
                    for (&b, slab) in group.iter().zip(child_reach) {
                        let board = &self.boards[b];
                        if self.matchups.is_some() {
                            self.terminal(
                                b,
                                &slab.raw,
                                &self.tree.nodes[boundary.terminal].payoffs,
                                &mut values,
                            );
                        } else {
                            boundary.value(
                                self.tree,
                                board,
                                (None, &slab.raw),
                                [self.hero; 2],
                                &mut values,
                                None,
                            );
                        }
                        for &h in &board.sorted {
                            out[h] += values[h];
                        }
                    }
                    return out;
                }
                let seen = self.seen(child);
                let mut parts: Vec<(Vec<usize>, Vec<InformedReach>)> = Vec::new();
                for (i, &b) in group.iter().enumerate() {
                    let cards = &self.boards[b].cards[..seen];
                    let part = parts
                        .iter()
                        .position(|(p, _)| self.boards[p[0]].cards[..seen] == *cards);
                    let part = part.unwrap_or_else(|| {
                        parts.push((Vec::new(), Vec::new()));
                        parts.len() - 1
                    });
                    parts[part].0.push(b);
                    parts[part].1.push(child_reach[i].clone());
                }
                parts
                    .par_iter()
                    .map(|(boards, slabs)| self.value(child, boards, slabs))
                    .reduce(
                        || vec![0.0; NUM_COMBOS],
                        |mut a, b| {
                            for (a, b) in a.iter_mut().zip(&b) {
                                *a += b;
                            }
                            a
                        },
                    )
            })
            .collect();
        for h in 0..NUM_COMBOS {
            out[h] = if mine {
                children
                    .iter()
                    .map(|c| c[h])
                    .fold(f64::NEG_INFINITY, f64::max)
            } else {
                children.iter().map(|c| c[h]).sum()
            };
        }
        out
    }
}

pub(crate) fn class_values(values: &[f64], scale: &[f64; NUM_COMBOS]) -> [f64; 169] {
    std::array::from_fn(|c| {
        Classes::get()
            .combos(c)
            .iter()
            .map(|&h| values[h] * scale[h])
            .sum::<f64>()
            / Classes::get().n(c) as f64
    })
}

pub(crate) fn discount(
    storage: &mut LeafStrategy,
    tree: &Subtree,
    hero: usize,
    update_offsets: &[usize],
    increments: &[f64],
    sums: &[f64],
    discount: &Discounts,
) {
    for (z, n) in tree.nodes.iter().enumerate() {
        if n.actor.map(|i| tree.active[i]) != Some(hero) || !tree.plays_street(n.street) {
            continue;
        }
        let start = storage.offsets[z];
        let end = storage
            .offsets
            .get(z + 1)
            .copied()
            .unwrap_or(storage.regrets.len());
        let update = update_offsets[z];
        for i in start..end {
            let j = update + (i - start);
            storage.regrets[i] += increments[j];
            storage.regrets[i] *= if storage.regrets[i] > 0.0 {
                discount.positive
            } else {
                discount.nonpositive
            };
            storage.sums[i] += discount.average * sums[j];
        }
    }
}
