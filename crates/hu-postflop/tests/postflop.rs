//! Multi-street postflop builder correctness: direct-enumeration equity on
//! a check-down tree, suit-isomorphism on/off equivalence, zero-sum and
//! exploitability invariants on a small flop solve, an all-in-runout
//! convergence check, and the memory-usage dry run against an actual build.

use std::time::Instant;

use hu_engine::{Dcfr, F32Storage, I16Storage, NodeKind, ParConfig, Solver};
use hu_postflop::game::{ChipEv, NoRake, PayoffPipeline};
use hu_postflop::{PerStreet, PostflopConfig, StreetTree, build_postflop_game, try_memory_usage};
use nlh::script::{ActionKind, CmpOp, Condition, Effect, Literal, Rule};
use nlh::{
    ALL_CARDS, Card, CardSet, Chips, NUM_COMBOS, PerPlayer, Player, Range, SizeSpec, Street,
    combo_cards, rank_of,
};
use rayon::prelude::*;
use spot::TreeVar;

fn chip_ev() -> PayoffPipeline<'static> {
    PayoffPipeline {
        rake: &NoRake,
        utility: &ChipEv,
    }
}

#[test]
fn tiny_compatible_mass_returns_input_error() {
    let mut ip: Range = "AsKs,2c3d".parse().unwrap();
    let tiny = nlh::combo_index("2c".parse().unwrap(), "3d".parse().unwrap());
    ip.set_weight(tiny, 1e-20);
    let config = PostflopConfig {
        board: parse_cards("4c 5d 7h"),
        ranges: PerPlayer::new("AsAh".parse().unwrap(), ip),
        pot: Chips(4),
        effective_stack: Chips(40),
        streets: PerStreet {
            flop: StreetTree::default(),
            turn: StreetTree::default(),
            river: StreetTree::default(),
        },
        min_bet: Chips(1),
        chip_rounding: nlh::Rounding::Nearest,
        scale: nlh::ChipScale::DEFAULT,
        iso_merging: true,
        track_node_info: false,
        preflop_aggressor: None,
        profile_suit_perms: None,
    };
    let error = hu_postflop::try_build_postflop_game(&config, chip_ev())
        .err()
        .expect("unresolvable compatible mass must be rejected");
    assert_eq!(error, hu_postflop::TreeBuildError::NoCompatibleMass);
    assert!(error.to_string().contains("OOP and IP hands"));
}

/// Readable common-rule fixtures for donk menus, per-level raises and all-in
/// sizing. The helper is private to these behavior tests.
#[derive(Clone, Debug)]
struct StreetMenus {
    oop_bet: Vec<SizeSpec>,
    ip_bet: Vec<SizeSpec>,
    oop_raise: Option<Vec<Vec<SizeSpec>>>,
    ip_raise: Option<Vec<Vec<SizeSpec>>>,
    oop_donk: Option<Vec<SizeSpec>>,
    aggression_limit: u32,
    /// Start the rules with `add bet [a]` and `add raise [a]`.
    allin_first: bool,
}

impl Default for StreetMenus {
    // Existing fixture trees explicitly end their raise menus after two aggressions.
    fn default() -> Self {
        StreetMenus {
            oop_bet: Vec::new(),
            ip_bet: Vec::new(),
            oop_raise: None,
            ip_raise: None,
            oop_donk: None,
            aggression_limit: 2,
            allin_first: false,
        }
    }
}

fn and(left: Condition<TreeVar>, right: Condition<TreeVar>) -> Condition<TreeVar> {
    Condition::And(Box::new(left), Box::new(right))
}

fn not(inner: Condition<TreeVar>) -> Condition<TreeVar> {
    Condition::Not(Box::new(inner))
}

/// Raise levels gated on `aggressions`: all but the final level match one
/// aggression count; the final level applies to all later raises.
fn raise_level_rules(
    street: Street,
    actor: Condition<TreeVar>,
    levels: &[Vec<SizeSpec>],
) -> Vec<Rule<TreeVar>> {
    let len = levels.len();
    levels
        .iter()
        .enumerate()
        .map(|(i, sizes)| {
            let aggression = if i + 1 < len {
                Condition::Compare {
                    var: TreeVar::Aggressions,
                    op: CmpOp::Eq,
                    value: Literal::Number((i + 1) as f64),
                }
            } else {
                Condition::Compare {
                    var: TreeVar::Aggressions,
                    op: CmpOp::Ge,
                    value: Literal::Number(len as f64),
                }
            };
            Rule {
                street,
                condition: and(actor.clone(), aggression),
                effect: Effect::Add,
                action: Some(ActionKind::Raise),
                sizes: sizes.clone(),
            }
        })
        .collect()
}

/// Build source-ordered common rules: the leading all-in, donk, OOP bet, IP
/// bet, then each player's raise levels. An unset raise menu reuses that
/// player's bet menu.
fn from_menus(street: Street, menus: StreetMenus) -> StreetTree {
    let not_in_position = not(Condition::Truth(TreeVar::InPosition));
    let in_position = Condition::Truth(TreeVar::InPosition);
    let donk = Condition::Truth(TreeVar::Donk);

    let mut rules = if menus.allin_first {
        hu_postflop::test_support::allin_rules(street)
    } else {
        Vec::new()
    };

    if let Some(donk_sizes) = &menus.oop_donk {
        rules.push(Rule {
            street,
            condition: and(not_in_position.clone(), donk.clone()),
            effect: Effect::Add,
            action: Some(ActionKind::Bet),
            sizes: donk_sizes.clone(),
        });
    }

    let oop_bet_condition = if menus.oop_donk.is_some() {
        and(not_in_position.clone(), not(donk))
    } else {
        not_in_position.clone()
    };
    rules.push(Rule {
        street,
        condition: oop_bet_condition,
        effect: Effect::Add,
        action: Some(ActionKind::Bet),
        sizes: menus.oop_bet.clone(),
    });

    rules.push(Rule {
        street,
        condition: in_position.clone(),
        effect: Effect::Add,
        action: Some(ActionKind::Bet),
        sizes: menus.ip_bet.clone(),
    });

    let oop_levels = menus
        .oop_raise
        .clone()
        .unwrap_or_else(|| vec![menus.oop_bet.clone()]);
    rules.extend(raise_level_rules(street, not_in_position, &oop_levels));

    let ip_levels = menus
        .ip_raise
        .clone()
        .unwrap_or_else(|| vec![menus.ip_bet.clone()]);
    rules.extend(raise_level_rules(street, in_position, &ip_levels));
    hu_postflop::test_support::limit_aggressions(&mut rules, street, menus.aggression_limit);

    StreetTree {
        nlh_rules: hu_postflop::test_support::street_rules(rules),
    }
}

/// A street whose bet menu and raise menu use different pot fractions —
/// `pot_fractions` shares those fractions, so the tests
/// exercising `oop_raise`/`ip_raise` independently of `oop_bet`/`ip_bet`
/// build the `StreetTree` by hand instead, via `StreetMenus`/`from_menus`
/// (unlike `pot_fractions`, this is a private test helper with only 4 call
/// sites, so it can afford a real `street` parameter instead of a
/// placeholder).
fn manual_street(
    street: Street,
    oop_bet: &[f64],
    ip_bet: &[f64],
    oop_raise: &[f64],
    ip_raise: &[f64],
    aggression_limit: u32,
) -> StreetTree {
    let sizes = |fractions: &[f64]| -> Vec<SizeSpec> {
        fractions
            .iter()
            .map(|&fraction| SizeSpec::PotAfterCall { fraction })
            .collect()
    };
    let raise_levels = |fractions: &[f64]| -> Vec<Vec<SizeSpec>> {
        if fractions.is_empty() {
            Vec::new()
        } else {
            vec![sizes(fractions)]
        }
    };
    from_menus(
        street,
        StreetMenus {
            oop_bet: sizes(oop_bet),
            ip_bet: sizes(ip_bet),
            oop_raise: Some(raise_levels(oop_raise)),
            ip_raise: Some(raise_levels(ip_raise)),
            aggression_limit,
            ..Default::default()
        },
    )
}

fn parse_cards(s: &str) -> Vec<Card> {
    s.split_whitespace().map(|c| c.parse().unwrap()).collect()
}

fn flop3(s: &str) -> [Card; 3] {
    parse_cards(s).try_into().unwrap()
}

/// A minimal river-start config for the tree-script rule-application tests
/// below: a completed 5-card board, single-combo ranges with plenty of
/// effective stack behind, and every rule under test living on `river`
/// (flop/turn are moot -- a river-start board deals no chance nodes).
fn river_only_config(river: StreetTree) -> PostflopConfig {
    PostflopConfig {
        board: parse_cards("2c 7d 9h Js Qs"),
        ranges: PerPlayer::new(
            "AA".parse::<Range>().unwrap(),
            "KK".parse::<Range>().unwrap(),
        ),
        pot: Chips(4),
        effective_stack: Chips(100),
        streets: PerStreet {
            flop: StreetTree::default(),
            turn: StreetTree::default(),
            river,
        },
        min_bet: Chips(1),
        chip_rounding: nlh::Rounding::Nearest,
        scale: nlh::ChipScale::DEFAULT,
        iso_merging: true,
        track_node_info: true,
        preflop_aggressor: None,
        profile_suit_perms: None,
    }
}

#[test]
fn raises_continue_to_the_stack_unless_a_script_rule_stops_them() {
    let build = |suffix: &str| {
        let source = format!("river {{ add bet [0.01bb] add raise [2x] }} {suffix}");
        let script =
            nlh::script::Script::compile(&source, &Default::default(), &spot::NLH_V1).unwrap();
        let river = StreetTree {
            nlh_rules: hu_postflop::test_support::street_rules(script.rules),
        };
        build_postflop_game(&river_only_config(river), chip_ev())
    };
    let labels = |game: &hu_postflop::PostflopGame, history: &str| {
        let node = game.node_by_history(history).expect("raise chain node");
        game.node_info[game.game.tree.tags[node as usize] as usize]
            .actions
            .clone()
    };
    let unrestricted = build("");
    assert_eq!(
        labels(&unrestricted, "r10r20r40r80"),
        ["fold", "call", "raise to 100"]
    );
    assert_eq!(labels(&unrestricted, "r10r20r40r80r100"), ["fold", "call"]);
    let restricted = build("river when aggressions >= 3 { remove raise }");
    assert_eq!(
        labels(&restricted, "r10r20"),
        ["fold", "call", "raise to 40"]
    );
    assert_eq!(labels(&restricted, "r10r20r40"), ["fold", "call"]);
}

/// Direct enumeration of a check-down flop subgame's value to P0: average
/// the pot-2 (+1/0/-1) payoff over every ordered (turn, river) completion
/// for each compatible hole-card pair, then weight-average over pairs by
/// their root range weights. This is exactly what the check-down tree
/// computes (the 1/45, 1/44 per-deal weights live inside the tree; here we
/// average uniformly over the 45*44 ordered runouts instead), so the two
/// must agree.
fn direct_checkdown_ev(board: [Card; 3], ranges: &PerPlayer<Range>) -> f64 {
    let board_set: CardSet = board.iter().copied().collect();
    let live: Vec<usize> = (0..NUM_COMBOS)
        .filter(|&combo| {
            let (c1, c2) = combo_cards(combo);
            !board_set.contains(c1) && !board_set.contains(c2)
        })
        .collect();

    let mut total_weight = 0.0f64;
    let mut total_value = 0.0f64;
    for &h0 in &live {
        let w0 = ranges[Player::P0].weight(h0) as f64;
        if w0 == 0.0 {
            continue;
        }
        let (a1, a2) = combo_cards(h0);
        for &h1 in &live {
            let (b1, b2) = combo_cards(h1);
            if b1 == a1 || b1 == a2 || b2 == a1 || b2 == a2 {
                continue;
            }
            let w1 = ranges[Player::P1].weight(h1) as f64;
            if w1 == 0.0 {
                continue;
            }

            let used: CardSet = [board[0], board[1], board[2], a1, a2, b1, b2]
                .into_iter()
                .collect();
            let remaining: Vec<Card> = ALL_CARDS
                .into_iter()
                .filter(|&c| !used.contains(c))
                .collect();

            let mut pair_sum = 0.0f64;
            let mut pair_count = 0u32;
            for &turn in &remaining {
                for &river in &remaining {
                    if turn == river {
                        continue;
                    }
                    let rank0 = rank_of(board.into_iter().chain([turn, river, a1, a2]));
                    let rank1 = rank_of(board.into_iter().chain([turn, river, b1, b2]));
                    let payoff = match rank0.cmp(&rank1) {
                        std::cmp::Ordering::Greater => 1.0,
                        std::cmp::Ordering::Equal => 0.0,
                        std::cmp::Ordering::Less => -1.0,
                    };
                    pair_sum += payoff;
                    pair_count += 1;
                }
            }

            let weight = w0 * w1;
            total_weight += weight;
            total_value += weight * (pair_sum / pair_count as f64);
        }
    }
    total_value / total_weight
}

/// Same reference computation as [`direct_checkdown_ev`] — average the
/// pot-2 (+1/0/-1) payoff over every ordered (turn, river) completion for
/// each compatible hole-card pair, weight-average over pairs — but
/// restructured for full-range scale, where `direct_checkdown_ev`'s
/// per-pair-then-per-runout loop (1,326^2 pairs x 990 unordered runouts,
/// each running its own pair of `rank_of` calls) is far too slow.
///
/// Instead this enumerates the 49*48/2 = 1,176 unordered (turn, river)
/// completions once. For each, it ranks every live combo a single time
/// (~1,176 x 1,326 `rank_of` calls total — the only calls in the hot path)
/// into a `rank_by_combo` table plus a `live` bitmap (combos overlapping the
/// runout's 5 cards are marked dead rather than relying on any particular
/// rank value as a sentinel). It then folds `sign(rank0 vs rank1)` for every
/// live *pair* into a shared 1,326x1,326 `f32` accumulator (~7 MB), weight 2
/// per unordered runout (standing for both turn/river orderings).
///
/// A pair's accumulated total, divided by 45*44 = 1,980 (the ordered runout
/// count avoiding that pair's 4 cards — not 49*48, since both hole-card
/// pairs are already fixed), is exactly that pair's average payoff over its
/// compatible runouts, matching `direct_checkdown_ev`'s inner average. Pairs
/// that share a card with each other, or with the flop, never accumulate
/// (skipped by the live check or the flop-conflict filter below) and are
/// excluded from the weighted average exactly as the root range zeroing
/// excludes them from the tree.
///
/// Runs over `rayon` chunks (~2.3G table lookups total across the pairwise
/// fold) to stay within a `--release` test's time budget.
fn direct_checkdown_ev_full_range(board: [Card; 3], ranges: &PerPlayer<Range>) -> f64 {
    let board_set: CardSet = board.iter().copied().collect();
    let remaining: Vec<Card> = ALL_CARDS
        .into_iter()
        .filter(|&c| !board_set.contains(c))
        .collect();
    assert_eq!(remaining.len(), 49);

    // Combo -> card pair, precomputed once so the pairwise fold below never
    // re-derives it from a combo index.
    let combo_pairs: Vec<(Card, Card)> = (0..NUM_COMBOS).map(combo_cards).collect();

    let runouts: Vec<(usize, usize)> = (0..remaining.len())
        .flat_map(|i| ((i + 1)..remaining.len()).map(move |j| (i, j)))
        .collect();
    assert_eq!(runouts.len(), 49 * 48 / 2);

    let zero_acc = || vec![0f32; NUM_COMBOS * NUM_COMBOS];
    let num_chunks = rayon::current_num_threads().max(1);
    let chunk_size = runouts.len().div_ceil(num_chunks);

    // acc[h0 * NUM_COMBOS + h1] accumulates `2 * sign(rank0 vs rank1)` over
    // every unordered runout where both h0 and h1 are live.
    let acc: Vec<f32> = runouts
        .par_chunks(chunk_size.max(1))
        .map(|chunk| {
            let mut acc = zero_acc();
            let mut rank_by_combo = vec![0u16; NUM_COMBOS];
            let mut live = vec![false; NUM_COMBOS];
            for &(i, j) in chunk {
                let turn = remaining[i];
                let river = remaining[j];
                let runout_set: CardSet = [board[0], board[1], board[2], turn, river]
                    .into_iter()
                    .collect();

                live.fill(false);
                for combo in 0..NUM_COMBOS {
                    let (c1, c2) = combo_pairs[combo];
                    if runout_set.contains(c1) || runout_set.contains(c2) {
                        continue;
                    }
                    rank_by_combo[combo] =
                        rank_of(board.into_iter().chain([turn, river, c1, c2])).0;
                    live[combo] = true;
                }

                for h0 in 0..NUM_COMBOS {
                    if !live[h0] {
                        continue;
                    }
                    let (a1, a2) = combo_pairs[h0];
                    let r0 = rank_by_combo[h0];
                    let row = &mut acc[h0 * NUM_COMBOS..(h0 + 1) * NUM_COMBOS];
                    for h1 in 0..NUM_COMBOS {
                        if !live[h1] {
                            continue;
                        }
                        let (b1, b2) = combo_pairs[h1];
                        if b1 == a1 || b1 == a2 || b2 == a1 || b2 == a2 {
                            continue;
                        }
                        let payoff = match r0.cmp(&rank_by_combo[h1]) {
                            std::cmp::Ordering::Greater => 2.0,
                            std::cmp::Ordering::Equal => 0.0,
                            std::cmp::Ordering::Less => -2.0,
                        };
                        row[h1] += payoff;
                    }
                }
            }
            acc
        })
        .reduce(zero_acc, |mut a, b| {
            for (x, y) in a.iter_mut().zip(&b) {
                *x += y;
            }
            a
        });

    let mut total_weight = 0.0f64;
    let mut total_value = 0.0f64;
    for h0 in 0..NUM_COMBOS {
        let (a1, a2) = combo_pairs[h0];
        if board_set.contains(a1) || board_set.contains(a2) {
            continue;
        }
        let w0 = ranges[Player::P0].weight(h0) as f64;
        if w0 == 0.0 {
            continue;
        }
        for h1 in 0..NUM_COMBOS {
            let (b1, b2) = combo_pairs[h1];
            if board_set.contains(b1) || board_set.contains(b2) {
                continue;
            }
            if b1 == a1 || b1 == a2 || b2 == a1 || b2 == a2 {
                continue;
            }
            let w1 = ranges[Player::P1].weight(h1) as f64;
            if w1 == 0.0 {
                continue;
            }
            let pair_value = acc[h0 * NUM_COMBOS + h1] as f64 / 1980.0;
            let weight = w0 * w1;
            total_weight += weight;
            total_value += weight * pair_value;
        }
    }
    total_value / total_weight
}

#[test]
fn no_bet_flop_value_matches_direct_enumeration() {
    let board = flop3("Qs Jh 2h");
    let ranges = PerPlayer::new(
        "AA,KK".parse::<Range>().unwrap(),
        "33,44".parse::<Range>().unwrap(),
    );
    let config = PostflopConfig {
        board: board.to_vec(),
        ranges: ranges.clone(),
        pot: Chips(2),
        effective_stack: Chips(100),
        // No bet fractions, no raises anywhere: a pure check-down tree.
        ..Default::default()
    };
    let game = build_postflop_game(&config, chip_ev());
    // Every node has exactly one legal action (check), so the average
    // strategy is degenerate regardless of iteration count.
    let mut solver = Solver::<_, F32Storage>::new(game.game, Box::<Dcfr>::default(), Some(1));
    solver.run(1);
    let got = solver.expected_value(Player::P0);
    let want = direct_checkdown_ev(board, &ranges);
    assert!(
        (got - want).abs() < 1e-4,
        "check-down EV mismatch: solver={got}, direct={want}"
    );
}

/// Same check-down invariant as `no_bet_flop_value_matches_direct_enumeration`
/// but at full-range scale (Range::full() for both players), which forces
/// the reference computation onto the efficient runout-major enumeration in
/// [`direct_checkdown_ev_full_range`] rather than the naive per-pair one.
#[test]
#[ignore = "full-range enumeration is heavy; CI runs it in release"]
fn no_bet_flop_value_full_ranges() {
    let board = flop3("Qs Jh 2h");
    let ranges = PerPlayer::new(Range::full(), Range::full());
    let config = PostflopConfig {
        board: board.to_vec(),
        ranges: ranges.clone(),
        pot: Chips(2),
        effective_stack: Chips(100),
        // No bet fractions, no raises anywhere: a pure check-down tree, same
        // degenerate single-action-per-node shape as the smaller test above.
        ..Default::default()
    };
    let game = build_postflop_game(&config, chip_ev());
    let mut solver = Solver::<_, F32Storage>::new(game.game, Box::<Dcfr>::default(), Some(1));
    solver.run(1);
    let got = solver.expected_value(Player::P0);
    let want = direct_checkdown_ev_full_range(board, &ranges);
    assert!(
        // f32 accumulation noise at full-range scale (millions of terms
        // summed through f32 chains, on both the solver and reference
        // sides) is larger than the small-range test's tolerance.
        (got - want).abs() < 5e-4,
        "full-range check-down EV mismatch: solver={got}, direct={want}"
    );
}

#[test]
#[ignore = "two 2000-iteration turn-tree solves are slow unoptimized; CI runs it in release"]
fn iso_on_off_converge_to_same_value() {
    // Flop is monotone spades (2s 7s Ks); the turn card 2h fixes hearts.
    // The board's stabilizer is then exactly {identity, swap(clubs,
    // diamonds)}, and the pair ranges below are symmetric under every suit
    // permutation, so the merged tree is an exact per-hand quotient of the
    // full tree (see `Builder::quotient_transition`); the sharper per-hand
    // agreement is pinned by `iso_quotient_matches_full_tree_per_hand`.
    // This test keeps the coarser end-to-end check on a longer solve:
    // converged values agree within the sum of both solves' exploitability
    // bounds — for a zero-sum game, any eps-equilibrium's value is within
    // eps of the game value.
    let board = parse_cards("2s 7s Ks 2h");
    let ranges = PerPlayer::new(
        "44,55".parse::<Range>().unwrap(),
        "33,66".parse::<Range>().unwrap(),
    );
    let base = PostflopConfig {
        board,
        ranges,
        pot: Chips(2),
        effective_stack: Chips(20),
        streets: PerStreet {
            flop: hu_postflop::test_support::pot_fractions(&[], &[], 0),
            turn: hu_postflop::test_support::pot_fractions(&[0.75], &[0.75], 1),
            river: hu_postflop::test_support::pot_fractions(&[], &[], 0),
        },
        ..Default::default()
    };
    let sequential = ParConfig {
        chance_depth: 0,
        min_children: usize::MAX,
    };

    let run = |iso_merging: bool| {
        let config = PostflopConfig {
            iso_merging,
            ..base.clone()
        };
        let game = build_postflop_game(&config, chip_ev());
        let mut solver =
            Solver::<_, F32Storage>::new(game.game, Box::<Dcfr>::default(), Some(2000));
        solver.set_par(sequential);
        solver.run(2000);
        let expl = solver.exploitability();
        let nash_conv = expl[Player::P0] + expl[Player::P1];
        (solver.expected_value(Player::P0), nash_conv)
    };

    let (ev_on, conv_on) = run(true);
    let (ev_off, conv_off) = run(false);
    assert!(conv_on < 1e-3, "merged solve did not converge: {conv_on}");
    assert!(conv_off < 1e-3, "full solve did not converge: {conv_off}");
    // Exploitability bound plus an f32 noise floor: expected values are
    // accumulated through f32 chains over ~10^3-node trees, which carries
    // ~1e-4 of summation noise at this tree size (both solves sit at
    // NashConv ~2e-6, far below it). A deal-weight scale bug (e.g. /49
    // instead of /45) shifts the value by ~1e-2 and still fails loudly.
    let bound = conv_on + conv_off + 5e-4;
    assert!(
        (ev_on - ev_off).abs() < bound,
        "converged values differ beyond the exploitability bound: \
         {ev_on} vs {ev_off} (bound {bound})"
    );
}

#[test]
fn asymmetric_ranges_suppress_iso_merging() {
    // Same board as above: the board stabilizer swaps clubs and diamonds.
    // P0's range holds AcAh but not AdAh, which that swap does not preserve,
    // so merging any {Xc, Xd} river pair would change the game. The builder
    // must fall back to singleton deals: with the symmetry filter in place,
    // iso on and off produce identical trees.
    let board = parse_cards("2s 7s Ks 2h");
    let base = PostflopConfig {
        board,
        ranges: PerPlayer::new(
            "AcAh,44".parse::<Range>().unwrap(),
            "33,66".parse::<Range>().unwrap(),
        ),
        pot: Chips(2),
        effective_stack: Chips(20),
        streets: PerStreet {
            flop: hu_postflop::test_support::pot_fractions(&[], &[], 0),
            turn: hu_postflop::test_support::pot_fractions(&[0.75], &[0.75], 1),
            river: hu_postflop::test_support::pot_fractions(&[], &[], 0),
        },
        ..Default::default()
    };
    let on = build_postflop_game(
        &PostflopConfig {
            iso_merging: true,
            ..base.clone()
        },
        chip_ev(),
    );
    let off = build_postflop_game(
        &PostflopConfig {
            iso_merging: false,
            ..base.clone()
        },
        chip_ev(),
    );
    assert_eq!(
        on.game.tree.nodes.len(),
        off.game.tree.nodes.len(),
        "asymmetric ranges admit no merging, trees must be identical in size"
    );

    // Sanity check of the suppression's converse: the symmetric ranges of
    // the convergence test above do merge (strictly fewer nodes with iso on).
    let sym = PostflopConfig {
        ranges: PerPlayer::new("44,55".parse().unwrap(), "33,66".parse().unwrap()),
        iso_merging: true,
        ..base
    };
    let sym_off = PostflopConfig {
        iso_merging: false,
        ..sym.clone()
    };
    let merged = build_postflop_game(&sym, chip_ev());
    let full = build_postflop_game(&sym_off, chip_ev());
    assert!(
        merged.game.tree.nodes.len() < full.game.tree.nodes.len(),
        "symmetric ranges must merge: {} vs {}",
        merged.game.tree.nodes.len(),
        full.game.tree.nodes.len()
    );
}

/// Flop board chosen for maximal suit-isomorphism merging: a monotone flop
/// pins one suit and leaves the other three completely free (stabilizer
/// `S_3`), which is the largest a 3-card flop's stabilizer can be. Even so,
/// a from-the-flop tree runs two chance deals (~6k nodes for this config) —
/// heavy enough that this and the all-in test below run under `--release`.
fn merged_flop() -> Vec<Card> {
    parse_cards("2s 7s Ks")
}

#[test]
#[ignore = "flop-starting trees run two chance deals (~6k nodes); CI runs it in release"]
fn flop_solve_is_zero_sum() {
    let config = PostflopConfig {
        board: merged_flop(),
        ranges: PerPlayer::new("AA,KK".parse().unwrap(), "QQ,JJ".parse().unwrap()),
        pot: Chips(4),
        effective_stack: Chips(20),
        streets: PerStreet {
            flop: hu_postflop::test_support::pot_fractions(&[], &[], 0),
            turn: hu_postflop::test_support::pot_fractions(&[], &[], 0),
            river: hu_postflop::test_support::pot_fractions(&[0.5], &[0.5], 1),
        },
        ..Default::default()
    };
    let game = build_postflop_game(&config, chip_ev());
    let mut solver = Solver::<_, F32Storage>::new(game.game, Box::<Dcfr>::default(), Some(50));
    solver.run(50);
    let sum = solver.expected_value(Player::P0) + solver.expected_value(Player::P1);
    assert!(sum.abs() < 1e-3, "zero-sum violated: {sum}");
    let expl = solver.exploitability();
    assert!(
        expl[Player::P0] > -1e-3 && expl[Player::P1] > -1e-3,
        "exploitability must be nonnegative: {expl:?}"
    );
}

/// Effective stack of 1 chip against a pot-2 subgame means any nonzero bet
/// fraction clamps to all-in; flop/turn menus never bet, so
/// the only decision in the whole tree is the river's bet/check and
/// call/fold. Rather than compute a closed-form equity bound, this checks
/// the two invariants that must hold at any equilibrium of a chip-EV
/// zero-sum game: the value sums to zero and neither player can improve by
/// deviating.
#[test]
#[ignore = "flop-starting trees run two chance deals (~6k nodes); CI runs it in release"]
fn allin_runout_is_zero_sum_and_nearly_unexploitable() {
    let config = PostflopConfig {
        board: merged_flop(),
        ranges: PerPlayer::new("AA".parse().unwrap(), "KK".parse().unwrap()),
        pot: Chips(2),
        effective_stack: Chips(1),
        streets: PerStreet {
            flop: hu_postflop::test_support::pot_fractions(&[], &[], 0),
            turn: hu_postflop::test_support::pot_fractions(&[], &[], 0),
            river: hu_postflop::test_support::pot_fractions(&[5.0], &[5.0], 1),
        },
        ..Default::default()
    };
    let game = build_postflop_game(&config, chip_ev());
    let mut solver = Solver::<_, F32Storage>::new(game.game, Box::<Dcfr>::default(), Some(300));
    solver.run(300);

    let sum = solver.expected_value(Player::P0) + solver.expected_value(Player::P1);
    assert!(sum.abs() < 1e-3, "zero-sum violated: {sum}");

    let expl = solver.exploitability();
    let nash_conv = expl[Player::P0] + expl[Player::P1];
    let one_percent_pot = config.pot.as_f64() * 0.01;
    assert!(
        nash_conv < one_percent_pot,
        "nash_conv = {nash_conv}, want < 1% pot = {one_percent_pot}"
    );
}

#[test]
fn memory_usage_matches_allocated() {
    /// `percent` bounds the counted game above by that share of the
    /// allocation plus the label allowance.
    fn check_save_workspace(
        config: &PostflopConfig,
        game: &hu_postflop::PostflopGame,
        percent: u64,
    ) {
        use std::mem::size_of;
        let tree = &game.game.tree;
        let hands =
            game.game.evaluator.hands.len(Player::P0) + game.game.evaluator.hands.len(Player::P1);
        let slots: Vec<_> = tree
            .storage_refs
            .iter()
            .map(|_| parking_lot::Mutex::new(Some((0.0f32, Vec::<u8>::with_capacity(hands * 2)))))
            .collect();
        let max_elements = tree
            .storage_refs
            .iter()
            .map(|sref| sref.num_actions as usize * sref.num_hands as usize)
            .max()
            .unwrap();
        let allocated = std::mem::size_of_val(slots.as_slice())
            + slots
                .iter()
                .map(|slot| slot.lock().as_ref().unwrap().1.capacity())
                .sum::<usize>()
            + tree.storage_refs.len() * size_of::<bool>()
            + tree.nodes.len() * size_of::<Street>()
            + {
                let elements = tree
                    .storage_len
                    .min(hu_postflop::sol::STRATEGY_BATCH_ELEMENTS.max(max_elements));
                let headers = size_of::<(hu_engine::StorageRef, Vec<u8>)>() + size_of::<Vec<f32>>();
                let min_elements = tree
                    .storage_refs
                    .iter()
                    .map(|sref| sref.len())
                    .min()
                    .unwrap();
                elements * 6
                    + tree.storage_refs.len().min(elements / min_elements.max(1)) * headers
                    + size_of::<Vec<(hu_engine::StorageRef, Vec<u8>)>>()
            };
        let estimate = try_memory_usage(config).unwrap();
        assert_eq!(estimate.save_bytes, allocated as u64);
        assert_eq!(estimate.f32_regret_bytes, tree.storage_len as u64 * 4);
        assert_eq!(
            estimate.i16_regret_bytes,
            tree.storage_len as u64 * 2 + tree.storage_refs.len() as u64 * 4
        );
        // The counted game bounds what the build allocates. Only the rank
        // group bound (one group per live hand, though wide ranges tie many
        // hands), unmerged payoff keys and the label allowance exceed it.
        let start = match config.board.len() {
            3 => Street::Flop,
            4 => Street::Turn,
            _ => Street::River,
        };
        let index = hu_postflop::index::GameIndex::from_game(
            &game.game,
            &game.node_info,
            start,
            config.scale,
            config.chip_rounding,
        );
        let allocated = tree.heap_bytes() + game.game.evaluator.heap_bytes() + index.heap_bytes();
        assert!(
            allocated <= estimate.game_bytes
                && estimate.game_bytes <= allocated * percent / 100 + (256 << 10),
            "game estimate {} for {allocated} allocated bytes",
            estimate.game_bytes
        );
    }
    let config = PostflopConfig {
        board: merged_flop(),
        ranges: PerPlayer::new("AA,KK".parse().unwrap(), "QQ,JJ".parse().unwrap()),
        pot: Chips(4),
        effective_stack: Chips(20),
        streets: PerStreet {
            flop: hu_postflop::test_support::pot_fractions(&[], &[], 0),
            turn: hu_postflop::test_support::pot_fractions(&[], &[], 0),
            river: hu_postflop::test_support::pot_fractions(&[0.5], &[0.5], 1),
        },
        ..Default::default()
    };
    let estimate = try_memory_usage(&config).unwrap();
    let game = build_postflop_game(&config, chip_ev());
    check_save_workspace(&config, &game, 125);

    // Wide ranges over a full river deal make the per-element arrays and
    // rank tables dominate the label allowance. The rank group bound counts
    // about twice the evaluator here.
    let wide_config = PostflopConfig {
        board: parse_cards("Ks 7h 2d 3c"),
        ranges: PerPlayer::new(
            "22+,A2s+,K9s+,ATo+".parse().unwrap(),
            "22+,A2s+,A2o+,K5s+,K9o+,Q8s+,QTo+,J8s+,T8s+,98s"
                .parse()
                .unwrap(),
        ),
        pot: Chips(10),
        effective_stack: Chips(100),
        streets: PerStreet {
            flop: StreetTree::default(),
            turn: hu_postflop::test_support::pot_fractions(&[0.5], &[0.5], 1),
            river: hu_postflop::test_support::pot_fractions(&[0.5], &[0.5], 1),
        },
        ..Default::default()
    };
    check_save_workspace(
        &wide_config,
        &build_postflop_game(&wide_config, chip_ev()),
        225,
    );

    assert_eq!(
        estimate.f32_bytes,
        game.game.tree.storage_len as u64 * 2 * 4
    );
    assert_eq!(estimate.nodes, game.game.tree.nodes.len() as u64);

    // Extend the cross-check to a tree that actually exercises donk menus,
    // per-level raises and leading all-in rules together
    // (flop -> turn, an IP bet OOP can only call sets up the turn's donk
    // spot), so `try_memory_usage`'s `Counting` mirror and the real `Builder`
    // can never disagree about any of these features' fan-out. Single-combo
    // ranges disjoint from an asymmetric board keep the two-chance-deal tree
    // small enough to build without `#[ignore]`.
    let flop = from_menus(
        Street::Flop,
        StreetMenus {
            ip_bet: vec![SizeSpec::PotAfterCall { fraction: 0.5 }],
            aggression_limit: 1,
            ..Default::default()
        },
    );
    let turn = from_menus(
        Street::Turn,
        StreetMenus {
            oop_bet: vec![SizeSpec::ToChips { value: 5 }],
            oop_donk: Some(vec![SizeSpec::ToChips { value: 3 }]),
            oop_raise: Some(vec![vec![SizeSpec::PreviousBetMultiple { factor: 3.0 }]]),
            ip_raise: Some(vec![
                vec![SizeSpec::PreviousBetMultiple { factor: 3.0 }],
                vec![SizeSpec::PreviousBetMultiple { factor: 2.0 }],
            ]),
            aggression_limit: 3,
            allin_first: true,
            ..Default::default()
        },
    );
    let rich_config = PostflopConfig {
        board: parse_cards("2s 7d 9h"),
        ranges: PerPlayer::new(
            "AsAh".parse::<Range>().unwrap(),
            "KdKc".parse::<Range>().unwrap(),
        ),
        pot: Chips(4),
        effective_stack: Chips(40),
        streets: PerStreet {
            flop,
            turn,
            river: StreetTree::default(),
        },
        min_bet: Chips(1),
        chip_rounding: nlh::Rounding::Nearest,
        scale: nlh::ChipScale::DEFAULT,
        iso_merging: true,
        track_node_info: true,
        preflop_aggressor: None,
        profile_suit_perms: None,
    };
    let rich_estimate = try_memory_usage(&rich_config).unwrap();
    let rich_game = build_postflop_game(&rich_config, chip_ev());
    check_save_workspace(&rich_config, &rich_game, 125);
    let real_terminals = rich_game
        .game
        .tree
        .nodes
        .iter()
        .filter(|node| node.kind == NodeKind::Terminal)
        .count() as u64;
    assert_eq!(
        rich_estimate.f32_bytes,
        rich_game.game.tree.storage_len as u64 * 2 * 4
    );
    assert_eq!(rich_estimate.nodes, rich_game.game.tree.nodes.len() as u64);
    assert_eq!(rich_estimate.terminals, real_terminals);

    // Extend the parity check once more to a tree the old fixed-menu grammar
    // could never express at all: a `force raise [...]` rule that strips
    // fold *and* call from a facing-bet node. The old menus always kept
    // fold+call as an unconditional baseline at every such node -- only bet
    // and raise candidates were ever configurable -- so a node with no
    // fold/call branch is a genuinely new tree shape, and `Builder`'s real
    // recursion and `Counting`'s dry-run mirror must still agree on it.
    let force_river = StreetTree {
        nlh_rules: hu_postflop::test_support::street_rules(vec![
            // Opens the betting so there is a facing-bet node to force at.
            Rule {
                street: Street::River,
                condition: Condition::Compare {
                    var: TreeVar::Aggressions,
                    op: CmpOp::Eq,
                    value: Literal::Number(0.0),
                },
                effect: Effect::Add,
                action: Some(ActionKind::Bet),
                sizes: vec![SizeSpec::PotAfterCall { fraction: 0.5 }],
            },
            // Facing that bet, fold and call are gone: the only legal
            // actions are the forced raise sizes.
            Rule {
                street: Street::River,
                condition: Condition::Compare {
                    var: TreeVar::Aggressions,
                    op: CmpOp::Eq,
                    value: Literal::Number(1.0),
                },
                effect: Effect::Force,
                action: Some(ActionKind::Raise),
                sizes: vec![SizeSpec::PreviousBetMultiple { factor: 2.0 }],
            },
        ]),
    };
    let force_config = PostflopConfig {
        board: parse_cards("2c 7d 9h Js Qs"),
        ranges: PerPlayer::new(
            "AA".parse::<Range>().unwrap(),
            "KK".parse::<Range>().unwrap(),
        ),
        pot: Chips(4),
        effective_stack: Chips(100),
        streets: PerStreet {
            flop: StreetTree::default(),
            turn: StreetTree::default(),
            river: force_river,
        },
        min_bet: Chips(1),
        chip_rounding: nlh::Rounding::Nearest,
        scale: nlh::ChipScale::DEFAULT,
        iso_merging: true,
        track_node_info: true,
        preflop_aggressor: None,
        profile_suit_perms: None,
    };
    let force_estimate = try_memory_usage(&force_config).unwrap();
    let force_game = build_postflop_game(&force_config, chip_ev());
    check_save_workspace(&force_config, &force_game, 125);
    let force_real_terminals = force_game
        .game
        .tree
        .nodes
        .iter()
        .filter(|node| node.kind == NodeKind::Terminal)
        .count() as u64;
    assert_eq!(
        force_estimate.f32_bytes,
        force_game.game.tree.storage_len as u64 * 2 * 4
    );
    assert_eq!(
        force_estimate.nodes,
        force_game.game.tree.nodes.len() as u64
    );
    assert_eq!(force_estimate.terminals, force_real_terminals);

    // The facing-bet node itself must actually have lost fold/call: this is
    // what makes the tree shape novel, not just a smaller number.
    let facing_bet = force_game
        .node_by_history("r2")
        .expect("facing-bet history");
    let tag = force_game.game.tree.tags[facing_bet as usize] as usize;
    assert!(
        !force_game.node_info[tag]
            .actions
            .contains(&"fold".to_string())
            && !force_game.node_info[tag]
                .actions
                .contains(&"call".to_string()),
        "a force raise rule must remove fold and call from the facing-bet node: {:?}",
        force_game.node_info[tag].actions
    );
}

/// Perf smoke test on a realistic 3-bet-pot spot: build + solve telemetry
/// (memory estimate, node/terminal/rank-table counts, build and solve wall
/// time, NashConv at two checkpoints) printed for CI logs, plus the one
/// correctness invariant cheap enough to assert without a golden value —
/// NashConv strictly decreases as DCFR gets more iterations, and never dips
/// meaningfully negative (a zero-sum solve's exploitability floor is 0, so
/// only f32/BR noise should ever push it slightly below).
#[test]
#[ignore = "perf smoke; CI runs it in release"]
fn smoke_solve_3bet_pot() {
    let board = flop3("Qs Jh 2h");
    let ranges = PerPlayer::new(
        "22+,ATs+,KTs+,QTs+,JTs,T9s,98s,AJo+,KQo"
            .parse::<Range>()
            .unwrap(),
        "22+,ATs+,KJs+,AQo+".parse::<Range>().unwrap(),
    );
    let config = PostflopConfig {
        board: board.to_vec(),
        ranges,
        pot: Chips(200),
        effective_stack: Chips(725),
        streets: PerStreet {
            flop: hu_postflop::test_support::pot_fractions(&[0.55], &[0.55], 2),
            turn: hu_postflop::test_support::pot_fractions(&[0.55], &[0.55], 2),
            river: hu_postflop::test_support::pot_fractions(&[0.55], &[0.55], 2),
        },
        min_bet: Chips(1),
        chip_rounding: nlh::Rounding::Nearest,
        scale: nlh::ChipScale::DEFAULT,
        iso_merging: true,
        track_node_info: false,
        preflop_aggressor: None,
        profile_suit_perms: None,
    };

    let estimate = try_memory_usage(&config).unwrap();
    println!(
        "smoke_solve_3bet_pot: try_memory_usage f32={:.1} MB, nodes={}, terminals={}, rank_tables={}",
        estimate.f32_bytes as f64 / (1024.0 * 1024.0),
        estimate.nodes,
        estimate.terminals,
        estimate.rank_tables,
    );

    let build_start = Instant::now();
    let game = build_postflop_game(&config, chip_ev());
    let build_time = build_start.elapsed();
    println!("smoke_solve_3bet_pot: build wall time = {build_time:?}");

    // Default `ParConfig` (set by `Solver::new`) — parallel over chance
    // branches.
    let mut solver = Solver::<_, F32Storage>::new(game.game, Box::<Dcfr>::default(), Some(200));

    let solve_start = Instant::now();
    solver.run(50);
    let first_time = solve_start.elapsed();
    let expl1 = solver.exploitability();
    let nash_conv_1 = expl1[Player::P0] + expl1[Player::P1];
    println!(
        "smoke_solve_3bet_pot: iter=50 NashConv={nash_conv_1:.4} ({:.3}% pot), wall={first_time:?}",
        nash_conv_1 / config.pot.as_f64() * 100.0,
    );

    let solve_start2 = Instant::now();
    solver.run(150);
    let second_time = solve_start2.elapsed();
    let expl2 = solver.exploitability();
    let nash_conv_2 = expl2[Player::P0] + expl2[Player::P1];
    println!(
        "smoke_solve_3bet_pot: iter=200 NashConv={nash_conv_2:.4} ({:.3}% pot), wall={second_time:?}",
        nash_conv_2 / config.pot.as_f64() * 100.0,
    );

    assert!(
        nash_conv_1.is_finite() && nash_conv_1 > -1e-3,
        "NashConv at 50 iters must be finite and non-negative (within noise): {nash_conv_1}"
    );
    assert!(
        nash_conv_2.is_finite() && nash_conv_2 > -1e-3,
        "NashConv at 200 iters must be finite and non-negative (within noise): {nash_conv_2}"
    );
    assert!(
        nash_conv_2 < nash_conv_1,
        "NashConv should decrease with more iterations: {nash_conv_1} (50 iters) -> \
         {nash_conv_2} (200 iters)"
    );
}

/// `track_node_info: false` must skip building history/action-label strings
/// altogether, not just skip storing them: `node_info` stays at just the
/// build-time untagged sentinel, and every compiled node's tag is 0.
#[test]
fn untracked_node_info_stays_empty() {
    let board = parse_cards("2s 7s Ks 2h");
    let config = PostflopConfig {
        board,
        ranges: PerPlayer::new("44,55".parse().unwrap(), "33,66".parse().unwrap()),
        pot: Chips(2),
        effective_stack: Chips(20),
        streets: PerStreet {
            flop: hu_postflop::test_support::pot_fractions(&[], &[], 0),
            turn: hu_postflop::test_support::pot_fractions(&[0.75], &[0.75], 1),
            river: hu_postflop::test_support::pot_fractions(&[], &[], 0),
        },
        min_bet: Chips(1),
        chip_rounding: nlh::Rounding::Nearest,
        scale: nlh::ChipScale::DEFAULT,
        iso_merging: true,
        track_node_info: false,
        preflop_aggressor: None,
        profile_suit_perms: None,
    };
    let game = build_postflop_game(&config, chip_ev());
    assert_eq!(
        game.node_info.len(),
        1,
        "untracked builds must keep only the untagged sentinel entry"
    );
    assert!(
        game.game.tree.tags.iter().all(|&t| t == 0),
        "untracked builds must tag every compiled node 0"
    );

    let mut solver = Solver::<_, F32Storage>::new(game.game, Box::<Dcfr>::default(), Some(10));
    solver.run(10);
    let ev = solver.expected_value(Player::P0);
    assert!(ev.is_finite(), "expected value must be finite: {ev}");
}

/// The quotient construction is exact per hand, not just in aggregate:
/// solving the merged tree and the full tree must produce (near-)identical
/// root strategies combo by combo. Trajectories agree up to f32 summation
/// order (the transition's backward sum vs sequential branch accumulation),
/// so the tolerance is a float-noise bound, not an exploitability bound.
#[test]
#[ignore = "slow unoptimized; CI runs it in release with --include-ignored"]
fn iso_quotient_matches_full_tree_per_hand() {
    let board = parse_cards("2s 7s Ks 2h");
    let ranges = PerPlayer::new(
        "44,55".parse::<Range>().unwrap(),
        "33,66".parse::<Range>().unwrap(),
    );
    let base = PostflopConfig {
        board,
        ranges: ranges.clone(),
        pot: Chips(2),
        effective_stack: Chips(20),
        streets: PerStreet {
            flop: hu_postflop::test_support::pot_fractions(&[], &[], 0),
            turn: hu_postflop::test_support::pot_fractions(&[0.75], &[0.75], 1),
            river: hu_postflop::test_support::pot_fractions(&[1.0], &[1.0], 1),
        },
        ..Default::default()
    };
    let sequential = ParConfig {
        chance_depth: 0,
        min_children: usize::MAX,
    };
    let run = |iso_merging: bool| {
        let config = PostflopConfig {
            iso_merging,
            ..base.clone()
        };
        let game = build_postflop_game(&config, chip_ev());
        let mut solver = Solver::<_, F32Storage>::new(game.game, Box::<Dcfr>::default(), Some(64));
        solver.set_par(sequential);
        solver.run(64);
        (
            solver.expected_value(Player::P0),
            solver.average_strategy_at(0),
        )
    };
    let (ev_on, sig_on) = run(true);
    let (ev_off, sig_off) = run(false);
    assert!(
        (ev_on - ev_off).abs() < 1e-4,
        "iso EV mismatch: {ev_on} vs {ev_off}"
    );
    assert_eq!(sig_on.len(), sig_off.len());
    let hands = hu_postflop::PostflopHands::new(&base.board, &ranges);
    let num_hands = hands.len(Player::P0);
    let num_actions = sig_on.len() / num_hands;
    for a in 0..num_actions {
        for combo in 0..NUM_COMBOS {
            if ranges[Player::P0].weight(combo) == 0.0 {
                continue;
            }
            let (x, y) = (
                sig_on[a * num_hands + hands.local(Player::P0, combo).unwrap()],
                sig_off[a * num_hands + hands.local(Player::P0, combo).unwrap()],
            );
            assert!(
                (x - y).abs() < 1e-4,
                "root strategy diverged: action {a} combo {combo}: merged {x} vs full {y}"
            );
        }
    }
}

/// In the *unmerged* tree, two isomorphic river branches must converge to
/// suit-permuted copies of one strategy — the symmetry the quotient encodes
/// structurally. Uses the clubs<->diamonds swap that stabilizes the board.
#[test]
#[ignore = "slow unoptimized; CI runs it in release with --include-ignored"]
fn member_branch_matches_suit_permuted_rep_branch() {
    let board = parse_cards("2s 7s Ks 2h");
    let ranges = PerPlayer::new(
        "44,55".parse::<Range>().unwrap(),
        "33,66".parse::<Range>().unwrap(),
    );
    let config = PostflopConfig {
        board,
        ranges: ranges.clone(),
        pot: Chips(2),
        effective_stack: Chips(20),
        streets: PerStreet {
            flop: hu_postflop::test_support::pot_fractions(&[], &[], 0),
            turn: hu_postflop::test_support::pot_fractions(&[], &[], 0),
            river: hu_postflop::test_support::pot_fractions(&[1.0], &[1.0], 1),
        },
        iso_merging: false,
        ..Default::default()
    };
    let game = build_postflop_game(&config, chip_ev());
    let node_info = game.node_info.clone();
    let tags = game.game.tree.tags.clone();
    let mut solver = Solver::<_, F32Storage>::new(game.game, Box::<Dcfr>::default(), Some(64));
    solver.set_par(ParConfig {
        chance_depth: 0,
        min_children: usize::MAX,
    });
    solver.run(64);

    let find = |history: &str| -> hu_engine::NodeId {
        let tag = node_info
            .iter()
            .position(|i| i.history == history)
            .unwrap_or_else(|| panic!("history {history:?} not found")) as u32;
        tags.iter().position(|&t| t == tag).unwrap() as u32
    };
    // Turn checks through; compare the 8c and 8d river branches under the
    // clubs<->diamonds swap ([1, 0, 2, 3] in suit order c, d, h, s).
    let perm: nlh::iso::SuitPerm = [1, 0, 2, 3];
    let node_c = find("xx[8c]");
    let node_d = find("xx[8d]");
    let sig_c = solver.average_strategy_at(node_c);
    let sig_d = solver.average_strategy_at(node_d);
    let hands = &solver.game().evaluator.hands;
    let num_hands = hands.len(Player::P0);
    let num_actions = sig_c.len() / num_hands;
    for a in 0..num_actions {
        for combo in 0..NUM_COMBOS {
            if ranges[Player::P0].weight(combo) == 0.0 {
                continue;
            }
            let x = sig_c[a * num_hands + hands.local(Player::P0, combo).unwrap()];
            let y = sig_d[a * num_hands
                + hands
                    .local(Player::P0, nlh::iso::permute_combo(&perm, combo))
                    .unwrap()];
            assert!(
                (x - y).abs() < 1e-3,
                "branches not suit-symmetric: action {a} combo {combo}: {x} vs {y}"
            );
        }
    }
}

/// The quantized `I16Storage` backend must solve a real postflop tree (not
/// just toy games) to essentially the same equilibrium as `F32Storage`: a
/// small turn-start spot (same board/ranges/turn-only betting shape as
/// `iso_on_off_converge_to_same_value` above, run for far fewer iterations)
/// solved sequentially with each backend must agree on both the expected
/// value and NashConv.
#[test]
#[ignore = "slow unoptimized; CI runs it in release with --include-ignored"]
fn i16_storage_matches_f32_on_small_turn_spot() {
    let board = parse_cards("2s 7s Ks 2h");
    let ranges = PerPlayer::new(
        "44,55".parse::<Range>().unwrap(),
        "33,66".parse::<Range>().unwrap(),
    );
    let config = PostflopConfig {
        board,
        ranges,
        pot: Chips(2),
        effective_stack: Chips(20),
        streets: PerStreet {
            flop: hu_postflop::test_support::pot_fractions(&[], &[], 0),
            turn: hu_postflop::test_support::pot_fractions(&[0.75], &[0.75], 1),
            river: hu_postflop::test_support::pot_fractions(&[], &[], 0),
        },
        ..Default::default()
    };
    let sequential = ParConfig {
        chance_depth: 0,
        min_children: usize::MAX,
    };
    let iters = 100;

    let game_f32 = build_postflop_game(&config, chip_ev());
    let mut solver_f32 =
        Solver::<_, F32Storage>::new(game_f32.game, Box::<Dcfr>::default(), Some(iters));
    solver_f32.set_par(sequential);
    solver_f32.run(iters);

    let game_i16 = build_postflop_game(&config, chip_ev());
    let mut solver_i16 =
        Solver::<_, I16Storage>::new(game_i16.game, Box::<Dcfr>::default(), Some(iters));
    solver_i16.set_par(sequential);
    solver_i16.run(iters);

    let ev_f32 = solver_f32.expected_value(Player::P0);
    let ev_i16 = solver_i16.expected_value(Player::P0);
    assert!(
        (ev_f32 - ev_i16).abs() < 2e-3,
        "expected_value diverged: f32={ev_f32} i16={ev_i16}"
    );

    let expl_f32 = solver_f32.exploitability();
    let expl_i16 = solver_i16.exploitability();
    let nash_conv_f32 = expl_f32[Player::P0] + expl_f32[Player::P1];
    let nash_conv_i16 = expl_i16[Player::P0] + expl_i16[Player::P1];
    assert!(
        (nash_conv_f32 - nash_conv_i16).abs() < 2e-3,
        "NashConv diverged: f32={nash_conv_f32} i16={nash_conv_i16}"
    );
}

/// `raise_fractions` sizes a raise off the pot after a call, independently
/// of `bet_fractions` (which only sizes a bet with no outstanding bet to
/// face) -- reads the action amounts straight off `node_info`, the same
/// history/action-label pattern `clairvoyance_game_matches_closed_form` in
/// `river.rs` uses. Pot 4, `bet_fractions = [0.5]` sizes the root bet to
/// `0.5 * 4 = 2`; facing that bet, `raise_fractions = [1.0]` sizes the
/// raise's additional amount to `1.0 * (pot + 2*bet) = 1.0 * (4 + 4) = 8`,
/// landing the total commitment at `2 + 8 = 10`.
#[test]
fn raise_fractions_size_independently_of_bet_fractions() {
    let board = parse_cards("2c 7d 9h Js Qs");
    let ranges = PerPlayer::new(
        "AA".parse::<Range>().unwrap(),
        "KK".parse::<Range>().unwrap(),
    );
    let config = PostflopConfig {
        board,
        ranges,
        pot: Chips(4),
        effective_stack: Chips(100),
        streets: PerStreet {
            flop: manual_street(Street::Flop, &[], &[], &[], &[], 0),
            turn: manual_street(Street::Turn, &[], &[], &[], &[], 0),
            river: manual_street(Street::River, &[0.5], &[0.5], &[1.0], &[1.0], 2),
        },
        min_bet: Chips(1),
        chip_rounding: nlh::Rounding::Nearest,
        scale: nlh::ChipScale::DEFAULT,
        iso_merging: true,
        track_node_info: true,
        preflop_aggressor: None,
        profile_suit_perms: None,
    };
    let game = build_postflop_game(&config, chip_ev());

    let root = game.node_by_history("").expect("root history");
    let root_tag = game.game.tree.tags[root as usize] as usize;
    assert!(
        game.node_info[root_tag]
            .actions
            .contains(&"bet 2".to_string()),
        "root actions: {:?}",
        game.node_info[root_tag].actions
    );

    let facing_bet = game.node_by_history("r2").expect("facing-bet history");
    let facing_tag = game.game.tree.tags[facing_bet as usize] as usize;
    assert!(
        game.node_info[facing_tag]
            .actions
            .contains(&"raise to 10".to_string()),
        "facing-bet actions: {:?}",
        game.node_info[facing_tag].actions
    );
}

/// When `raise_fractions` equals `bet_fractions`, the tree is identical
/// (same node count, same action amounts) to the pre-split single-list
/// behaviour, since the raise then reuses the bet's own fraction: additional
/// = `0.5 * (pot + 2*bet) = 0.5 * (4 + 4) = 4`, landing the total commitment
/// at `2 + 4 = 6`. A distinct raise fraction (`1.0`, as in the test above)
/// changes that amount but not the tree's shape -- node count depends only
/// on how many distinct fractions each list holds, not their values.
#[test]
fn an_unset_raise_menu_reuses_the_bet_menu() {
    // The pre-`StreetTree` grammar had `oop_raise`/`ip_raise` fall back to
    // `oop`/`ip`, so a config that names only bet sizes still raises with
    // them. Losing that fallback would silently shrink every such tree, so
    // pin it: `None` and an explicit copy of the bet menu must build the
    // same tree, and an explicit empty menu must not.
    let board = parse_cards("2c 7d 9h Js Qs");
    let ranges = PerPlayer::new(
        "AA".parse::<Range>().unwrap(),
        "KK".parse::<Range>().unwrap(),
    );
    let bets = vec![SizeSpec::PotAfterCall { fraction: 0.5 }];
    let build = |oop_raise: Option<Vec<Vec<SizeSpec>>>| {
        let river = from_menus(
            Street::River,
            StreetMenus {
                oop_bet: bets.clone(),
                ip_bet: bets.clone(),
                oop_raise: oop_raise.clone(),
                ip_raise: oop_raise,
                ..Default::default()
            },
        );
        try_memory_usage(&PostflopConfig {
            board: board.clone(),
            ranges: ranges.clone(),
            pot: Chips(10),
            effective_stack: Chips(50),
            streets: PerStreet {
                river,
                ..PerStreet::default()
            },
            ..PostflopConfig::default()
        })
        .unwrap()
    };

    let fallback = build(None);
    let explicit = build(Some(vec![bets.clone()]));
    assert_eq!(
        (fallback.nodes, fallback.terminals),
        (explicit.nodes, explicit.terminals),
        "an unset raise menu must build the same tree as an explicit copy of the bet menu"
    );

    let never = build(Some(Vec::new()));
    assert!(
        never.nodes < fallback.nodes,
        "an explicitly empty raise menu must remove the raise branches: \
         {} vs {}",
        never.nodes,
        fallback.nodes
    );
}

#[test]
fn matching_raise_and_bet_fractions_reproduce_shared_size_tree() {
    let board = parse_cards("2c 7d 9h Js Qs");
    let ranges = PerPlayer::new(
        "AA".parse::<Range>().unwrap(),
        "KK".parse::<Range>().unwrap(),
    );
    // Shared-size street: `oop_raise`/`ip_raise` reuse the same 0.5 pot
    // fraction as `oop_bet`/`ip_bet` in the common-rule fixture.
    let shared_river = hu_postflop::test_support::pot_fractions(&[0.5], &[0.5], 2);
    let shared_config = PostflopConfig {
        board: board.clone(),
        ranges: ranges.clone(),
        pot: Chips(4),
        effective_stack: Chips(100),
        streets: PerStreet {
            flop: StreetTree::default(),
            turn: StreetTree::default(),
            river: shared_river,
        },
        min_bet: Chips(1),
        chip_rounding: nlh::Rounding::Nearest,
        scale: nlh::ChipScale::DEFAULT,
        iso_merging: true,
        track_node_info: true,
        preflop_aggressor: None,
        profile_suit_perms: None,
    };
    let shared_game = build_postflop_game(&shared_config, chip_ev());

    // Distinct-size street: same 0.5 bet menu, but a 1.0 raise menu.
    let distinct_river = manual_street(Street::River, &[0.5], &[0.5], &[1.0], &[1.0], 2);
    let distinct_config = PostflopConfig {
        board,
        ranges,
        pot: Chips(4),
        effective_stack: Chips(100),
        streets: PerStreet {
            flop: StreetTree::default(),
            turn: StreetTree::default(),
            river: distinct_river,
        },
        min_bet: Chips(1),
        chip_rounding: nlh::Rounding::Nearest,
        scale: nlh::ChipScale::DEFAULT,
        iso_merging: true,
        track_node_info: true,
        preflop_aggressor: None,
        profile_suit_perms: None,
    };
    let distinct_game = build_postflop_game(&distinct_config, chip_ev());

    assert_eq!(
        shared_game.game.tree.nodes.len(),
        distinct_game.game.tree.nodes.len(),
        "raise fraction value must not change tree shape"
    );

    let facing_bet = shared_game
        .node_by_history("r2")
        .expect("facing-bet history");
    let facing_tag = shared_game.game.tree.tags[facing_bet as usize] as usize;
    assert!(
        shared_game.node_info[facing_tag]
            .actions
            .contains(&"raise to 6".to_string()),
        "facing-bet actions: {:?}",
        shared_game.node_info[facing_tag].actions
    );
}

// --- New size-literal grammar: raise levels, donk, all-in handling --------

/// `oop_raise`/`ip_raise` index by raise level (index 0 = the street's
/// first raise, deeper levels reuse the last entry): a `"3x"` at level 0
/// must size off the bet it faces, and a distinct `"2.5x"` at level 1 must
/// size off the *raise* it faces, not repeat level 0's multiple.
#[test]
fn raise_levels_apply_distinct_multiples_per_level() {
    let board = parse_cards("2c 7d 9h Js Qs");
    let ranges = PerPlayer::new(
        "AA".parse::<Range>().unwrap(),
        "KK".parse::<Range>().unwrap(),
    );
    let river = from_menus(
        Street::River,
        StreetMenus {
            oop_bet: vec![SizeSpec::ToChips { value: 10 }],
            oop_raise: Some(vec![
                vec![SizeSpec::PreviousBetMultiple { factor: 3.0 }],
                vec![SizeSpec::PreviousBetMultiple { factor: 2.5 }],
            ]),
            ip_raise: Some(vec![
                vec![SizeSpec::PreviousBetMultiple { factor: 3.0 }],
                vec![SizeSpec::PreviousBetMultiple { factor: 2.5 }],
            ]),
            aggression_limit: 3,
            ..Default::default()
        },
    );
    let config = PostflopConfig {
        board,
        ranges,
        pot: Chips(4),
        effective_stack: Chips(1000),
        streets: PerStreet {
            flop: StreetTree::default(),
            turn: StreetTree::default(),
            river,
        },
        min_bet: Chips(1),
        chip_rounding: nlh::Rounding::Nearest,
        scale: nlh::ChipScale::DEFAULT,
        iso_merging: true,
        track_node_info: true,
        preflop_aggressor: None,
        profile_suit_perms: None,
    };
    let game = build_postflop_game(&config, chip_ev());

    // Level 0 (the street's first raise, facing OOP's opening 10-chip bet):
    // "3x" of the bet, i.e. 30.
    let facing_bet = game.node_by_history("r10").expect("facing-bet history");
    let tag = game.game.tree.tags[facing_bet as usize] as usize;
    assert!(
        game.node_info[tag]
            .actions
            .contains(&"raise to 30".to_string()),
        "level 0 should apply 3x the bet: {:?}",
        game.node_info[tag].actions
    );

    // Level 1 (the second raise, facing IP's 30-chip raise): "2.5x" of the
    // raise (75), not level 0's "3x" (which would give 90).
    let facing_reraise = game
        .node_by_history("r10r30")
        .expect("facing-reraise history");
    let tag = game.game.tree.tags[facing_reraise as usize] as usize;
    assert!(
        game.node_info[tag]
            .actions
            .contains(&"raise to 75".to_string()),
        "level 1 should apply 2.5x the raise it faces: {:?}",
        game.node_info[tag].actions
    );
    assert!(
        !game.node_info[tag]
            .actions
            .contains(&"raise to 90".to_string()),
        "level 1 must not reuse level 0's 3x multiple: {:?}",
        game.node_info[tag].actions
    );
}

/// `oop_donk` gates OOP's opening menu on a street whose previous street's
/// last aggressor was IP: an empty donk menu (`Some(vec![])`) removes OOP's
/// bet from that turn node, while the same turn node (reached after the flop
/// checked through instead) keeps OOP's ordinary `oop_bet` menu, since
/// `previous_aggressor` is `None` there.
#[test]
fn donk_menu_controls_oop_opening_action_after_a_called_ip_bet() {
    let board = parse_cards("2s 7d 9h");
    let ranges = PerPlayer::new(
        "AsAh".parse::<Range>().unwrap(),
        "KdKc".parse::<Range>().unwrap(),
    );
    let flop = from_menus(
        Street::Flop,
        StreetMenus {
            ip_bet: vec![SizeSpec::PotAfterCall { fraction: 0.5 }],
            aggression_limit: 1,
            ..Default::default()
        },
    );
    let turn = from_menus(
        Street::Turn,
        StreetMenus {
            oop_bet: vec![SizeSpec::ToChips { value: 5 }],
            oop_donk: Some(Vec::new()),
            aggression_limit: 1,
            ..Default::default()
        },
    );
    let config = PostflopConfig {
        board,
        ranges,
        pot: Chips(2),
        effective_stack: Chips(100),
        streets: PerStreet {
            flop,
            turn,
            river: StreetTree::default(),
        },
        min_bet: Chips(1),
        chip_rounding: nlh::Rounding::Nearest,
        scale: nlh::ChipScale::DEFAULT,
        iso_merging: true,
        track_node_info: true,
        preflop_aggressor: None,
        profile_suit_perms: None,
    };
    let game = build_postflop_game(&config, chip_ev());

    // IP bet the flop (root check "x", IP bets to 1, OOP calls: "xr1c"),
    // then a turn card deals: `previous_aggressor = Some(IP)`, so the empty
    // donk menu applies and OOP's turn node must offer only "check". The
    // history must be exactly "xr1c[Xy]" (8 chars) -- a bare prefix/suffix
    // match would also catch a deeper river-entry node reached after the
    // turn itself checks through (e.g. "xr1c[Xy]xx[Ab]"), which has its own
    // (empty, default) menu and would make this assertion pass for the
    // wrong reason.
    let donked_node = game
        .node_info
        .iter()
        .find(|info| info.history.starts_with("xr1c[") && info.history.len() == 8)
        .unwrap_or_else(|| {
            panic!(
                "expected a turn node after a called IP flop bet: {:?}",
                game.node_info
                    .iter()
                    .map(|i| &i.history)
                    .collect::<Vec<_>>()
            )
        });
    assert_eq!(
        donked_node.actions,
        vec!["check".to_string()],
        "an empty donk menu must remove OOP's bet: {:?}",
        donked_node.actions
    );

    // Flop checked through ("xx"): `previous_aggressor = None`, so OOP's
    // turn node keeps its ordinary bet menu. Same exact-length guard as
    // above: "xx[Xy]" is 6 chars.
    let checked_node = game
        .node_info
        .iter()
        .find(|info| info.history.starts_with("xx[") && info.history.len() == 6)
        .unwrap_or_else(|| panic!("expected a turn node after a flop check-check"));
    assert!(
        checked_node.actions.contains(&"bet 5".to_string()),
        "a checked-through flop must not suppress OOP's turn bet menu: {:?}",
        checked_node.actions
    );
}

/// A leading `add bet [a]` adds exactly one extra all-in action alongside a
/// sized menu that has room below the maximum, but does not duplicate the
/// all-in target when a sized entry already resolves to it.
#[test]
fn allin_rule_adds_one_action_without_duplicating_an_already_allin_size() {
    let board = parse_cards("2c 7d 9h Js Qs");
    let ranges = PerPlayer::new(
        "AA".parse::<Range>().unwrap(),
        "KK".parse::<Range>().unwrap(),
    );
    let with_room = from_menus(
        Street::River,
        StreetMenus {
            oop_bet: vec![SizeSpec::StackFraction { fraction: 0.5 }],
            allin_first: true,
            aggression_limit: 1,
            ..Default::default()
        },
    );
    let config_a = PostflopConfig {
        board: board.clone(),
        ranges: ranges.clone(),
        pot: Chips(2),
        effective_stack: Chips(10),
        streets: PerStreet {
            flop: StreetTree::default(),
            turn: StreetTree::default(),
            river: with_room,
        },
        min_bet: Chips(1),
        chip_rounding: nlh::Rounding::Nearest,
        scale: nlh::ChipScale::DEFAULT,
        iso_merging: true,
        track_node_info: true,
        preflop_aggressor: None,
        profile_suit_perms: None,
    };
    let game_a = build_postflop_game(&config_a, chip_ev());
    let root_a = game_a.node_by_history("").expect("root history");
    let tag_a = game_a.game.tree.tags[root_a as usize] as usize;
    assert_eq!(
        game_a.node_info[tag_a].actions,
        vec![
            "check".to_string(),
            "bet 5".to_string(),
            "bet 10".to_string(),
        ],
        "the all-in rule should add exactly one extra all-in action: {:?}",
        game_a.node_info[tag_a].actions
    );

    let already_allin = from_menus(
        Street::River,
        StreetMenus {
            oop_bet: vec![SizeSpec::StackFraction { fraction: 1.0 }],
            allin_first: true,
            aggression_limit: 1,
            ..Default::default()
        },
    );
    let config_b = PostflopConfig {
        board,
        ranges,
        pot: Chips(2),
        effective_stack: Chips(10),
        streets: PerStreet {
            flop: StreetTree::default(),
            turn: StreetTree::default(),
            river: already_allin,
        },
        min_bet: Chips(1),
        chip_rounding: nlh::Rounding::Nearest,
        scale: nlh::ChipScale::DEFAULT,
        iso_merging: true,
        track_node_info: true,
        preflop_aggressor: None,
        profile_suit_perms: None,
    };
    let game_b = build_postflop_game(&config_b, chip_ev());
    let root_b = game_b.node_by_history("").expect("root history");
    let tag_b = game_b.game.tree.tags[root_b as usize] as usize;
    assert_eq!(
        game_b.node_info[tag_b].actions,
        vec!["check".to_string(), "bet 10".to_string()],
        "an already-all-in size must not be duplicated by the all-in rule: {:?}",
        game_b.node_info[tag_b].actions
    );
}

/// A raise proposal that resolves under the minimum full raise is bumped up
/// to it rather than standing as an illegal short raise.
#[test]
fn sub_minimum_raise_is_bumped_to_the_minimum_full_raise() {
    let board = parse_cards("2c 7d 9h Js Qs");
    let ranges = PerPlayer::new(
        "AA".parse::<Range>().unwrap(),
        "KK".parse::<Range>().unwrap(),
    );
    // OOP opens for 2 (a literal `ToChips`, so `min_bet`'s default of 1 has
    // no effect on the open itself): the facing node's `last_full_raise` is
    // then 2, and the minimum full raise is `bet_to_match(2) +
    // last_full_raise(2) = 4`. IP's raise menu proposes a 20% pot-after-call
    // raise, which resolves to 3 -- under the minimum -- so it must be
    // bumped up to 4 rather than standing as its own action.
    let river = from_menus(
        Street::River,
        StreetMenus {
            oop_bet: vec![SizeSpec::ToChips { value: 2 }],
            ip_raise: Some(vec![vec![SizeSpec::PotAfterCall { fraction: 0.2 }]]),
            aggression_limit: 2,
            ..Default::default()
        },
    );
    let config = PostflopConfig {
        board,
        ranges,
        pot: Chips(2),
        effective_stack: Chips(100),
        streets: PerStreet {
            flop: StreetTree::default(),
            turn: StreetTree::default(),
            river,
        },
        min_bet: Chips(1),
        chip_rounding: nlh::Rounding::Nearest,
        scale: nlh::ChipScale::DEFAULT,
        iso_merging: true,
        track_node_info: true,
        preflop_aggressor: None,
        profile_suit_perms: None,
    };
    let game = build_postflop_game(&config, chip_ev());
    let facing_bet = game.node_by_history("r2").expect("facing-bet history");
    let tag = game.game.tree.tags[facing_bet as usize] as usize;
    assert!(
        game.node_info[tag]
            .actions
            .contains(&"raise to 4".to_string()),
        "a sub-minimum raise proposal must be bumped to the minimum full raise: {:?}",
        game.node_info[tag].actions
    );
    assert!(
        !game.node_info[tag]
            .actions
            .contains(&"raise to 3".to_string()),
        "the sub-minimum raw target must not survive alongside the bumped one: {:?}",
        game.node_info[tag].actions
    );
}

/// `min_bet` is the smallest legal opening bet: a config with `min_bet =
/// Chips(5)` bumps a 3-chip opening proposal up to 5 rather than opening
/// for less.
#[test]
fn min_bet_refuses_to_open_below_its_own_value() {
    let board = parse_cards("2c 7d 9h Js Qs");
    let ranges = PerPlayer::new(
        "AA".parse::<Range>().unwrap(),
        "KK".parse::<Range>().unwrap(),
    );
    let river = from_menus(
        Street::River,
        StreetMenus {
            oop_bet: vec![SizeSpec::ToChips { value: 3 }],
            aggression_limit: 1,
            ..Default::default()
        },
    );
    let config = PostflopConfig {
        board,
        ranges,
        pot: Chips(2),
        effective_stack: Chips(100),
        streets: PerStreet {
            flop: StreetTree::default(),
            turn: StreetTree::default(),
            river,
        },
        min_bet: Chips(5),
        chip_rounding: nlh::Rounding::Nearest,
        scale: nlh::ChipScale::DEFAULT,
        iso_merging: true,
        track_node_info: true,
        preflop_aggressor: None,
        profile_suit_perms: None,
    };
    let game = build_postflop_game(&config, chip_ev());
    let root = game.node_by_history("").expect("root history");
    let tag = game.game.tree.tags[root as usize] as usize;
    assert_eq!(
        game.node_info[tag].actions,
        vec!["check".to_string(), "bet 5".to_string()],
        "an opening bet below min_bet must be bumped up to min_bet: {:?}",
        game.node_info[tag].actions
    );
}

/// An odd starting pot builds and solves like any other; its chip-EV
/// terminal payoffs match the even pot one chip larger exactly (both round
/// the shared floor/ceil split the same way once the extra chip is
/// absorbed), and exceed the even pot one chip smaller by exactly 1.
#[test]
fn odd_pot_terminal_payoffs_match_the_neighboring_even_pots() {
    // Deterministic showdown, no betting at all: P0 (the full house board's
    // Aces) always wins, so its chip-EV payoff is exactly `pot -
    // oop_share`, i.e. the amount contributed by IP. `oop_share = pot / 2`
    // (floor) regardless of parity, so an odd pot and the even pot one chip
    // *larger* both give IP the same ceil share -- while the even pot one
    // chip *smaller* gives IP one less chip, dropping P0's EV by exactly 1.
    let board = parse_cards("Ks Kh Kd 2c 2d");
    let ranges = PerPlayer::new(
        "AA".parse::<Range>().unwrap(),
        "QQ".parse::<Range>().unwrap(),
    );
    let ev_for_pot = |pot: u32| -> f64 {
        let config = PostflopConfig {
            board: board.clone(),
            ranges: ranges.clone(),
            pot: Chips(pot),
            effective_stack: Chips(100),
            streets: PerStreet {
                flop: StreetTree::default(),
                turn: StreetTree::default(),
                river: StreetTree::default(),
            },
            min_bet: Chips(1),
            chip_rounding: nlh::Rounding::Nearest,
            scale: nlh::ChipScale::DEFAULT,
            iso_merging: true,
            track_node_info: true,
            preflop_aggressor: None,
            profile_suit_perms: None,
        };
        let game = build_postflop_game(&config, chip_ev());
        let mut solver = Solver::<_, F32Storage>::new(game.game, Box::<Dcfr>::default(), Some(1));
        solver.run(1);
        solver.expected_value(Player::P0)
    };

    let ev_odd = ev_for_pot(7);
    let ev_smaller_even = ev_for_pot(6);
    let ev_larger_even = ev_for_pot(8);

    assert!(
        (ev_odd - ev_larger_even).abs() < 1e-6,
        "odd pot 7 (OOP=3/IP=4) should match even pot 8's EV (OOP=4/IP=4): \
         {ev_odd} vs {ev_larger_even}"
    );
    assert!(
        (ev_odd - ev_smaller_even - 1.0).abs() < 1e-6,
        "odd pot 7 should exceed even pot 6's EV (OOP=3/IP=3) by exactly 1 chip: \
         {ev_odd} vs {ev_smaller_even}"
    );
}

/// A history round trip through `viewer::river_entry_state` using the `r`
/// compact-history token (not the pre-rename `b`): a bet *and* a raise both
/// emit `r{to}` tokens, and replaying that exact history reconstructs the
/// same pot/effective-stack the trunk itself carried into the river.
#[test]
fn history_round_trip_uses_r_tokens_through_river_entry_state() {
    let board = parse_cards("2s 7s Ks 2h");
    let ranges = PerPlayer::new(
        "44,55".parse::<Range>().unwrap(),
        "33,66".parse::<Range>().unwrap(),
    );
    let config = PostflopConfig {
        board,
        ranges,
        pot: Chips(2),
        effective_stack: Chips(20),
        streets: PerStreet {
            flop: StreetTree::default(),
            turn: hu_postflop::test_support::pot_fractions(&[0.75], &[0.75], 2),
            river: StreetTree::default(),
        },
        min_bet: Chips(1),
        chip_rounding: nlh::Rounding::Nearest,
        scale: nlh::ChipScale::DEFAULT,
        iso_merging: true,
        track_node_info: true,
        preflop_aggressor: None,
        profile_suit_perms: None,
    };
    let game = build_postflop_game(&config, chip_ev());

    // OOP bets 2 ("r2"), IP raises to 7 ("r7"), OOP calls ("c"): the
    // river-entry history is "r2r7c[Xy]" for whichever card the chance node
    // deals -- both the opening bet and the raise answering it use `r`.
    let entry = game
        .node_info
        .iter()
        .find(|info| info.history.starts_with("r2r7c[") && info.history.ends_with(']'))
        .unwrap_or_else(|| {
            panic!(
                "expected a river-entry node at \"r2r7c[..]\": {:?}",
                game.node_info
                    .iter()
                    .map(|i| &i.history)
                    .collect::<Vec<_>>()
            )
        });

    let state = hu_postflop::river_entry_state(&config, &entry.history)
        .unwrap_or_else(|e| panic!("replay failed for history {:?}: {e}", entry.history));

    // c = 7 (both players' turn-street contribution once the raise is
    // called): pot' = trunk.pot(2) + 2*7 = 16, eff' = trunk.stack(20) - 7 = 13.
    assert_eq!(state.pot, Chips(16));
    assert_eq!(state.effective_stack, Chips(13));
    assert_eq!(state.board.len(), 5);
    assert!(
        game.node_by_history(&entry.history).is_some(),
        "the replayed history must resolve back to a real node in the trunk"
    );
}

/// The root is a node like any other: values read at node 0 against the
/// root ranges must aggregate to exactly what `expected_value` reports.
/// This is what lets `export ev` answer any node with the same primitive
/// the root EV already uses.
#[test]
fn per_node_values_at_the_root_agree_with_the_root_expected_value() {
    let board = parse_cards("2c 7d 9h Js Qs");
    let ranges = PerPlayer::new(
        "22+,A2s+".parse::<Range>().unwrap(),
        "22+,A2s+".parse::<Range>().unwrap(),
    );
    let config = PostflopConfig {
        board,
        ranges,
        pot: Chips(20),
        effective_stack: Chips(80),
        streets: PerStreet {
            river: hu_postflop::test_support::pot_fractions(&[0.5], &[0.5], 2),
            ..PerStreet::default()
        },
        ..PostflopConfig::default()
    };
    let pipeline = PayoffPipeline {
        rake: &NoRake,
        utility: &ChipEv,
    };
    let game = build_postflop_game(&config, pipeline);
    let mut solver = Solver::<_, F32Storage>::new(game.game, Box::<Dcfr>::default(), Some(64));
    solver.run(64);

    let root_ranges = &solver.game().root_ranges;
    for player in Player::BOTH {
        let reach = PerPlayer::new(
            root_ranges[Player::P0].as_slice(),
            root_ranges[Player::P1].as_slice(),
        );
        let values = solver.expected_values_at(0, player, reach);
        let own = &root_ranges[player];
        let total: f64 = own
            .iter()
            .zip(&values)
            .map(|(&r, &v)| r as f64 * v as f64)
            .sum();
        let aggregated = total / solver.game().normalizer;
        let expected = solver.expected_value(player);
        assert!(
            (aggregated - expected).abs() < 1e-6,
            "player {player:?}: per-node {aggregated} vs root {expected}"
        );
    }

    // And a best response is never worse than the profile it answers.
    let reach = PerPlayer::new(
        root_ranges[Player::P0].as_slice(),
        root_ranges[Player::P1].as_slice(),
    );
    let ev = solver.expected_values_at(0, Player::P0, reach);
    let br = solver.best_response_values_at(0, Player::P0, reach);
    for (hand, (&value, &best)) in ev.iter().zip(&br).enumerate() {
        assert!(
            best >= value - 1e-4,
            "hand {hand}: br {best} below profile value {value}"
        );
    }
}

/// A node's recorded contribution is what re-bases its counterfactual
/// values onto the subgame-start basis, so it has to be the real total —
/// starting-pot share included — and the two sides have to sum to the pot
/// at that node.
#[test]
fn node_info_records_the_pot_contribution_at_each_node() {
    let board = parse_cards("2c 7d 9h Js Qs");
    let ranges = PerPlayer::new(
        "AA".parse::<Range>().unwrap(),
        "KK".parse::<Range>().unwrap(),
    );
    let config = PostflopConfig {
        board,
        ranges,
        pot: Chips(20),
        effective_stack: Chips(80),
        streets: PerStreet {
            river: hu_postflop::test_support::pot_fractions(&[0.5], &[0.5], 2),
            ..PerStreet::default()
        },
        ..PostflopConfig::default()
    };
    let pipeline = PayoffPipeline {
        rake: &NoRake,
        utility: &ChipEv,
    };
    let game = build_postflop_game(&config, pipeline);

    let root = game
        .node_info
        .iter()
        .find(|info| info.history.is_empty())
        .expect("root node info");
    assert_eq!(root.contrib[Player::P0], Chips(10));
    assert_eq!(root.contrib[Player::P1], Chips(10));
    assert_eq!(root.street, nlh::Street::River);

    // After OOP bets 10 (50% of a 20 pot) the pot at that node is 30.
    let faced = game
        .node_info
        .iter()
        .find(|info| info.history == "r10")
        .expect("node after a 10 bet");
    assert_eq!(faced.contrib[Player::P0], Chips(20));
    assert_eq!(faced.contrib[Player::P1], Chips(10));

    for info in &game.node_info {
        if info.history == "<untagged>" {
            continue;
        }
        let pot = info.contrib[Player::P0] + info.contrib[Player::P1];
        assert!(
            pot >= config.pot,
            "history {:?}: pot {pot} below the starting pot",
            info.history
        );
    }
}

// --- Internal tree-script rule application (public dialect: docs/nlh-input-v1.jp.md §9).

#[test]
fn tree_script_effect_add_appends_a_wager_candidate() {
    let river = StreetTree {
        nlh_rules: hu_postflop::test_support::street_rules(vec![Rule {
            street: Street::River,
            condition: Condition::Const(true),
            effect: Effect::Add,
            action: Some(ActionKind::Bet),
            sizes: vec![SizeSpec::ToChips { value: 5 }],
        }]),
    };
    let game = build_postflop_game(&river_only_config(river), chip_ev());
    let root = game.node_by_history("").expect("root history");
    let tag = game.game.tree.tags[root as usize] as usize;
    assert_eq!(
        game.node_info[tag].actions,
        vec!["check".to_string(), "bet 5".to_string()],
        "add must append the sized wager to the base action list: {:?}",
        game.node_info[tag].actions
    );
}

#[test]
fn tree_script_effect_remove_strips_every_wager_of_that_kind() {
    let river = StreetTree {
        nlh_rules: hu_postflop::test_support::street_rules(vec![
            Rule {
                street: Street::River,
                condition: Condition::Const(true),
                effect: Effect::Add,
                action: Some(ActionKind::Bet),
                sizes: vec![SizeSpec::ToChips { value: 5 }],
            },
            Rule {
                street: Street::River,
                condition: Condition::Const(true),
                effect: Effect::Remove,
                action: Some(ActionKind::Bet),
                sizes: vec![],
            },
        ]),
    };
    let game = build_postflop_game(&river_only_config(river), chip_ev());
    let root = game.node_by_history("").expect("root history");
    let tag = game.game.tree.tags[root as usize] as usize;
    assert_eq!(
        game.node_info[tag].actions,
        vec!["check".to_string()],
        "remove must strip every wager of its action kind: {:?}",
        game.node_info[tag].actions
    );
}

#[test]
fn tree_script_effect_replace_swaps_the_wager_menu() {
    let river = StreetTree {
        nlh_rules: hu_postflop::test_support::street_rules(vec![
            Rule {
                street: Street::River,
                condition: Condition::Const(true),
                effect: Effect::Add,
                action: Some(ActionKind::Bet),
                sizes: vec![SizeSpec::ToChips { value: 5 }],
            },
            Rule {
                street: Street::River,
                condition: Condition::Const(true),
                effect: Effect::Replace,
                action: Some(ActionKind::Bet),
                sizes: vec![SizeSpec::ToChips { value: 8 }],
            },
        ]),
    };
    let game = build_postflop_game(&river_only_config(river), chip_ev());
    let root = game.node_by_history("").expect("root history");
    let tag = game.game.tree.tags[root as usize] as usize;
    assert_eq!(
        game.node_info[tag].actions,
        vec!["check".to_string(), "bet 8".to_string()],
        "replace must drop the earlier wager and offer only its own sizes: {:?}",
        game.node_info[tag].actions
    );
}

#[test]
fn tree_script_effect_force_drops_fold_check_and_call_too() {
    let river = StreetTree {
        nlh_rules: hu_postflop::test_support::street_rules(vec![Rule {
            street: Street::River,
            condition: Condition::Truth(TreeVar::Unopened),
            effect: Effect::Force,
            action: Some(ActionKind::Bet),
            sizes: vec![SizeSpec::ToChips { value: 8 }],
        }]),
    };
    let game = build_postflop_game(&river_only_config(river), chip_ev());
    let root = game.node_by_history("").expect("root history");
    let tag = game.game.tree.tags[root as usize] as usize;
    assert_eq!(
        game.node_info[tag].actions,
        vec!["bet 8".to_string()],
        "force must replace the whole action list, check included: {:?}",
        game.node_info[tag].actions
    );
}

#[test]
fn tree_script_effect_checkdown_keeps_only_check() {
    let river = StreetTree {
        nlh_rules: hu_postflop::test_support::street_rules(vec![
            Rule {
                street: Street::River,
                condition: Condition::Const(true),
                effect: Effect::Add,
                action: Some(ActionKind::Bet),
                sizes: vec![SizeSpec::ToChips { value: 5 }],
            },
            Rule {
                street: Street::River,
                condition: Condition::Const(true),
                effect: Effect::Checkdown,
                action: None,
                sizes: vec![],
            },
        ]),
    };
    let game = build_postflop_game(&river_only_config(river), chip_ev());
    let root = game.node_by_history("").expect("root history");
    let tag = game.game.tree.tags[root as usize] as usize;
    assert_eq!(
        game.node_info[tag].actions,
        vec!["check".to_string()],
        "checkdown must remove every action except check: {:?}",
        game.node_info[tag].actions
    );
}

/// Adding raise candidates at a node with no outstanding bet changes nothing.
#[test]
fn tree_script_rule_action_kind_mismatch_is_inert() {
    let river = StreetTree {
        nlh_rules: hu_postflop::test_support::street_rules(vec![Rule {
            street: Street::River,
            condition: Condition::Const(true),
            effect: Effect::Add,
            action: Some(ActionKind::Raise),
            sizes: vec![SizeSpec::ToChips { value: 9 }],
        }]),
    };
    let mut config = river_only_config(river);
    let game = build_postflop_game(&config, chip_ev());
    let root = game.node_by_history("").expect("root history");
    let tag = game.game.tree.tags[root as usize] as usize;
    assert_eq!(
        game.node_info[tag].actions,
        vec!["check".to_string()],
        "a raise-kind rule must be inert at a bet-kind node: {:?}",
        game.node_info[tag].actions
    );

    // Force replaces the entire common-input menu even when that action has
    // no legal candidates. Both walkers must reject the resulting empty node.
    config.streets.river.nlh_rules.rules[0].effect = Effect::Force;
    let build_error = hu_postflop::try_build_postflop_game(&config, chip_ev())
        .err()
        .expect("forcing unavailable raise candidates must reject construction");
    assert_eq!(
        build_error,
        hu_postflop::TreeBuildError::EmptyMenu {
            street: Street::River,
            player: Player::P0,
        }
    );
    assert_eq!(
        hu_postflop::try_memory_usage(&config).unwrap_err(),
        build_error
    );
}

/// Common-input rules reject empty menus instead of inventing fallback actions.
#[test]
fn tree_script_emptying_a_node_is_rejected() {
    // (a) `force` with an empty size menu leaves no legal action.
    let no_room = StreetTree {
        nlh_rules: hu_postflop::test_support::street_rules(vec![Rule {
            street: Street::River,
            condition: Condition::Const(true),
            effect: Effect::Force,
            action: Some(ActionKind::Bet),
            sizes: vec![],
        }]),
    };
    let config = river_only_config(no_room);
    let build_error = hu_postflop::try_build_postflop_game(&config, chip_ev())
        .err()
        .expect("empty menu must reject construction");
    assert_eq!(
        build_error,
        hu_postflop::TreeBuildError::EmptyMenu {
            street: Street::River,
            player: Player::P0,
        }
    );
    assert_eq!(
        hu_postflop::try_memory_usage(&config).unwrap_err(),
        build_error
    );

    // (b) `remove`, after an earlier `force` already dropped check: nothing
    // is left at all once the forced wager is also removed.
    let force_then_remove = StreetTree {
        nlh_rules: hu_postflop::test_support::street_rules(vec![
            Rule {
                street: Street::River,
                condition: Condition::Const(true),
                effect: Effect::Force,
                action: Some(ActionKind::Bet),
                sizes: vec![SizeSpec::ToChips { value: 5 }],
            },
            Rule {
                street: Street::River,
                condition: Condition::Const(true),
                effect: Effect::Remove,
                action: Some(ActionKind::Bet),
                sizes: vec![],
            },
        ]),
    };
    let config = river_only_config(force_then_remove);
    let build_error = hu_postflop::try_build_postflop_game(&config, chip_ev())
        .err()
        .expect("removing the forced menu must reject construction");
    assert_eq!(
        build_error,
        hu_postflop::TreeBuildError::EmptyMenu {
            street: Street::River,
            player: Player::P0,
        }
    );
    assert_eq!(
        hu_postflop::try_memory_usage(&config).unwrap_err(),
        build_error
    );

    // (c) `checkdown` facing a bet selects fold.
    let bet_then_checkdown = StreetTree {
        nlh_rules: hu_postflop::test_support::street_rules(vec![
            Rule {
                street: Street::River,
                condition: Condition::Const(true),
                effect: Effect::Add,
                action: Some(ActionKind::Bet),
                sizes: vec![SizeSpec::ToChips { value: 5 }],
            },
            Rule {
                street: Street::River,
                condition: Condition::Compare {
                    var: TreeVar::Aggressions,
                    op: CmpOp::Ge,
                    value: Literal::Number(1.0),
                },
                effect: Effect::Checkdown,
                action: None,
                sizes: vec![],
            },
        ]),
    };
    let game = build_postflop_game(&river_only_config(bet_then_checkdown), chip_ev());
    let facing_bet = game.node_by_history("r5").expect("facing-bet history");
    let tag = game.game.tree.tags[facing_bet as usize] as usize;
    assert_eq!(
        game.node_info[tag].actions,
        vec!["fold".to_string()],
        "checkdown facing a bet must select fold: {:?}",
        game.node_info[tag].actions
    );
}

/// `preflop_aggressor` seeds the starting street's `previous_aggressor`:
/// the aggressor's own node sees `cbet`, the other player's node (reached
/// after a check, still at `aggressions == 0`) sees `donk`, and with no
/// preflop aggressor at all neither ever fires.
#[test]
fn tree_script_preflop_aggressor_drives_cbet_and_donk() {
    let river = StreetTree {
        nlh_rules: hu_postflop::test_support::street_rules(vec![
            Rule {
                street: Street::River,
                condition: Condition::Truth(TreeVar::Cbet),
                effect: Effect::Add,
                action: Some(ActionKind::Bet),
                sizes: vec![SizeSpec::ToChips { value: 5 }],
            },
            Rule {
                street: Street::River,
                condition: Condition::Truth(TreeVar::Donk),
                effect: Effect::Add,
                action: Some(ActionKind::Bet),
                sizes: vec![SizeSpec::ToChips { value: 7 }],
            },
        ]),
    };
    let build = |preflop_aggressor: Option<Player>| {
        let mut config = river_only_config(river.clone());
        config.preflop_aggressor = preflop_aggressor;
        build_postflop_game(&config, chip_ev())
    };
    let actions_at = |game: &hu_postflop::PostflopGame, history: &str| -> Vec<String> {
        let id = game.node_by_history(history).expect("node history");
        let tag = game.game.tree.tags[id as usize] as usize;
        game.node_info[tag].actions.clone()
    };

    // P0 (OOP, root) was the preflop aggressor: root sees cbet, and P1's
    // node after P0 checks (still aggressions == 0) sees donk.
    let game = build(Some(Player::P0));
    assert_eq!(
        actions_at(&game, ""),
        vec!["check".to_string(), "bet 5".to_string()],
        "the preflop aggressor's own node must see cbet"
    );
    assert_eq!(
        actions_at(&game, "x"),
        vec!["check".to_string(), "bet 7".to_string()],
        "the other player's node must see donk"
    );

    // P1 (IP) was the preflop aggressor: cbet/donk swap sides.
    let game = build(Some(Player::P1));
    assert_eq!(
        actions_at(&game, ""),
        vec!["check".to_string(), "bet 7".to_string()],
        "the non-aggressor's own node must see donk"
    );
    assert_eq!(
        actions_at(&game, "x"),
        vec!["check".to_string(), "bet 5".to_string()],
        "the preflop aggressor's node must see cbet"
    );

    // No preflop aggressor at all: neither variable is ever true.
    let game = build(None);
    assert_eq!(
        actions_at(&game, ""),
        vec!["check".to_string()],
        "with no preflop aggressor, cbet must never fire"
    );
    assert_eq!(
        actions_at(&game, "x"),
        vec!["check".to_string()],
        "with no preflop aggressor, donk must never fire"
    );
}

/// A board predicate (`paired`) selects a different action list on
/// different turn runouts of the same flop, specialized once per dealt
/// board rather than reused across every card.
#[test]
fn tree_script_board_predicate_selects_different_menus_on_different_runouts() {
    let turn = StreetTree {
        nlh_rules: hu_postflop::test_support::street_rules(vec![Rule {
            street: Street::Turn,
            condition: Condition::Truth(TreeVar::Paired),
            effect: Effect::Add,
            action: Some(ActionKind::Bet),
            sizes: vec![SizeSpec::ToChips { value: 9 }],
        }]),
    };
    let config = PostflopConfig {
        board: parse_cards("2c 7d 9h"),
        ranges: PerPlayer::new(
            "AsAh".parse::<Range>().unwrap(),
            "QdQc".parse::<Range>().unwrap(),
        ),
        pot: Chips(4),
        effective_stack: Chips(100),
        streets: PerStreet {
            flop: StreetTree::default(),
            turn,
            river: StreetTree::default(),
        },
        min_bet: Chips(1),
        chip_rounding: nlh::Rounding::Nearest,
        scale: nlh::ChipScale::DEFAULT,
        iso_merging: false,
        track_node_info: true,
        preflop_aggressor: None,
        profile_suit_perms: None,
    };
    let game = build_postflop_game(&config, chip_ev());

    // "2h" pairs the flop's "2c": the turn's `paired` predicate fires.
    let paired_turn = game.node_by_history("xx[2h]").expect("paired turn history");
    let tag = game.game.tree.tags[paired_turn as usize] as usize;
    assert!(
        game.node_info[tag].actions.contains(&"bet 9".to_string()),
        "a paired runout must offer the predicate-gated bet: {:?}",
        game.node_info[tag].actions
    );

    // "Ks" does not pair the board: the predicate must not fire.
    let unpaired_turn = game
        .node_by_history("xx[Ks]")
        .expect("unpaired turn history");
    let tag = game.game.tree.tags[unpaired_turn as usize] as usize;
    assert_eq!(
        game.node_info[tag].actions,
        vec!["check".to_string()],
        "an unpaired runout must not offer the predicate-gated bet: {:?}",
        game.node_info[tag].actions
    );
}

/// A tiny multi-street config exercising `PostflopGame::rule_hits` /
/// `MemoryEstimate::rule_hits`: flop has two rules -- an OOP bet rule
/// (`!in_position`) that must match the flop's very first decision (P0
/// always acts first), and a raise rule nested under a contradiction
/// (`aggressions == 0 && aggressions == 1`) that can never be true -- the
/// exact "never fires" shape a nested `when` can produce (see
/// `docs/nlh-input-v1.jp.md`'s unused-rule warning definition).
/// Turn has one rule, `Condition::Const(false)`,
/// deliberately never true. Single-combo ranges disjoint from the board
/// keep the build small enough to run without `#[ignore]`.
fn rule_hits_fixture() -> PostflopConfig {
    let flop_rules = vec![
        Rule {
            street: Street::Flop,
            condition: not(Condition::Truth(TreeVar::InPosition)),
            effect: Effect::Add,
            action: Some(ActionKind::Bet),
            sizes: vec![SizeSpec::PotAfterCall { fraction: 0.5 }],
        },
        Rule {
            street: Street::Flop,
            condition: and(
                Condition::Compare {
                    var: TreeVar::Aggressions,
                    op: CmpOp::Eq,
                    value: Literal::Number(0.0),
                },
                Condition::Compare {
                    var: TreeVar::Aggressions,
                    op: CmpOp::Eq,
                    value: Literal::Number(1.0),
                },
            ),
            effect: Effect::Add,
            action: Some(ActionKind::Raise),
            sizes: vec![SizeSpec::PreviousBetMultiple { factor: 2.0 }],
        },
    ];
    let turn_rules = vec![Rule {
        street: Street::Turn,
        condition: Condition::Const(false),
        effect: Effect::Add,
        action: Some(ActionKind::Bet),
        sizes: vec![SizeSpec::PotAfterCall { fraction: 0.5 }],
    }];
    PostflopConfig {
        board: parse_cards("2s 7d 9h"),
        ranges: PerPlayer::new(
            "AsAh".parse::<Range>().unwrap(),
            "KdKc".parse::<Range>().unwrap(),
        ),
        pot: Chips(4),
        effective_stack: Chips(40),
        streets: PerStreet {
            flop: StreetTree {
                nlh_rules: hu_postflop::test_support::street_rules(flop_rules),
            },
            turn: StreetTree {
                nlh_rules: hu_postflop::test_support::street_rules(turn_rules),
            },
            river: StreetTree::default(),
        },
        min_bet: Chips(1),
        chip_rounding: nlh::Rounding::Nearest,
        scale: nlh::ChipScale::DEFAULT,
        iso_merging: true,
        track_node_info: true,
        preflop_aggressor: None,
        profile_suit_perms: None,
    }
}

/// A rule whose condition is satisfied is recorded as matched; a rule whose
/// condition is never true is recorded as unmatched; and the two are kept
/// in separate per-street vectors, so street A's rule 0 and street B's rule
/// 0 can disagree without colliding (flop rule 0 matches here, turn rule 0
/// does not -- both are "rule 0" of their own street).
#[test]
fn rule_hits_are_tracked_per_rule_and_do_not_collide_across_streets() {
    let config = rule_hits_fixture();
    let game = build_postflop_game(&config, chip_ev());

    assert!(
        game.rule_hits.flop[0],
        "the OOP bet rule opens the flop's root decision and must be recorded as matched"
    );
    assert!(
        !game.rule_hits.flop[1],
        "the nested-contradiction raise rule can never be true and must be recorded as unmatched"
    );
    assert!(
        !game.rule_hits.turn[0],
        "turn rule 0 is `Const(false)` and must never be recorded as matched, \
         regardless of flop rule 0's own (unrelated) state"
    );
}

/// `try_memory_usage`'s dry run (`Counting`) and the real build (`Builder`)
/// share `node_actions`, so they must report the exact same `rule_hits` for
/// the same config -- the property that lets the CLI print its dead-rule
/// warning off the cheap preflight estimate instead of the real build.
#[test]
fn memory_usage_rule_hits_match_the_real_build() {
    let config = rule_hits_fixture();
    let estimate = try_memory_usage(&config).unwrap();
    let game = build_postflop_game(&config, chip_ev());

    assert_eq!(
        estimate.rule_hits, game.rule_hits,
        "the dry run and the real build must agree on every rule's match state"
    );
}
