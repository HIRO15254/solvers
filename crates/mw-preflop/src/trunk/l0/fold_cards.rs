//! An approximate account of the cards that folded seats hold.
//!
//! The trunk model deals every other seat independently given only the hero's cards, so a
//! fold tells nothing about the cards left for the seats behind. With
//! `EvaluationOptions::fold_cards` the model keeps its prior and its per-seat masses and
//! multiplies them by the factors computed here.
//!
//! One walk per hero class follows the tree and keeps, for each card, the chance that it is
//! still in the deck. At a fold the folding seat's combos are weighted by that chance, and
//! the cards the seat is expected to hold, given the line it took, leave the deck. This
//! gives, at every fold:
//!
//! - the folded seats' reach for an active hero's class;
//! - the same without a hero, which turns into the factor of an active seat's range: a
//!   class's reach of the folds over the reach without a hero (the hero's and the other
//!   active seats' cards are combined to first order, not jointly);
//! - with chip payoffs, for the folding seat as the hero, the reach of all other seats at
//!   this node. Below its fold the hero's payoff is constant, so one factor per fold serves
//!   every terminal below.
//!
//! With tournament prizes a folded seat's payoff still depends on the play below its fold.
//! There the walk goes on below every fold a second time, with the folding seat as the
//! hero: its own fold takes no card, and each later fold gives the reach of the other
//! folded seats. At a terminal the folded seat then takes the factors of a seat left in the
//! hand: the other folded seats' reach next to its class, the ranges of the seats left
//! weighted by their fit to those folds, and the share of their deals that share no card.
//! Two seats left are two opponents of the folded seat, so prizes take these factors with
//! `disjoint_hands` only. The showdown of the seats left is not dealt next to the folded
//! seat's cards (`leaves::dealt_folded_values`).
//!
//! No factor depends on the hero's own strategy.
//!
//! With whole ranges every hand of a seat fits the other seats' ranges equally, and each
//! chance is the line's count over the range's in the same deck. With a partial range it is
//! not so, and the reach of the lines is a ratio of two counts of deals: the lines' over the
//! ranges'. The walk then keeps a second deck, left by the ranges alone of the seats before,
//! and counts each seat's range in it. An active seat's class is weighted by how well it
//! fits the folded seats' ranges too, and its range is counted again with those weights.
//!
//! With `EvaluationOptions::disjoint_hands` the reach of the opponents left at a terminal
//! also counts only their deals that share no card (`super::joint`).
//!
//! With `EvaluationOptions::board_cards` the walk without a hero also keeps, per rank, the
//! chance that a card of it is still in the deck of the lines. The ranks that the folded
//! seats are expected to hold come on the board less often than the others, and the
//! outcome counts of a showdown of two seats move by that much, to first order
//! (`BoardRankTable::tilt`).
use rayon::prelude::*;

use super::{Model, Reach, Terminal, Tree};
use crate::trunk::classes::Classes;
use nlh::class_of_combo as class;

mod whole;

const COMBOS: usize = 1326;
/// The walk without a hero.
const NONE: usize = 169;

/// The factors of one terminal, each over the model's own value.
pub(crate) struct FoldCards {
    /// Ordered uses absolute opponent and fold masses, not ratios to independent deals.
    pub(crate) ordered: Option<std::sync::Arc<super::ordered::Ordered>>,
    /// The folded seats' reach for an active hero's class.
    pub(crate) folded: [f64; 169],
    /// An active seat's class weight.
    pub(crate) range: [f64; 169],
    /// Per active seat and class: the other active seats' counts of their ranges next to
    /// the class over those counts with the weights of `range`. Empty where every range is
    /// whole.
    pub(crate) fit: Vec<[f64; 169]>,
    /// The reach of every other seat, per seat and class.
    pub(crate) others: Vec<[f64; 169]>,
    /// Per rank, how much more likely than the others a card of it is to come on the board,
    /// with the cards that the folded seats are expected to hold; zero without
    /// `board_cards`.
    pub(crate) board: [f64; 13],
}

/// Per card, the chance that it is still in the deck.
#[derive(Clone)]
struct Decks {
    /// After the lines that the seats before took.
    lines: [f64; 52],
    /// After their ranges alone; kept with partial ranges only.
    ranges: [f64; 52],
}

struct Walk<'a> {
    tree: &'a Tree,
    reach: &'a [Reach],
    weights: &'a [[f64; 169]],
    classes: &'a [u8; COMBOS],
    /// For partial ranges only: (high card, low card, class) in combo order.
    support: &'a [Vec<[u8; 3]>],
    /// The seats in acting order.
    order: &'a [usize],
    /// The child of a fold to its index in `out`.
    edge: &'a [usize],
    hero: usize,
    /// Whether some range is partial.
    partial: bool,
    /// Combos of each class left by the hero's cards, as the model counts them.
    counts: [f64; 169],
    /// Each seat's range in those counts.
    totals: Vec<f64>,
    /// Per fold: the reach of the folds so far, that reach over the model's, the reach of
    /// the other seats for the folding seat over the model's, and the count of the folded
    /// seats' ranges.
    out: Vec<[f64; 4]>,
    /// Per fold and rank, the chance that a card of the rank is still in the deck of the
    /// lines; the walk without a hero only.
    ranks: Vec<[f64; 13]>,
    /// Whether the payoffs are tournament prizes.
    prizes: bool,
    /// With tournament prizes, per fold and seat: the index in `sub` of a seat that has
    /// folded by then.
    slots: &'a [usize],
    /// With tournament prizes, per slot: the reach of the folds other than the seat's own,
    /// that reach over the model's, and the count of those seats' ranges.
    sub: Vec<[f64; 3]>,
}

impl Walk<'_> {
    fn line(&self, node: usize, seat: usize) -> [f64; 169] {
        std::array::from_fn(|d| self.weights[seat][d] * self.reach[node].pi(seat, d))
    }

    /// The chance that `seat` took `line` with the cards left, that chance over the
    /// model's, and the seat's count of its range. The cards the seat is expected to hold
    /// leave the decks.
    fn step(&self, decks: &mut Decks, seat: usize, line: &[f64; 169]) -> [f64; 3] {
        let model: f64 = self.counts.iter().zip(line).map(|(k, x)| k * x).sum();
        let (mut taken, mut total) = (0.0, 0.0);
        let mut used = [0.0; 52];
        if self.partial {
            // The range's count does not depend on the line: it is kept where the line
            // cannot be taken, for the walks of the classes that can take it.
            let mut held = [0.0; 52];
            let range = &self.weights[seat];
            for &combo in &self.support[seat] {
                let [a, b, d] = combo.map(usize::from);
                let y = decks.ranges[a] * decks.ranges[b] * range[d];
                total += y;
                held[a] += y;
                held[b] += y;
                let x = decks.lines[a] * decks.lines[b] * line[d];
                taken += x;
                used[a] += x;
                used[b] += x;
            }
            if total == 0.0 {
                return [0.0; 3];
            }
            for (card, held) in decks.ranges.iter_mut().zip(held) {
                *card = (*card - held / total).max(0.0);
            }
        } else {
            if model == 0.0 {
                return [0.0; 3];
            }
            // With unit range weights, walk nlh::combo_index in order. This
            // is the first row to touch `hi`, so its sum starts at zero.
            let deck = &decks.lines;
            let mut cursor = 0;
            for hi in 1..deck.len() {
                let mut row = 0.0;
                let high = deck[hi];
                let classes = &self.classes[cursor..cursor + hi];
                for lo in 0..hi {
                    let free = high * deck[lo];
                    total += free;
                    let x = free * line[usize::from(classes[lo])];
                    taken += x;
                    row += x;
                    used[lo] += x;
                }
                used[hi] = row;
                cursor += hi;
            }
        }
        if model == 0.0 || taken == 0.0 {
            return [0.0, 0.0, total];
        }
        for (card, used) in decks.lines.iter_mut().zip(used) {
            *card = (*card - used / taken).max(0.0);
        }
        let chance = taken / total;
        [chance, chance / (model / self.totals[seat]), total]
    }

    fn visit(&mut self, node: usize, decks: &Decks, state: [f64; 3], folded: u32, acted: u32) {
        let tree = self.tree;
        let Some(actor) = tree.nodes[node].actor else {
            return;
        };
        for (label, &child) in tree.nodes[node]
            .labels
            .iter()
            .zip(&tree.nodes[node].children)
        {
            if label != "fold" {
                self.visit(child, decks, state, folded, acted | 1 << actor);
                continue;
            }
            let mut others = 0.0;
            if self.prizes {
                self.sub[self.slots[self.edge[child] * tree.seats + actor]] = state;
                self.below(child, decks, state, actor);
            } else if self.hero != NONE && self.weights[actor][self.hero] > 0.0 && state[1] > 0.0 {
                // Seats that have not acted take every hand of their range: with whole
                // ranges that is certain, with partial ones the cards left by the lines
                // before may fit their ranges better or worse than the ranges before do.
                others = state[1];
                let mut left = decks.clone();
                let skipped = if self.partial {
                    folded
                } else {
                    folded | !acted
                };
                for &seat in self.order {
                    if seat == actor || skipped >> seat & 1 == 1 {
                        continue;
                    }
                    others *= self.step(&mut left, seat, &self.line(child, seat))[1];
                    if others == 0.0 {
                        break;
                    }
                }
            }
            let mut left = decks.clone();
            let step = self.step(&mut left, actor, &self.line(child, actor));
            let next = [state[0] * step[0], state[1] * step[1], state[2] * step[2]];
            self.out[self.edge[child]] = [next[0], next[1], others, next[2]];
            if let Some(ranks) = self.ranks.get_mut(self.edge[child]) {
                *ranks = std::array::from_fn(|rank| left.lines[4 * rank]);
            }
            // The ranges' counts below are read for the classes that cannot take the lines.
            if next[0] > 0.0 || (self.partial && next[2] > 0.0) {
                self.visit(child, &left, next, folded | 1 << actor, acted | 1 << actor);
            }
        }
    }

    /// `visit` below the fold of `hero`, a seat that the walk's class stands next to: the
    /// seat's own fold has taken no card.
    fn below(&mut self, node: usize, decks: &Decks, state: [f64; 3], hero: usize) {
        let tree = self.tree;
        let Some(actor) = tree.nodes[node].actor else {
            return;
        };
        for (label, &child) in tree.nodes[node]
            .labels
            .iter()
            .zip(&tree.nodes[node].children)
        {
            if label != "fold" {
                self.below(child, decks, state, hero);
                continue;
            }
            let mut left = decks.clone();
            let step = self.step(&mut left, actor, &self.line(child, actor));
            let next = [state[0] * step[0], state[1] * step[1], state[2] * step[2]];
            self.sub[self.slots[self.edge[child] * tree.seats + hero]] = next;
            if next[0] > 0.0 || (self.partial && next[2] > 0.0) {
                self.below(child, &left, next, hero);
            }
        }
    }
}

/// Per seat of `heroes` and class: the counts of the ranges of the seats left other than
/// it, next to the class, over those counts with each of their classes weighted by `fit`.
/// With `disjoint_hands` the counts are of the deals where they share no card.
fn fits(
    model: &Model<'_>,
    heroes: &[usize],
    active: &[usize],
    fit: &[f64; 169],
) -> Vec<[f64; 169]> {
    let catalog = Classes::get();
    let mut fits = vec![[1.0; 169]; model.weights.len()];
    for &p in heroes {
        for &other in active.iter().filter(|&&other| other != p) {
            let weights = &model.weights[other];
            for &c in &model.support[p] {
                let (mut plain, mut fitted) = (0.0, 0.0);
                for &d in &model.support[other] {
                    let count = f64::from(catalog.k(c, d)) * weights[d];
                    plain += count;
                    fitted += count * fit[d];
                }
                fits[p][c] *= if fitted > 0.0 { plain / fitted } else { 0.0 };
            }
        }
    }
    let opponents = |p: usize| active.iter().copied().filter(move |&j| j != p);
    if let Some(roots) = &model.joint
        && heroes.iter().any(|&p| opponents(p).count() >= 2)
    {
        let ranges: Vec<[f64; 169]> = active
            .iter()
            .map(|&j| std::array::from_fn(|d| model.weights[j][d] * fit[d]))
            .collect();
        let ranges = super::joint::Ranges::new(&ranges);
        for &p in heroes {
            let others: Vec<usize> = opponents(p).collect();
            if others.len() < 2 {
                continue;
            }
            // A hero out of the hand leaves no range out.
            let slot = active.iter().position(|&j| j == p).unwrap_or(usize::MAX);
            for &c in &model.support[p] {
                let fitted = ranges.share(slot, c);
                fits[p][c] *= if fitted > 0.0 {
                    roots.share(c, &others) / fitted
                } else {
                    0.0
                };
            }
        }
    }
    fits
}

/// With tournament prizes: the reach of every other seat for the classes of `p`, a seat that
/// has folded before terminal `t`. `states` gives, per walk, what `Walk::below` kept at the
/// terminal's latest fold.
fn folded_seat(
    model: &Model<'_>,
    reach: &Reach,
    t: &Terminal,
    p: usize,
    partial: bool,
    states: impl Fn(usize) -> [f64; 3],
) -> [f64; 169] {
    let all = states(NONE);
    let mut others = [1.0; 169];
    let mut range = [1.0; 169];
    let mut fit = [1.0; 169];
    for c in 0..169 {
        let state = states(c);
        others[c] = state[1];
        if all[0] > 0.0 {
            range[c] = state[0] / all[0];
            if partial {
                fit[c] = state[2] / all[2];
                range[c] *= fit[c];
            }
        }
    }
    if partial && all[0] > 0.0 {
        for (factor, fit) in others
            .iter_mut()
            .zip(&fits(model, &[p], &t.active, &fit)[p])
        {
            *factor *= fit;
        }
    }
    for &other in &t.active {
        apply_fit(model, reach, p, other, &range, &mut others);
    }
    if t.active.len() >= 2 {
        let roots = model
            .joint
            .as_ref()
            .expect("prizes take fold_cards with disjoint_hands only");
        let ranges: Vec<[f64; 169]> = t
            .active
            .iter()
            .map(|&j| std::array::from_fn(|d| model.weights[j][d] * reach.pi(j, d) * range[d]))
            .collect();
        let ranges = super::joint::Ranges::new(&ranges);
        for &c in &model.support[p] {
            let start = roots.share(c, &t.active);
            others[c] *= if start > 0.0 {
                ranges.share(usize::MAX, c) / start
            } else {
                0.0
            };
        }
    }
    others
}

fn apply_fit(
    model: &Model<'_>,
    reach: &Reach,
    hero: usize,
    other: usize,
    range: &[f64; 169],
    factors: &mut [f64; 169],
) {
    let classes = &model.support[hero];
    let weighted = reach.class_masses(model, other, classes, Some(range));
    for &c in classes {
        let mass = reach.mass(other, c);
        if mass > 0.0 {
            factors[c] *= weighted[c] / mass;
        }
    }
}

/// Recompute the factors of every terminal from the reaches' `pi` and `mass`.
pub(crate) fn refresh(tree: &Tree, model: &Model<'_>, reach: &mut [Reach]) {
    refresh_in_pool(tree, model, reach, rayon::current_num_threads());
}

type FoldRows = (Vec<[f64; 4]>, Vec<[f64; 13]>, Vec<[f64; 3]>);

pub(super) fn refresh_in_pool(tree: &Tree, model: &Model<'_>, reach: &mut [Reach], workers: usize) {
    let ordered = model
        .options
        .ordered
        .then(|| super::ordered::contexts(tree, reach));
    let catalog = Classes::get();
    let seats = tree.seats;
    let classes: [u8; COMBOS] = std::array::from_fn(|v| class(v) as u8);
    let first = tree.nodes[0].actor.unwrap_or(0);
    let order: Vec<usize> = (0..seats).map(|i| (first + i) % seats).collect();
    // Per node: the latest fold on its path, and each seat's own fold.
    let prizes = !model.game().is_chip_ev();
    let mut edge = vec![usize::MAX; tree.nodes.len()];
    let mut latest = vec![usize::MAX; tree.nodes.len()];
    let mut own = vec![usize::MAX; tree.nodes.len() * seats];
    let mut edges = 0;
    let mut slots = Vec::new();
    let mut kept = 0;
    for (z, node) in tree.nodes.iter().enumerate() {
        let Some((parent, action)) = node.parent else {
            continue;
        };
        latest[z] = latest[parent];
        own.copy_within(parent * seats..(parent + 1) * seats, z * seats);
        if tree.nodes[parent].labels[action] == "fold" {
            edge[z] = edges;
            latest[z] = edges;
            own[z * seats + tree.nodes[parent].actor.unwrap()] = edges;
            edges += 1;
            if prizes {
                slots.extend(own[z * seats..(z + 1) * seats].iter().map(|&fold| {
                    if fold == usize::MAX {
                        return usize::MAX;
                    }
                    kept += 1;
                    kept - 1
                }));
            }
        }
    }
    let partial = model.weights.iter().flatten().any(|&weight| weight != 1.0);
    // Skip exactly the zero weights once, before the per-class walks.
    let support = if partial {
        model
            .weights
            .iter()
            .map(|weights| {
                let n = weights
                    .iter()
                    .enumerate()
                    .filter(|&(_, &w)| w != 0.0)
                    .map(|(d, _)| catalog.n(d))
                    .sum();
                let mut hand = Vec::with_capacity(n);
                for (v, &d) in classes.iter().enumerate() {
                    if weights[usize::from(d)] != 0.0 {
                        let [a, b] = catalog.cards(v);
                        hand.push([a.index() as u8, b.index() as u8, d]);
                    }
                }
                hand
            })
            .collect::<Vec<_>>()
    } else {
        Vec::new()
    };
    let shared: &[Reach] = reach;
    let scalar = |hero: usize| {
        let mut deck = [1.0; 52];
        let counts = if hero == NONE {
            std::array::from_fn(|d| catalog.n(d) as f64)
        } else {
            for card in catalog.cards(catalog.representative(hero)) {
                deck[card.index()] = 0.0;
            }
            std::array::from_fn(|d| f64::from(catalog.k(hero, d)))
        };
        let mut walk = Walk {
            tree,
            reach: shared,
            weights: &model.weights,
            classes: &classes,
            support: &support,
            order: &order,
            edge: &edge,
            hero,
            partial,
            counts,
            totals: model
                .weights
                .iter()
                .map(|w| counts.iter().zip(w).map(|(k, w)| k * w).sum())
                .collect(),
            out: vec![[0.0; 4]; edges],
            ranks: if hero == NONE {
                vec![[1.0; 13]; edges]
            } else {
                Vec::new()
            },
            prizes,
            slots: &slots,
            sub: vec![[0.0; 3]; kept],
        };
        let decks = Decks {
            lines: deck,
            ranges: deck,
        };
        walk.visit(0, &decks, [1.0; 3], 0, 0);
        (walk.out, walk.ranks, walk.sub)
    };
    // Keep at least one independent job per worker. The final class and
    // the unconditional walk (which also collects board ranks) stay scalar.
    let mut walks: Vec<FoldRows> = if !partial && !prizes && workers <= 168 / 4 {
        let batch = whole::Batch {
            tree,
            reach: shared,
            classes: &classes,
            order: &order,
            edge: &edge,
            edges,
        };
        let mut rows = vec![(Vec::new(), Vec::new(), Vec::new()); NONE + 1];
        let (groups, tail) = rows.split_at_mut(168);
        rayon::join(
            || {
                if workers <= 168 / 8 {
                    batch.run::<8>(groups)
                } else {
                    batch.run::<4>(groups)
                }
            },
            || {
                tail.par_iter_mut()
                    .enumerate()
                    .for_each(|(i, row)| *row = scalar(168 + i))
            },
        );
        rows
    } else {
        (0..=NONE).into_par_iter().map(scalar).collect()
    };
    let ranks = std::mem::take(&mut walks[NONE].1);
    let (walks, subs): (Vec<_>, Vec<_>) = walks.into_iter().map(|walk| (walk.0, walk.2)).unzip();
    reach
        .par_iter_mut()
        .zip(&tree.nodes)
        .enumerate()
        .for_each(|(z, (reach, node))| {
            let Some(t) = &node.terminal else {
                return;
            };
            if let Some(ref contexts) = ordered
                && let Some(context) = &contexts[z]
            {
                reach.cards = Some(super::ordered::factors(model, reach, t, context));
                return;
            }
            let state = latest[z];
            let mut factors = FoldCards {
                ordered: None,
                folded: [1.0; 169],
                range: [1.0; 169],
                fit: Vec::new(),
                others: vec![[1.0; 169]; seats],
                board: [0.0; 13],
            };
            if state != usize::MAX {
                let all = walks[NONE][state];
                if model.options.board_cards {
                    let mean = ranks[state].iter().sum::<f64>() / 13.0;
                    factors.board = ranks[state].map(|chance| chance / mean - 1.0);
                }
                // How well a class fits the folded seats' ranges: their count next to it
                // over their count without it.
                let mut fit = [1.0; 169];
                for (c, walk) in walks[..NONE].iter().enumerate() {
                    let walk = walk[state];
                    factors.folded[c] = walk[1];
                    if all[0] > 0.0 {
                        factors.range[c] = walk[0] / all[0];
                        if partial {
                            fit[c] = walk[3] / all[3];
                            factors.range[c] *= fit[c];
                        }
                    }
                }
                if partial && all[0] > 0.0 {
                    factors.fit = fits(model, &t.active, &t.active, &fit);
                }
            }
            let share_fit = !partial && t.active.len() >= 3;
            for p in 0..seats {
                if !t.active.contains(&p) {
                    // A seat out of the hand without a fold keeps the model's reach.
                    let fold = own[z * seats + p];
                    if fold != usize::MAX && prizes {
                        let slot = slots[state * seats + p];
                        factors.others[p] =
                            folded_seat(model, reach, t, p, partial, |walk| subs[walk][slot]);
                    } else if fold != usize::MAX {
                        for (factor, walk) in factors.others[p].iter_mut().zip(&walks) {
                            *factor = walk[fold][2];
                        }
                    }
                    continue;
                }
                factors.others[p] = factors.folded;
                if let Some(fit) = factors.fit.get(p) {
                    for (factor, fit) in factors.others[p].iter_mut().zip(fit) {
                        *factor *= fit;
                    }
                }
                if share_fit {
                    continue;
                }
                for &other in t.active.iter().filter(|&&other| other != p) {
                    apply_fit(
                        model,
                        reach,
                        p,
                        other,
                        &factors.range,
                        &mut factors.others[p],
                    );
                }
            }
            if share_fit {
                // Every hero requests all 169 classes. Apply each opponent's
                // ratio once to all other seats, in the original active order.
                for &other in &t.active {
                    let mut ratio = reach.class_masses(
                        model,
                        other,
                        &model.support[other],
                        Some(&factors.range),
                    );
                    for (c, v) in ratio.iter_mut().enumerate() {
                        let mass = reach.mass(other, c);
                        *v = if mass > 0.0 { *v / mass } else { 1.0 };
                    }
                    for &p in &t.active {
                        if p != other {
                            for (v, factor) in factors.others[p].iter_mut().zip(&ratio) {
                                *v *= factor;
                            }
                        }
                    }
                }
            }
            if let Some(roots) = &model.joint
                && t.active.len() >= 3
            {
                // The opponents left share no card (`joint`): per pair, the share of such
                // deals of their ranges here over that of their starting ranges. The range
                // weights are those of the masses above, so two opponents are exact.
                let mut ranges: Vec<[f64; 169]> = t
                    .active
                    .iter()
                    .map(|&j| {
                        std::array::from_fn(|d| {
                            model.weights[j][d] * reach.pi(j, d) * factors.range[d]
                        })
                    })
                    .collect();
                let sparse = if partial {
                    Some(super::joint::Ranges::new(&ranges))
                } else {
                    super::joint::all_shares(&mut ranges);
                    None
                };
                for (slot, &p) in t.active.iter().enumerate() {
                    let others: Vec<usize> = t.active.iter().copied().filter(|&j| j != p).collect();
                    for &c in &model.support[p] {
                        let start = roots.share(c, &others);
                        factors.others[p][c] *= if start > 0.0 {
                            let share = match &sparse {
                                Some(r) => r.share(slot, c),
                                None => ranges[slot][c],
                            };
                            share / start
                        } else {
                            0.0
                        };
                    }
                }
            }
            reach.cards = Some(Box::new(factors));
        });
}
