use super::{
    Board, BucketSource, Subtree,
    cards::{Q, Strength},
    tree::StreetBoundary,
};
use crate::trunk::scratch::Reused;
use crate::trunk::{
    classes::{Classes, class},
    l0::{Model, Terminal, Tree, eval::Reach, solve::Discounts},
};
use anyhow::{Context, Result, ensure};
use nlh::NUM_COMBOS;
use rayon::prelude::*;
use std::{
    cell::RefCell,
    io::{BufReader, BufWriter, Read, Write},
};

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

    /// The f64 slots of the training buffers `threads` workers hold at once
    /// with `boards` boards per leaf. A worker trains one leaf at a time: it
    /// keeps two update buffers per chunk of boards until the leaf's chunks
    /// are reduced in board order, and pools its profile rows, all sized like
    /// that leaf. The bound assumes the workers train the largest leaves.
    pub fn training_buffer_slots(&self, threads: usize, boards: usize) -> usize {
        let buffers = 2 * boards.div_ceil(CHUNK) + LEAF_POOL;
        buffers.saturating_mul(self.largest_leaves(threads))
    }
}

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
        let mut nodes = 0;
        let mut slots = 0;
        let leaves = tree
            .nodes
            .iter()
            .enumerate()
            .filter_map(|(terminal, n)| {
                let t = n.terminal.as_ref()?.joint()?;
                let variant = source.leaf_variant(terminal);
                let source: &dyn BucketSource = if variant > 0 {
                    &source.variants()[variant - 1]
                } else {
                    source.low_spr().map_or(source, |(max_spr, finer)| {
                        if t.flop_spr <= max_spr { finer } else { source }
                    })
                };
                let mut size = 0;
                let offsets = t
                    .nodes
                    .iter()
                    .map(|n| {
                        let offset = size;
                        if n.actor.is_some() {
                            nodes += 1;
                            size += source.count(n.street) * n.children.len();
                        }
                        offset
                    })
                    .collect();
                if !keep.is_none_or(|k| k.contains(&terminal)) {
                    size = 0;
                }
                slots += size;
                Some(LeafStrategy {
                    terminal,
                    variant,
                    offsets,
                    regrets: vec![0.0; size],
                    sums: vec![0.0; size],
                })
            })
            .collect();
        Self {
            leaves,
            nodes,
            slots,
        }
    }

    /// The sizes of `new`'s full layout, without allocating it.
    pub fn layout(tree: &Tree, source: &dyn BucketSource) -> Layout {
        let mut layout = Layout::default();
        for (terminal, n) in tree.nodes.iter().enumerate() {
            let Some(t) = n.terminal.as_ref().and_then(|t| t.joint()) else {
                continue;
            };
            let variant = source.leaf_variant(terminal);
            let source: &dyn BucketSource =
                if variant > 0 {
                    &source.variants()[variant - 1]
                } else {
                    source.low_spr().map_or(source, |(max_spr, finer)| {
                        if t.flop_spr <= max_spr { finer } else { source }
                    })
                };
            let mut leaf_slots = 0;
            for n in t.nodes.iter().filter(|n| n.actor.is_some()) {
                layout.decisions += 1;
                leaf_slots += source.count(n.street) * n.children.len();
            }
            layout.slots += leaf_slots;
            layout.leaf_slots.push(leaf_slots);
        }
        layout
    }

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
    pub(crate) fn profile(&self, tree: &Subtree, average: bool) -> Reused<Vec<f64>> {
        let mut rows = Reused::take_bounded(&ROWS, LEAF_POOL, Vec::new);
        rows.resize(self.regrets.len(), 0.0);
        rows.fill(0.0);
        for (z, n) in tree.nodes.iter().enumerate() {
            if n.actor.is_none() || !tree.plays_street(n.street) {
                continue;
            }
            let start = self.offsets[z];
            let end = self.offsets.get(z + 1).copied().unwrap_or(rows.len());
            for (out, input) in rows[start..end].chunks_mut(n.children.len()).zip(
                if average {
                    &self.sums[start..end]
                } else {
                    &self.regrets[start..end]
                }
                .chunks(n.children.len()),
            ) {
                let sum: f64 = input.iter().map(|&r| r.max(0.0)).sum();
                let uniform = 1.0 / out.len() as f64;
                for (a, &r) in out.iter_mut().zip(input) {
                    *a = if sum > 0.0 { r.max(0.0) / sum } else { uniform };
                }
            }
        }
        rows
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
    /// Relative buckets per depth, `[depth][combo]`, for the node being visited.
    mapped: Vec<u32>,
    /// The hero's own reach and live combo count per bucket, `[bucket][2]`,
    /// at the node whose updates are being written.
    bucket_reach: Vec<f64>,
}

/// Buckets each live combo by the mid-point of its equal-strength group in the
/// actor's reach-weighted strength distribution (with no reach, by position),
/// crossed with the combo's class.
#[cfg(test)]
pub(crate) fn relative_buckets(strength: &Strength, reach: &[f64], out: &mut [u32]) {
    relative_leaf_buckets(strength, f64::INFINITY, 0, reach, None, out);
}

/// `relative_buckets` at a leaf with this flop SPR and card variant
/// (`LeafStrategy::variant`). Where the street has opponent levels
/// (`Strength::opponent`), `opponent` is the reach of the actor's opponent
/// at the node, and each combo's level is its showdown equity against it.
pub(crate) fn relative_leaf_buckets(
    strength: &Strength,
    spr: f64,
    variant: usize,
    reach: &[f64],
    opponent: Option<&[f64]>,
    out: &mut [u32],
) {
    percentile_buckets(strength, spr, variant, reach, out);
    if let Some(levels) = &strength.opponent {
        let opponent = opponent.expect("opponent levels need the opponent's reach at the node");
        equity_levels(strength, levels, variant, opponent, out);
    }
}

/// Replaces each live combo's strength level by equal ranges of its showdown
/// equity on the board so far (ties half) against `opponent`, among the
/// opponent combos sharing no card with it, with the variant's number of
/// levels; a combo no opponent combo can meet keeps its strength-table level
/// on that scale.
fn equity_levels(
    strength: &Strength,
    levels: &super::cards::OpponentLevels,
    variant: usize,
    opponent: &[f64],
    out: &mut [u32],
) {
    let catalog = Classes::get();
    let base = levels.levels;
    let n = if variant > 0 {
        levels.variants[variant - 1]
    } else {
        base
    };
    let (order, groups) = levels
        .showdown
        .as_ref()
        .map_or((&strength.order, &strength.groups), |(order, groups)| {
            (order, groups)
        });
    let mut all = Mass::default();
    for &h in order {
        all.add(catalog, h, opponent[h]);
    }
    let mut below = Mass::default();
    for &(start, end) in groups {
        let mut tie = Mass::default();
        for &h in &order[start..end] {
            tie.add(catalog, h, opponent[h]);
        }
        for &h in &order[start..end] {
            // `disjoint` removes the combo's own weight twice; add it back
            // where the sum holds it.
            let met = all.disjoint(catalog, h) + opponent[h];
            let old = strength.class[h] as usize / levels.stride % base;
            let level = if met > 0.0 {
                let tied = tie.disjoint(catalog, h) + opponent[h];
                let equity = (below.disjoint(catalog, h) + 0.5 * tied) / met;
                ((equity * n as f64) as usize).min(n - 1)
            } else {
                old * n / base
            };
            // A variant's intermediate may leave the u32 range; the result does not.
            out[h] = out[h]
                .wrapping_add((level * levels.stride) as u32)
                .wrapping_sub((old * levels.stride) as u32);
        }
        below.absorb(&tie);
    }
}

fn percentile_buckets(
    strength: &Strength,
    spr: f64,
    variant: usize,
    reach: &[f64],
    out: &mut [u32],
) {
    let (n, classes, class, shift) = if variant > 0 {
        let (count, classes, shift) = strength.variants[variant - 1];
        (count, classes, &strength.class, shift)
    } else {
        strength
            .low_spr
            .as_ref()
            .filter(|f| spr <= f.max_spr)
            .map_or(
                (strength.count, strength.classes, &strength.class, 0),
                |f| (f.count, f.classes, &f.class, 0),
            )
    };
    let total: f64 = strength.order.iter().map(|&h| reach[h]).sum();
    let count = n as f64;
    let live = strength.order.len() as f64;
    let mass = strength.prior + strength.prior_fraction * total;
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
    cards: (&crate::BettingState, &[nlh::Card], &Board),
    reach: (Option<&[f64]>, &[f64]),
    seats: [usize; 2],
    values: &mut [f64],
    best: Option<&mut [f64]>,
);

#[cfg(test)]
pub(super) fn checkdown_boundary_values(
    tree: &Subtree,
    boundary: &StreetBoundary,
    (_, _, board): (&crate::BettingState, &[nlh::Card], &Board),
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
    /// Weight each combo's regret by its own reach relative to the mean own
    /// reach of the combos sharing its bucket, instead of equally. With perfect
    /// recall every combo in a bucket has the same own reach and this is plain
    /// counterfactual regret; abstract buckets also hold combos the hero's
    /// range does not contain, which otherwise shape the shared strategy.
    pub own_reach_regret: bool,
}

pub(crate) struct Mapping<'a> {
    pub opponent: &'a [f64; NUM_COMBOS],
    pub own: &'a [f64; NUM_COMBOS],
    pub rows: Option<&'a [f64]>,
    pub normalize: bool,
}

impl Scratch {
    #[cfg(test)]
    pub(crate) fn mapped(&self) -> &[u32] {
        &self.mapped
    }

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
        // Specialize once at the root, keeping mapping branches and slab work
        // out of the default traversal's hot loops.
        if pass.mapping.is_some() {
            self.run::<true>(pass, updates, pass.hero);
        } else {
            self.run::<false>(pass, updates, pass.hero);
        }
    }

    /// Evaluate another seat's utility while retaining the active hero's
    /// strategy and relative bucket mapping.
    #[cfg(test)]
    pub(crate) fn pass_for_payoff(&mut self, pass: &Pass<'_>, payoff_seat: usize) {
        if pass.mapping.is_some() {
            self.run::<true>(pass, None, payoff_seat);
        } else {
            self.run::<false>(pass, None, payoff_seat);
        }
    }

    fn run<const MAPPING: bool>(
        &mut self,
        pass: &Pass<'_>,
        mut updates: Option<(&mut [f64], &mut [f64], f64)>,
        payoff_seat: usize,
    ) {
        let walk = Walk {
            pass,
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
        self.visit::<MAPPING>(&walk, &mut updates, 0, 0, [0; 2], 0);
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
    fn visit<const MAPPING: bool>(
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
            own_reach_regret,
            ..
        } = walk.pass;
        let local = walk.local;
        let n = &tree.nodes[z];
        if n.actor.is_none() {
            let catalog = Classes::get();
            let slab = &self.opponent[opponent..opponent + NUM_COMBOS];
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
                &n.payoffs,
                walk.payoff_seat,
                local,
                &mut self.values[out..out + NUM_COMBOS],
            );
            if auxiliary {
                self.best[out..out + NUM_COMBOS]
                    .copy_from_slice(&self.values[out..out + NUM_COMBOS]);
            }
            return;
        }
        self.grow::<MAPPING>(walk, depth + 1);
        let mine = n.actor == Some(local);
        let k = n.children.len();
        let street = n.street.index() - 1;
        let tracked = board.tracked(street);
        let at = depth * NUM_COMBOS;
        let relative = if let Some(strength) = &board.relative {
            let (own_slab, opponent_slab) = if MAPPING {
                (&self.map_own, &self.map_opponent)
            } else {
                (&self.own, &self.opponent)
            };
            let (own, opponent) = if MAPPING && mapping.as_ref().unwrap().rows.is_none() {
                (0, 0)
            } else {
                (own, opponent)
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
            relative_leaf_buckets(
                &strength[street],
                tree.flop_spr,
                storage.variant,
                reach,
                Some(other),
                &mut self.mapped[at..at + NUM_COMBOS],
            );
            true
        } else {
            false
        };
        let buckets = &board.buckets[street];
        let offset = storage.offsets[z];
        let next = (depth + 1) * NUM_COMBOS;
        let children = (depth + 1) * walk.width * NUM_COMBOS;
        for (a, &child) in n.children.iter().enumerate() {
            let (slab, from) = if mine {
                (&mut self.own, own)
            } else {
                (&mut self.opponent, opponent)
            };
            let map = if relative {
                &self.mapped[at..at + NUM_COMBOS]
            } else {
                &buckets[..]
            };
            for &h in tracked {
                slab[next + h] = slab[from + h] * rows[offset + map[h] as usize * k + a];
            }
            if MAPPING && let Some(mapping_rows) = mapping.as_ref().unwrap().rows {
                let (slab, from) = if mine {
                    (&mut self.map_own, own)
                } else {
                    (&mut self.map_opponent, opponent)
                };
                for &h in tracked {
                    slab[next + h] =
                        slab[from + h] * mapping_rows[offset + map[h] as usize * k + a];
                }
                if mapping.as_ref().unwrap().normalize {
                    let entry: f64 = tracked.iter().map(|&h| slab[h]).sum();
                    let total: f64 = tracked.iter().map(|&h| slab[next + h]).sum();
                    if total > 0.0 {
                        let factor = entry / total;
                        for &h in tracked {
                            slab[next + h] *= factor;
                        }
                    }
                }
            }
            if !mine {
                self.fresh[depth + 1] = false;
            }
            let reach = if mine { [opponent, next] } else { [next, own] };
            let out = children + a * NUM_COMBOS;
            if let Some(boundary) = tree.boundary(child) {
                let [opponent, own] = reach;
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
            } else {
                self.visit::<MAPPING>(walk, updates, child, depth + 1, reach, out);
            }
        }
        let map = if relative {
            &self.mapped[at..at + NUM_COMBOS]
        } else {
            &buckets[..]
        };
        let weighted = mine && own_reach_regret && updates.is_some();
        if weighted {
            let end = storage
                .offsets
                .get(z + 1)
                .copied()
                .unwrap_or(storage.regrets.len());
            self.bucket_reach.clear();
            self.bucket_reach.resize(2 * ((end - offset) / k), 0.0);
            for &h in &board.sorted {
                let b = 2 * map[h] as usize;
                self.bucket_reach[b] += self.own[own + h];
                self.bucket_reach[b + 1] += 1.0;
            }
        }
        for &h in &board.sorted {
            let row = offset + map[h] as usize * k;
            let mut value = 0.0;
            if mine {
                let mut best = f64::NEG_INFINITY;
                for a in 0..k {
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
                    // The combo's own reach over its bucket's mean; a bucket
                    // nobody reaches keeps plain counterfactual regret. At 1
                    // the product is exact, so unweighted updates are unchanged.
                    let share = if weighted {
                        let b = 2 * map[h] as usize;
                        let (total, count) = (self.bucket_reach[b], self.bucket_reach[b + 1]);
                        if total > 0.0 {
                            self.own[own + h] * count / total
                        } else {
                            1.0
                        }
                    } else {
                        1.0
                    };
                    for a in 0..k {
                        regrets[row + a] += *weight
                            * share
                            * scale[h]
                            * (self.values[children + a * NUM_COMBOS + h] - value);
                        sums[row + a] += *weight * self.own[own + h] * rows[row + a];
                    }
                }
            } else {
                let mut best = 0.0;
                for a in 0..k {
                    let child = children + a * NUM_COMBOS + h;
                    value += self.values[child];
                    if auxiliary {
                        best += self.best[child];
                    }
                }
                self.values[out + h] = value;
                if auxiliary {
                    self.best[out + h] = best;
                }
            }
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
    let rho = |seat: usize, h: usize| reach.range(model, seat, class(h));
    let folded: [f64; 169] = std::array::from_fn(|c| reach.folded(tree.seats, active, hero, c) / Q);
    let mut opponent_input = Reused::take_with(&INPUTS, || Box::new([0.0; NUM_COMBOS]));
    let mut own = Reused::take_with(&INPUTS, || Box::new([0.0; NUM_COMBOS]));
    let mut scale = Reused::take_with(&INPUTS, || Box::new([0.0; NUM_COMBOS]));
    for h in 0..NUM_COMBOS {
        opponent_input[h] = rho(opponent, h);
    }
    for h in 0..NUM_COMBOS {
        own[h] = rho(hero, h);
    }
    for h in 0..NUM_COMBOS {
        scale[h] = folded[class(h)];
    }
    (opponent_input, own, scale)
}

/// What `folded_expectations` sums over the hands of the two seats left on one board.
#[derive(Clone, Copy, Default)]
pub(crate) struct FoldedSums {
    /// Per seat, its payoff times the mass of the hands.
    pub(crate) payoffs: [f64; crate::types::MAX_SEATS],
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
        own_reach_regret: false,
    };
    let walk = Walk {
        pass: &pass,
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
                pass.tree.flop_spr,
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

pub(crate) fn folded_class_values(
    tree: &Tree,
    model: &Model<'_>,
    reach: &Reach,
    terminal: usize,
    hero: usize,
    expected: f64,
) -> [f64; 169] {
    let active = &tree.nodes[terminal].terminal.as_ref().unwrap().active;
    std::array::from_fn(|c| {
        if model.weights[hero][c] == 0.0 {
            return 0.0;
        }
        expected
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
        own_reach_regret: false,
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
pub(crate) fn informed_best_response(
    tree: &Subtree,
    storage: &LeafStrategy,
    rows: &[f64],
    boards: &[Board],
    hero: usize,
    opponent: &[f64; NUM_COMBOS],
) -> Vec<f64> {
    let walk = Informed {
        tree,
        storage,
        rows,
        boards,
        hero,
        local: usize::from(tree.active[0] != hero),
    };
    let group: Vec<usize> = (0..boards.len()).collect();
    let reach: Vec<Vec<f64>> = group.iter().map(|_| opponent.to_vec()).collect();
    walk.value(0, &group, &reach)
}

struct Informed<'a> {
    tree: &'a Subtree,
    storage: &'a LeafStrategy,
    rows: &'a [f64],
    boards: &'a [Board],
    hero: usize,
    local: usize,
}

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

    /// Node `z`'s value summed over `group`, boards that agree on the cards
    /// `z` sees, with the opponent's reach per board in `reach`.
    fn value(&self, z: usize, group: &[usize], reach: &[Vec<f64>]) -> Vec<f64> {
        let catalog = Classes::get();
        let n = &self.tree.nodes[z];
        let mut out = vec![0.0; NUM_COMBOS];
        if n.actor.is_none() {
            let mut values = vec![0.0; NUM_COMBOS];
            for (&b, slab) in group.iter().zip(reach) {
                let board = &self.boards[b];
                let total = Mass::of(board, catalog, slab);
                settle(
                    board,
                    catalog,
                    &total,
                    slab,
                    &n.payoffs,
                    self.hero,
                    self.local,
                    &mut values,
                );
                for &h in &board.sorted {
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
                                self.tree.flop_spr,
                                self.storage.variant,
                                slab,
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
                let child_reach: Vec<Vec<f64>> = if mine {
                    reach.to_vec()
                } else {
                    group
                        .iter()
                        .zip(reach)
                        .zip(&maps)
                        .map(|((&b, slab), map)| {
                            let mut next = vec![0.0; NUM_COMBOS];
                            for &h in self.boards[b].tracked(street) {
                                next[h] = slab[h] * self.rows[offset + map[h] as usize * k + a];
                            }
                            next
                        })
                        .collect()
                };
                if let Some(boundary) = self.tree.boundary(child) {
                    let mut values = vec![0.0; NUM_COMBOS];
                    let mut out = vec![0.0; NUM_COMBOS];
                    for (&b, slab) in group.iter().zip(&child_reach) {
                        let board = &self.boards[b];
                        boundary.value(
                            self.tree,
                            board,
                            (None, slab),
                            [self.hero; 2],
                            &mut values,
                            None,
                        );
                        for &h in &board.sorted {
                            out[h] += values[h];
                        }
                    }
                    return out;
                }
                let seen = self.seen(child);
                let mut parts: Vec<(Vec<usize>, Vec<Vec<f64>>)> = Vec::new();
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
        for i in start..end {
            storage.regrets[i] += increments[i];
            storage.regrets[i] *= if storage.regrets[i] > 0.0 {
                discount.positive
            } else {
                discount.nonpositive
            };
            storage.sums[i] += discount.average * sums[i];
        }
    }
}
