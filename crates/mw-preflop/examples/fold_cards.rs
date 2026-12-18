//! Check a card-availability correction of the trunk model's reach against physical deals.
//!
//! The trunk model deals every other seat independently, given only the hero's cards. The
//! correction walks the other seats in order and keeps, for each card, the chance that it is
//! still in the deck: the next seat's combos are weighted by that chance, and the cards the
//! seat is expected to hold, given the line it took, are taken away.
use anyhow::{Context, Result, bail, ensure};
use mw_preflop::trunk::{
    classes::Classes,
    l0::{self, EvaluationOptions, Model, Profile, Reach, Tree},
    tables::{HuShowdownTable, ThreeWayTable},
};
use nlh::class_of_combo as class;
use rand::{Rng, SeedableRng};
use rand_chacha::ChaCha8Rng;
use rayon::prelude::*;
use serde_json::json;
use std::path::PathBuf;

const KINDS: [&str; 5] = [
    "uncontested",
    "two_player_flop",
    "two_player_showdown",
    "multiway_all_in",
    "multiway_flop",
];
const LANES: u64 = 64;

struct End {
    node: usize,
    kind: usize,
    active: Vec<usize>,
    /// Payoffs that do not depend on the cards: folded seats, and the winner of an
    /// uncontested pot. Unknown for folded seats where four or more seats are left.
    fixed: Vec<Option<f64>>,
    /// Win/tie/lose payoffs of the two seats left, by slot in `active`.
    duel: Option<[[f64; 3]; 2]>,
    /// The seats in the order the correction walks them: folded seats first.
    order: Vec<usize>,
}

/// A first-in raise: the end where every later seat folds, and all ends below the raise.
struct Open {
    seat: usize,
    raise: usize,
    fold_end: usize,
    below: Vec<usize>,
}

/// Reach and two-player showdown value of every end, as each seat sees them.
struct Views {
    reach: Vec<Vec<f64>>,
    duel: Vec<Vec<f64>>,
}

struct Combos {
    cards: Vec<[usize; 2]>,
    class: Vec<usize>,
}

struct Step {
    taken: f64,
    total: f64,
    value: f64,
}

/// The chance that each combo is still free of the seats walked so far. Without `pairs` it
/// is the product of one chance per card; with `pairs` it is kept per combo, which is exact
/// for the first two seats after the hero.
struct Deck {
    pairs: bool,
    cards: [f64; 52],
    free: [f64; 1326],
}

impl Deck {
    fn new(pairs: bool, hero: usize, combos: &Combos) -> Self {
        let catalog = Classes::get();
        let mut cards = [1.0; 52];
        for card in catalog.cards(catalog.representative(hero)) {
            cards[card.index()] = 0.0;
        }
        Self {
            pairs,
            cards,
            free: std::array::from_fn(|v| cards[combos.cards[v][0]] * cards[combos.cards[v][1]]),
        }
    }
}

/// One seat of the walk: `total` weighs its range by the combos left, `taken` its line, and
/// `value` its line times `duel`. The cards it is expected to hold leave the deck.
fn step(
    deck: &mut Deck,
    combos: &Combos,
    range: &[f64; 169],
    line: &[f64; 169],
    duel: Option<&[f64; 169]>,
) -> Step {
    let mut out = Step {
        taken: 0.0,
        total: 0.0,
        value: 0.0,
    };
    let mut used = [0.0; 52];
    let mut held = [0.0; 1326];
    for (v, (cards, &d)) in combos.cards.iter().zip(&combos.class).enumerate() {
        let free = deck.free[v];
        if free == 0.0 {
            continue;
        }
        out.total += free * range[d];
        let x = free * line[d];
        if x == 0.0 {
            continue;
        }
        held[v] = x;
        out.taken += x;
        used[cards[0]] += x;
        used[cards[1]] += x;
        if let Some(duel) = duel {
            out.value += x * duel[d];
        }
    }
    if out.taken > 0.0 {
        if !deck.pairs {
            for (a, u) in deck.cards.iter_mut().zip(used) {
                *a = (*a - u / out.taken).max(0.0);
            }
        }
        for (v, cards) in combos.cards.iter().enumerate() {
            if deck.pairs {
                // The seat holds one of the two cards: either card, less the combo of both.
                let blocked = (used[cards[0]] + used[cards[1]] - held[v]) / out.taken;
                deck.free[v] *= (1.0 - blocked).max(0.0);
            } else {
                deck.free[v] = deck.cards[cards[0]] * deck.cards[cards[1]];
            }
        }
    }
    out
}

fn duel_row(t2: &[[f64; 3]], c: usize, payoffs: &[f64; 3]) -> [f64; 169] {
    std::array::from_fn(|d| (0..3).map(|o| t2[c * 169 + d][o] * payoffs[o]).sum())
}

/// The reach and showdown value of every end in the trunk model `model`: the plain model, or
/// with `EvaluationOptions::fold_cards` the solver's own form of the correction.
fn model_views(
    seats: usize,
    ends: &[End],
    reach: &[Reach],
    model: &Model<'_>,
    t2: &[[f64; 3]],
) -> Views {
    let weights = model.weights();
    let catalog = Classes::get();
    let mut views = Views {
        reach: Vec::new(),
        duel: Vec::new(),
    };
    for p in 0..seats {
        let raw: Vec<f64> = (0..169)
            .map(|c| {
                catalog.n(c) as f64
                    * weights[p][c]
                    * (0..seats)
                        .filter(|&j| j != p)
                        .map(|j| {
                            (0..169)
                                .map(|d| f64::from(catalog.k(c, d)) * weights[j][d])
                                .sum::<f64>()
                        })
                        .product::<f64>()
            })
            .collect();
        let total: f64 = raw.iter().sum();
        let (r, v): (Vec<f64>, Vec<f64>) = ends
            .par_iter()
            .map(|end| {
                let at = &reach[end.node];
                let slot = end
                    .duel
                    .and_then(|_| end.active.iter().position(|&s| s == p));
                let mut sums = (0.0, 0.0);
                for (c, &weight) in weights[p].iter().enumerate() {
                    let own = catalog.n(c) as f64 * weight / total * at.pi(p, c);
                    if own == 0.0 {
                        continue;
                    }
                    sums.0 += own * at.others(seats, p, c);
                    if let Some(slot) = slot {
                        let other = end.active[1 - slot];
                        let row = duel_row(t2, c, &end.duel.unwrap()[slot]);
                        let showdown: f64 = (0..169)
                            .map(|d| {
                                f64::from(catalog.k(c, d)) * at.range(model, other, d) * row[d]
                            })
                            .sum();
                        sums.1 += own * showdown * at.folded(seats, &end.active, p, c);
                    }
                }
                sums
            })
            .unzip();
        views.reach.push(r);
        views.duel.push(v);
    }
    views
}

#[allow(clippy::too_many_arguments)]
fn corrected_views(
    seats: usize,
    ends: &[End],
    reach: &[Reach],
    weights: &[[f64; 169]],
    t2: &[[f64; 3]],
    combos: &Combos,
    base: &[usize],
    pairs: bool,
) -> Views {
    let catalog = Classes::get();
    let mut views = Views {
        reach: Vec::new(),
        duel: Vec::new(),
    };
    for p in 0..seats {
        let raw: Vec<f64> = (0..169)
            .into_par_iter()
            .map(|c| {
                let mut value = catalog.n(c) as f64 * weights[p][c];
                if value == 0.0 {
                    return 0.0;
                }
                let mut deck = Deck::new(pairs, c, combos);
                for &j in base.iter().filter(|&&j| j != p) {
                    value *= step(&mut deck, combos, &weights[j], &weights[j], None).taken;
                }
                value
            })
            .collect();
        let total: f64 = raw.iter().sum();
        let (r, v): (Vec<f64>, Vec<f64>) = ends
            .par_iter()
            .map(|end| {
                let at = &reach[end.node];
                let lines: Vec<[f64; 169]> = (0..seats)
                    .map(|j| std::array::from_fn(|d| weights[j][d] * at.pi(j, d)))
                    .collect();
                let slot = end
                    .duel
                    .and_then(|_| end.active.iter().position(|&s| s == p));
                let others: Vec<usize> = end.order.iter().copied().filter(|&j| j != p).collect();
                let mut sums = (0.0, 0.0);
                for (c, prior) in raw.iter().enumerate() {
                    let mut probability = prior / total * at.pi(p, c);
                    if probability == 0.0 {
                        continue;
                    }
                    let mut deck = Deck::new(pairs, c, combos);
                    for (i, &j) in others.iter().enumerate() {
                        let row = slot
                            .filter(|_| i + 1 == others.len())
                            .map(|slot| duel_row(t2, c, &end.duel.unwrap()[slot]));
                        let s = step(&mut deck, combos, &weights[j], &lines[j], row.as_ref());
                        if s.taken == 0.0 {
                            probability = 0.0;
                            break;
                        }
                        if row.is_some() {
                            sums.1 += probability * s.value / s.total;
                        }
                        probability *= s.taken / s.total;
                    }
                    sums.0 += probability;
                }
                sums
            })
            .unzip();
        views.reach.push(r);
        views.duel.push(v);
    }
    views
}

/// Sums over one lane of physical deals: every end's reach, each seat's two-player showdown
/// value at every end, and the deals' weight.
struct Lane {
    reach: Vec<f64>,
    duel: Vec<Vec<f64>>,
    weight: f64,
}

#[allow(clippy::too_many_arguments)]
fn real_lane(
    tree: &Tree,
    profile: &Profile,
    weights: &[[f64; 169]],
    ends: &[End],
    end_of: &[usize],
    t2: &[[f64; 3]],
    class_of: &[usize],
    deals: u64,
    seed: u64,
    lane: u64,
) -> Lane {
    let mut key = [0; 32];
    key[..8].copy_from_slice(&seed.to_le_bytes());
    key[8..16].copy_from_slice(&lane.to_le_bytes());
    let mut rng = ChaCha8Rng::from_seed(key);
    let mut out = Lane {
        reach: vec![0.0; ends.len()],
        duel: vec![vec![0.0; ends.len()]; tree.seats],
        weight: 0.0,
    };
    let mut deck: [usize; 52] = std::array::from_fn(|i| i);
    let mut classes = vec![0; tree.seats];
    let mut stack = Vec::new();
    for _ in 0..deals {
        for i in 0..2 * tree.seats {
            let j = rng.gen_range(i..52);
            deck.swap(i, j);
        }
        let mut weight = 1.0;
        for (seat, slot) in classes.iter_mut().enumerate() {
            *slot = class_of[deck[2 * seat] * 52 + deck[2 * seat + 1]];
            weight *= weights[seat][*slot];
        }
        if weight == 0.0 {
            continue;
        }
        out.weight += weight;
        stack.push((0, weight));
        while let Some((z, probability)) = stack.pop() {
            let node = &tree.nodes[z];
            if let Some(actor) = node.actor {
                let row = profile.row(tree, z, classes[actor]);
                for (&child, &share) in node.children.iter().zip(row) {
                    if share > 0.0 {
                        stack.push((child, probability * share));
                    }
                }
                continue;
            }
            let e = end_of[z];
            out.reach[e] += probability;
            if let Some(duel) = &ends[e].duel {
                for slot in 0..2 {
                    let hero = ends[e].active[slot];
                    let pair = classes[hero] * 169 + classes[ends[e].active[1 - slot]];
                    out.duel[hero][e] +=
                        probability * (0..3).map(|o| t2[pair][o] * duel[slot][o]).sum::<f64>();
                }
            }
        }
    }
    out
}

fn lane_views(lanes: &[&Lane], seats: usize) -> Views {
    let weight: f64 = lanes.iter().map(|lane| lane.weight).sum();
    let mean = |pick: &dyn Fn(&Lane) -> &Vec<f64>| -> Vec<f64> {
        (0..pick(lanes[0]).len())
            .map(|e| lanes.iter().map(|lane| pick(lane)[e]).sum::<f64>() / weight)
            .collect()
    };
    let reach = mean(&|lane| &lane.reach);
    Views {
        reach: vec![reach; seats],
        duel: (0..seats).map(|p| mean(&|lane| &lane.duel[p])).collect(),
    }
}

/// Per seat and kind: reach, the card-independent payoffs and the two-player showdown value.
/// Then every first-in raise's chance that all later seats fold, and the chance of a walk.
fn summary(ends: &[End], opens: &[Open], walk: Option<(usize, usize)>, views: &Views) -> Vec<f64> {
    let mut out = Vec::new();
    for p in 0..views.reach.len() {
        let mut rows = [[0.0; 3]; 5];
        for (e, end) in ends.iter().enumerate() {
            let reach = views.reach[p][e];
            rows[end.kind][0] += reach;
            if let Some(payoff) = end.fixed[p] {
                rows[end.kind][1] += reach * payoff;
            }
            rows[end.kind][2] += views.duel[p][e];
        }
        out.extend(rows.as_flattened());
    }
    for open in opens {
        let below: f64 = open.below.iter().map(|&e| views.reach[open.seat][e]).sum();
        out.push(if below > 0.0 {
            views.reach[open.seat][open.fold_end] / below
        } else {
            0.0
        });
    }
    if let Some((seat, e)) = walk {
        out.push(views.reach[seat][e]);
    }
    out
}

fn main() -> Result<()> {
    let mut config = None;
    let mut profile = None;
    let mut output = None;
    let mut tables_dir = PathBuf::from(".cache/p2-trunk");
    let mut deals: u64 = 16_777_216;
    let mut deal_seed = 0;
    let mut reverse = false;
    let mut correction = String::from("cards");
    let mut threads = None;
    let mut args = std::env::args().skip(1);
    while let Some(arg) = args.next() {
        if arg == "--help" {
            println!(
                "fold_cards --config TOML --profile JSON --output JSON [--tables-dir PATH] [--deals 16777216] [--deal-seed 0] [--order acting|reverse (the order in which the correction walks the seats; ignored by solver)] [--correction cards|pairs|solver (keep the chance of being free per card, or per combo, or use the trunk model's own fold_cards factors)] [--threads N]"
            );
            return Ok(());
        }
        let value = args
            .next()
            .with_context(|| format!("missing value for {arg}"))?;
        match arg.as_str() {
            "--config" => config = Some(PathBuf::from(value)),
            "--profile" => profile = Some(PathBuf::from(value)),
            "--output" => output = Some(PathBuf::from(value)),
            "--tables-dir" => tables_dir = value.into(),
            "--deals" => deals = value.parse()?,
            "--deal-seed" => deal_seed = value.parse()?,
            "--order" => {
                reverse = match value.as_str() {
                    "acting" => false,
                    "reverse" => true,
                    _ => bail!("--order must be acting or reverse"),
                }
            }
            "--correction" => {
                ensure!(
                    ["cards", "pairs", "solver"].contains(&value.as_str()),
                    "--correction must be cards, pairs or solver"
                );
                correction = value;
            }
            "--threads" => threads = Some(value.parse::<usize>()?),
            _ => bail!("unknown argument {arg}"),
        }
    }
    ensure!(threads != Some(0), "threads must be positive");
    ensure!(deals >= 2 * LANES, "--deals must be at least {}", 2 * LANES);
    if let Some(threads) = threads {
        rayon::ThreadPoolBuilder::new()
            .num_threads(threads)
            .build_global()?;
    }
    let config = config.context("--config is required")?;
    let profile = profile.context("--profile is required")?;
    let output = output.context("--output is required")?;
    let game = l0::game_from_config(&std::fs::read_to_string(&config)?, &config)?;
    ensure!(
        game.is_chip_ev(),
        "the check needs chip EV: a folded seat's payoff must not depend on the cards"
    );
    let tree = Tree::build_with(&game, l0::FlopValues::JOINT)?;
    let t2_table = HuShowdownTable::load_or_build(&tables_dir)?;
    let t3_table = ThreeWayTable::load_or_build(&tables_dir, 4096, 0)?;
    let tables = (&t2_table, &t3_table);
    let model = Model::new(&game, &tables, EvaluationOptions::default())?;
    let document: l0::ClassProfileDocument = serde_json::from_slice(&std::fs::read(profile)?)?;
    let profile = Profile::from_json(&tree, &document)?;
    let reach = l0::reaches(&tree, &profile, &model);
    let weights = model.weights();
    let seats = tree.seats;
    let catalog = Classes::get();

    let mut t2 = vec![[0.0; 3]; 169 * 169];
    for c in 0..169 {
        for d in 0..169 {
            let k = f64::from(catalog.k(c, d));
            if k > 0.0 {
                t2[c * 169 + d] = t2_table.t2(c, d)?.map(|x| x / k);
            }
        }
    }
    let combos = Combos {
        cards: (0..1326)
            .map(|v| catalog.cards(v).map(|card| card.index()))
            .collect(),
        class: (0..1326).map(class).collect(),
    };
    let mut class_of = vec![0; 52 * 52];
    for (cards, &c) in combos.cards.iter().zip(&combos.class) {
        class_of[cards[0] * 52 + cards[1]] = c;
        class_of[cards[1] * 52 + cards[0]] = c;
    }

    let first = tree.nodes[0].actor.context("the root is terminal")?;
    let mut base: Vec<usize> = (0..seats).map(|i| (first + i) % seats).collect();
    if reverse {
        base.reverse();
    }
    let mut folded = vec![0u32; tree.nodes.len()];
    for (z, node) in tree.nodes.iter().enumerate() {
        if let Some((parent, action)) = node.parent {
            folded[z] = folded[parent];
            if tree.nodes[parent].labels[action] == "fold" {
                folded[z] |= 1 << tree.nodes[parent].actor.unwrap();
            }
        }
    }
    let mut ends = Vec::new();
    let mut end_of = vec![usize::MAX; tree.nodes.len()];
    for (z, node) in tree.nodes.iter().enumerate() {
        let Some(t) = &node.terminal else { continue };
        ensure!(
            (0..seats).all(|s| t.active.contains(&s) == (folded[z] >> s & 1 == 0)),
            "fold labels disagree with the seats left at node {z}"
        );
        let kind = match (t.active.len(), t.provider.is_some()) {
            (1, _) => 0,
            (2, true) => 1,
            (2, false) => 2,
            (_, false) => 3,
            (_, true) => 4,
        };
        let mut fixed = vec![None; seats];
        for (p, slot) in fixed.iter_mut().enumerate() {
            if (t.active.len() == 1 || !t.active.contains(&p)) && !t.payoffs.is_empty() {
                ensure!(
                    t.payoffs.iter().all(|row| row[p] == t.payoffs[0][p]),
                    "the payoff of seat {p} at node {z} depends on the cards"
                );
                *slot = Some(t.payoffs[0][p]);
            }
        }
        let duel = (t.active.len() == 2).then(|| {
            [0, 1].map(|slot| {
                let payoffs = t.hero_payoffs(t.active[slot]);
                [payoffs[0], payoffs[1], payoffs[2]]
            })
        });
        let order = base
            .iter()
            .copied()
            .filter(|s| !t.active.contains(s))
            .chain(base.iter().copied().filter(|s| t.active.contains(s)))
            .collect();
        end_of[z] = ends.len();
        ends.push(End {
            node: z,
            kind,
            active: t.active.clone(),
            fixed,
            duel,
            order,
        });
    }
    let below = |ancestor: usize| -> Vec<usize> {
        (0..ends.len())
            .filter(|&e| {
                let mut z = ends[e].node;
                while z != ancestor {
                    match tree.nodes[z].parent {
                        Some((parent, _)) => z = parent,
                        None => return false,
                    }
                }
                true
            })
            .collect()
    };
    let fold_of = |z: usize| {
        let node = &tree.nodes[z];
        node.labels
            .iter()
            .position(|label| label == "fold")
            .map(|a| node.children[a])
    };
    let mut opens = Vec::new();
    let mut walk = None;
    let mut first_in = Some(0);
    while let Some(z) = first_in {
        let node = &tree.nodes[z];
        let Some(actor) = node.actor else {
            if ends[end_of[z]].active.len() == 1 {
                walk = Some((ends[end_of[z]].active[0], end_of[z]));
            }
            break;
        };
        let raises = node
            .labels
            .iter()
            .enumerate()
            .filter(|(_, label)| label.starts_with("raise"));
        for (raise, (a, _)) in raises.enumerate() {
            let mut end = Some(node.children[a]);
            while let Some(x) = end
                && tree.nodes[x].actor.is_some()
            {
                end = fold_of(x);
            }
            if let Some(x) = end
                && ends[end_of[x]].active == [actor]
            {
                opens.push(Open {
                    seat: actor,
                    raise,
                    fold_end: end_of[x],
                    below: below(node.children[a]),
                });
            }
        }
        first_in = fold_of(z);
    }

    let modelled = model_views(seats, &ends, &reach, &model, &t2);
    let corrected = if correction == "solver" {
        let options = EvaluationOptions {
            fold_cards: true,
            ..Default::default()
        };
        let model = Model::new(&game, &tables, options)?;
        let start = std::time::Instant::now();
        let reach = l0::reaches(&tree, &profile, &model);
        println!(
            "reaches with fold_cards: {:.3}s",
            start.elapsed().as_secs_f64()
        );
        model_views(seats, &ends, &reach, &model, &t2)
    } else {
        let pairs = correction == "pairs";
        corrected_views(seats, &ends, &reach, weights, &t2, &combos, &base, pairs)
    };
    let lanes: Vec<Lane> = (0..LANES)
        .into_par_iter()
        .map(|lane| {
            real_lane(
                &tree,
                &profile,
                weights,
                &ends,
                &end_of,
                &t2,
                &class_of,
                deals / LANES,
                deal_seed,
                lane,
            )
        })
        .collect();
    let real = lane_views(&lanes.iter().collect::<Vec<_>>(), seats);
    let spread = |values: Vec<Vec<f64>>| -> Vec<f64> {
        (0..values[0].len())
            .map(|i| {
                let mean = values.iter().map(|v| v[i]).sum::<f64>() / LANES as f64;
                let squares: f64 = values.iter().map(|v| (v[i] - mean).powi(2)).sum();
                (squares / (LANES * (LANES - 1)) as f64).sqrt()
            })
            .collect()
    };
    let per_lane: Vec<Views> = lanes
        .iter()
        .map(|lane| lane_views(&[lane], seats))
        .collect();
    let stats = [&modelled, &corrected, &real].map(|v| summary(&ends, &opens, walk, v));
    let stderr = spread(
        per_lane
            .iter()
            .map(|v| summary(&ends, &opens, walk, v))
            .collect(),
    );
    let reach_stderr = spread(per_lane.iter().map(|v| v.reach[0].clone()).collect());
    let entry = |i: usize| {
        json!({
            "model": stats[0][i],
            "corrected": stats[1][i],
            "real": stats[2][i],
            "stderr": stderr[i],
        })
    };
    let distance = |views: &Views, p: usize| -> f64 {
        (0..ends.len())
            .map(|e| (views.reach[p][e] - real.reach[p][e]).abs())
            .sum()
    };
    let report = json!({
        "format": "p2-fold-cards-check",
        "version": 1,
        "deals": deals / LANES * LANES,
        "deal_seed": deal_seed,
        "order": if reverse { "reverse" } else { "acting" },
        "correction": correction,
        "kinds": KINDS,
        "seats": (0..seats).map(|p| json!({
            "seat": p,
            "reach_sum": {
                "model": modelled.reach[p].iter().sum::<f64>(),
                "corrected": corrected.reach[p].iter().sum::<f64>(),
            },
            "reach_distance": {
                "model": distance(&modelled, p),
                "corrected": distance(&corrected, p),
                "noise": reach_stderr.iter().sum::<f64>() * (2.0 / std::f64::consts::PI).sqrt(),
            },
            "kinds": (0..5).map(|k| json!({
                "reach": entry((p * 5 + k) * 3),
                "fixed": entry((p * 5 + k) * 3 + 1),
                "duel": entry((p * 5 + k) * 3 + 2),
            })).collect::<Vec<_>>(),
        })).collect::<Vec<_>>(),
        "opens": opens.iter().enumerate().map(|(i, open)| json!({
            "seat": open.seat,
            "raise": open.raise,
            "all_fold": entry(seats * 15 + i),
        })).collect::<Vec<_>>(),
        "walk": walk.map(|(seat, _)| json!({
            "seat": seat,
            "reach": entry(seats * 15 + opens.len()),
        })),
    });
    std::fs::write(&output, serde_json::to_vec_pretty(&report)?)?;
    for p in 0..seats {
        println!(
            "seat {p}: uncontested model {:.6}, corrected {:.6}, real {:.6} +/- {:.6}",
            stats[0][p * 15 + 1],
            stats[1][p * 15 + 1],
            stats[2][p * 15 + 1],
            stderr[p * 15 + 1]
        );
    }
    Ok(())
}
