use anyhow::{Result, ensure};
use rayon::prelude::*;
use serde::Serialize;
use std::time::Instant;

use super::{Profile, Tree};
use crate::HoldemGame;
use crate::input::invalid;
use crate::trunk::{
    classes::Classes,
    tables::{BoardRankTable, HuShowdownTable, OpponentDeal, ThreeWayTable},
};

/// Lookups occur only while preparing class slabs, never in contraction loops.
/// T2 is unnormalized (sums to K); T3 is hero/first/second oriented, including
/// the opponent swap convention of `ThreeWayTable::p3`.
pub trait Tables: Sync {
    /// Stable identity of table semantics/data for L1 resume.
    /// Stateful implementations must override this with a content identity.
    fn state_identity(&self) -> [u8; 32] {
        *blake3::hash(std::any::type_name::<Self>().as_bytes()).as_bytes()
    }

    fn t2(&self, c: usize, d: usize) -> Result<[f64; 3]>;
    fn p3(&self, c: usize, d: usize, e: usize) -> Result<[f64; 13]>;
    /// Whether `p3` deals the two opponents hands that share no card
    /// (`OpponentDeal::Disjoint`), as `EvaluationOptions::disjoint_hands` needs.
    fn disjoint(&self) -> bool {
        false
    }
    /// Per rank, what `t2` gains where a card of that rank is that much more likely than
    /// the others to come on the board (`BoardRankTable::tilt`); `None` without the table
    /// that `EvaluationOptions::board_cards` needs.
    fn board_ranks(&self, _c: usize, _d: usize) -> Result<Option<[[f64; 3]; 13]>> {
        Ok(None)
    }
}

impl Tables for (&HuShowdownTable, &ThreeWayTable) {
    fn state_identity(&self) -> [u8; 32] {
        let mut hash = blake3::Hasher::new();
        hash.update(self.0.payload_hash().as_bytes());
        hash.update(self.1.payload_hash().as_bytes());
        *hash.finalize().as_bytes()
    }

    fn t2(&self, c: usize, d: usize) -> Result<[f64; 3]> {
        self.0.t2(c, d)
    }
    fn p3(&self, c: usize, d: usize, e: usize) -> Result<[f64; 13]> {
        Ok(self.1.p3(c, d, e)?.map(f64::from))
    }
    fn disjoint(&self) -> bool {
        self.1.deal() == OpponentDeal::Disjoint
    }
}

/// The tables of `(T2, T3)` and, where `board_cards` needs it, T2 by board rank; without it
/// the identity is that of `(T2, T3)`.
impl Tables for (&HuShowdownTable, &ThreeWayTable, Option<&BoardRankTable>) {
    fn state_identity(&self) -> [u8; 32] {
        let mut hash = blake3::Hasher::new();
        hash.update(self.0.payload_hash().as_bytes());
        hash.update(self.1.payload_hash().as_bytes());
        if let Some(ranks) = self.2 {
            hash.update(ranks.payload_hash().as_bytes());
        }
        *hash.finalize().as_bytes()
    }

    fn t2(&self, c: usize, d: usize) -> Result<[f64; 3]> {
        self.0.t2(c, d)
    }
    fn p3(&self, c: usize, d: usize, e: usize) -> Result<[f64; 13]> {
        Ok(self.1.p3(c, d, e)?.map(f64::from))
    }
    fn disjoint(&self) -> bool {
        self.1.deal() == OpponentDeal::Disjoint
    }
    fn board_ranks(&self, c: usize, d: usize) -> Result<Option<[[f64; 3]; 13]>> {
        self.2.map(|ranks| ranks.tilt(c, d)).transpose()
    }
}

#[derive(Clone, Copy)]
pub struct EvaluationOptions {
    pub k4_samples: u64,
    pub seed: u64,
    pub top_infosets: usize,
    /// Approximate the cards that folded seats hold (`fold_cards`). With
    /// tournament prizes a folded seat is a hero at every terminal below its fold, with two
    /// or more seats left there: this needs `disjoint_hands`.
    pub fold_cards: bool,
    /// The opponents left in the hand share no card (`disjoint_hands`). Needs
    /// `fold_cards` and tables whose `Tables::disjoint` holds.
    pub disjoint_hands: bool,
    /// The cards that folded seats hold do not come on the board of a
    /// two-player showdown either (`board_cards`). Needs `fold_cards` and tables with
    /// `Tables::board_ranks`.
    pub board_cards: bool,
    /// Condition an informative-first fold walk jointly on live hands and public cards.
    /// Requires full cash ranges and all three folded-card options.
    pub ordered: bool,
    #[cfg(test)]
    pub(crate) sample_three_way: bool,
}

impl Default for EvaluationOptions {
    fn default() -> Self {
        Self {
            k4_samples: 2048,
            seed: 0,
            top_infosets: 20,
            fold_cards: false,
            disjoint_hands: false,
            board_cards: false,
            ordered: false,
            #[cfg(test)]
            sample_three_way: false,
        }
    }
}

type RankGains = [[f32; 3]; 13];
const BOARD_LANES: usize = 8;

/// Full cash ranges can stream the same opponent against eight hero classes.
/// Keep just one layout. Prize calculations also need individual class pairs.
pub(super) enum BoardGains {
    Off,
    Pairs(Vec<RankGains>),
    Stripes(Vec<[[f32; BOARD_LANES]; 39]>),
}

impl BoardGains {
    pub(super) fn load(tables: &dyn Tables, striped: bool) -> Result<Self> {
        let pair = |c, d| -> Result<RankGains> {
            let ranks = tables.board_ranks(c, d)?.ok_or_else(|| {
                invalid(
                    "evaluation.board_cards",
                    "board_cards needs a table of T2 by board rank",
                )
            })?;
            Ok(ranks.map(|outcomes| outcomes.map(|x| x as f32)))
        };
        if !striped {
            let mut pairs = Vec::with_capacity(169 * 169);
            for c in 0..169 {
                for d in 0..169 {
                    pairs.push(pair(c, d)?);
                }
            }
            return Ok(Self::Pairs(pairs));
        }
        let mut stripes = Vec::with_capacity(169usize.div_ceil(BOARD_LANES) * 169);
        for start in (0..169).step_by(BOARD_LANES) {
            for d in 0..169 {
                let mut stripe = [[0.0; BOARD_LANES]; 39];
                for c in start..(start + BOARD_LANES).min(169) {
                    for (lane, gain) in stripe.iter_mut().zip(pair(c, d)?.as_flattened()) {
                        lane[c - start] = *gain;
                    }
                }
                stripes.push(stripe);
            }
        }
        Ok(Self::Stripes(stripes))
    }

    pub(super) fn adjust(
        &self,
        values: &mut [f64; 169],
        support: &[usize],
        opponent: &[(usize, f64)],
        tilt: &RankGains,
    ) {
        match self {
            Self::Off => unreachable!("board adjustment without board gains"),
            Self::Pairs(pairs) => {
                for &c in support {
                    for &(d, r) in opponent {
                        let moved: f32 = tilt
                            .as_flattened()
                            .iter()
                            .zip(pairs[c * 169 + d].as_flattened())
                            .map(|(tilt, gain)| tilt * gain)
                            .sum();
                        values[c] += r * f64::from(moved);
                    }
                }
            }
            Self::Stripes(stripes) => {
                debug_assert_eq!(support.len(), 169);
                // Both reductions keep their original order and precision. Only
                // the loop across independent hero hands is vectorized.
                for (dst, block) in values
                    .chunks_mut(BOARD_LANES)
                    .zip(stripes.as_chunks::<169>().0)
                {
                    let mut total = [0.0; BOARD_LANES];
                    total[..dst.len()].copy_from_slice(dst);
                    for &(d, r) in opponent {
                        let mut moved = [-0.0f32; BOARD_LANES];
                        for (&a, gains) in tilt.as_flattened().iter().zip(&block[d]) {
                            for j in 0..BOARD_LANES {
                                moved[j] += a * gains[j];
                            }
                        }
                        for j in 0..BOARD_LANES {
                            total[j] += r * f64::from(moved[j]);
                        }
                    }
                    dst.copy_from_slice(&total[..dst.len()]);
                }
            }
        }
    }
}

pub struct Model<'a> {
    game: &'a HoldemGame,
    pub(crate) tables: &'a dyn Tables,
    pub(crate) options: EvaluationOptions,
    pub(crate) weights: Vec<[f64; 169]>,
    pub warnings: Vec<String>,
    pub(crate) support: Vec<Vec<usize>>,
    pub(crate) live: Vec<Vec<Vec<usize>>>,
    pub(crate) normalizers: Vec<f64>,
    /// The starting ranges' share of disjoint deals; `Some` with `disjoint_hands`.
    pub(crate) joint: Option<super::joint::Roots>,
    pub(super) board: BoardGains,
    pub(super) ordered_pairs: Vec<super::ordered::Pair>,
}

impl<'a> Model<'a> {
    pub fn evaluation_options(&self) -> EvaluationOptions {
        self.options
    }

    pub fn weights(&self) -> &[[f64; 169]] {
        &self.weights
    }

    pub fn game(&self) -> &HoldemGame {
        self.game
    }

    pub fn tables(&self) -> &dyn Tables {
        self.tables
    }

    pub fn new(
        game: &'a HoldemGame,
        tables: &'a dyn Tables,
        options: EvaluationOptions,
    ) -> Result<Self> {
        ensure!(
            options.k4_samples > 0,
            invalid("evaluation.k4_samples", "k4 sample count must be positive")
        );
        ensure!(
            !options.disjoint_hands || options.fold_cards,
            invalid(
                "evaluation.disjoint_hands",
                "disjoint_hands needs fold_cards"
            )
        );
        ensure!(
            game.num_players() == 2 || tables.disjoint() == options.disjoint_hands,
            invalid(
                "evaluation.disjoint_hands",
                "disjoint_hands needs a three-way table of disjoint hands, and only it takes one"
            )
        );
        ensure!(
            !options.board_cards || options.fold_cards,
            invalid("evaluation.board_cards", "board_cards needs fold_cards")
        );
        ensure!(
            !options.fold_cards || options.disjoint_hands || game.is_chip_ev(),
            invalid(
                "evaluation.fold_cards",
                "fold_cards with tournament prizes needs disjoint_hands"
            )
        );
        let catalog = Classes::get();
        let mut warnings = Vec::new();
        let weights: Vec<_> = game
            .config()
            .ranges
            .iter()
            .enumerate()
            .map(|(i, range)| {
                let w = catalog.weights(&range.range);
                warnings.extend(w.warnings.iter().map(|w| {
                    format!(
                        "seat {i}: suit-asymmetric {} ({}..{}), using class mean",
                        w.name, w.min, w.max
                    )
                }));
                w.weights
            })
            .collect();
        let support: Vec<Vec<usize>> = weights
            .iter()
            .map(|w| (0..169).filter(|&c| w[c] > 0.0).collect())
            .collect();
        let normalizers = deal_normalizers(&weights, &support)?;
        ensure!(
            !options.ordered
                || (options.fold_cards
                    && options.disjoint_hands
                    && options.board_cards
                    && game.is_chip_ev()
                    && weights.iter().flatten().all(|&w| w == 1.0)),
            invalid(
                "evaluation.ordered",
                "ordered requires full cash ranges and all folded-card options"
            )
        );
        let ordered_pairs = if options.ordered {
            super::ordered::tables(tables)?
        } else {
            Vec::new()
        };
        let live = (0..169)
            .map(|c| {
                let dead = catalog.combo_mask(catalog.representative(c));
                (0..169)
                    .map(|d| {
                        catalog
                            .combos(d)
                            .iter()
                            .copied()
                            .filter(|&v| catalog.combo_mask(v) & dead == 0)
                            .collect()
                    })
                    .collect()
            })
            .collect();
        let joint = options
            .disjoint_hands
            .then(|| super::joint::Roots::new(&weights));
        let board = if options.board_cards {
            let striped = game.is_chip_ev() && support.iter().all(|s| s.len() == 169);
            BoardGains::load(tables, striped)?
        } else {
            BoardGains::Off
        };
        Ok(Self {
            game,
            tables,
            options,
            weights,
            warnings,
            support,
            live,
            normalizers,
            joint,
            board,
            ordered_pairs,
        })
    }

    pub(crate) fn sample_three_way(&self) -> bool {
        #[cfg(test)]
        {
            self.options.sample_three_way
        }
        #[cfg(not(test))]
        {
            false
        }
    }

    /// What scales a terminal's value for the hero's class where `others` are the opponents
    /// left: one unless `disjoint_hands` counts only their deals that share no card.
    pub(crate) fn joint_scale(&self, c: usize, others: &[usize]) -> f64 {
        self.joint
            .as_ref()
            .map_or(1.0, |roots| roots.scale(c, others))
    }
}

pub(crate) fn deal_normalizers(weights: &[[f64; 169]], support: &[Vec<usize>]) -> Result<Vec<f64>> {
    let catalog = Classes::get();
    let z: Vec<[f64; 169]> = weights
        .iter()
        .zip(support)
        .map(|(w, s)| {
            std::array::from_fn(|c| s.iter().map(|&d| f64::from(catalog.k(c, d)) * w[d]).sum())
        })
        .collect();
    let normalizers: Vec<_> = weights
        .iter()
        .enumerate()
        .map(|(p, w)| {
            support[p]
                .iter()
                .map(|&c| {
                    catalog.n(c) as f64
                        * w[c]
                        * (0..weights.len())
                            .filter(|&j| j != p)
                            .map(|j| z[j][c])
                            .product::<f64>()
                })
                .sum::<f64>()
        })
        .collect();
    ensure!(
        normalizers.iter().all(|&t| t.is_finite() && t > 0.0),
        invalid("ranges", "ranges have T_p = 0 (no hero-conditioned deal)")
    );
    Ok(normalizers)
}

#[derive(Debug, Clone, Serialize, PartialEq)]
pub struct LocalGain {
    pub path: Vec<String>,
    pub class: String,
    pub local_gain: f64,
    pub profile_row: Vec<f64>,
    pub best_action: String,
}

#[derive(Debug, Clone, Serialize, PartialEq)]
pub struct SeatEvaluation {
    pub seat: usize,
    pub name: String,
    pub value: f64,
    pub best_response: f64,
    pub gain: f64,
    /// Sum over defaulted (node,class) pairs. Nested defaulted decisions can
    /// count the same trajectory repeatedly, so this mass can exceed one.
    pub defaulted_mass: f64,
    /// Slot k contains reach with k active seats; slot zero is unused.
    pub reach_by_active_count: Vec<f64>,
    /// Contribution to value from terminals with k active seats.
    pub value_by_active_count: Vec<f64>,
    /// The part of `value_by_active_count` from the terminals that the seat has folded
    /// before.
    pub folded_value_by_active_count: Vec<f64>,
    pub telescoping_residual: f64,
    pub top_infosets: Vec<LocalGain>,
}

#[derive(Debug, Serialize)]
pub struct Evaluation {
    pub seats: Vec<SeatEvaluation>,
    /// Pure class best responses, indexed by node * 169 + class for each seat.
    #[serde(skip)]
    pub best_response_actions: Vec<Vec<u8>>,
    pub nash_conv: f64,
    pub warnings: Vec<String>,
    pub timings: PhaseTimings,
}

#[derive(Debug, Serialize)]
pub struct PhaseTimings {
    pub reaches: f64,
    pub t2: f64,
    pub t3: f64,
    pub k4: f64,
    pub backward: f64,
}

pub struct Reach {
    pub(crate) pi: Vec<f64>,
    pub(crate) mass: Vec<f64>,
    /// Terminal factors of the `fold_cards` model; `None` in the plain model.
    pub(crate) cards: Option<Box<super::fold_cards::FoldCards>>,
}

impl Reach {
    pub fn pi(&self, seat: usize, c: usize) -> f64 {
        self.pi[seat * 169 + c]
    }
    pub fn mass(&self, seat: usize, c: usize) -> f64 {
        self.mass[seat * 169 + c]
    }
    pub(crate) fn ordered(&self) -> Option<&super::ordered::Ordered> {
        self.cards.as_ref()?.ordered.as_deref()
    }
    /// The reach of every seat but `hero`, for the hero's class.
    pub fn others(&self, seats: usize, hero: usize, c: usize) -> f64 {
        if let Some(cards) = &self.cards
            && cards.ordered.is_some()
        {
            return cards.others[hero][c];
        }
        let mass: f64 = (0..seats)
            .filter(|&j| j != hero)
            .map(|j| self.mass(j, c))
            .product();
        match &self.cards {
            Some(cards) => mass * cards.others[hero][c],
            None => mass,
        }
    }
    /// The reach of the seats outside `active`, for the class of `hero`, an active seat.
    pub fn folded(&self, seats: usize, active: &[usize], hero: usize, c: usize) -> f64 {
        if let Some(cards) = &self.cards
            && cards.ordered.is_some()
        {
            return cards.folded[c];
        }
        let mass: f64 = (0..seats)
            .filter(|j| !active.contains(j))
            .map(|j| self.mass(j, c))
            .product();
        match &self.cards {
            Some(cards) => mass * cards.folded[c] * cards.fit.get(hero).map_or(1.0, |fit| fit[c]),
            None => mass,
        }
    }
    /// The class weight of an active seat's range at a terminal.
    pub fn range(&self, model: &Model<'_>, seat: usize, c: usize) -> f64 {
        let r = model.weights[seat][c] * self.pi(seat, c);
        match &self.cards {
            Some(cards) => r * cards.range[c],
            None => r,
        }
    }
    /// The seat's own class weights, as its mass counts them.
    pub(crate) fn rho(&self, model: &Model<'_>, seat: usize) -> Vec<(usize, f64)> {
        model.support[seat]
            .iter()
            .filter_map(|&d| {
                let r = model.weights[seat][d] * self.pi(seat, d);
                (r > 0.0).then_some((d, r))
            })
            .collect()
    }
    /// The seat's mass next to each requested hero class, optionally tilted by
    /// folded cards. Keep both the order of opponent classes and (K * rho) * fit.
    pub(super) fn class_masses(
        &self,
        model: &Model<'_>,
        seat: usize,
        classes: &[usize],
        fit: Option<&[f64; 169]>,
    ) -> [f64; 169] {
        use std::sync::LazyLock;
        // Iterate contiguous hero classes inside each opponent class, so each
        // lane is an independent sum. Do not substitute K(d,c): K is asymmetric.
        static BY_OPPONENT: LazyLock<[[u8; 169]; 169]> = LazyLock::new(|| {
            let catalog = Classes::get();
            std::array::from_fn(|d| std::array::from_fn(|c| catalog.k(c, d)))
        });
        if classes.len() == 169 {
            let counts = &*BY_OPPONENT;
            // Preserve the sign of the iterator sum for unreachable lines.
            let mut mass = [std::iter::empty::<f64>().sum::<f64>(); 169];
            for &d in &model.support[seat] {
                let r = model.weights[seat][d] * self.pi(seat, d);
                if r > 0.0 {
                    let factor = fit.map_or(1.0, |weights| weights[d]);
                    for (m, &k) in mass.iter_mut().zip(&counts[d]) {
                        *m += f64::from(k) * r * factor;
                    }
                }
            }
            return mass;
        }
        let mut mass = [0.0; 169];
        let catalog = Classes::get();
        let rho = self.rho(model, seat);
        for &c in classes {
            mass[c] = rho
                .iter()
                .map(|&(d, r)| f64::from(catalog.k(c, d)) * r * fit.map_or(1.0, |w| w[d]))
                .sum();
        }
        mass
    }

    fn update_mass(&mut self, model: &Model<'_>, seat: usize, classes: &[usize]) {
        let mass = self.class_masses(model, seat, classes, None);
        self.mass[seat * 169..(seat + 1) * 169].copy_from_slice(&mass);
    }

    /// The positive class weights of an active seat's range at a terminal.
    pub(crate) fn active_rho(&self, model: &Model<'_>, seat: usize) -> Vec<(usize, f64)> {
        model.support[seat]
            .iter()
            .filter_map(|&d| {
                let r = self.range(model, seat, d);
                (r > 0.0).then_some((d, r))
            })
            .collect()
    }
}

pub fn reaches(tree: &Tree, profile: &Profile, model: &Model<'_>) -> Vec<Reach> {
    let mut reaches: Vec<Reach> = Vec::with_capacity(tree.nodes.len());
    for n in &tree.nodes {
        let mut pi = if let Some((p, _)) = n.parent {
            reaches[p].pi.clone()
        } else {
            vec![1.0; tree.seats * 169]
        };
        if let Some((p, a)) = n.parent {
            let actor = tree.nodes[p].actor.unwrap();
            for &d in &model.support[actor] {
                pi[actor * 169 + d] *= profile.row(tree, p, d)[a];
            }
        }
        reaches.push(Reach {
            pi,
            mass: vec![0.0; tree.seats * 169],
            cards: None,
        });
    }
    let classes: Vec<_> = (0..169)
        .filter(|&c| model.weights.iter().any(|w| w[c] > 0.0))
        .collect();
    reaches.par_iter_mut().for_each(|reach| {
        for seat in 0..tree.seats {
            reach.update_mass(model, seat, &classes);
        }
    });
    if model.options.fold_cards {
        super::fold_cards::refresh(tree, model, &mut reaches);
    }
    reaches
}

/// Solver reads pi at its own decisions (averaging) and rho at terminals.
/// Mass is read only by leaf_values at terminals; decision masses stay unused.
pub(crate) fn solver_reaches(tree: &Tree, profile: &Profile, model: &Model<'_>) -> Vec<Reach> {
    let mut reach: Vec<_> = tree
        .nodes
        .iter()
        .map(|_| Reach {
            pi: vec![1.0; tree.seats * 169],
            mass: vec![0.0; tree.seats * 169],
            cards: None,
        })
        .collect();
    for seat in 0..tree.seats {
        update_reach(tree, profile, model, &mut reach, seat);
    }
    if model.options.fold_cards {
        super::fold_cards::refresh(tree, model, &mut reach);
    }
    reach
}

/// Rebuild one seat along the path, retaining the full evaluator's exact
/// multiplication order and rho sum order, including unsupported pi entries.
pub(crate) fn update_reach(
    tree: &Tree,
    profile: &Profile,
    model: &Model<'_>,
    reach: &mut [Reach],
    seat: usize,
) {
    let offset = seat * 169;
    for (z, node) in tree.nodes.iter().enumerate() {
        if let Some((parent, action)) = node.parent {
            let (before, after) = reach.split_at_mut(z);
            after[0].pi[offset..offset + 169]
                .copy_from_slice(&before[parent].pi[offset..offset + 169]);
            if tree.nodes[parent].actor == Some(seat) {
                for &d in &model.support[seat] {
                    after[0].pi[offset + d] *= profile.row(tree, parent, d)[action];
                }
            }
        } else {
            reach[z].pi[offset..offset + 169].fill(1.0);
        }
    }
    let classes: Vec<_> = (0..169)
        .filter(|&c| model.weights.iter().any(|w| w[c] > 0.0))
        .collect();
    // In DFS order, adjacent terminals often differ only in other seats'
    // actions. The unconditioned mass depends only on this seat's pi.
    // Keep a reference within each parallel chunk, not a per-node cache.
    let chunk = reach
        .len()
        .div_ceil(4 * rayon::current_num_threads())
        .clamp(8, 256);
    reach
        .par_chunks_mut(chunk)
        .zip(tree.nodes.par_chunks(chunk))
        .for_each(|(rows, nodes)| {
            let range = offset..offset + 169;
            let mut last: Option<&Reach> = None;
            for (row, node) in rows.iter_mut().zip(nodes) {
                if node.terminal.is_none() {
                    continue;
                }
                if let Some(prev) = last
                    && prev.pi[range.clone()] == row.pi[range.clone()]
                {
                    row.mass[range.clone()].copy_from_slice(&prev.mass[range.clone()]);
                } else {
                    row.update_mass(model, seat, &classes);
                    last = Some(row);
                }
            }
        });
}

/// Counterfactual profile values at every node for one seat, using the same
/// terminal contractions and backward pass as the trunk solver. Supplied L1
/// values replace the checkdown baseline; they exclude the hero's own reach
/// and include every opponent's reach, just like the L0 terminal values.
pub fn profile_values(
    tree: &Tree,
    profile: &Profile,
    model: &Model<'_>,
    reach: &[Reach],
    hero: usize,
    l1_values: &[(usize, [f64; 169])],
) -> Result<Vec<[f64; 169]>> {
    let mut values = terminal_values(tree, profile, model, reach, hero, l1_values)?;
    super::solve::backward_values(tree, profile, &model.support[hero], hero, &mut values);
    Ok(values)
}

/// Like [`profile_values`], but the hero plays a best response at each of its own
/// decisions below every node (opponents keep the profile). A class the profile never
/// brings to a node still gets the value of its best continuation there.
pub fn best_response_values(
    tree: &Tree,
    profile: &Profile,
    model: &Model<'_>,
    reach: &[Reach],
    hero: usize,
    l1_values: &[(usize, [f64; 169])],
) -> Result<Vec<[f64; 169]>> {
    let mut values = terminal_values(tree, profile, model, reach, hero, l1_values)?;
    // Children follow their parent in the arena, so a reverse sweep finishes them first.
    for z in (0..tree.nodes.len()).rev() {
        let node = &tree.nodes[z];
        if node.terminal.is_some() {
            continue;
        }
        for &c in &model.support[hero] {
            values[z][c] = if node.actor == Some(hero) {
                node.children
                    .iter()
                    .map(|&child| values[child][c])
                    .fold(f64::NEG_INFINITY, f64::max)
            } else {
                node.children.iter().map(|&child| values[child][c]).sum()
            };
        }
    }
    Ok(values)
}

/// The hero's terminal values of [`profile_values`] (L1 values and the leaf3 transfer applied).
fn terminal_values(
    tree: &Tree,
    profile: &Profile,
    model: &Model<'_>,
    reach: &[Reach],
    hero: usize,
    l1_values: &[(usize, [f64; 169])],
) -> Result<Vec<[f64; 169]>> {
    profile.validate(tree)?;
    ensure!(hero < tree.seats, "seat outside tree");
    ensure!(
        tree.game_fingerprint == model.game().game_fingerprint(),
        "model/tree mismatch"
    );
    ensure!(
        reach.len() == tree.nodes.len(),
        "reach/tree length mismatch"
    );
    let mut leaves = super::leaves::leaf_values(
        tree,
        model,
        reach,
        &[hero],
        super::leaves::K4Plan::model(model),
    )?;
    for &(z, values) in l1_values {
        ensure!(
            tree.nodes
                .get(z)
                .and_then(|n| n.terminal.as_ref())
                .is_some_and(|t| t.joint().is_some() && t.active.contains(&hero)),
            "node {z} is not an L1 leaf for seat {hero}"
        );
        leaves.values[hero][z] = values;
    }
    if let Some(solve) = tree.solve_values() {
        solve.apply(tree, model, reach, hero, [&mut leaves.values[hero]]);
    }
    Ok(std::mem::take(&mut *leaves.values[hero]))
}

pub fn evaluate(tree: &Tree, profile: &Profile, model: &Model<'_>) -> Result<Evaluation> {
    ensure!(
        tree.l1_leaf_count() == 0,
        "L1 leaves require the L1 evaluator"
    );
    profile.validate(tree)?;
    ensure!(
        tree.game_fingerprint == model.game.game_fingerprint(),
        "model/tree mismatch"
    );
    let start = Instant::now();
    let reach = reaches(tree, profile, model);
    let reach_seconds = start.elapsed().as_secs_f64();
    let n = tree.nodes.len();
    ensure!(
        tree.nodes.iter().all(|node| node.children.len() <= 254),
        "L0 nodes may have at most 254 actions"
    );
    let leaves = super::leaves::leaf_values(
        tree,
        model,
        &reach,
        &(0..tree.seats).collect::<Vec<_>>(),
        super::leaves::K4Plan::model(model),
    )?;
    let t2_seconds = leaves.t2;
    let t3_seconds = leaves.t3;
    let k4_seconds = leaves.k4;
    let leaves = leaves.values;
    let start = Instant::now();
    let mut seats = Vec::new();
    let mut best_response_actions = Vec::new();
    for (p, mut values) in leaves.into_iter().enumerate() {
        if let Some(solve) = tree.solve_values() {
            solve.apply(tree, model, &reach, p, [&mut values]);
        }
        let mut actions = vec![u8::MAX; n * 169];
        for (z, node) in tree.nodes.iter().enumerate() {
            if node.actor == Some(p) {
                actions[z * 169..(z + 1) * 169].fill(0);
            }
        }
        let mut best = values.clone();
        let mut locals = Vec::new();
        let mut defaulted_mass = 0.0;
        let mut reach_by_active_count = vec![0.0; tree.seats + 1];
        let mut value_by_active_count = vec![0.0; tree.seats + 1];
        let mut folded_value_by_active_count = vec![0.0; tree.seats + 1];
        let mut local_total = 0.0;
        for z in (0..n).rev() {
            let node = &tree.nodes[z];
            for &c in &model.support[p] {
                let weight =
                    Classes::get().n(c) as f64 * model.weights[p][c] / model.normalizers[p];
                let prob = weight * reach[z].pi(p, c) * reach[z].others(tree.seats, p, c);
                if let Some(t) = &node.terminal {
                    reach_by_active_count[t.active.len()] += prob;
                    let value = weight * reach[z].pi(p, c) * values[z][c];
                    value_by_active_count[t.active.len()] += value;
                    if !t.active.contains(&p) {
                        folded_value_by_active_count[t.active.len()] += value;
                    }
                    continue;
                }
                if node.actor == Some(p) {
                    if profile.is_defaulted(z, c) {
                        defaulted_mass += prob;
                    }
                    let row = profile.row(tree, z, c);
                    let mut maximum = f64::NEG_INFINITY;
                    let mut best_action = 0;
                    let mut mixed = 0.0;
                    let mut value = 0.0;
                    for (a, &child) in node.children.iter().enumerate() {
                        value += row[a] * values[child][c];
                        mixed += row[a] * best[child][c];
                        if best[child][c] > maximum {
                            maximum = best[child][c];
                            best_action = a;
                        }
                    }
                    values[z][c] = value;
                    best[z][c] = maximum;
                    actions[z * 169 + c] = best_action as u8;
                    let local = weight * reach[z].pi(p, c) * (maximum - mixed);
                    local_total += local;
                    if local > 0.0 {
                        locals.push((local, z, c, best_action));
                    }
                } else {
                    values[z][c] = node.children.iter().map(|&child| values[child][c]).sum();
                    best[z][c] = node.children.iter().map(|&child| best[child][c]).sum();
                }
            }
        }
        let aggregate = |v: &[f64; 169]| {
            model.support[p]
                .iter()
                .map(|&c| Classes::get().n(c) as f64 * model.weights[p][c] * v[c])
                .sum::<f64>()
                / model.normalizers[p]
        };
        let value = aggregate(&values[0]);
        ensure!(
            (value_by_active_count.iter().sum::<f64>() - value).abs() <= 1e-9 * (1.0 + value.abs()),
            "terminal values do not sum to value for seat {p}"
        );
        let best_response = aggregate(&best[0]);
        let gain = best_response - value;
        let residual = local_total - gain;
        ensure!(
            gain >= -1e-9 * (1.0 + value.abs()),
            "BR below profile value for seat {p}"
        );
        ensure!(
            residual.abs() <= 1e-9 * (1.0 + gain.abs()),
            "local gains do not telescope for seat {p}: {residual}"
        );
        let reach_sum: f64 = reach_by_active_count.iter().sum();
        // The fold_cards factors do not keep the reach normalized: about
        // 1e-3 off with full ranges, percents with narrow ranges.
        ensure!(
            (reach_sum - 1.0).abs() <= if model.options.fold_cards { 0.1 } else { 1e-9 },
            "terminal reach does not sum to one for seat {p}: {reach_sum}"
        );
        locals.sort_by(|a, b| {
            b.0.total_cmp(&a.0)
                .then_with(|| a.1.cmp(&b.1))
                .then_with(|| a.2.cmp(&b.2))
        });
        let top_infosets = locals
            .into_iter()
            .take(model.options.top_infosets)
            .map(|(local_gain, z, c, a)| LocalGain {
                path: tree.path(z),
                class: Classes::get().name(c),
                local_gain,
                profile_row: profile.row(tree, z, c).to_vec(),
                best_action: tree.nodes[z].labels[a].clone(),
            })
            .collect();
        seats.push(SeatEvaluation {
            seat: p,
            name: format!("seat {p}"),
            value,
            best_response,
            gain: gain.max(0.0),
            defaulted_mass,
            reach_by_active_count,
            value_by_active_count,
            folded_value_by_active_count,
            telescoping_residual: residual,
            top_infosets,
        });
        best_response_actions.push(actions);
    }
    Ok(Evaluation {
        nash_conv: seats.iter().map(|s| s.gain).sum(),
        seats,
        best_response_actions,
        warnings: model.warnings.clone(),
        timings: PhaseTimings {
            reaches: reach_seconds,
            t2: t2_seconds,
            t3: t3_seconds,
            k4: k4_seconds,
            backward: start.elapsed().as_secs_f64(),
        },
    })
}
