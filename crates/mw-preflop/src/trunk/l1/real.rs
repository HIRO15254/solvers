//! Experimental: scores a trunk profile and the saved average of its
//! two-player flop leaves on physical deals of the input game.
//!
//! The model deals every other seat's hand independently, disjoint only from
//! the hero's hand, and leaves the folded seats' cards in the deck. Here the
//! hole cards are dealt as in the input game, and each sampled board carries
//! many such deals, so that the model's value of the leaves on the same board
//! pairs with them. A deal is weighted by the inverse of the probability
//! that a board avoids the hands it must avoid:
//!
//! - `real`: the board avoids every seat's hand, as in the input game. Only
//!   such deals are walked;
//! - `loose`: at each terminal the board avoids the hands of the seats still
//!   in the pot and may repeat a folded seat's card. A terminal that pays
//!   the same whatever the cards counts every deal.
//!
//! `real - loose` is what the folded seats' cards take from the board, and
//! `loose - model` is what the dependence between the hole cards changes: at
//! a two-player terminal that is the folded seats' cards alone, and at a
//! larger one also the overlap between the opponents' hands.
//!
//! The Postflop strategy is the saved average with the model's own card
//! mapping, which is a strategy of the input game when the mapping reads only
//! the public cards. Only the Preflop classes respond.
//!
//! With prizes a seat that folded before a leaf is paid by how the two left
//! play it out: the deals pay it at the leaf's terminals, and its model value
//! there is `pass::folded_seat_values` over the same boards.
use super::{
    Board, LeafStrategy, RelativeReach, Strategies, Subtree,
    pass::{
        FoldedSums, Mapping, Pass, Scratch, class_values, folded_expectations, folded_seat_values,
        inputs, mapping_inputs, relative_leaf_buckets, scratch,
    },
};
use crate::SampledWorld;
use crate::trunk::{
    classes::Classes,
    l0::{
        Estimate, FOLLOW, FittedResponses, Model, Profile, Tree,
        eval::{Reach, reaches},
        leaves::{K4Plan, leaf_values},
        real::{
            Deal, FIT_LANES, MAX_SEATS, Moments, Prepared, fit_terminals, fitted,
            validate_responses,
        },
    },
    scratch::Reused,
};
use anyhow::{Result, ensure};
use nlh::NUM_COMBOS;
use rand::SeedableRng;
use rand_chacha::ChaCha8Rng;
use rayon::prelude::*;
use serde::Serialize;

/// The terminal kinds that values are reported by. Three seats left and four or more are apart: the model
/// values them by different tables.
pub const REAL_KINDS: [&str; 7] = [
    "uncontested",
    "two_player_flop",
    "two_player_showdown",
    "three_player_all_in",
    "four_or_more_all_in",
    "three_player_flop",
    "four_or_more_flop",
];
const KINDS: usize = REAL_KINDS.len();
/// `REAL_KINDS` index of the leaves that have a Postflop strategy.
const FLOP: usize = 1;

#[derive(Debug, Clone, Copy)]
pub struct RealOptions {
    /// Hole-card deals drawn per board. Those the board avoids give `real`.
    pub deals_per_board: u64,
    /// How many of a board's first deals give `loose`; at most
    /// `deals_per_board`. Fitting ignores it.
    pub loose_deals_per_board: u64,
    pub seed: u64,
}

/// A saved Postflop average as the rows it plays: every leaf's sums
/// normalized like `LeafStrategy::profile`, without the regrets.
pub struct AverageRows {
    leaves: Vec<LeafStrategy>,
}

impl AverageRows {
    pub fn new(tree: &Tree, strategies: Strategies) -> Result<Self> {
        let mut leaves = strategies.leaves;
        for leaf in &mut leaves {
            let subtree = subtree(tree, leaf.terminal);
            leaf.regrets = Vec::new();
            for (z, n) in subtree.nodes.iter().enumerate() {
                if n.actor.is_none() || !subtree.plays_street(n.street) {
                    continue;
                }
                let start = leaf.offsets[z];
                let end = leaf.offsets.get(z + 1).copied().unwrap_or(leaf.sums.len());
                ensure!(
                    start < end && end <= leaf.sums.len(),
                    "the leaf at terminal {} has no saved average",
                    leaf.terminal
                );
                for row in leaf.sums[start..end].chunks_mut(n.children.len()) {
                    let sum: f64 = row.iter().map(|&r| r.max(0.0)).sum();
                    let uniform = 1.0 / row.len() as f64;
                    for r in row {
                        *r = if sum > 0.0 { r.max(0.0) / sum } else { uniform };
                    }
                }
            }
        }
        Ok(Self { leaves })
    }
}

fn subtree(tree: &Tree, terminal: usize) -> &Subtree {
    tree.nodes[terminal]
        .terminal
        .as_ref()
        .unwrap()
        .joint()
        .unwrap()
}

type Combos = Box<[f64; NUM_COMBOS]>;

/// One two-player flop leaf and what its two seats bring to it.
struct Leaf<'a> {
    subtree: &'a Subtree,
    /// The leaf's rows are `storage.sums` (`AverageRows`).
    storage: &'a LeafStrategy,
    /// Per subtree node, the index of its decision in the leaf.
    decisions: Vec<usize>,
    /// The leaf's first decision in a board's maps.
    first: usize,
    /// Starting weight times trunk reach per combo of `subtree.active`.
    entry: [Combos; 2],
    /// Ordered uses these preflop marginals only for relative mapping.
    marginal: Option<[Combos; 2]>,
    /// The folded seats' mass per combo of either active seat (`inputs`).
    scale: Combos,
    /// Per active seat and class, the weight of the class value at this leaf
    /// in the seat's model value.
    weights: [Box<[f64; 169]>; 2],
}

impl Leaf<'_> {
    /// Writes each decision's bucket per combo on `board` into `maps`, as the
    /// model's pass maps them: by both seats' reaches at the decision.
    fn map(
        &self,
        board: &Board,
        z: usize,
        depth: usize,
        at: [usize; 2],
        reach: &mut [Vec<f64>; 2],
        maps: &mut [u32],
    ) {
        let n = &self.subtree.nodes[z];
        let Some(actor) = n.actor else {
            return;
        };
        let street = n.street.index() - 1;
        let next = (depth + 1) * NUM_COMBOS;
        for slab in reach.iter_mut() {
            if slab.len() < next + NUM_COMBOS {
                slab.resize(next + NUM_COMBOS, 0.0);
            }
        }
        let start = (self.first + self.decisions[z]) * NUM_COMBOS;
        match &board.relative {
            Some(strength) => relative_leaf_buckets(
                &strength[street],
                self.storage.variant,
                &reach[actor][at[actor]..at[actor] + NUM_COMBOS],
                Some(&reach[1 - actor][at[1 - actor]..at[1 - actor] + NUM_COMBOS]),
                &mut maps[start..start + NUM_COMBOS],
            ),
            None => maps[start..start + NUM_COMBOS].copy_from_slice(&board.buckets[street]),
        }
        let k = n.children.len();
        let offset = self.storage.offsets[z];
        for (a, &child) in n.children.iter().enumerate() {
            if self.subtree.boundary(child).is_some() {
                continue;
            }
            let map = &maps[start..start + NUM_COMBOS];
            let (before, after) = reach[actor].split_at_mut(next);
            for &h in board.tracked(street) {
                after[h] =
                    before[at[actor] + h] * self.storage.sums[offset + map[h] as usize * k + a];
            }
            let mut below = at;
            below[actor] = next;
            self.map(board, child, depth + 1, below, reach, maps);
        }
    }

    /// Adds `p` times every seat's expected payoff below `z` when `hands`,
    /// the combos of `subtree.active`, play the mapped rows. `outcome` is the
    /// showdown's payoff vector: 0 when the first hand wins, 1 for a tie.
    fn play(
        &self,
        maps: &[u32],
        z: usize,
        p: f64,
        hands: [usize; 2],
        outcome: usize,
        out: &mut [f64; MAX_SEATS],
    ) {
        let n = &self.subtree.nodes[z];
        let Some(actor) = n.actor else {
            self.settle(z, p, outcome, out);
            return;
        };
        let k = n.children.len();
        let bucket = maps[(self.first + self.decisions[z]) * NUM_COMBOS + hands[actor]];
        let row = self.storage.offsets[z] + bucket as usize * k;
        for (a, &child) in n.children.iter().enumerate() {
            let q = self.storage.sums[row + a];
            if q > 0.0 {
                if let Some(boundary) = self.subtree.boundary(child) {
                    self.settle(boundary.terminal, p * q, outcome, out);
                } else {
                    self.play(maps, child, p * q, hands, outcome, out);
                }
            }
        }
    }

    fn settle(&self, z: usize, p: f64, outcome: usize, out: &mut [f64; MAX_SEATS]) {
        let payoffs = &self.subtree.nodes[z].payoffs;
        let payoff = &payoffs[if payoffs.len() == 1 { 0 } else { outcome }];
        for (o, u) in out.iter_mut().zip(payoff) {
            *o += p * u;
        }
    }
}

/// What the deals of one board or one deal add, per seat.
#[derive(Clone)]
struct Sums {
    real: [[f64; KINDS]; MAX_SEATS],
    loose: [[f64; KINDS]; MAX_SEATS],
    /// Per response set, the seat's `real` value when it alone responds.
    responses: Vec<[f64; MAX_SEATS]>,
}

impl Sums {
    fn new(sets: usize) -> Self {
        Self {
            real: [[0.0; KINDS]; MAX_SEATS],
            loose: [[0.0; KINDS]; MAX_SEATS],
            responses: vec![[0.0; MAX_SEATS]; sets],
        }
    }
}

struct Workspace {
    pass: Reused<Scratch>,
    /// `[decision][combo]` over all leaves, for the board being dealt on.
    maps: Vec<u32>,
    reach: [Vec<f64>; 2],
    /// Path probabilities per node and slot (`l0::evaluate_real`), or per
    /// node and seat the others' when fitting.
    slots: Vec<f64>,
}

struct Plan<'a> {
    tree: &'a Tree,
    profile: &'a Profile,
    model: &'a Model<'a>,
    /// The profile's reach of every trunk node.
    reach: Vec<Reach>,
    prepared: Prepared,
    leaves: Vec<Leaf<'a>>,
    /// With prizes, per leaf and seat that folded before it: the weight, in
    /// the seat's model value, of its payoff summed over the hands of the
    /// two seats left (`folded_expectations`). Empty with chip EV, where a
    /// folded seat is paid the same whatever the cards.
    folded: Vec<[f64; MAX_SEATS]>,
    /// Per trunk node, its leaf in `leaves` or `usize::MAX`.
    leaf: Vec<usize>,
    kinds: Vec<usize>,
    /// Per trunk node, one bit per seat still in the pot.
    active: Vec<usize>,
    /// `[node * seats + seat]`: the seat's payoff at a terminal that pays it
    /// the same whatever the cards, else NaN.
    constant: Vec<f64>,
    decisions: usize,
    /// The inverse probability that a uniform board avoids `k` hands.
    inverse: [f64; MAX_SEATS + 1],
    /// Per seat and kind, the model's value of the terminals whose value
    /// does not depend on the sampled boards: all but the leaves' active
    /// seats and, with prizes, the seats that folded before a leaf.
    exact: [[f64; KINDS]; MAX_SEATS],
}

impl<'a> Plan<'a> {
    fn new(
        tree: &'a Tree,
        profile: &'a Profile,
        model: &'a Model<'a>,
        strategies: &'a AverageRows,
        relative_reach: RelativeReach,
    ) -> Result<Self> {
        profile.validate(tree)?;
        ensure!(
            tree.game_fingerprint == model.game().game_fingerprint(),
            "model/tree mismatch"
        );
        ensure!(
            tree.solve_values().is_none(),
            "physical deals with flop leaves exclude the leaf3 transfer"
        );
        ensure!(
            relative_reach == RelativeReach::Current,
            "physical deals with flop leaves need the current relative reach"
        );
        let seats = tree.seats;
        let prizes = !model.game().is_chip_ev();
        let reach = reaches(tree, profile, model);
        let base = leaf_values(
            tree,
            model,
            &reach,
            &(0..seats).collect::<Vec<_>>(),
            K4Plan::model(model),
        )?
        .values;
        let catalog = Classes::get();
        let weight = |p: usize, z: usize, c: usize| {
            catalog.n(c) as f64 * model.weights[p][c] / model.normalizers[p] * reach[z].pi(p, c)
        };
        let mut leaf = vec![usize::MAX; tree.nodes.len()];
        let mut folded = Vec::new();
        let mut leaves = Vec::with_capacity(strategies.leaves.len());
        let mut decisions = 0;
        for storage in &strategies.leaves {
            let z = storage.terminal;
            let subtree = subtree(tree, z);
            let first = decisions;
            let indices = subtree
                .nodes
                .iter()
                .map(|n| {
                    let index = decisions - first;
                    decisions += usize::from(n.actor.is_some() && subtree.plays_street(n.street));
                    index
                })
                .collect();
            let (opponent, own, scale) = inputs(tree, model, &reach[z], z, subtree.active[0]);
            let marginal = reach[z].ordered().map(|_| {
                let (other, own) =
                    mapping_inputs(model, &reach[z], &subtree.active, subtree.active[0]);
                [(*own).clone(), (*other).clone()]
            });
            let weights = subtree.active.map(|p| {
                let mut weights = Box::new([0.0; 169]);
                for &c in &model.support[p] {
                    weights[c] = weight(p, z, c);
                }
                weights
            });
            if prizes {
                // A unit payoff sum over a unit mass gives the seat's class
                // values per unit of the payoff, in either model.
                let mut weights = [0.0; MAX_SEATS];
                for p in (0..seats).filter(|p| !subtree.active.contains(p)) {
                    let mut unit = FoldedSums {
                        mass: 1.0,
                        ..Default::default()
                    };
                    unit.payoffs[p] = 1.0;
                    let values = folded_seat_values(tree, model, &reach[z], z, p, &unit);
                    weights[p] = model.support[p]
                        .iter()
                        .map(|&c| weight(p, z, c) * values[c])
                        .sum();
                }
                folded.push(weights);
            }
            leaf[z] = leaves.len();
            leaves.push(Leaf {
                subtree,
                storage,
                decisions: indices,
                first,
                entry: [(*own).clone(), (*opponent).clone()],
                marginal,
                scale: (*scale).clone(),
                weights,
            });
        }
        let mut kinds = vec![0; tree.nodes.len()];
        let mut active = vec![0; tree.nodes.len()];
        let mut constant = vec![f64::NAN; tree.nodes.len() * seats];
        let mut exact = [[0.0; KINDS]; MAX_SEATS];
        for (z, node) in tree.nodes.iter().enumerate() {
            let Some(t) = &node.terminal else {
                continue;
            };
            ensure!(
                t.joint().is_some() == (leaf[z] != usize::MAX),
                "the saved average and the tree disagree on the flop leaves"
            );
            kinds[z] = match (t.active.len(), t.provider.is_some()) {
                (1, _) => 0,
                (2, _) if t.joint().is_some() => FLOP,
                (2, _) => 2,
                (3, false) => 3,
                (_, false) => 4,
                (3, true) => 5,
                (_, true) => 6,
            };
            active[z] = t.active.iter().fold(0, |mask, &s| mask | 1 << s);
            let payoffs: Vec<&Vec<f64>> = match t.joint() {
                Some(subtree) if !subtree.plays_street(nlh::Street::River) => {
                    let mut payoffs = Vec::new();
                    let mut pending = vec![0];
                    while let Some(z) = pending.pop() {
                        if let Some(boundary) = subtree.boundary(z) {
                            payoffs.extend(&subtree.nodes[boundary.terminal].payoffs);
                        } else {
                            let n = &subtree.nodes[z];
                            payoffs.extend(&n.payoffs);
                            pending.extend(n.children.iter().rev());
                        }
                    }
                    payoffs
                }
                Some(subtree) => subtree.nodes.iter().flat_map(|n| &n.payoffs).collect(),
                None => t.payoffs.iter().collect(),
            };
            for p in 0..seats {
                if let Some(first) = payoffs.first().map(|u| u[p])
                    && payoffs.iter().all(|u| u[p] == first)
                {
                    constant[z * seats + p] = first;
                }
                if t.joint().is_none() || !(prizes || t.active.contains(&p)) {
                    exact[p][kinds[z]] += model.support[p]
                        .iter()
                        .map(|&c| weight(p, z, c) * base[p][z][c])
                        .sum::<f64>();
                }
            }
        }
        let mut inverse = [1.0; MAX_SEATS + 1];
        for (k, inverse) in inverse.iter_mut().enumerate() {
            for card in 0..5 {
                *inverse *= (52 - card) as f64 / (52 - 2 * k - card) as f64;
            }
        }
        let prepared = Prepared::new(tree, model.game())?;
        Ok(Self {
            tree,
            profile,
            model,
            reach,
            prepared,
            leaves,
            folded,
            leaf,
            kinds,
            active,
            constant,
            decisions,
            inverse,
            exact,
        })
    }

    fn workspace(&self, slots: usize) -> Workspace {
        Workspace {
            pass: scratch(),
            maps: vec![0; self.decisions * NUM_COMBOS],
            reach: [vec![0.0; NUM_COMBOS], vec![0.0; NUM_COMBOS]],
            slots: vec![0.0; slots * self.tree.nodes.len()],
        }
    }

    /// Maps every leaf's decisions on `board`.
    fn map(&self, ws: &mut Workspace, board: &Board) {
        for leaf in &self.leaves {
            let entry = leaf.marginal.as_ref().unwrap_or(&leaf.entry);
            for (slab, entry) in ws.reach.iter_mut().zip(entry) {
                slab[..NUM_COMBOS].copy_from_slice(&entry[..]);
            }
            leaf.map(board, 0, 0, [0, 0], &mut ws.reach, &mut ws.maps);
        }
    }

    /// The model's value of the leaves on `board`, per active seat.
    fn model(&self, ws: &mut Workspace, board: &Board) -> [f64; MAX_SEATS] {
        let mut model = [0.0; MAX_SEATS];
        for leaf in &self.leaves {
            for (local, &hero) in leaf.subtree.active.iter().enumerate() {
                let opponent = &leaf.entry[1 - local];
                if opponent.iter().all(|&r| r == 0.0) {
                    continue;
                }
                ws.pass.pass(
                    &Pass {
                        tree: leaf.subtree,
                        storage: leaf.storage,
                        rows: &leaf.storage.sums,
                        board,
                        hero,
                        opponent,
                        own: &leaf.entry[local],
                        scale: &leaf.scale,
                        auxiliary: false,
                        mapping: leaf
                            .marginal
                            .as_ref()
                            .filter(|_| board.relative.is_some())
                            .map(|entry| Mapping {
                                opponent: &entry[1 - local],
                                own: &entry[local],
                                rows: &leaf.storage.sums,
                            }),
                        ordered: self.reach[leaf.storage.terminal].ordered(),
                    },
                    None,
                );
                let values = class_values(&ws.pass.values, &leaf.scale);
                model[hero] += leaf.weights[local]
                    .iter()
                    .zip(&values)
                    .map(|(w, v)| w * v)
                    .sum::<f64>();
            }
        }
        model
    }

    /// With prizes, every leaf's sums over the hands of its two seats on
    /// `board`, which the seats that folded before it are paid by.
    fn folded(&self, ws: &mut Workspace, board: &Board) -> Vec<FoldedSums> {
        self.leaves[..self.folded.len()]
            .iter()
            .map(|leaf| {
                folded_expectations(
                    self.tree,
                    self.model,
                    &self.reach[leaf.storage.terminal],
                    leaf.storage,
                    &leaf.storage.sums,
                    board,
                    &mut ws.pass,
                )
            })
            .collect()
    }

    /// The payoffs of terminal `z` that depend on the cards, where the board
    /// avoids the hands of the seats in the pot; zeros elsewhere.
    fn payoff<'u>(
        &'u self,
        ws: &Workspace,
        board: &Board,
        world: &SampledWorld,
        deal: &Deal,
        z: usize,
        utility: &'u mut [f64; MAX_SEATS],
    ) -> &'u [f64] {
        match self.leaf[z] {
            usize::MAX => deal.payoff(self.tree, &self.prepared, z, utility),
            index => {
                let leaf = &self.leaves[index];
                let hands = leaf.subtree.active.map(|s| world.hole_combo(s));
                let outcome = match board.ranks[hands[0]].cmp(&board.ranks[hands[1]]) {
                    std::cmp::Ordering::Greater => 0,
                    std::cmp::Ordering::Equal => 1,
                    std::cmp::Ordering::Less => 2,
                };
                leaf.play(&ws.maps, 0, 1.0, hands, outcome, utility);
                &utility[..]
            }
        }
    }

    /// Adds one deal on the mapped `board`: the profile in slot zero, and in
    /// slot `1 + set * seats + seat` the seat alone playing the response set.
    /// A deal that meets the board adds to `loose` alone, when `loose`.
    /// Returns whether the board avoids every hand.
    fn deal(
        &self,
        ws: &mut Workspace,
        board: &Board,
        responses: &[Vec<Vec<u8>>],
        (world, loose): (&SampledWorld, bool),
        sums: &mut Sums,
    ) -> bool {
        let tree = self.tree;
        let seats = tree.seats;
        let (deal, live) = Deal::on_board(tree, world, &board.cards);
        let all = live == (1 << seats) - 1;
        if !all && !loose {
            return false;
        }
        let responses = if all { responses } else { &[] };
        let slots = 1 + seats * responses.len();
        let real = if all { self.inverse[seats] } else { 0.0 };
        ws.slots[..slots].fill(1.0);
        let mut z = 0;
        while z < tree.nodes.len() {
            let mut reach = [0.0; 1 + MAX_SEATS * 6];
            reach[..slots].copy_from_slice(&ws.slots[z * slots..(z + 1) * slots]);
            if reach[..slots].iter().all(|&p| p == 0.0) {
                z = self.prepared.ends[z];
                continue;
            }
            let node = &tree.nodes[z];
            if let Some(t) = &node.terminal {
                let constant = &self.constant[z * seats..(z + 1) * seats];
                let shown = self.active[z] & !live == 0;
                let mut utility = [0.0; MAX_SEATS];
                let mut payoff: &[f64] = &[0.0; MAX_SEATS];
                if shown && constant.iter().any(|c| c.is_nan()) {
                    payoff = self.payoff(ws, board, world, &deal, z, &mut utility);
                }
                let weight = if loose && shown {
                    self.inverse[t.active.len()]
                } else {
                    0.0
                };
                let kind = self.kinds[z];
                for i in 0..seats {
                    let (value, counted) = if constant[i].is_nan() {
                        (real * payoff[i], weight * payoff[i])
                    } else {
                        (real * constant[i], f64::from(u8::from(loose)) * constant[i])
                    };
                    sums.real[i][kind] += reach[0] * value;
                    sums.loose[i][kind] += reach[0] * counted;
                    for (s, response) in sums.responses.iter_mut().enumerate().take(responses.len())
                    {
                        response[i] += reach[1 + s * seats + i] * value;
                    }
                }
            } else {
                let actor = node.actor.unwrap();
                let c = deal.classes[actor];
                let row = self.profile.row(tree, z, c);
                for (a, &child) in node.children.iter().enumerate() {
                    let next = &mut ws.slots[child * slots..(child + 1) * slots];
                    next[0] = reach[0] * row[a];
                    for (s, responses) in responses.iter().enumerate() {
                        let action = usize::from(responses[actor][z * 169 + c]);
                        for i in 0..seats {
                            let slot = 1 + s * seats + i;
                            next[slot] = reach[slot]
                                * if i == actor && action != usize::from(FOLLOW) {
                                    f64::from(a == action)
                                } else {
                                    row[a]
                                };
                        }
                    }
                }
            }
            z += 1;
        }
        all
    }

    /// Adds the `real` terminal payoffs of one deal that avoids the board,
    /// weighted by the other seats' path probabilities, to `weights`
    /// (`l0::real::fitted`).
    fn fit(
        &self,
        ws: &mut Workspace,
        board: &Board,
        world: &SampledWorld,
        (terminal_indices, terminals): (&[usize], usize),
        weights: &mut [f64],
    ) {
        let tree = self.tree;
        let seats = tree.seats;
        let (deal, live) = Deal::on_board(tree, world, &board.cards);
        if live != (1 << seats) - 1 {
            return;
        }
        let real = self.inverse[seats];
        let offsets: [usize; MAX_SEATS] =
            std::array::from_fn(|i| (i * 169 + deal.classes[i]) * terminals);
        ws.slots[..seats].fill(1.0);
        let mut z = 0;
        while z < tree.nodes.len() {
            let mut reach = [0.0; MAX_SEATS];
            reach[..seats].copy_from_slice(&ws.slots[z * seats..(z + 1) * seats]);
            if reach[..seats].iter().all(|&r| r == 0.0) {
                z = self.prepared.ends[z];
                continue;
            }
            let node = &tree.nodes[z];
            if node.terminal.is_some() {
                let constant = &self.constant[z * seats..(z + 1) * seats];
                let mut utility = [0.0; MAX_SEATS];
                let mut payoff: &[f64] = &[0.0; MAX_SEATS];
                if constant.iter().any(|c| c.is_nan()) {
                    payoff = self.payoff(ws, board, world, &deal, z, &mut utility);
                }
                for i in 0..seats {
                    let value = if constant[i].is_nan() {
                        payoff[i]
                    } else {
                        constant[i]
                    };
                    weights[offsets[i] + terminal_indices[z]] += reach[i] * (real * value);
                }
            } else {
                let actor = node.actor.unwrap();
                let row = self.profile.row(tree, z, deal.classes[actor]);
                for (a, &child) in node.children.iter().enumerate() {
                    for (i, &r) in reach.iter().enumerate().take(seats) {
                        ws.slots[child * seats + i] = r * if i == actor { 1.0 } else { row[a] };
                    }
                }
            }
            z += 1;
        }
    }
}

/// What one board gives: its deals, the model's value of the leaves per
/// active seat, the leaves' sums for the folded seats, and the counts of
/// deal attempts and of deals that the board avoids.
type BoardSums = (Sums, [f64; MAX_SEATS], Vec<FoldedSums>, [u64; 2]);

fn deal_key(seed: u64) -> [u8; 32] {
    let mut hasher = blake3::Hasher::new();
    hasher.update(b"solvers.p2.trunk.l1.real.v1");
    hasher.update(&seed.to_le_bytes());
    *hasher.finalize().as_bytes()
}

fn deal_rng(key: [u8; 32], deal: u64) -> ChaCha8Rng {
    let mut rng = ChaCha8Rng::from_seed(key);
    rng.set_stream(deal);
    rng
}

#[derive(Debug, Clone, Serialize, PartialEq)]
pub struct RealValue {
    /// The model's value on the same boards.
    pub model: f64,
    pub real: Estimate,
    pub loose: Estimate,
    pub real_minus_model: Estimate,
    pub loose_minus_model: Estimate,
    pub real_minus_loose: Estimate,
}

#[derive(Debug, Clone, Serialize, PartialEq)]
pub struct RealResponse {
    /// The seat's `real` gain from playing the response set alone.
    pub gain: Estimate,
    /// The same on the boards of even and of odd index.
    pub half_gains: [Estimate; 2],
}

#[derive(Debug, Clone, Serialize, PartialEq)]
pub struct RealSeat {
    pub seat: usize,
    pub name: String,
    pub value: RealValue,
    /// In `REAL_KINDS` order.
    pub kinds: Vec<RealValue>,
    pub responses: Vec<RealResponse>,
}

#[derive(Debug, Clone, Serialize, PartialEq)]
pub struct RealEvaluation {
    pub seats: Vec<RealSeat>,
    pub kinds: Vec<&'static str>,
    /// Per response set, the sum over seats of the unilateral gains.
    pub response_gain_sums: Vec<RealResponse>,
    pub boards: usize,
    pub deals_per_board: u64,
    pub loose_deals_per_board: u64,
    /// The share of the deals that the board avoided.
    pub real_deal_share: f64,
    pub seed: u64,
    pub mean_deal_attempts: f64,
}

/// Moments over boards of one `RealValue`.
#[derive(Clone, Copy, Default)]
struct ValueMoments {
    model: f64,
    moments: [Moments; 5],
}

impl ValueMoments {
    fn add(&mut self, model: f64, real: f64, loose: f64, n: u64) {
        self.model += model;
        for (moments, x) in
            self.moments
                .iter_mut()
                .zip([real, loose, real - model, loose - model, real - loose])
        {
            moments.add(x, n);
        }
    }

    fn value(self, n: u64) -> RealValue {
        let [
            real,
            loose,
            real_minus_model,
            loose_minus_model,
            real_minus_loose,
        ] = self.moments.map(|m| m.estimate(n));
        RealValue {
            model: self.model / n as f64,
            real,
            loose,
            real_minus_model,
            loose_minus_model,
            real_minus_loose,
        }
    }
}

#[derive(Clone, Copy, Default)]
struct ResponseMoments {
    all: Moments,
    halves: [Moments; 2],
}

impl ResponseMoments {
    /// `board` is the board's index, from zero.
    fn add(&mut self, gain: f64, board: usize) {
        self.all.add(gain, board as u64 + 1);
        self.halves[board % 2].add(gain, (board / 2) as u64 + 1);
    }

    fn response(self, boards: usize) -> RealResponse {
        RealResponse {
            gain: self.all.estimate(boards as u64),
            half_gains: [0, 1].map(|h| self.halves[h].estimate(((boards + 1 - h) / 2) as u64)),
        }
    }
}

/// Scores `profile` with the leaves' saved average on
/// `options.deals_per_board` physical hole-card deals per board, next to the
/// model's value on the same boards. Each estimate's error is taken over the
/// boards, which are independent; the deals of one board share its cards.
/// The response sets are scored on the deals that give `real`.
/// The reported bits do not depend on the thread count.
#[allow(clippy::too_many_arguments)]
pub fn evaluate_real(
    tree: &Tree,
    profile: &Profile,
    model: &Model<'_>,
    strategies: &AverageRows,
    boards: &[Board],
    relative_reach: RelativeReach,
    responses: &[Vec<Vec<u8>>],
    options: RealOptions,
) -> Result<RealEvaluation> {
    ensure!(
        boards.len() >= 4,
        "physical deals need at least four boards"
    );
    ensure!(
        (1..=options.deals_per_board).contains(&options.loose_deals_per_board),
        "physical deals need a loose deal per board, and no more than the deals"
    );
    validate_responses(tree, responses)?;
    let plan = Plan::new(tree, profile, model, strategies, relative_reach)?;
    let sampler = model.game().deal_sampler()?;
    let key = deal_key(options.seed);
    let seats = tree.seats;
    let per_board = options.deals_per_board;
    let results: Vec<_> = boards
        .par_iter()
        .enumerate()
        .map_init(
            || plan.workspace(1 + seats * responses.len()),
            |ws, (b, board)| -> Result<BoardSums> {
                plan.map(ws, board);
                let model = plan.model(ws, board);
                let folded = plan.folded(ws, board);
                let mut sums = Sums::new(responses.len());
                let mut counts = [0; 2];
                for d in 0..per_board {
                    let mut rng = deal_rng(key, b as u64 * per_board + d);
                    let sample = sampler.sample_counted(&mut rng)?;
                    counts[0] += u64::from(sample.attempts);
                    let loose = d < options.loose_deals_per_board;
                    let all = plan.deal(ws, board, responses, (&sample.world, loose), &mut sums);
                    counts[1] += u64::from(all);
                }
                Ok((sums, model, folded, counts))
            },
        )
        .collect::<Result<_>>()?;
    let scale = 1.0 / per_board as f64;
    let loose_scale = 1.0 / options.loose_deals_per_board as f64;
    let mut values = vec![ValueMoments::default(); seats];
    let mut kinds = vec![[ValueMoments::default(); KINDS]; seats];
    let mut gains = vec![vec![ResponseMoments::default(); seats]; responses.len()];
    let mut gain_sums = vec![ResponseMoments::default(); responses.len()];
    let mut counts = [0; 2];
    // With `fold_cards` a folded seat's payoff at a leaf is a ratio of sums
    // over the boards of a half (`l1::evaluate`): a board adds its payoff
    // sum over the half's mean mass.
    let mut masses = vec![[0.0; 2]; plan.folded.len()];
    for (b, (_, _, folded, _)) in results.iter().enumerate() {
        let half = boards.len().div_ceil(2) - (b % 2) * (boards.len() % 2);
        for (mass, sums) in masses.iter_mut().zip(folded) {
            mass[b % 2] += sums.mass / half as f64;
        }
    }
    for (b, (sums, active, folded, board_counts)) in results.iter().enumerate() {
        let n = b as u64 + 1;
        counts[0] += board_counts[0];
        counts[1] += board_counts[1];
        let mut leaves = *active;
        for (l, (weights, folded)) in plan.folded.iter().zip(folded).enumerate() {
            let terminal = plan.leaves[l].storage.terminal;
            let mass = match plan.reach[terminal].cards {
                Some(_) => masses[l][b % 2],
                None => 1.0,
            };
            if mass > 0.0 {
                for i in 0..seats {
                    leaves[i] += weights[i] * folded.payoffs[i] / mass;
                }
            }
        }
        let mut real_values = [0.0; MAX_SEATS];
        for i in 0..seats {
            let mut total = [0.0; 3];
            for (k, kind) in kinds[i].iter_mut().enumerate() {
                let model = plan.exact[i][k] + if k == FLOP { leaves[i] } else { 0.0 };
                let (real, loose) = (sums.real[i][k] * scale, sums.loose[i][k] * loose_scale);
                kind.add(model, real, loose, n);
                for (sum, x) in total.iter_mut().zip([model, real, loose]) {
                    *sum += x;
                }
            }
            values[i].add(total[0], total[1], total[2], n);
            real_values[i] = total[1];
        }
        for (s, response) in sums.responses.iter().enumerate() {
            let mut sum = 0.0;
            for i in 0..seats {
                let gain = response[i] * scale - real_values[i];
                gains[s][i].add(gain, b);
                sum += gain;
            }
            gain_sums[s].add(sum, b);
        }
    }
    let n = boards.len() as u64;
    Ok(RealEvaluation {
        seats: (0..seats)
            .map(|i| RealSeat {
                seat: i,
                name: format!("seat {i}"),
                value: values[i].value(n),
                kinds: kinds[i].iter().map(|k| k.value(n)).collect(),
                responses: gains.iter().map(|g| g[i].response(boards.len())).collect(),
            })
            .collect(),
        kinds: REAL_KINDS.to_vec(),
        response_gain_sums: gain_sums.iter().map(|g| g.response(boards.len())).collect(),
        boards: boards.len(),
        deals_per_board: per_board,
        loose_deals_per_board: options.loose_deals_per_board,
        real_deal_share: counts[1] as f64 / (n * per_board) as f64,
        seed: options.seed,
        mean_deal_attempts: counts[0] as f64 / (n * per_board) as f64,
    })
}

/// `l0::fit_real_responses` with the leaves' saved average: fits each seat's
/// class-level Preflop responses to the `real` payoffs of the deals, of
/// `options.deals_per_board` per board, that avoid their board. The boards
/// form sixteen lanes by index. Score the fitted actions on other boards and
/// deals (`evaluate_real`) for a lower bound of the seat's gain.
#[allow(clippy::too_many_arguments)]
pub fn fit_real_responses(
    tree: &Tree,
    profile: &Profile,
    model: &Model<'_>,
    strategies: &AverageRows,
    boards: &[Board],
    relative_reach: RelativeReach,
    options: RealOptions,
    thresholds: &[f64],
) -> Result<FittedResponses> {
    ensure!(
        boards.len() >= FIT_LANES,
        "fitting needs at least {FIT_LANES} boards"
    );
    ensure!(
        options.deals_per_board >= 1,
        "physical deals need a deal per board"
    );
    let (terminal_indices, terminals) = fit_terminals(tree, thresholds)?;
    let plan = Plan::new(tree, profile, model, strategies, relative_reach)?;
    let key = deal_key(options.seed);
    let sampler = model.game().deal_sampler()?;
    let per_board = options.deals_per_board;
    let lanes = (0..FIT_LANES)
        .into_par_iter()
        .map(|lane| -> Result<Vec<f64>> {
            let mut ws = plan.workspace(tree.seats);
            let mut weights = vec![0.0; tree.seats * 169 * terminals];
            for b in (lane..boards.len()).step_by(FIT_LANES) {
                plan.map(&mut ws, &boards[b]);
                for d in 0..per_board {
                    let mut rng = deal_rng(key, b as u64 * per_board + d);
                    let sample = sampler.sample_counted(&mut rng)?;
                    plan.fit(
                        &mut ws,
                        &boards[b],
                        &sample.world,
                        (&terminal_indices, terminals),
                        &mut weights,
                    );
                }
            }
            Ok(weights)
        })
        .collect::<Result<Vec<_>>>()?;
    Ok(fitted(
        tree,
        profile,
        &lanes,
        (&terminal_indices, terminals),
        crate::trunk::l0::RealOptions {
            deals: boards.len() as u64 * per_board,
            seed: options.seed,
        },
        thresholds,
    ))
}

#[cfg(test)]
mod tests {
    use super::super::tests::{Buckets, Synthetic, close, config, fixed, game, near};
    use super::super::{BucketSource, CardSpec, Options, Relative, evaluate, evaluation_boards};
    use super::*;
    use crate::trunk::l0::{self, EvaluationOptions, FlopValues};
    use rand::Rng;

    /// A random profile and random average sums.
    fn fixture(tree: &Tree, source: &dyn BucketSource, seed: u64) -> (Profile, Strategies) {
        let mut rng = ChaCha8Rng::seed_from_u64(seed);
        let mut document = Profile::uniform(tree).export(tree);
        for node in &mut document.nodes {
            for row in &mut node.probabilities {
                for p in row {
                    *p = rng.gen_range(0.01..1.0);
                }
            }
        }
        let mut strategies = Strategies::new(tree, source);
        for sum in strategies.leaves.iter_mut().flat_map(|l| &mut l.sums) {
            *sum = rng.gen_range(0.01..1.0);
        }
        (Profile::from_json(tree, &document).unwrap(), strategies)
    }

    /// Playing the mapped rows hand against hand, summed over the pairs of
    /// hands with the model's weights, is the model's pass on that board.
    #[test]
    fn hands_playing_the_mapped_rows_sum_to_the_model_pass() {
        let cards = CardSpec::recommended();
        let relative = Relative {
            levels: 4,
            opponent_levels: [true; 3],
            ..cards.source(&Buckets)
        };
        let sources: [&dyn BucketSource; 2] = [&Buckets, &relative];
        let catalog = Classes::get();
        for players in [2, 3] {
            let g = game(&config(players, false));
            let tree = Tree::build_with(&g, FlopValues::JOINT).unwrap();
            let model = Model::new(&g, &Synthetic, EvaluationOptions::default()).unwrap();
            for source in sources {
                let (profile, strategies) = fixture(&tree, source, 7);
                let average = AverageRows::new(&tree, strategies).unwrap();
                let plan =
                    Plan::new(&tree, &profile, &model, &average, RelativeReach::Current).unwrap();
                assert!(!plan.leaves.is_empty());
                let mut ws = plan.workspace(1);
                for cards in ["Ah Kd 2c 3s 7h", "Ac Kc Qc 4d 4h"] {
                    let board = Board::new(fixed(cards), source);
                    plan.map(&mut ws, &board);
                    let observed = plan.model(&mut ws, &board);
                    let mut expected = [0.0; MAX_SEATS];
                    for leaf in &plan.leaves {
                        let [first, second] = leaf.subtree.active;
                        for &h in &board.sorted {
                            for &o in &board.sorted {
                                if catalog.combo_mask(h) & catalog.combo_mask(o) != 0 {
                                    continue;
                                }
                                let outcome = match board.ranks[h].cmp(&board.ranks[o]) {
                                    std::cmp::Ordering::Greater => 0,
                                    std::cmp::Ordering::Equal => 1,
                                    std::cmp::Ordering::Less => 2,
                                };
                                let mut payoff = [0.0; MAX_SEATS];
                                leaf.play(&ws.maps, 0, 1.0, [h, o], outcome, &mut payoff);
                                let pair = leaf.entry[0][h] * leaf.entry[1][o];
                                expected[first] +=
                                    pair * leaf.scale[h] * payoff[first] / model.normalizers[first];
                                expected[second] += pair * leaf.scale[o] * payoff[second]
                                    / model.normalizers[second];
                            }
                        }
                    }
                    assert!(observed.iter().any(|&v| v != 0.0));
                    for p in 0..players {
                        near(expected[p], observed[p]);
                    }
                }
            }
        }
    }

    #[test]
    fn model_value_on_the_boards_is_the_evaluation_value() {
        for players in [2, 3] {
            let g = game(&config(players, false));
            let tree = Tree::build_with(&g, FlopValues::JOINT).unwrap();
            let model = Model::new(&g, &Synthetic, EvaluationOptions::default()).unwrap();
            let (profile, strategies) = fixture(&tree, &Buckets, 11);
            let boards = evaluation_boards(
                &Buckets,
                &Options {
                    l1_eval_boards: 6,
                    ..Default::default()
                },
            );
            let evaluation = evaluate(
                &tree,
                &profile,
                &model,
                &strategies,
                &boards,
                (false, false),
            )
            .unwrap();
            let average = AverageRows::new(&tree, strategies).unwrap();
            let real = evaluate_real(
                &tree,
                &profile,
                &model,
                &average,
                &boards,
                RelativeReach::Current,
                &[],
                RealOptions {
                    deals_per_board: 1,
                    loose_deals_per_board: 1,
                    seed: 0,
                },
            )
            .unwrap();
            for p in 0..players {
                let seat = &real.seats[p];
                close(seat.value.model, evaluation.seats[p].value);
                close(seat.value.model, seat.kinds.iter().map(|k| k.model).sum());
            }
        }
    }

    /// With two players the model deals as the input game does: the physical
    /// deals agree with it where its tables are exact, a board avoiding the
    /// seats in the pot avoids all, and the fit reads the same deals.
    /// `loose` counts a fold on every deal and `real` on those the board
    /// avoids.
    #[test]
    fn two_player_deals_reproduce_the_model_and_the_fit_reads_the_same_deals() {
        let g = game(&config(2, false));
        let tree = Tree::build_with(&g, FlopValues::JOINT).unwrap();
        let model = Model::new(&g, &Synthetic, EvaluationOptions::default()).unwrap();
        let (profile, strategies) = fixture(&tree, &Buckets, 13);
        let average = AverageRows::new(&tree, strategies).unwrap();
        let boards = evaluation_boards(
            &Buckets,
            &Options {
                l1_eval_boards: 64,
                ..Default::default()
            },
        );
        let options = RealOptions {
            deals_per_board: 400,
            loose_deals_per_board: 400,
            seed: 5,
        };
        let fit = fit_real_responses(
            &tree,
            &profile,
            &model,
            &average,
            &boards,
            RelativeReach::Current,
            options,
            &[],
        )
        .unwrap();
        let real = evaluate_real(
            &tree,
            &profile,
            &model,
            &average,
            &boards,
            RelativeReach::Current,
            std::slice::from_ref(&fit.actions),
            options,
        )
        .unwrap();
        for (seat, fitted) in real.seats.iter().zip(&fit.seats) {
            // The synthetic showdown table is not the game's.
            for kind in [0, FLOP] {
                let difference = &seat.kinds[kind].real_minus_model;
                assert!(
                    difference.mean.abs() <= 4.0 * difference.stderr,
                    "{difference:?}"
                );
            }
            assert!(seat.kinds[FLOP].real.stderr > 0.0);
            for kind in &seat.kinds[FLOP..] {
                assert_eq!(kind.real, kind.loose);
            }
            let folds = &seat.kinds[0].real_minus_loose;
            assert!(folds.stderr > 0.0 && folds.mean.abs() <= 4.0 * folds.stderr);
            close(fitted.value, seat.value.real.mean);
            close(fitted.gain, seat.responses[0].gain.mean);
            assert!(fitted.gain > 0.0);
        }
    }

    /// Without flop leaves the deals sharing a board estimate what
    /// `l0::evaluate_real` does from a board per deal.
    #[test]
    fn checkdown_tree_agrees_with_a_board_per_deal() {
        // The folded seat's cards decide who can improve: a board that
        // repeats them would not be the game's.
        let g = game(
            "schema = 'solvers.nlh/v1'\n[table]\nplayers = 3\n[table.stacks]\nBTN = 3\nBB = 3\n\
             SB = 3\n[ranges]\nBTN = 'AA'\nBB = 'KK'\nSB = 'AKs,AKo'\n[tree]\nscript = '''\n\
             preflop { replace raise [a] }\nflop, turn, river { replace bet [a] remove raise }\n\
             flop, turn, river when players >= 2 { checkdown }\n\
             preflop when aggressions >= 1 { remove raise }\n'''\n",
        );
        let tree = Tree::build_with(&g, FlopValues::JOINT).unwrap();
        let model = Model::new(&g, &Synthetic, EvaluationOptions::default()).unwrap();
        let (profile, strategies) = fixture(&tree, &Buckets, 17);
        assert!(strategies.leaves.is_empty());
        let average = AverageRows::new(&tree, strategies).unwrap();
        let boards = evaluation_boards(
            &Buckets,
            &Options {
                l1_eval_boards: 1024,
                ..Default::default()
            },
        );
        let real = evaluate_real(
            &tree,
            &profile,
            &model,
            &average,
            &boards,
            RelativeReach::Current,
            &[],
            RealOptions {
                deals_per_board: 64,
                loose_deals_per_board: 64,
                seed: 1,
            },
        )
        .unwrap();
        let reference = l0::evaluate_real(
            &tree,
            &profile,
            &[],
            &g,
            l0::RealOptions {
                deals: 1 << 17,
                seed: 2,
            },
        )
        .unwrap();
        assert!(real.seats.iter().any(|seat| {
            let difference = &seat.kinds[2].real_minus_loose;
            difference.mean.abs() > 8.0 * difference.stderr
        }));
        for (seat, reference) in real.seats.iter().zip(&reference.seats) {
            let showdown = &seat.kinds[2].real;
            let error = showdown
                .stderr
                .hypot(reference.value_by_active_count[2].stderr);
            assert!(
                (showdown.mean - reference.value_by_active_count[2].mean).abs() <= 4.0 * error,
                "{showdown:?} {:?}",
                reference.value_by_active_count[2]
            );
            let error = seat.value.real.stderr.hypot(reference.value.stderr);
            assert!(error > 0.0);
            assert!(
                (seat.value.real.mean - reference.value.mean).abs() <= 4.0 * error,
                "{:?} {:?}",
                seat.value.real,
                reference.value
            );
            let multiway = seat.kinds[3].real.mean + seat.kinds[5].real.mean;
            let error = (seat.kinds[3].real.stderr + seat.kinds[5].real.stderr)
                .hypot(reference.value_by_active_count[3].stderr);
            assert!(
                (multiway - reference.value_by_active_count[3].mean).abs() <= 4.0 * error,
                "{multiway} {:?}",
                reference.value_by_active_count[3]
            );
        }
    }
}
