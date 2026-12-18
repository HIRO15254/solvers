//! Three-player postflop leaf solver.

use anyhow::{Context, Result, ensure};
use nlh::betting::{BettingState, HandPhase, SeatStatus};
use nlh::{
    BoardRanker, Card, MAX_SEATS, NUM_CLASSES, NUM_COMBOS, SeatId, SeatVec, Street, class_index,
    combo_cards, rank_of,
};
use rand::{Rng, SeedableRng};
use rand_chacha::ChaCha8Rng;
use rayon::prelude::*;
use rustc_hash::FxHashMap;
use serde::{Deserialize, Serialize};

use super::tree::Terminal;
use super::values::{FlopTable, StatelessFlopProvider};
use crate::{HoldemGame, trunk::classes::Ordering3};

#[derive(Clone, Copy, Debug, Serialize, Deserialize)]
pub struct ThreeOptions {
    pub flops: usize,
    pub buckets: usize,
    pub iterations: usize,
    pub samples: usize,
    pub seed: u64,
    /// Deals per sweep of each hero class's own response to the other seats' average
    /// strategies; 0 leaves the table with the shared bucket strategy's values. The shared
    /// strategy was shaped by each class in proportion to its weight in the seat's range, and
    /// not at all by a class outside it. A class's table value is therefore the shared
    /// strategy's at its share of the seat's heaviest class, and its own response's for the
    /// rest: against opponents that cannot answer it, the own response of a class inside the
    /// range overstates its value.
    #[serde(default, skip_serializing_if = "is_zero")]
    pub own: usize,
    /// Deals from all ranges draw the flop at random and redraw it with the hands on a
    /// collision, so a flop the ranges often hit is as rare as in play. Without it the training
    /// deals every flop equally often.
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub dealt_flops: bool,
    /// Diagnostic: deals per sweep of each hero class's own response to the other seats'
    /// average strategies (`ThreeTable::response`); 0 skips it.
    #[serde(default, skip_serializing_if = "is_zero")]
    pub responses: usize,
    /// Diagnostic: deals per sweep of each seat's bucket-level response to the other seats'
    /// average strategies (`ThreeResponse::exploit`); 0 skips it.
    #[serde(default, skip_serializing_if = "is_zero")]
    pub exploit: usize,
}
fn is_zero(deals: &usize) -> bool {
    *deals == 0
}
impl Default for ThreeOptions {
    /// 128 flops: with 16, swapping the flop set moved a seat's mean gain by up to 0.14 prize
    /// units (0.017 with 128). `samples` is per hero class and seat.
    fn default() -> Self {
        Self {
            flops: 128,
            buckets: 16,
            iterations: 2_000_000,
            samples: 2000,
            seed: 0,
            own: 0,
            responses: 0,
            exploit: 0,
            dealt_flops: false,
        }
    }
}

/// Held-out checks of one leaf solve. They draw from their own random stream, so the table's
/// values do not depend on them.
#[derive(Clone, Default, Serialize, Deserialize)]
pub struct ThreeResponse {
    /// Per active seat and class, on the same `samples` deals drawn after the response was
    /// trained: the mean value when the class plays the shared bucket strategy, its standard
    /// error, the mean gain of the class's own response over it, that gain's standard error, the
    /// mean gain of always checking and folding, and its standard error. `None` for a class with
    /// no compatible deal. Empty without `ThreeOptions::responses`.
    pub classes: Vec<Vec<Option<[f64; 6]>>>,
    /// Per active seat, on `samples` deals from all ranges drawn after the response was trained:
    /// the mean gain of the seat's bucket-level response over its average strategy and the
    /// gain's standard error. Empty without `ThreeOptions::exploit`.
    pub exploit: Vec<[f64; 2]>,
    /// Per flop, the share of the training's hand draws that fit the flop and each other. Empty
    /// with `ThreeOptions::dealt_flops`.
    pub flop_acceptance: Vec<f64>,
    /// Per active seat, on `samples` deals from all ranges: the seat's mean value with every flop
    /// dealt equally often, as the training deals them, less its mean value with the flops
    /// weighted by `flop_acceptance`, and the difference's standard error. Empty when the
    /// training made no deal.
    #[serde(default)]
    pub flop_weighting: Vec<[f64; 2]>,
}

#[derive(Clone, Default, Serialize, Deserialize)]
pub struct ThreeTable {
    /// Per active seat and class; `None` for a class with no compatible deal.
    pub active: Vec<Vec<Option<f64>>>,
    pub folded: Vec<(usize, f64)>,
    #[serde(default)]
    pub infosets: usize,
    /// Diagnostic: each active seat's mean utility over deals drawn from all ranges,
    /// the same deals as `folded`.
    #[serde(default)]
    pub range_means: Vec<f64>,
    /// Always serialized: solver states store tables with postcard, which cannot decode a
    /// skipped field.
    #[serde(default)]
    pub response: Option<ThreeResponse>,
}

impl FlopTable for ThreeTable {
    fn active(&self) -> &[Vec<Option<f64>>] {
        &self.active
    }

    fn folded(&self) -> &[(usize, f64)] {
        &self.folded
    }
}

pub(super) struct ThreeProvider<'a> {
    pub boards: &'a ThreeBoards,
    pub options: &'a ThreeOptions,
}

impl StatelessFlopProvider for ThreeProvider<'_> {
    type Table = ThreeTable;

    fn value(
        &self,
        game: &HoldemGame,
        leaf: &Terminal,
        node: usize,
        ranges: &[[f64; NUM_CLASSES]],
    ) -> Result<Option<ThreeTable>> {
        if leaf.active.len() != 3 || leaf.state.flop_players != 3 {
            return Ok(None);
        }
        let ranges: &[[f64; NUM_CLASSES]; 3] = ranges.try_into()?;
        if ranges.iter().any(|row| row.iter().sum::<f64>() <= 1e-12) {
            return Ok(None);
        }
        let seed = self.options.seed ^ (node as u64).wrapping_mul(0x9e3779b97f4a7c15);
        solve_leaf(game, leaf, ranges, self.boards, self.options, seed)
    }
}

#[derive(Clone, Copy)]
struct Combo {
    cards: [Card; 2],
    class: usize,
    mask: u64,
}
fn mask(c: Card) -> u64 {
    1u64 << c.index()
}
fn combos() -> Vec<Combo> {
    (0..NUM_COMBOS)
        .map(|i| {
            let (a, b) = combo_cards(i);
            Combo {
                cards: [a, b],
                class: class_index(
                    a.rank().max(b.rank()),
                    a.rank().min(b.rank()),
                    a.suit() == b.suit(),
                ),
                mask: mask(a) | mask(b),
            }
        })
        .collect()
}
fn board_key(board: &[Card]) -> [u8; 5] {
    let mut key = [u8::MAX; 5];
    for (i, c) in board.iter().enumerate() {
        key[i] = c.index() as u8;
    }
    key[..board.len()].sort_unstable();
    key
}
#[derive(Default)]
struct BucketScratch {
    ranked: Vec<u32>,
    order: Vec<(f64, usize)>,
}

fn ranked_combos(ranked: &mut Vec<u32>, board: [Card; 5], used: u64, combos: &[Combo]) {
    let ranker = BoardRanker::new(board);
    ranked.clear();
    ranked.extend(
        combos
            .iter()
            .enumerate()
            .filter(|(_, c)| c.mask & used == 0)
            .map(|(i, c)| {
                // Sorting the packed key orders first by rank, then by combo index.
                (u32::from(ranker.rank(c.cards).0) << 16) | i as u32
            }),
    );
    ranked.sort_unstable();
}

fn position_buckets(order: impl ExactSizeIterator<Item = usize>, count: usize) -> Vec<u16> {
    let len = order.len();
    let mut result = vec![0; NUM_COMBOS];
    for (position, i) in order.enumerate() {
        result[i] = (position * count / len) as u16;
    }
    result
}

fn bucket_table(
    scratch: &mut BucketScratch,
    key: [u8; 5],
    count: usize,
    combos: &[Combo],
) -> Vec<u16> {
    let BucketScratch { ranked, order } = scratch;
    let len = key.iter().position(|&c| c == u8::MAX).unwrap_or(key.len());
    let mut board = key.map(|c| Card::from_index(if c == u8::MAX { 0 } else { c }));
    let board_mask = board[..len].iter().fold(0, |m, &c| m | mask(c));
    if len == board.len() {
        // On a complete board the squared percentile increases with rank, and
        // combos with the same rank are ordered by combo index either way.
        ranked_combos(ranked, board, board_mask, combos);
        return position_buckets(ranked.iter().map(|&entry| usize::from(entry as u16)), count);
    }
    let seed = key[..len].iter().fold(0x85ebca6bu64, |h, &x| {
        h.wrapping_mul(1099511628211) ^ u64::from(x)
    });
    let mut rng = ChaCha8Rng::seed_from_u64(seed);
    let mut scores = [0.0; NUM_COMBOS];
    let mut counts = [0u32; NUM_COMBOS];
    for _ in 0..8 {
        let mut used = board_mask;
        for slot in &mut board[len..] {
            loop {
                let c = Card::from_index(rng.gen_range(0..52));
                if used & mask(c) == 0 {
                    used |= mask(c);
                    *slot = c;
                    break;
                }
            }
        }
        ranked_combos(ranked, board, used, combos);
        let mut i = 0;
        while i < ranked.len() {
            let rank = ranked[i] >> 16;
            let mut j = i + 1;
            while j < ranked.len() && ranked[j] >> 16 == rank {
                j += 1;
            }
            let hs = (i as f64 + (j - i) as f64 * 0.5) / ranked.len() as f64;
            for &entry in &ranked[i..j] {
                let c = usize::from(entry as u16);
                scores[c] += hs * hs;
                counts[c] += 1;
            }
            i = j;
        }
    }
    order.clear();
    order.extend(
        combos
            .iter()
            .enumerate()
            .filter(|(_, c)| c.mask & board_mask == 0)
            .map(|(i, _)| {
                (
                    if counts[i] == 0 {
                        0.0
                    } else {
                        scores[i] / f64::from(counts[i])
                    },
                    i,
                )
            }),
    );
    order.sort_unstable_by(|a, b| a.0.total_cmp(&b.0).then(a.1.cmp(&b.1)));
    position_buckets(order.iter().map(|&(_, i)| i), count)
}

struct Flop {
    cards: [Card; 3],
    mask: u64,
    table: u32,
    /// Turn tables on the diagonal; river tables in both orders off it.
    runouts: Box<[[u32; 52]; 52]>,
}

/// Immutable board abstraction shared by independent leaf solves.
pub struct ThreeBoards {
    flops: Vec<Flop>,
    tables: Vec<Vec<u16>>,
    buckets: usize,
}
impl ThreeBoards {
    pub fn new(options: &ThreeOptions) -> Result<Self> {
        ensure!(
            options.flops > 0 && (1..=u16::MAX as usize).contains(&options.buckets),
            "invalid board parameters"
        );
        let mut rng = ChaCha8Rng::seed_from_u64(options.seed);
        let mut flops = Vec::with_capacity(options.flops);
        for _ in 0..options.flops {
            let mut f = [Card::from_index(0); 3];
            let mut used = 0;
            for slot in &mut f {
                loop {
                    let c = Card::from_index(rng.gen_range(0..52));
                    if used & mask(c) == 0 {
                        *slot = c;
                        used |= mask(c);
                        break;
                    }
                }
            }
            flops.push(f);
        }
        Self::with_flops(flops, options.buckets)
    }

    /// Bucket tables for a given flop set (e.g. to reproduce another tool's flops).
    pub fn with_flops(flops: Vec<[Card; 3]>, buckets: usize) -> Result<Self> {
        ensure!(
            !flops.is_empty() && (1..=u16::MAX as usize).contains(&buckets),
            "invalid board parameters"
        );
        for flop in &flops {
            ensure!(
                flop[0] != flop[1] && flop[0] != flop[2] && flop[1] != flop[2],
                "duplicate flop card"
            );
        }
        let mut keys = Vec::new();
        let mut indices = FxHashMap::default();
        let mut index = |key| {
            *indices.entry(key).or_insert_with(|| {
                // At most C(52, 3) + C(52, 4) + C(52, 5) distinct boards.
                let index = keys.len() as u32;
                keys.push(key);
                index
            })
        };
        let flops = flops
            .into_iter()
            .map(|cards| {
                let [a, b, c] = cards;
                let table = index(board_key(&cards));
                let used = cards.iter().fold(0, |m, &c| m | mask(c));
                let mut runouts = Box::new([[0; 52]; 52]);
                for turn in 0..52 {
                    let t = Card::from_index(turn as u8);
                    if used & mask(t) != 0 {
                        continue;
                    }
                    runouts[turn][turn] = index(board_key(&[a, b, c, t]));
                    for river in turn + 1..52 {
                        let r = Card::from_index(river as u8);
                        if used & mask(r) == 0 {
                            let i = index(board_key(&[a, b, c, t, r]));
                            runouts[turn][river] = i;
                            runouts[river][turn] = i;
                        }
                    }
                }
                Flop {
                    cards,
                    mask: used,
                    table,
                    runouts,
                }
            })
            .collect();
        drop(indices);
        let combos = combos();
        let tables = keys
            .into_par_iter()
            .map_init(BucketScratch::default, |scratch, k| {
                bucket_table(scratch, k, buckets, &combos)
            })
            .collect();
        Ok(Self {
            flops,
            tables,
            buckets,
        })
    }
}

/// Maximum scripted actions at a three-player postflop decision.
const MAX_ACTIONS: usize = 8;
/// Maximum number of public decision and terminal nodes in one three-player flop tree.
const MAX_NODES: usize = 200_000;

#[derive(Clone, Copy)]
struct Decision {
    actor: usize,
    street: usize,
    first_child: usize,
    len: usize,
    info_row: usize,
}

enum Node {
    Decision(Decision),
    Terminal {
        state: Box<BettingState>,
        first_payoff: usize,
        uncontested: bool,
    },
}

struct ThreeTree {
    nodes: Vec<Node>,
    children: Vec<usize>,
    info_rows: usize,
    payoff_slots: usize,
}

pub(crate) fn validate_tree(game: &HoldemGame, leaf: &Terminal) -> Result<()> {
    ThreeTree::build(game, leaf).map(|_| ()).map_err(|error| {
        if error.is::<spot::SpotError>() {
            return error;
        }
        error.context(
            "three-player flop solve exceeds the script limits or cannot build its tree; \
             simplify [tree] script, for example: \
             flop, turn, river when flop_players == 3 { replace bet [50%] remove raise }",
        )
    })
}

impl ThreeTree {
    fn build(game: &HoldemGame, terminal: &Terminal) -> Result<Self> {
        let mut tree = Self {
            nodes: Vec::new(),
            children: Vec::new(),
            info_rows: 0,
            payoff_slots: 0,
        };
        let root = terminal.three_root.as_deref().unwrap_or(&terminal.state);
        let mut pending = vec![(None, root.clone(), 1)];
        while let Some((parent_edge, state, depth)) = pending.pop() {
            if depth > crate::trunk::MAX_TREE_DEPTH {
                return Err(spot::SpotError::new(
                    spot::Code::NLH003,
                    "tree",
                    format!(
                        "three-player action line on {:?} exceeds the maximum tree depth of {}",
                        state.street,
                        crate::trunk::MAX_TREE_DEPTH
                    ),
                )
                .into());
            }
            let index = tree.nodes.len();
            if let Some(edge) = parent_edge {
                tree.children[edge] = index;
            }
            if state.phase != HandPhase::Betting {
                let uncontested = matches!(state.phase, HandPhase::Uncontested { .. });
                tree.nodes.push(Node::Terminal {
                    state: Box::new(state),
                    first_payoff: tree.payoff_slots,
                    uncontested,
                });
                tree.payoff_slots += if uncontested { 1 } else { Ordering3::ALL.len() };
                continue;
            }
            let seat = game
                .actor(&state)
                .context("three-player decision without an actor")?;
            let actor = terminal
                .active
                .iter()
                .position(|&s| s == seat)
                .context("three-player actor outside the active seats")?;
            let actions = game.legal_actions(&state);
            let len = actions.len();
            if len == 0 {
                return Err(crate::trunk::empty_menu(game, &state, seat).into());
            }
            ensure!(
                len <= MAX_ACTIONS,
                "three-player flop decision has {len} actions; the action cap is {MAX_ACTIONS}"
            );
            ensure!(
                index + 1 + pending.len() + len <= MAX_NODES,
                "three-player flop tree is too large (maximum {MAX_NODES} nodes); \
                 its size is determined by the script's flop/turn/river rules for flop_players == 3"
            );
            let first_child = tree.children.len();
            tree.children.resize(first_child + len, 0);
            tree.nodes.push(Node::Decision(Decision {
                actor,
                street: state.street.index() - Street::Flop.index(),
                first_child,
                len,
                info_row: tree.info_rows,
            }));
            tree.info_rows += usize::from(len > 1);
            for a in (0..len).rev() {
                pending.push((
                    Some(first_child + a),
                    game.next_state_with(&state, &actions, a),
                    depth + 1,
                ));
            }
        }
        Ok(tree)
    }

    fn child(&self, decision: Decision, action: usize) -> usize {
        self.children[decision.first_child + action]
    }
}
#[derive(Clone, Copy, Default)]
struct Info {
    regret: [f64; MAX_ACTIONS],
    sum: [f64; MAX_ACTIONS],
    visited: bool,
}
fn normalized(weights: [f64; MAX_ACTIONS], n: usize) -> [f64; MAX_ACTIONS] {
    let total: f64 = weights[..n].iter().sum();
    let mut out = [0.0; MAX_ACTIONS];
    for i in 0..n {
        out[i] = if total > 0.0 {
            weights[i] / total
        } else {
            1.0 / n as f64
        };
    }
    out
}
impl Info {
    fn strategy(&self, n: usize) -> [f64; MAX_ACTIONS] {
        normalized(self.regret.map(|r| r.max(0.0)), n)
    }
}
struct Infos {
    /// Unvisited decisions have offset zero; their bucket rows are allocated on first visit.
    rows: Vec<usize>,
    entries: Vec<Info>,
    averages: Vec<[f64; MAX_ACTIONS]>,
    visited: usize,
}
impl Infos {
    fn new(rows: usize) -> Self {
        Self {
            rows: vec![0; rows],
            entries: vec![Info::default()],
            averages: Vec::new(),
            visited: 0,
        }
    }

    fn visit(&mut self, row: usize, bucket: u16, buckets: usize) -> usize {
        let start = &mut self.rows[row];
        if *start == 0 {
            *start = self.entries.len();
            self.entries.resize(*start + buckets, Info::default());
        }
        let index = *start + usize::from(bucket);
        let info = &mut self.entries[index];
        if !info.visited {
            info.visited = true;
            self.visited += 1;
        }
        index
    }

    fn freeze(&mut self, nodes: &[Node], buckets: usize) {
        self.averages = std::mem::take(&mut self.entries)
            .into_iter()
            .map(|info| info.sum)
            .collect();
        for node in nodes {
            if let Node::Decision(decision) = node
                && decision.len > 1
            {
                let start = self.rows[decision.info_row];
                if start != 0 {
                    for sum in &mut self.averages[start..start + buckets] {
                        *sum = normalized(*sum, decision.len);
                    }
                }
            }
        }
    }

    fn average(&self, decision: Decision, bucket: u16) -> [f64; MAX_ACTIONS] {
        let start = self.rows[decision.info_row];
        if start == 0 {
            let mut uniform = [0.0; MAX_ACTIONS];
            uniform[..decision.len].fill(1.0 / decision.len as f64);
            uniform
        } else {
            self.averages[start + usize::from(bucket)]
        }
    }
}
#[derive(Clone, Copy, Hash, PartialEq, Eq)]
struct Key {
    node: usize,
    bucket: u16,
}
struct Deal {
    /// Index of the flop.
    flop: usize,
    buckets: [[u16; 3]; 3],
    ranks: [u16; 3],
    ordering: usize,
    /// Draws this deal took, the accepted one included.
    attempts: u64,
}
/// How one seat decides in an evaluation, in place of the shared average strategy.
enum Own<'a> {
    /// Checks and folds to a bet when allowed; otherwise takes the first legal action.
    CheckFold,
    /// The action of a response where it has one.
    Response(&'a Response),
}
/// Where a seat's own response leaves the shared average strategy: the action it takes.
type Response = FxHashMap<Key, u8>;
/// Sweeps of policy improvement in a response.
const SWEEPS: usize = 4;
/// A response leaves the shared strategy at an information set only for an action whose mean
/// advantage is at least this many standard errors, over at least `MIN_VISITS` visits.
const ADVANTAGE_ERRORS: f64 = 2.0;
const MIN_VISITS: usize = 8;
/// One sweep's record of an information set: per action, the sum and the sum of squares of its
/// advantage over the value of the response so far.
#[derive(Clone, Copy, Default)]
struct Advantage {
    visits: usize,
    sum: [f64; MAX_ACTIONS],
    squares: [f64; MAX_ACTIONS],
}
/// Mean and standard error of `n` values with sum `sum` and sum of squares `squares`.
fn moments(sum: f64, squares: f64, n: usize) -> [f64; 2] {
    let n = n as f64;
    let mean = sum / n;
    let variance = (squares / n - mean * mean).max(0.0);
    [mean, (variance / (n - 1.0).max(1.0)).sqrt()]
}
const DRAW_BINS: usize = 256;

struct RangeDraw {
    cumulative: Vec<f64>,
    cuts: [u16; DRAW_BINS + 1],
}
impl RangeDraw {
    fn new(cumulative: Vec<f64>) -> Self {
        let total = cumulative[NUM_COMBOS - 1];
        let cuts = std::array::from_fn(|bin| {
            let bound = (bin as f64 / DRAW_BINS as f64) * total;
            cumulative.partition_point(|v| *v <= bound) as u16
        });
        Self { cumulative, cuts }
    }

    fn index(&self, unit: f64) -> usize {
        let bin = (unit * DRAW_BINS as f64) as usize;
        let start = usize::from(self.cuts[bin]);
        let end = usize::from(self.cuts[bin + 1]);
        let x = unit * self.cumulative[NUM_COMBOS - 1];
        // These power-of-two bin boundaries bracket `unit` exactly. Multiplication by
        // the positive total is monotone even when rounding puts `x` on a boundary.
        start + self.cumulative[start..end].partition_point(|v| *v <= x)
    }
}
struct Engine<'a> {
    game: &'a HoldemGame,
    terminal: &'a Terminal,
    boards: &'a ThreeBoards,
    options: &'a ThreeOptions,
    combos: Vec<Combo>,
    by_class: [Vec<usize>; NUM_CLASSES],
    draws: [RangeDraw; 3],
    tree: ThreeTree,
    infos: Infos,
    payoffs: Vec<Option<[f64; MAX_SEATS]>>,
}
impl Engine<'_> {
    fn deal(
        &self,
        rng: &mut ChaCha8Rng,
        flop_index: usize,
        hero: Option<(usize, usize)>,
    ) -> Result<Option<Deal>> {
        // A deal needs a hero combo that fits some flop.
        if !hero.is_none_or(|(_, class)| {
            self.boards.flops.iter().any(|flop| {
                self.by_class[class]
                    .iter()
                    .any(|&i| self.combos[i].mask & flop.mask == 0)
            })
        }) {
            return Ok(None);
        }
        for attempt in 1..=1_000_000 {
            // A hero-conditioned deal redraws the flop and the hero combo on every collision, so
            // the class's flops and combos keep the weights they have in play.
            let flop_index = if hero.is_some() || self.options.dealt_flops {
                rng.gen_range(0..self.boards.flops.len())
            } else {
                flop_index
            };
            let flop = &self.boards.flops[flop_index];
            let mut used = flop.mask;
            let mut indices = [0; 3];
            if let Some((seat, class)) = hero {
                let candidates = &self.by_class[class];
                let index = candidates[rng.gen_range(0..candidates.len())];
                if used & self.combos[index].mask != 0 {
                    continue;
                }
                indices[seat] = index;
                used |= self.combos[index].mask;
            }
            let mut valid = true;
            for (s, slot) in indices.iter_mut().enumerate() {
                if hero.is_some_and(|(h, _)| h == s) {
                    continue;
                }
                let idx = self.draws[s].index(rng.r#gen::<f64>());
                if used & self.combos[idx].mask != 0 {
                    valid = false;
                    break;
                }
                used |= self.combos[idx].mask;
                *slot = idx;
            }
            if !valid {
                continue;
            }
            let [a, b, c] = flop.cards;
            let mut board = [a, b, c, Card::from_index(0), Card::from_index(0)];
            for slot in &mut board[3..] {
                loop {
                    let c = Card::from_index(rng.gen_range(0..52));
                    if used & mask(c) == 0 {
                        used |= mask(c);
                        *slot = c;
                        break;
                    }
                }
            }
            let turn = board[3].index();
            let river = board[4].index();
            let row = &flop.runouts[turn];
            let tables =
                [flop.table, row[turn], row[river]].map(|i| &self.boards.tables[i as usize]);
            let buckets = indices.map(|i| tables.map(|table| table[i]));
            let ranks = std::array::from_fn(|s| {
                rank_of(board.into_iter().chain(self.combos[indices[s]].cards)).0
            });
            return Ok(Some(Deal {
                flop: flop_index,
                buckets,
                ranks,
                ordering: Ordering3::from_ranks(ranks[0], ranks[1], ranks[2]).index(),
                attempts: attempt,
            }));
        }
        // The ranges (with the hero class) leave no compatible deal, or almost none.
        Ok(None)
    }
    #[inline]
    fn award(&mut self, node: usize, deal: &Deal, seat: usize) -> Result<f64> {
        let Node::Terminal {
            first_payoff,
            uncontested,
            ..
        } = self.tree.nodes[node]
        else {
            unreachable!("only terminal nodes are settled");
        };
        let slot = first_payoff + if uncontested { 0 } else { deal.ordering };
        if let Some(values) = &self.payoffs[slot] {
            Ok(values[seat])
        } else {
            self.fill_payoff(node, slot, deal.ranks, seat)
        }
    }

    #[cold]
    fn fill_payoff(
        &mut self,
        node: usize,
        slot: usize,
        ranks: [u16; 3],
        seat: usize,
    ) -> Result<f64> {
        let Node::Terminal {
            state, uncontested, ..
        } = &self.tree.nodes[node]
        else {
            unreachable!("only terminal nodes are settled");
        };
        let values = if *uncontested {
            self.game.l0_uncontested_utilities(state)?
        } else {
            let mut seat_ranks = SeatVec::try_new(vec![None; state.num_seats()])?;
            for (&seat, rank) in self.terminal.active.iter().zip(ranks) {
                let seat = SeatId(seat as u8);
                if state.seats[seat].status != SeatStatus::Folded {
                    seat_ranks[seat] = Some(rank);
                }
            }
            self.game.l0_ranked_utilities(state, &seat_ranks)?
        };
        let mut payoffs = [0.0; MAX_SEATS];
        payoffs[..values.len()].copy_from_slice(&values);
        self.payoffs[slot] = Some(payoffs);
        Ok(payoffs[seat])
    }

    fn key(node: usize, decision: Decision, deal: &Deal) -> Key {
        Key {
            node,
            bucket: deal.buckets[decision.actor][decision.street],
        }
    }

    fn decision(&self, node: &mut usize) -> Option<Decision> {
        while let Node::Decision(decision) = self.tree.nodes[*node] {
            if decision.len > 1 {
                return Some(decision);
            }
            *node = self.tree.child(decision, 0);
        }
        None
    }

    fn train(
        &mut self,
        mut node: usize,
        deal: &Deal,
        traverser: usize,
        rng: &mut ChaCha8Rng,
    ) -> Result<f64> {
        let Some(decision) = self.decision(&mut node) else {
            return self.award(node, deal, self.terminal.active[traverser]);
        };
        let Decision { actor, len: n, .. } = decision;
        let bucket = deal.buckets[actor][decision.street];
        let index = self
            .infos
            .visit(decision.info_row, bucket, self.options.buckets);
        let strat = self.infos.entries[index].strategy(n);
        if actor == traverser {
            let mut values = [0.0; MAX_ACTIONS];
            let mut v = 0.0;
            for (choice, value) in values.iter_mut().enumerate().take(n) {
                *value = self.train(self.tree.child(decision, choice), deal, traverser, rng)?;
                v += strat[choice] * *value;
            }
            let info = &mut self.infos.entries[index];
            for (regret, value) in info.regret.iter_mut().zip(&values).take(n) {
                *regret += value - v;
            }
            Ok(v)
        } else {
            let info = &mut self.infos.entries[index];
            for (sum, p) in info.sum.iter_mut().zip(&strat).take(n) {
                *sum += p;
            }
            let x = rng.r#gen::<f64>();
            let mut choice = 0;
            let mut cumulative = strat[0];
            while choice + 1 < n && x >= cumulative {
                choice += 1;
                cumulative += strat[choice];
            }
            self.train(self.tree.child(decision, choice), deal, traverser, rng)
        }
    }
    /// The expected utility of `seat` (a table seat) when every seat plays its average strategy,
    /// except that active seat `own.0` decides by `own.1`.
    fn evaluate(
        &mut self,
        mut node: usize,
        deal: &Deal,
        seat: usize,
        own: Option<(usize, &Own<'_>)>,
    ) -> Result<f64> {
        let Some(decision) = self.decision(&mut node) else {
            return self.award(node, deal, seat);
        };
        let Decision { actor, len: n, .. } = decision;
        let key = Self::key(node, decision, deal);
        let p = match own {
            Some((hero, Own::CheckFold)) if hero == actor => Self::pure(0),
            Some((hero, Own::Response(response))) if hero == actor => {
                self.own(&key, decision, response)
            }
            _ => self.infos.average(decision, key.bucket),
        };
        let mut value = 0.0;
        for (choice, &prob) in p.iter().enumerate().take(n) {
            if prob > 0.0 {
                value +=
                    prob * self.evaluate(self.tree.child(decision, choice), deal, seat, own)?;
            }
        }
        Ok(value)
    }
    fn pure(choice: usize) -> [f64; MAX_ACTIONS] {
        let mut p = [0.0; MAX_ACTIONS];
        p[choice] = 1.0;
        p
    }
    /// A responding seat's strategy at its information set `key`.
    fn own(&self, key: &Key, decision: Decision, response: &Response) -> [f64; MAX_ACTIONS] {
        match response.get(key) {
            Some(&choice) => Self::pure(choice as usize),
            None => self.infos.average(decision, key.bucket),
        }
    }
    /// One deal of a sweep: the value of active seat `hero` when it plays `response` and the
    /// other seats, sampled, their average strategies. At each of the hero's decisions it tries
    /// every action and records the action's advantage over that value.
    fn respond(
        &mut self,
        mut node: usize,
        deal: &Deal,
        hero: usize,
        response: &Response,
        advantages: &mut FxHashMap<Key, Advantage>,
        rng: &mut ChaCha8Rng,
    ) -> Result<f64> {
        let Some(decision) = self.decision(&mut node) else {
            return self.award(node, deal, self.terminal.active[hero]);
        };
        let Decision { actor, len: n, .. } = decision;
        let key = Self::key(node, decision, deal);
        if actor != hero {
            let p = self.infos.average(decision, key.bucket);
            let x = rng.r#gen::<f64>();
            let mut choice = 0;
            let mut cumulative = p[0];
            while choice + 1 < n && x >= cumulative {
                choice += 1;
                cumulative += p[choice];
            }
            let next = self.tree.child(decision, choice);
            return self.respond(next, deal, hero, response, advantages, rng);
        }
        let p = self.own(&key, decision, response);
        let mut values = [0.0; MAX_ACTIONS];
        let mut v = 0.0;
        for (choice, value) in values.iter_mut().enumerate().take(n) {
            let next = self.tree.child(decision, choice);
            *value = self.respond(next, deal, hero, response, advantages, rng)?;
            v += p[choice] * *value;
        }
        let entry = advantages.entry(key).or_default();
        entry.visits += 1;
        for (choice, value) in values.iter().enumerate().take(n) {
            let advantage = value - v;
            entry.sum[choice] += advantage;
            entry.squares[choice] += advantage * advantage;
        }
        Ok(v)
    }
    /// Active seat `hero`'s own response to the other seats' average strategies, by policy
    /// improvement from the shared average strategy: `SWEEPS` sweeps of `deals` deals each, of
    /// all ranges or with the hero's hand in `class`. After a sweep the response takes, at every
    /// information set, the action whose advantage the sweep found clearly positive. `None` when
    /// the class has no compatible deal.
    fn response(
        &mut self,
        hero: usize,
        class: Option<usize>,
        deals: usize,
        rng: &mut ChaCha8Rng,
    ) -> Result<Option<Response>> {
        let flops = self.boards.flops.len();
        let mut response = Response::default();
        for _ in 0..SWEEPS {
            let mut advantages = FxHashMap::default();
            for t in 0..deals {
                let Some(deal) = self.deal(rng, t % flops, class.map(|class| (hero, class)))?
                else {
                    return Ok(None);
                };
                self.respond(0, &deal, hero, &response, &mut advantages, rng)?;
            }
            for (key, advantage) in advantages {
                if advantage.visits < MIN_VISITS {
                    continue;
                }
                let Node::Decision(decision) = self.tree.nodes[key.node] else {
                    unreachable!("only decisions have action advantages");
                };
                let best = (0..decision.len)
                    .max_by(|&a, &b| advantage.sum[a].total_cmp(&advantage.sum[b]))
                    .unwrap();
                let [mean, error] = moments(
                    advantage.sum[best],
                    advantage.squares[best],
                    advantage.visits,
                );
                if mean > 0.0 && mean >= ADVANTAGE_ERRORS * error {
                    response.insert(key, best as u8);
                }
            }
        }
        Ok(Some(response))
    }
    /// The held-out checks of a trained leaf (`ThreeResponse`).
    fn checks(&mut self, rng: &mut ChaCha8Rng, attempts: &[[u64; 2]]) -> Result<ThreeResponse> {
        let flops = self.boards.flops.len();
        let samples = self.options.samples;
        let mut classes = Vec::new();
        if self.options.responses > 0 {
            for hero in 0..3 {
                let seat = self.terminal.active[hero];
                let mut row = vec![None; NUM_CLASSES];
                'class: for (class, entry) in row.iter_mut().enumerate() {
                    let deals = self.options.responses;
                    let Some(response) = self.response(hero, Some(class), deals, rng)? else {
                        continue 'class;
                    };
                    // Shared value, response gain and check-fold gain: sums and squares.
                    let mut sums = [0.0; 6];
                    for _ in 0..samples {
                        let Some(deal) = self.deal(rng, 0, Some((hero, class)))? else {
                            continue 'class;
                        };
                        let shared = self.evaluate(0, &deal, seat, None)?;
                        let own = Own::Response(&response);
                        let responded = self.evaluate(0, &deal, seat, Some((hero, &own)))?;
                        let floor = self.evaluate(0, &deal, seat, Some((hero, &Own::CheckFold)))?;
                        for (i, x) in [shared, responded - shared, floor - shared]
                            .into_iter()
                            .enumerate()
                        {
                            sums[2 * i] += x;
                            sums[2 * i + 1] += x * x;
                        }
                    }
                    let [shared, shared_error] = moments(sums[0], sums[1], samples);
                    let [gain, gain_error] = moments(sums[2], sums[3], samples);
                    let [floor, floor_error] = moments(sums[4], sums[5], samples);
                    *entry = Some([shared, shared_error, gain, gain_error, floor, floor_error]);
                }
                classes.push(row);
            }
        }
        let mut exploit = Vec::new();
        if self.options.exploit > 0 {
            for hero in 0..3 {
                let seat = self.terminal.active[hero];
                let response = self
                    .response(hero, None, self.options.exploit, rng)?
                    .expect("the training dealt these ranges");
                let mut sums = [0.0; 2];
                for sample in 0..samples {
                    let deal = self
                        .deal(rng, sample % flops, None)?
                        .expect("the training dealt these ranges");
                    let own = Own::Response(&response);
                    let gain = self.evaluate(0, &deal, seat, Some((hero, &own)))?
                        - self.evaluate(0, &deal, seat, None)?;
                    sums[0] += gain;
                    sums[1] += gain * gain;
                }
                exploit.push(moments(sums[0], sums[1], samples));
            }
        }
        let acceptance: Vec<f64> = attempts
            .iter()
            .map(|&[accepted, drawn]| accepted as f64 / drawn.max(1) as f64)
            .collect();
        let mean = (0..samples)
            .filter_map(|sample| acceptance.get(sample % flops))
            .sum::<f64>()
            / samples as f64;
        let mut flop_weighting = Vec::new();
        if mean > 0.0 {
            let mut sums = [[0.0; 2]; 3];
            for sample in 0..samples {
                let flop = sample % flops;
                let deal = self
                    .deal(rng, flop, None)?
                    .expect("the training dealt these ranges");
                for (hero, sum) in sums.iter_mut().enumerate() {
                    let seat = self.terminal.active[hero];
                    let x = self.evaluate(0, &deal, seat, None)? * (1.0 - acceptance[flop] / mean);
                    sum[0] += x;
                    sum[1] += x * x;
                }
            }
            flop_weighting = sums
                .map(|[sum, squares]| moments(sum, squares, samples))
                .to_vec();
        }
        Ok(ThreeResponse {
            classes,
            exploit,
            flop_acceptance: acceptance,
            flop_weighting,
        })
    }
}

/// Diagnostic: the trunk's leaf value at terminal `z` (the L0 leaf model, without form D), per active seat
/// and class, divided by the other seats' reach mass; `None` where that mass is zero.
pub fn trunk_values(
    tree: &super::Tree,
    model: &super::Model<'_>,
    reach: &[super::Reach],
    z: usize,
) -> Result<Vec<Vec<Option<f64>>>> {
    let terminal = tree.nodes[z]
        .terminal
        .as_ref()
        .ok_or_else(|| anyhow::anyhow!("not a terminal"))?;
    let leaves = super::leaves::leaf_values(
        tree,
        model,
        reach,
        &terminal.active,
        super::leaves::K4Plan::model(model),
    )?;
    Ok(terminal
        .active
        .iter()
        .map(|&seat| {
            (0..NUM_CLASSES)
                .map(|c| {
                    let mass: f64 = (0..tree.seats)
                        .filter(|&j| j != seat)
                        .map(|j| reach[z].mass(j, c))
                        .product();
                    (mass > 0.0).then(|| leaves.values[seat][z][c] / mass)
                })
                .collect()
        })
        .collect())
}

/// Train one leaf and evaluate every hero class against the other ranges.
/// `None` when deals from the ranges find no compatible combination.
pub fn solve_leaf(
    game: &HoldemGame,
    terminal: &Terminal,
    ranges: &[[f64; NUM_CLASSES]; 3],
    boards: &ThreeBoards,
    options: &ThreeOptions,
    seed: u64,
) -> Result<Option<ThreeTable>> {
    ensure!(
        terminal.active.len() == 3 && terminal.state.flop_players == 3,
        "expected a three-player flop leaf"
    );
    ensure!(
        options.samples > 0 && options.buckets == boards.buckets,
        "invalid solver parameters"
    );
    let combos = combos();
    let mut by_class: [Vec<usize>; NUM_CLASSES] = std::array::from_fn(|_| Vec::new());
    for (i, combo) in combos.iter().enumerate() {
        by_class[combo.class].push(i);
    }
    let mut cumulative: [Vec<f64>; 3] = std::array::from_fn(|_| Vec::with_capacity(NUM_COMBOS));
    for s in 0..3 {
        ensure!(
            ranges[s].iter().all(|w| w.is_finite() && *w >= 0.0),
            "invalid range"
        );
        let mut sum = 0.0;
        for c in &combos {
            sum += ranges[s][c.class];
            cumulative[s].push(sum);
        }
        ensure!(sum.is_finite() && sum > 0.0, "empty range");
    }
    let tree = ThreeTree::build(game, terminal)?;
    let seats = terminal.state.seats.len();
    let mut engine = Engine {
        game,
        terminal,
        boards,
        options,
        combos,
        by_class,
        draws: cumulative.map(RangeDraw::new),
        infos: Infos::new(tree.info_rows),
        payoffs: vec![None; tree.payoff_slots],
        tree,
    };
    let mut rng = ChaCha8Rng::seed_from_u64(seed);
    // Per flop, the accepted deals and the draws they took, when every flop is dealt equally.
    let mut attempts = if options.dealt_flops {
        Vec::new()
    } else {
        vec![[0u64; 2]; boards.flops.len()]
    };
    for t in 0..options.iterations {
        let Some(deal) = engine.deal(&mut rng, t % boards.flops.len(), None)? else {
            return Ok(None);
        };
        if let Some(entry) = attempts.get_mut(deal.flop) {
            entry[0] += 1;
            entry[1] += deal.attempts;
        }
        engine.train(0, &deal, t % 3, &mut rng)?;
    }
    engine.infos.freeze(&engine.tree.nodes, options.buckets);
    let mut active = vec![vec![None; NUM_CLASSES]; 3];
    for (s, values) in active.iter_mut().enumerate() {
        let heaviest = ranges[s].iter().copied().fold(0.0, f64::max);
        'class: for (class, value) in values.iter_mut().enumerate() {
            let share = ranges[s][class] / heaviest;
            let response = if options.own > 0 && share < 1.0 {
                match engine.response(s, Some(class), options.own, &mut rng)? {
                    Some(response) => Some(response),
                    None => continue 'class,
                }
            } else {
                None
            };
            let own = response.as_ref().map(Own::Response);
            let own = own.as_ref().map(|own| (s, own));
            let mut sum = 0.0;
            for sample in 0..options.samples {
                let Some(deal) =
                    engine.deal(&mut rng, sample % boards.flops.len(), Some((s, class)))?
                else {
                    continue 'class;
                };
                let shared = engine.evaluate(0, &deal, terminal.active[s], None)?;
                sum += match own {
                    Some(_) => {
                        share * shared
                            + (1.0 - share) * engine.evaluate(0, &deal, terminal.active[s], own)?
                    }
                    None => shared,
                };
            }
            *value = Some(sum / options.samples as f64);
        }
    }
    let folded_seats: Vec<_> = (0..seats)
        .filter(|s| !terminal.active.contains(s))
        .collect();
    let mut folded = folded_seats.iter().map(|&s| (s, 0.0)).collect::<Vec<_>>();
    let mut range_means = vec![0.0; 3];
    for sample in 0..options.samples {
        let Some(deal) = engine.deal(&mut rng, sample % boards.flops.len(), None)? else {
            return Ok(None);
        };
        for (seat, value) in &mut folded {
            *value += engine.evaluate(0, &deal, *seat, None)? / options.samples as f64;
        }
        for (i, mean) in range_means.iter_mut().enumerate() {
            *mean += engine.evaluate(0, &deal, terminal.active[i], None)? / options.samples as f64;
        }
    }
    let response = if options.responses > 0 || options.exploit > 0 {
        let mut rng = ChaCha8Rng::seed_from_u64(seed ^ 0x7265_7370_6f6e_7365);
        Some(engine.checks(&mut rng, &attempts)?)
    } else {
        None
    };
    Ok(Some(ThreeTable {
        active,
        folded,
        infosets: engine.infos.visited,
        range_means,
        response,
    }))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::trunk::l0::{FlopValues, Tree, game_from_config};
    use nlh::betting::Action;
    use std::path::Path;

    const STANDARD: &str =
        "flop, turn, river when flop_players == 3 { replace bet [50%] remove raise }";
    const CHECKDOWN: &str = "flop, turn, river when flop_players == 3 { checkdown }";

    #[test]
    fn leaf3_checkdown_conservation_and_thread_determinism() {
        let (game, tree) = fixture(3, [6; 3], CHECKDOWN);
        let terminal = three_way(&tree, false);
        assert!(terminal.three_root.is_none());
        assert!(
            terminal.provider.is_none(),
            "elided turns should not create a transfer target"
        );
        let options = ThreeOptions {
            flops: 1,
            buckets: 4,
            iterations: 8,
            samples: 64,
            seed: 42,
            ..ThreeOptions::default()
        };
        let ranges = [[1.0; NUM_CLASSES]; 3];
        let run = |threads| {
            rayon::ThreadPoolBuilder::new()
                .num_threads(threads)
                .build()
                .unwrap()
                .install(|| {
                    let boards = ThreeBoards::new(&options).unwrap();
                    let table = solve_leaf(&game, terminal, &ranges, &boards, &options, 123)
                        .unwrap()
                        .unwrap();
                    (boards, table)
                })
        };
        let (boards, a) = run(1);
        let (_, b) = run(4);
        assert_eq!(a.active, b.active);
        assert_eq!(a.folded, b.folded);

        // Under uniform ranges each board-compatible combo has the same
        // marginal probability. This includes the folded-seat utilities.
        let board_mask = boards.flops[0].mask;
        let combos = combos();
        let mut counts = [0usize; NUM_CLASSES];
        for combo in &combos {
            if combo.mask & board_mask == 0 {
                counts[combo.class] += 1;
            }
        }
        let total: usize = counts.iter().sum();
        let sum: f64 = a
            .active
            .iter()
            .map(|values| {
                values
                    .iter()
                    .zip(counts)
                    .map(|(v, n)| v.unwrap() * n as f64 / total as f64)
                    .sum::<f64>()
            })
            .sum::<f64>()
            + a.folded.iter().map(|(_, value)| value).sum::<f64>();
        assert!(sum.abs() < 0.5, "sampled chip utility sum: {sum}");

        // Check one class independently against direct sampled settlements.
        let mut cumulative: [Vec<f64>; 3] = std::array::from_fn(|_| Vec::new());
        for row in &mut cumulative {
            for i in 1..=NUM_COMBOS {
                row.push(i as f64);
            }
        }
        let mut by_class: [Vec<usize>; NUM_CLASSES] = std::array::from_fn(|_| Vec::new());
        for (i, combo) in combos.iter().enumerate() {
            by_class[combo.class].push(i);
        }
        let tree = ThreeTree::build(&game, terminal).unwrap();
        let mut engine = Engine {
            game: &game,
            terminal,
            boards: &boards,
            options: &options,
            combos,
            by_class,
            draws: cumulative.map(RangeDraw::new),
            infos: Infos::new(tree.info_rows),
            payoffs: vec![None; tree.payoff_slots],
            tree,
        };
        let mut rng = ChaCha8Rng::seed_from_u64(123);
        for _ in 0..options.iterations {
            engine.deal(&mut rng, 0, None).unwrap().unwrap();
        }
        let class = 0;
        let seat = terminal.active[0];
        let mut direct = 0.0;
        for _ in 0..options.samples {
            let deal = engine.deal(&mut rng, 0, Some((0, class))).unwrap().unwrap();
            let payoff = terminal.ranked(&game, &deal.ranks).unwrap()[seat];
            assert_eq!(engine.evaluate(0, &deal, seat, None).unwrap(), payoff);
            direct += payoff;
        }
        assert_eq!(a.active[0][class], Some(direct / options.samples as f64));
    }

    #[test]
    fn leaf3_script_sets_bets_and_raises_and_conserves_chips() {
        let aggressive = "flop when flop_players == 3 { replace bet [33%,75%] replace raise [100%] }\n\
                          flop when flop_players == 3 && aggressions >= 2 { remove raise }\n\
                          turn, river when flop_players == 3 { checkdown }";
        for (script, bets, raises) in [(STANDARD, 1, 0), (aggressive, 2, 1)] {
            let (game, trunk) = fixture(3, [100, 100, 60], script);
            let terminal = three_way(&trunk, false);
            let root = terminal.three_root.as_deref().unwrap();
            assert_eq!(root.flop_players, 3);
            let tree = ThreeTree::build(&game, terminal).unwrap();
            let Node::Decision(start) = tree.nodes[0] else {
                panic!("expected a flop decision");
            };
            assert_eq!(start.len, 1 + bets);
            let actions = game.legal_actions(root);
            assert!(matches!(actions[0], Action::Check));
            assert!(
                actions[1..]
                    .iter()
                    .all(|a| matches!(a, Action::BetTo { .. }))
            );
            let facing = game.next_state_with(root, &actions, 1);
            let Node::Decision(facing_node) = tree.nodes[tree.child(start, 1)] else {
                panic!("expected a decision facing the bet");
            };
            assert_eq!(facing_node.len, 2 + raises);
            let actions = game.legal_actions(&facing);
            assert!(matches!(
                actions.as_slice(),
                [Action::Fold, Action::Call { .. }, ..]
            ));
            assert!(
                actions[2..]
                    .iter()
                    .all(|a| matches!(a, Action::RaiseTo { .. }))
            );

            let chips = |state: &BettingState| {
                state
                    .seats
                    .iter()
                    .map(|s| (s.remaining + s.total_committed()).raw())
                    .sum::<u64>()
            };
            let initial = chips(root);
            let mut pending = vec![(0, root.clone())];
            while let Some((node, state)) = pending.pop() {
                assert_eq!(chips(&state), initial);
                match &tree.nodes[node] {
                    Node::Decision(decision) => {
                        let actions = game.legal_actions(&state);
                        assert_eq!(decision.len, actions.len());
                        assert_eq!(terminal.active[decision.actor], game.actor(&state).unwrap());
                        for a in 0..actions.len() {
                            pending.push((
                                tree.child(*decision, a),
                                game.next_state_with(&state, &actions, a),
                            ));
                        }
                    }
                    Node::Terminal { state: stored, .. } => assert_eq!(**stored, state),
                }
            }
        }
    }

    #[test]
    fn leaf3_forced_bet_keeps_an_unwagered_baseline_and_a_scripted_tree() {
        let script = "flop when unopened { force bet [1bb] } turn, river { checkdown }";
        let (game, trunk) = fixture(3, [10; 3], script);
        let joint = trunk
            .nodes
            .iter()
            .find_map(|n| n.terminal.as_ref()?.joint())
            .unwrap();
        assert_eq!(joint.nodes[0].labels, ["bet-to:1000"]);
        let terminal = three_way(&trunk, false);
        let root = terminal.three_root.as_deref().unwrap();
        assert_eq!(terminal.state.pot_size(), root.pot_size());
        assert_eq!(terminal.state.phase, HandPhase::Showdown);
        let tree = ThreeTree::build(&game, terminal).unwrap();
        let Node::Decision(first) = tree.nodes[0] else {
            panic!("expected a forced flop bet");
        };
        assert_eq!(first.len, 1);
        assert!(matches!(
            game.legal_actions(root).as_slice(),
            [Action::BetTo { .. }]
        ));
    }

    #[test]
    fn leaf3_depth_counts_both_root_and_terminal() {
        // A bet, min-raises, then two calls. Turn and river checks are elided.
        for raises in [509, 510] {
            let script = format!(
                "flop when flop_players == 3 {{
                    if unopened {{ force bet [min] }}
                    else if aggressions < {raises} {{ force raise [min] }}
                    else {{ force call [] }}
                }}
                turn, river {{ checkdown }}"
            );
            let (game, trunk) = fixture(3, [600; 3], &script);
            let result = ThreeTree::build(&game, three_way(&trunk, false));
            if raises == 509 {
                let tree = result.unwrap();
                assert_eq!(tree.nodes.len(), crate::trunk::MAX_TREE_DEPTH);
                assert!(matches!(tree.nodes.last(), Some(Node::Terminal { .. })));
            } else {
                let error = result.err().expect("513 nodes must be rejected");
                let error = error.downcast_ref::<spot::SpotError>().unwrap();
                assert_eq!(error.code, spot::Code::NLH003);
                assert_eq!(error.key.as_deref(), Some("tree"));
                assert!(error.message.contains("maximum tree depth of 512"));
            }
        }
    }

    #[test]
    fn leaf3_all_in_seat_can_win_the_main_pot_but_cannot_act() {
        let (game, tree) = fixture(3, [6, 6, 2], STANDARD);
        let terminal = tree
            .nodes
            .iter()
            .filter_map(|n| n.terminal.as_ref())
            .find(|t| {
                t.three_root
                    .as_ref()
                    .is_some_and(|root| root.seats[SeatId(2)].status == SeatStatus::AllIn)
            })
            .unwrap();
        let tree = ThreeTree::build(&game, terminal).unwrap();
        assert!(tree.nodes.iter().all(|node| !matches!(
            node, Node::Decision(d) if terminal.active[d.actor] == 2
        )));
        let options = ThreeOptions {
            flops: 1,
            buckets: 4,
            iterations: 8,
            samples: 8,
            ..Default::default()
        };
        let boards = ThreeBoards::new(&options).unwrap();
        let table = solve_leaf(
            &game,
            terminal,
            &[[1.0; NUM_CLASSES]; 3],
            &boards,
            &options,
            5,
        )
        .unwrap()
        .unwrap();
        let all_in = terminal.active.iter().position(|&seat| seat == 2).unwrap();
        let aces = table.active[all_in][class_index(12, 12, false)].unwrap();
        let seven_two = table.active[all_in][class_index(5, 0, false)].unwrap();
        assert!((-2.0..=4.0).contains(&seven_two) && aces <= 4.0 && aces > seven_two);
    }

    #[test]
    fn leaf3_rejects_scripts_over_the_action_or_node_cap() {
        let many_actions =
            "flop when flop_players == 3 { replace bet [1bb,2bb,3bb,4bb,5bb,6bb,7bb,8bb] }";
        let many_nodes = "flop, turn, river when flop_players == 3 { replace bet [1bb,2bb,3bb,4bb] replace raise [2x,3x,4x] }\n\
                          flop, turn, river when flop_players == 3 && aggressions >= 2 { remove raise }";
        for (script, message) in [
            (many_actions, "action cap is 8"),
            (many_nodes, "three-player flop tree is too large"),
        ] {
            let (game, tree) = fixture(3, [100; 3], script);
            let error = ThreeTree::build(&game, three_way(&tree, false))
                .err()
                .expect("expected tree cap");
            assert!(error.to_string().contains(message), "{error}");
        }
    }

    /// A 2bb open can be called by two seats, with a fourth seat on request.
    fn fixture(players: usize, [btn, sb, bb]: [u64; 3], script: &str) -> (HoldemGame, Tree) {
        let (stack, range) = if players == 4 {
            ("CO = 6\n", "CO = '72o'\n")
        } else {
            ("", "")
        };
        let config = format!(
            "schema = 'solvers.nlh/v1'\n\
            [table]\nplayers = {players}\n[table.stacks]\nBTN = {btn}\nBB = {bb}\nSB = {sb}\n{stack}\
            [ranges]\nBTN = '72o'\nBB = '72o'\nSB = '72o'\n{range}\
            [tree]\nscript = '''\npreflop {{ replace raise [2bb] }}\n\
            flop, turn, river {{ replace bet [a] remove raise }}\n\
            preflop when aggressions >= 1 {{ remove raise }}\n{script}\n'''\n"
        );
        let game = game_from_config(&config, Path::new("leaf3.toml")).unwrap();
        let tree = Tree::build_with(&game, FlopValues::JOINT).unwrap();
        (game, tree)
    }

    /// A three-player flop leaf; with `shifted`, one whose active seats are not seats 0, 1, 2.
    fn three_way(tree: &Tree, shifted: bool) -> &Terminal {
        tree.nodes
            .iter()
            .filter_map(|n| n.terminal.as_ref())
            .find(|t| {
                t.state.flop_players == 3
                    && t.active.len() == 3
                    && (t.active != [0, 1, 2]) == shifted
            })
            .unwrap()
    }

    #[test]
    fn leaf3_undealable_class_leaves_the_seat_s_other_classes() {
        let (game, tree) = fixture(3, [6; 3], STANDARD);
        let terminal = three_way(&tree, false);
        let options = ThreeOptions {
            flops: 1,
            buckets: 4,
            iterations: 8,
            samples: 4,
            ..ThreeOptions::default()
        };
        // Three sevens on the only flop: no seat can hold a pair of sevens.
        let flop = ["7s", "7h", "7d"].map(|card| card.parse().unwrap());
        let boards = ThreeBoards::with_flops(vec![flop], options.buckets).unwrap();
        let ranges = [[1.0; NUM_CLASSES]; 3];
        let table = solve_leaf(&game, terminal, &ranges, &boards, &options, 5)
            .unwrap()
            .unwrap();
        // Ranks run from 0 (deuce) to 12 (ace).
        let sevens = class_index(5, 5, false);
        for values in &table.active {
            for (class, value) in values.iter().enumerate() {
                assert_eq!(value.is_none(), class == sevens, "class {class}");
            }
        }
    }

    #[test]
    fn leaf3_checks_leave_the_table_and_respond_to_untrained_opponents() {
        // One of seats 0 to 2 has folded, so an active seat's index is not its table seat.
        let flop_only = "flop when flop_players == 3 { replace bet [50%] remove raise }\n\
                         turn, river when flop_players == 3 { checkdown }";
        let (game, tree) = fixture(4, [6; 3], flop_only);
        let terminal = three_way(&tree, true);
        // No training: every seat's average strategy is uniform, so it folds half of the time
        // to any bet and bets half of the time with nothing. Betting on the flop only keeps
        // the test short.
        let plain = ThreeOptions {
            flops: 2,
            buckets: 4,
            iterations: 0,
            samples: 400,
            seed: 3,
            ..ThreeOptions::default()
        };
        let checked = ThreeOptions {
            responses: 250,
            exploit: 800,
            ..plain
        };
        let boards = ThreeBoards::new(&plain).unwrap();
        let ranges = [[1.0; NUM_CLASSES]; 3];
        let solve = |options: &ThreeOptions| {
            solve_leaf(&game, terminal, &ranges, &boards, options, 9)
                .unwrap()
                .unwrap()
        };
        let (a, b) = (solve(&plain), solve(&checked));
        assert_eq!(a.active, b.active);
        assert_eq!(a.folded, b.folded);
        assert!(a.response.is_none());
        let response = b.response.unwrap();
        let aces = class_index(12, 12, false);
        for (seat, classes) in response.classes.iter().enumerate() {
            let [shared, _, gain, gain_error, floor, floor_error] = classes[aces].unwrap();
            // The table's value of the class is the shared strategy's, on other deals.
            assert!(
                (shared - b.active[seat][aces].unwrap()).abs() < 1.0,
                "seat {seat}"
            );
            // Aces gain by not folding, and lose by always checking and folding.
            assert!(
                gain > 5.0 * gain_error && gain > 0.2,
                "seat {seat}: {gain} {gain_error}"
            );
            assert!(
                floor < -5.0 * floor_error,
                "seat {seat}: {floor} {floor_error}"
            );
            // Every class's own response is at least as good as checking and folding.
            for entry in classes.iter().flatten() {
                assert!(
                    entry[2] - entry[4] > -4.0 * (entry[3] + entry[5]),
                    "seat {seat}"
                );
            }
        }
        // Each seat as a whole gains against untrained opponents as well.
        for [gain, error] in response.exploit {
            assert!(gain > 5.0 * error && gain > 0.1, "{gain} {error}");
        }
        assert_eq!(response.flop_acceptance.len(), 2);

        // A table with own responses mixes the two values by the class's share of the seat's
        // heaviest class. Aces outside the first seat's range take their own response's value,
        // which beats the untrained strategy's; at a part of the full weight they move towards
        // the shared value in proportion. The deals do not depend on the seat's own range.
        let owned = |weight: f64| {
            let mut ranges = ranges;
            ranges[0][aces] = weight;
            let options = ThreeOptions { own: 250, ..plain };
            solve_leaf(&game, terminal, &ranges, &boards, &options, 9)
                .unwrap()
                .unwrap()
                .active[0][aces]
                .unwrap()
        };
        let (outside, quarter, half) = (owned(0.0), owned(0.25), owned(0.5));
        assert!(outside > a.active[0][aces].unwrap() + 0.2);
        assert!(half < outside - 0.1);
        assert!((quarter - (outside + half) / 2.0).abs() < 1e-6);

        // Without bets there is nothing to decide, and nothing to gain.
        let (game, tree) = fixture(4, [6; 3], CHECKDOWN);
        let response = solve_leaf(&game, three_way(&tree, true), &ranges, &boards, &checked, 9)
            .unwrap()
            .unwrap()
            .response
            .unwrap();
        for entry in response.classes.iter().flatten().flatten() {
            assert_eq!((entry[2], entry[4]), (0.0, 0.0));
        }
        assert!(response.exploit.iter().all(|gain| gain[0] == 0.0));
    }

    #[test]
    fn leaf3_scripts_can_limit_betting_to_earlier_streets() {
        let two = "flop, turn when flop_players == 3 { replace bet [50%] remove raise }\n\
                   river when flop_players == 3 { checkdown }";
        for (script, last_street) in [(two, 1), (STANDARD, 2)] {
            let (game, tree) = fixture(3, [6; 3], script);
            let subtree = ThreeTree::build(&game, three_way(&tree, false)).unwrap();
            let last = subtree
                .nodes
                .iter()
                .filter_map(|node| match node {
                    Node::Decision(d) if d.len > 1 => Some(d.street),
                    _ => None,
                })
                .max()
                .unwrap();
            assert_eq!(last, last_street);
        }
    }

    #[test]
    fn leaf3_dealt_flops_are_as_frequent_as_the_ranges_leave_them() {
        let (game, tree) = fixture(3, [6; 3], STANDARD);
        let terminal = three_way(&tree, false);
        // Every seat holds ace-king suited. The first flop takes one of its four combos, so
        // 3 * 2 * 1 of the 4^3 hand draws fit it, against 4 * 3 * 2 for the second flop.
        let flops: Vec<[Card; 3]> = ["AsKs2c", "7c4d2s"]
            .iter()
            .map(|flop| std::array::from_fn(|i| flop[2 * i..2 * i + 2].parse().unwrap()))
            .collect();
        let boards = ThreeBoards::with_flops(flops, 4).unwrap();
        let suited = class_index(12, 11, true);
        let range: Vec<f64> = combos()
            .iter()
            .scan(0.0, |sum, combo| {
                *sum += f64::from(u8::from(combo.class == suited));
                Some(*sum)
            })
            .collect();
        for dealt_flops in [false, true] {
            let options = ThreeOptions {
                flops: 2,
                buckets: 4,
                dealt_flops,
                ..ThreeOptions::default()
            };
            let tree = ThreeTree::build(&game, terminal).unwrap();
            let engine = Engine {
                game: &game,
                terminal,
                boards: &boards,
                options: &options,
                combos: combos(),
                by_class: std::array::from_fn(|_| Vec::new()),
                draws: std::array::from_fn(|_| RangeDraw::new(range.clone())),
                infos: Infos::new(tree.info_rows),
                payoffs: vec![None; tree.payoff_slots],
                tree,
            };
            let mut rng = ChaCha8Rng::seed_from_u64(7);
            let deals = 3000;
            let second = (0..deals)
                .filter(|_| engine.deal(&mut rng, 0, None).unwrap().unwrap().flop == 1)
                .count();
            if dealt_flops {
                let share = second as f64 / deals as f64;
                assert!((share - 0.8).abs() < 0.03, "{share}");
            } else {
                assert_eq!(second, 0);
            }
        }
    }
}
