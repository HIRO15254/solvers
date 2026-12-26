use mw_preflop::betting::BettingMenu;
use mw_preflop::input::{self, P2Sections, Settings};
use nlh::betting::{Action, BettingState, HandPhase};
use nlh::script::{RuleContext, Value, VarSource};
use nlh::{MwChips, SeatId, Street};
use spot::{Document, TreeVar};
use std::path::Path;

fn document(text: &str) -> Document {
    Document::parse(text, Path::new("input.toml")).unwrap()
}
fn saved_document(text: &str) -> Document {
    Document::parse_saved(text, Path::new("input.toml")).unwrap()
}
fn lower_saved(text: &str) -> input::Lowered {
    let doc = saved_document(text);
    let settings = Settings::parse(&doc.spot, &doc.solver, &doc.output).unwrap();
    input::lower(&doc.spot, &settings).unwrap()
}
fn lower(text: &str) -> input::Lowered {
    let doc = document(text);
    let settings = Settings::parse(&doc.spot, &doc.solver, &doc.output).unwrap();
    input::lower(&doc.spot, &settings).unwrap()
}
fn root(lowered: &input::Lowered) -> BettingState {
    BettingState::new(&lowered.game.setup, &lowered.game.betting).unwrap()
}
fn config(players: usize, straddles: &str, script: &str) -> String {
    format!(
        "schema = \"solvers.nlh/v1\"\n[table]\nplayers = {players}\nstack = 100\nstraddles = {straddles}\n[tree]\nscript = '''{script}\npreflop when aggressions >= 4 {{ remove raise }}\nflop, turn, river when aggressions >= 3 {{ remove raise }}\n'''\n"
    )
}

#[test]
fn trunk_values_defaults_and_explicit_options_round_trip() {
    use mw_preflop::trunk::l0::FlopProvider::{Checkdown, Joint, Solve};

    let raw = config(3, "[]", "flop, turn, river { checkdown }");
    let defaults = lower(&raw).trunk.values;
    assert_eq!(
        (defaults.two_way, defaults.three_way, defaults.four_plus),
        (Joint, Solve, Checkdown)
    );
    assert_eq!(
        defaults.solve,
        input::ValueSolve {
            flops: 128,
            training_deals: 2_000_000,
            value_deals: 4_000,
            refresh_every: 100,
            refresh_until: 1000,
            seed: 0,
        }
    );

    let raw = raw
        + "[solver.values]\nthree_way = 'checkdown'\n[solver.values.solve]\nflops = 2\nseed = 17\n";
    let doc = saved_document(&raw);
    let effective = doc.normalize(&P2Sections).unwrap();
    assert!(effective.contains("[solver.values]\n"));
    assert!(effective.contains("[solver.values.solve]\n"));
    assert_eq!(
        saved_document(&effective).normalize(&P2Sections).unwrap(),
        effective
    );
    let configured = lower_saved(&effective).trunk.values;
    assert_eq!(configured.three_way, Checkdown);
    assert_eq!(
        configured.solve,
        input::ValueSolve {
            flops: 2,
            seed: 17,
            ..defaults.solve
        }
    );
}

#[test]
fn trunk_value_diagnostics_name_the_full_key() {
    use spot::Code::{NLH002, NLH003};
    let base = config(3, "[]", "flop, turn, river { checkdown }");
    for (input, code, key, message) in [
        (
            "[solver.values]\ntwo_way = 'checkdown'",
            NLH003,
            "solver.values.two_way",
            "joint",
        ),
        (
            "[solver.values]\nthree_way = 'joint'",
            NLH003,
            "solver.values.three_way",
            "solve or checkdown",
        ),
        (
            "[solver.values]\nfour_plus = 'solve'",
            NLH003,
            "solver.values.four_plus",
            "checkdown",
        ),
        (
            "[solver.values]\nturn = 'joint'",
            NLH002,
            "solver.values.turn",
            "unknown key",
        ),
        (
            "[solver.values.solve]\nbuckets = 8",
            NLH002,
            "solver.values.solve.buckets",
            "unknown key",
        ),
        (
            "[solver.values.solve]\nseed = -1",
            NLH003,
            "solver.values.solve.seed",
            "nonnegative",
        ),
    ] {
        let doc = saved_document(&format!("{base}{input}\n"));
        let error = Settings::parse(&doc.spot, &doc.solver, &doc.output).unwrap_err();
        assert_eq!(error.code, code);
        assert_eq!(error.key.as_deref(), Some(key));
        assert!(error.message.contains(message), "{error}");
    }
    for key in [
        "flops",
        "training_deals",
        "value_deals",
        "refresh_every",
        "refresh_until",
    ] {
        let doc = saved_document(&format!("{base}[solver.values.solve]\n{key} = 0\n"));
        let error = Settings::parse(&doc.spot, &doc.solver, &doc.output).unwrap_err();
        assert_eq!(error.code, NLH003);
        assert_eq!(
            error.key.as_deref(),
            Some(format!("solver.values.solve.{key}").as_str())
        );
        assert!(error.message.contains("positive"));
    }
}

#[test]
fn default_rake_unit_preserves_game_fingerprint() {
    let raw = config(3, "[]", "flop, turn, river { checkdown }")
        + "[economics.rake]\nrate = 0.05\ncap = 4\n";
    let lowered = lower(&raw);
    let game = mw_preflop::HoldemGame::new(&lowered.game, &lowered.utility, &lowered.rake).unwrap();
    let explicit = raw.replace("rate = 0.05", "rounding_unit = 0.001\nrate = 0.05");
    let explicit = lower(&explicit);
    let explicit_game =
        mw_preflop::HoldemGame::new(&explicit.game, &explicit.utility, &explicit.rake).unwrap();
    assert_eq!(game.game_fingerprint(), explicit_game.game_fingerprint());
}

#[test]
fn p2_rake_cap_preserves_exact_chip_amount() {
    let raw = config(3, "[]", "") + "[economics.rake]\nrate = 0.05\ncap = '9007199254740993c'\n";
    assert!(matches!(
        document(&raw).spot.economics.rake,
        economics::RakeConfig::Generic {
            cap_chips: Some(9_007_199_254_740_993),
            ..
        }
    ));
    let lowered = lower(&raw);
    assert!(matches!(
        lowered.rake,
        economics::CompiledRake::Generic {
            cap: Some(MwChips(9_007_199_254_740_993)),
            ..
        }
    ));
}

#[test]
fn chip_scale_and_rounding_are_part_of_the_game_fingerprint() {
    let fingerprint = |raw: &str| {
        let lowered = lower(raw);
        mw_preflop::HoldemGame::new(&lowered.game, &lowered.utility, &lowered.rake)
            .unwrap()
            .game_fingerprint()
    };
    let raw = config(3, "[]", "flop, turn, river { checkdown }");
    let default = fingerprint(&raw);
    let explicit = raw.replace(
        "stack = 100\n",
        "stack = 100\nbb_chips = 1000\nchip_rounding = \"nearest\"\n",
    );
    assert_eq!(fingerprint(&explicit), default);
    for grid in ["bb_chips = 2000\n", "chip_rounding = \"down\"\n"] {
        let coarse = raw.replace("stack = 100\n", &format!("stack = 100\n{grid}"));
        assert_ne!(fingerprint(&coarse), default, "{grid}");
    }
}

#[test]
fn odd_chip_denomination_reports_tree_pot_in_bb() {
    let raw = config(3, "[]", "flop, turn, river { checkdown }")
        .replace("stack = 100\n", "stack = 100\nbb_chips = 3\nsb = \"1c\"\n");
    let lowered = lower(&raw);
    let state = root(&lowered);
    let actor = state.to_act.unwrap();
    assert_eq!(state.pot_size(), MwChips(4));
    assert_eq!(
        RuleContext::from_state(&state, actor).value(TreeVar::Pot),
        Value::Number(4.0 / 3.0)
    );
}

#[test]
fn spec_p2_example_defaults_normalize_idempotently_and_lower() {
    let raw = config(
        6,
        "[]",
        "preflop { when unopened { replace raise [2.5bb, a] remove call } when aggressions >= 1 { replace raise [3x, a] } } flop, turn, river { checkdown }",
    ) + "[run]\nmemory = \"6GiB\"\nmax_time = \"12h\"\n";
    let doc = document(&raw);
    let normalized = doc.normalize(&P2Sections).unwrap();
    assert_eq!(
        document(&normalized).normalize(&P2Sections).unwrap(),
        normalized
    );
    let parsed = document(&normalized);
    let settings = Settings::parse(&parsed.spot, &parsed.solver, &parsed.output).unwrap();
    assert_eq!(settings.output, input::Output::default());
    let lowered = lower(&normalized);
    assert_eq!(lowered.run.memory_bytes, 6 * 1024 * 1024 * 1024);
    assert_eq!(lowered.run.max_time_seconds, Some(43_200.0));
    assert_eq!(lowered.run.checkpoint_interval_seconds, 900.0);
    assert!(lowered.run.final_checkpoint);
    let betting = &lowered.game.betting;
    let state = root(&lowered);
    assert_eq!(state.to_act, Some(SeatId::new_unchecked(3)));
    assert_eq!(state.pot_size(), MwChips(1500));
    assert!(
        state
            .legal_actions(betting)
            .unwrap()
            .iter()
            .any(|a| matches!(
                a,
                Action::RaiseTo {
                    to: MwChips(2500),
                    ..
                }
            ))
    );
    assert!(
        !state
            .legal_actions(betting)
            .unwrap()
            .iter()
            .any(|a| matches!(a, Action::Call { .. }))
    );
}

#[test]
fn scriptless_tree_has_only_passive_actions_and_sb_one_is_supported() {
    for players in 2..=9 {
        let raw = config(players, "[]", "").replace("stack = 100", "stack = 100\nsb = 1");
        let lowered = lower(&raw);
        let state = root(&lowered);
        let actions = state.legal_actions(&lowered.game.betting).unwrap();
        assert!(
            actions
                .iter()
                .all(|a| matches!(a, Action::Fold | Action::Check | Action::Call { .. }))
        );
        let small = if players == 2 { 0 } else { 1 };
        assert_eq!(
            state.current_wager(SeatId::new_unchecked(small)),
            MwChips(1000)
        );
    }
}

#[test]
fn product_owned_keys_and_values_have_nlh_diagnostics() {
    let base = config(6, "[]", "");
    for suffix in [
        "[solver]\niso_merging = true",
        "[output]\nsolution_streets = 'full'",
    ] {
        let error = saved_document(&format!("{base}{suffix}"))
            .normalize(&P2Sections)
            .unwrap_err();
        assert_eq!(error.code, spot::Code::NLH002);
        assert!(
            error
                .to_string()
                .contains("this spot is solved by the Preflop solver"),
            "{error}"
        );
    }
    let error = document(&format!("{base}[solver]\ntypo = true"))
        .normalize(&P2Sections)
        .unwrap_err();
    assert_eq!(error.code, spot::Code::NLH002);
    assert_eq!(error.key.as_deref(), Some("solver.typo"));
    let error = saved_document(&format!("{base}[output]\nprobability_encoding = 'i16'"))
        .normalize(&P2Sections)
        .unwrap_err();
    assert_eq!(error.code, spot::Code::NLH003);
    assert_eq!(error.key.as_deref(), Some("output.probability_encoding"));
}

#[test]
fn tournament_field_chips_remain_exact_beyond_float_integer_precision() {
    let raw = config(3, "[]", "")
        .replace("stack = 100\n", "stack = 100\nbb_chips = 3\nsb = '1c'\n")
        + "[economics]\nkind = 'tournament'\npayouts = [100, 60, 30]\noutside_field = ['9007199254740993c']\n";
    let lowered = lower(&raw);
    let economics::UtilityConfig::TournamentIcm { outside_field, .. } = &lowered.utility else {
        panic!("expected tournament utility");
    };
    assert_eq!(outside_field[0].stack_chips, 9_007_199_254_740_993);
    mw_preflop::HoldemGame::new(&lowered.game, &lowered.utility, &lowered.rake).unwrap();
}

#[test]
fn economics_and_run_limits_lower_in_their_declared_units() {
    let raw = config(3, "[]", "")
        + r#"
[economics]
kind = "tournament"
payouts = [1000, 600, 400]
outside_field = [18, 26]
[solver.stop]
target = "5%prizes"
[run]
threads = 2
memory = "7GiB"
max_time = "2m"
checkpoint_interval = "5m"
final_checkpoint = false
[output]
probability_encoding = "f32"
"#;
    let lowered = lower_saved(&raw);
    let economics::UtilityConfig::TournamentIcm {
        outside_field,
        payouts,
        ..
    } = &lowered.utility
    else {
        panic!()
    };
    assert_eq!(outside_field[0].name, "outside-0");
    assert_eq!(outside_field[0].stack_chips, 18_000);
    assert_eq!(outside_field[1].stack_chips, 26_000);
    assert_eq!(payouts, &[1000.0, 600.0, 400.0, 0.0, 0.0]);
    assert_eq!(lowered.trunk.stop.target, Some(100.0));
    assert_eq!(lowered.run.threads, 2);
    assert_eq!(lowered.run.memory_bytes, 7 * 1024 * 1024 * 1024);
    assert_eq!(lowered.run.max_time_seconds, Some(120.0));
    assert_eq!(lowered.run.checkpoint_interval_seconds, 300.0);
    assert!(!lowered.run.final_checkpoint);
    let antes = lower(&config(3, "[]", "").replace("stack = 100", "stack = 100\nante = 0.125"));
    assert_eq!(antes.game.setup.forced_antes.as_slice(), [MwChips(125); 3]);
    assert_eq!(antes.game.setup.common_ante, MwChips::ZERO);
    let bb_ante = lower(&config(3, "[]", "").replace("stack = 100", "stack = 100\nbb_ante = 0.5"));
    assert_eq!(bb_ante.game.setup.common_ante, MwChips(500));
    assert_eq!(
        bb_ante.game.setup.forced_antes.as_slice(),
        [MwChips::ZERO; 3]
    );
}

fn assert_straddles(
    players: usize,
    posts: &str,
    order: &[&str],
    minimum: u64,
    three_x: u64,
    call: u64,
) {
    let lowered = lower(&config(
        players,
        posts,
        "preflop { replace raise [min, 3x] }",
    ));
    let betting = &lowered.game.betting;
    let initial = root(&lowered);
    let mut state = initial.clone();
    let actions = state.legal_actions(betting).unwrap();
    for amount in [minimum, three_x] {
        assert!(
            actions
                .iter()
                .any(|a| matches!(a, Action::RaiseTo { to, .. } if to.raw() == amount)),
            "{actions:?}"
        );
    }
    for position in order {
        let actor = state.to_act.unwrap();
        assert_eq!(nlh::position_name(actor, state.button, players), *position);
        assert_eq!(state.aggressive_actions, 0);
        let actions = state.legal_actions(betting).unwrap();
        let action = actions
            .iter()
            .find(|a| matches!(a, Action::Call { .. } | Action::Check))
            .unwrap()
            .clone();
        if *position == order[0] {
            assert_eq!(state.amount_to_call(actor).raw(), call);
        }
        if *position == *order.last().unwrap() {
            assert_eq!(action, Action::Check);
        }
        state.apply(action, betting).unwrap();
    }
    assert_eq!(state.street, Street::Flop);
    assert_eq!(state.big_blind.raw(), 1000);
    assert_eq!(state.minimum_full_target().raw(), 1000);
    // The normalized v1 document carries the same live posts and menu.
    let raw = config(players, posts, "preflop { replace raise [min, 3x] }");
    let normalized = document(&raw).normalize(&P2Sections).unwrap();
    let again = lower(&normalized);
    assert_eq!(root(&again), initial);
    assert_eq!(
        initial.legal_actions(&again.game.betting).unwrap(),
        initial.legal_actions(betting).unwrap()
    );
}

#[test]
fn live_straddles_preserve_order_raise_limp_and_postflop_bb() {
    assert_straddles(
        6,
        "[2, 4]",
        &["CO", "BTN", "SB", "BB", "UTG", "HJ"],
        8000,
        12000,
        4000,
    );
    assert_straddles(3, "[2]", &["SB", "BB", "BTN"], 4000, 6000, 1500);
    assert_straddles(
        6,
        "[2, 4, 8]",
        &["BTN", "SB", "BB", "UTG", "HJ", "CO"],
        16000,
        24000,
        8000,
    );
}

#[test]
fn common_cbet_and_donk_follow_the_preceding_street() {
    use nlh::betting::Move;
    let lowered = lower(&config(3, "[]", ""));
    let mut state = root(&lowered);
    for action in [Move::RaiseTo(MwChips(3000)), Move::Fold, Move::Call] {
        state
            .apply_action(state.resolve_move(action).unwrap(), &nlh::NoStreetPolicy)
            .unwrap();
    }
    let value = |state: &BettingState, actor, var| RuleContext::from_state(state, actor).value(var);
    assert_eq!(
        value(&state, SeatId::new_unchecked(0), TreeVar::Cbet),
        Value::Bool(true)
    );
    assert_eq!(
        value(&state, SeatId::new_unchecked(2), TreeVar::Donk),
        Value::Bool(true)
    );
    state
        .apply_action(
            state.resolve_move(Move::BetTo(MwChips(2000))).unwrap(),
            &nlh::NoStreetPolicy,
        )
        .unwrap();
    state
        .apply_action(
            state.resolve_move(Move::Call).unwrap(),
            &nlh::NoStreetPolicy,
        )
        .unwrap();
    assert_eq!(state.street, Street::Turn);
    assert_eq!(
        value(&state, SeatId::new_unchecked(2), TreeVar::Cbet),
        Value::Bool(true)
    );
    assert_eq!(
        value(&state, SeatId::new_unchecked(0), TreeVar::Donk),
        Value::Bool(true)
    );
    for _ in 0..2 {
        state
            .apply_action(
                state.resolve_move(Move::Check).unwrap(),
                &nlh::NoStreetPolicy,
            )
            .unwrap();
    }
    assert_eq!(state.street, Street::River);
    for actor in [0, 2] {
        for var in [TreeVar::Cbet, TreeVar::Donk] {
            assert_eq!(
                value(&state, SeatId::new_unchecked(actor), var),
                Value::Bool(false)
            );
        }
    }
    // A river cbet rule is unused after a checked turn: preceding-street
    // aggression, rather than the original preflop raiser, controls cbet.
    let raw = config(3, "[]", "river when cbet { remove check }");
    let lowered = lower(&raw);
    let betting = &lowered.game.betting;
    state.apply(Action::Check, betting).unwrap();
    assert_eq!(state.legal_actions(betting).unwrap(), vec![Action::Check]);
}

#[test]
fn random_preflop_lines_agree_with_spot_facts_and_replay() {
    use rand::{Rng, SeedableRng};
    let raw = config(6, "[]", "preflop { replace raise [min, 3x, a] }");
    let lowered = lower(&raw);
    let mut rng = rand_chacha::ChaCha8Rng::seed_from_u64(61);
    let mut compared = 0;
    for _ in 0..2000 {
        let mut state = root(&lowered);
        let mut tokens = Vec::new();
        while state.street == Street::Preflop && state.phase == HandPhase::Betting {
            let actor = state.to_act.unwrap();
            let ctx = RuleContext::from_state(&state, actor);
            assert_eq!(ctx.value(TreeVar::Aggressions), ctx.value(TreeVar::Raises));
            assert_eq!(ctx.value(TreeVar::Cbet), Value::Bool(false));
            assert_eq!(ctx.value(TreeVar::Donk), Value::Bool(false));
            assert_eq!(
                ctx.value(TreeVar::Pot),
                Value::Number(state.scale().to_bb(state.pot_size()))
            );
            assert_eq!(
                ctx.value(TreeVar::ToCall),
                Value::Number(state.scale().to_bb(state.amount_to_call(actor)))
            );
            let actions = state.legal_actions(&lowered.game.betting).unwrap();
            let action = actions[rng.gen_range(0..actions.len())].clone();
            let spelling = match action {
                Action::Fold => None,
                Action::Check => Some("x".into()),
                Action::Call { .. } => Some("c".into()),
                Action::RaiseTo { to, .. } => Some(format!("r{}", state.scale().amount_text(to))),
                _ => unreachable!(),
            };
            if let Some(spelling) = spelling {
                tokens.push(format!(
                    "{} {spelling}",
                    nlh::position_name(actor, state.button, 6)
                ));
            }
            state.apply(action, &lowered.game.betting).unwrap();
        }
        if state.street != Street::Flop
            || state.active_mask().len() != 2
            || state.non_folded_mask().len() != 2
        {
            continue;
        }
        let line = tokens.join(", ");
        let parsed = document(
            &(raw.clone()
                + &format!("[spot]\nline = '{line}'\nboard = 'Ks 7h 2d'\n[ranges]\n")
                + &state
                    .non_folded_mask()
                    .iter()
                    .map(|seat| {
                        format!("{} = 'random'\n", nlh::position_name(seat, state.button, 6))
                    })
                    .collect::<String>()),
        );
        assert_eq!(parsed.spot.start, state);
        for player in [
            parsed.spot.context.oop.as_ref().unwrap(),
            parsed.spot.context.ip.as_ref().unwrap(),
        ] {
            let ctx = RuleContext::from_state(&state, player.seat);
            let facts = &player.preflop;
            for (var, expected) in [
                (TreeVar::FlopPlayers, Value::Number(2.0)),
                (TreeVar::Limpers, Value::Number(facts.limpers.into())),
                (TreeVar::Flats, Value::Number(facts.flats.into())),
                (
                    TreeVar::OpenColdCalls,
                    Value::Number(facts.open_cold_calls.into()),
                ),
                (TreeVar::Squeeze, Value::Bool(facts.squeeze)),
                (
                    TreeVar::PreflopParticipant,
                    Value::Bool(facts.preflop_participant),
                ),
                (
                    TreeVar::InPositionToLastAggressor,
                    Value::Bool(facts.in_position_to_last_aggressor),
                ),
            ] {
                assert_eq!(ctx.value(var), expected, "{line}");
            }
            assert_eq!(
                ctx.value(TreeVar::LastPreflopAggressorPosition),
                Value::Text(
                    state
                        .last_preflop_aggressor
                        .map(|s| nlh::position_name(s, state.button, 6))
                        .unwrap_or("")
                )
            );
            assert_eq!(
                facts.last_preflop_aggressor_position,
                state
                    .last_preflop_aggressor
                    .map(|s| nlh::position_name(s, state.button, 6))
                    .unwrap_or("")
            );
        }
        compared += 1;
    }
    assert!(compared > 20, "only {compared} eligible HU lines");
}

#[test]
fn tree_controls_source_order_and_integer_boundaries_are_explicit() {
    let raw = config(3, "[]", "preflop { force raise [3bb] force raise [4bb] }");
    let lowered = lower(&raw);
    let state = root(&lowered);
    let actions = state.legal_actions(&lowered.game.betting).unwrap();
    assert_eq!(actions.len(), 1);
    assert!(matches!(
        actions[0],
        Action::RaiseTo {
            to: MwChips(4000),
            ..
        }
    ));

    let raw = config(3, "[]", "preflop { replace raise [a] }").replace("stack = 100", "stack = 10");
    let lowered = lower(&raw);
    let state = root(&lowered);
    assert!(
        state
            .legal_actions(&lowered.game.betting)
            .unwrap()
            .iter()
            .any(|a| matches!(
                a,
                Action::RaiseTo {
                    to: MwChips(10000),
                    all_in: true,
                    ..
                }
            ))
    );

    let raw = config(3, "[]", "preflop { when unopened { replace raise [2.5bb] } when !unopened { replace raise [10bb] } } preflop when aggressions >= 1 { jam raise > 33.333%stack }")
        .replace("stack = 100", "stack = 20");
    let lowered = lower(&raw);
    let mut state = root(&lowered);
    let open = state
        .legal_actions(&lowered.game.betting)
        .unwrap()
        .into_iter()
        .find(|a| {
            matches!(
                a,
                Action::RaiseTo {
                    to: MwChips(2500),
                    ..
                }
            )
        })
        .unwrap();
    state.apply(open, &lowered.game.betting).unwrap();
    assert!(
        state
            .legal_actions(&lowered.game.betting)
            .unwrap()
            .iter()
            .any(|a| matches!(
                a,
                Action::RaiseTo {
                    to: MwChips(20000),
                    all_in: true,
                    ..
                }
            ))
    );

    // The normalized v1 document lowers to the same root and menu.
    let normalized = document(&raw).normalize(&P2Sections).unwrap();
    let again = lower(&normalized);
    assert_eq!(root(&again), root(&lowered));
    assert_eq!(
        root(&again).legal_actions(&again.game.betting).unwrap(),
        root(&lowered).legal_actions(&lowered.game.betting).unwrap()
    );
}

#[test]
fn p2_board_variable_names_are_reserved_with_or_without_a_param_probe() {
    for (script, expected) in [
        (
            "define paired = unopened\npreflop when paired { remove raise }",
            "\"paired\" is a reserved name and cannot be used as a param or define",
        ),
        (
            "preflop when position == paired { remove raise }",
            "right side must be a literal, not variable \"paired\"",
        ),
        (
            "preflop when board_cards == 3 { remove call }",
            "unknown identifier \"board_cards\"",
        ),
    ] {
        for suffix in ["", "\n# param"] {
            let invalid = config(3, "[]", &format!("{script}{suffix}"));
            let Err(error) = Document::parse(&invalid, Path::new("input.toml")) else {
                panic!("accepted invalid script: {script}{suffix}");
            };
            assert_eq!(error.key.as_deref(), Some("tree.script"));
            assert_eq!(
                error.message,
                format!("the Preflop solver: line 1: {expected}"),
                "{script}{suffix}"
            );
        }
    }
}

#[test]
fn p2_chip_and_rounded_bb_tree_sizes_reach_the_action_menu() {
    for (mode, literal, expected) in [
        ("down", "2.5bb", 7),
        ("nearest", "2.5", 8),
        ("up", "2.5bb", 8),
        ("nearest", "7c", 7),
        ("down", "0.1bb", 6),
    ] {
        let script = format!("preflop {{ replace raise [{literal}] }}");
        let raw = config(3, "[]", &script).replace(
            "stack = 100\n",
            &format!("stack = 100\nbb_chips = 3\nsb = '1c'\nchip_rounding = '{mode}'\n"),
        );
        let lowered = lower(&raw);
        let state = root(&lowered);
        assert!(
            state
                .legal_actions(&lowered.game.betting)
                .unwrap()
                .iter()
                .any(|action| {
                    matches!(action, Action::RaiseTo { to, .. } if *to == MwChips(expected))
                }),
            "{mode} {literal}"
        );
    }
}

#[test]
fn straddle_configuration_rejects_invalid_posts_without_panicking() {
    // Valid posts name consecutive seats after the blinds; Spot owns that order.
    let valid = lower(&config(6, "[2, 4]", ""));
    assert_eq!(
        valid.game.setup.straddles,
        [
            (SeatId::new_unchecked(3), MwChips(2000)),
            (SeatId::new_unchecked(4), MwChips(4000)),
        ]
    );
    assert_eq!(
        valid.game.setup.preflop_first_to_act,
        SeatId::new_unchecked(5)
    );
    for (players, posts, key) in [
        (6, "[1.5]", "table.straddles.0"),
        (6, "[2, 3.5]", "table.straddles.1"),
        (6, "[2, 4, 8, 16, 32]", "table.straddles"),
        (6, "[100]", "table.straddles.0"),
        (3, "[2, 4]", "table.straddles"),
        (2, "[2]", "table.straddles"),
    ] {
        let Err(error) = Document::parse(&config(players, posts, ""), Path::new("input.toml"))
        else {
            panic!("{players} players accepted straddles {posts}");
        };
        assert_eq!(error.code, spot::Code::NLH003, "{posts}: {error}");
        assert_eq!(error.key.as_deref(), Some(key), "{posts}: {error}");
    }
}

#[test]
fn p2_type_errors_keep_full_dotted_keys_and_target_is_strict() {
    let base = config(3, "[]", "");
    for (suffix, key) in [
        ("[solver]\nkind = 2", "solver.kind"),
        ("[solver.leaves]\nboards = '2'", "solver.leaves.boards"),
        (
            "[solver.stop]\nmax_iterations = '1'",
            "solver.stop.max_iterations",
        ),
        ("[solver.stop]\ntarget = 0.05", "solver.stop.target"),
        ("[solver.stop]\ntarget = true", "solver.stop.target"),
        (
            "[output]\nprobability_encoding = 2",
            "output.probability_encoding",
        ),
    ] {
        let doc = saved_document(&(base.clone() + suffix));
        let error = doc.normalize(&P2Sections).unwrap_err();
        assert_eq!(error.code, spot::Code::NLH002, "{suffix}: {error}");
        assert!(error.to_string().contains(key), "{suffix}: {error}");
    }
    let unitless = document(&(base + "[solver.stop]\ntarget = '0.05'"));
    let error = unitless.normalize(&P2Sections).unwrap_err();
    assert_eq!(error.code, spot::Code::NLH003);
    assert_eq!(error.key.as_deref(), Some("solver.stop.target"));
}

#[test]
fn trunk_defaults_overrides_and_unit_targets() {
    let raw = config(3, "[]", "flop, turn, river { checkdown }");
    let doc = document(&raw);
    let normalized = doc.normalize(&P2Sections).unwrap();
    assert_eq!(
        document(&normalized).normalize(&P2Sections).unwrap(),
        normalized
    );
    let trunk = lower(&normalized).trunk;
    assert_eq!(trunk.stop.max_iterations, 6000);
    assert_eq!(trunk.stop.check_every, 100);
    assert_eq!(trunk.stop.target, None);
    assert_eq!(trunk.leaves.buckets, 16);
    assert_eq!(trunk.leaves.leaf_groups, "own");
    assert_eq!(trunk.leaves.hand, "draws,pairs");
    let customized = raw.clone()
        + "[solver.stop]\ntarget = '0.01bb'\nmax_iterations = 9\ncheck_every = 2\n[solver.leaves]\nbuckets = 2\nlevels = 2\nlow_spr_levels = 'none'\nleaf_groups = 'none'\n";
    let trunk = lower_saved(&customized).trunk;
    assert_eq!(trunk.stop.target, Some(0.01));
    assert_eq!(trunk.stop.check_every, 2);
    assert_eq!(trunk.leaves.buckets, 2);
    let posted = config(3, "[2]", "flop, turn, river { checkdown }")
        .replace("stack = 100\n", "stack = 100\nante = 0.25\n")
        + "[solver.stop]\ntarget = '10%pot'\n";
    let doc = document(&posted);
    assert_eq!(doc.spot.context.pot, MwChips(4250));
    assert!((lower(&posted).trunk.stop.target.unwrap() - 0.425).abs() < 1e-12);
    for suffix in [
        "[solver.stop]\ntarget = '1%prizes'\n",
        "[solver.stop]\ntarget = 1\n",
        "[solver.stop]\ncheck_every = 0\n",
        "[solver.leaves]\nbuckets = 0\n",
        "[solver.leaves]\nflop_groups = 'some-path'\n",
    ] {
        let doc = saved_document(&(raw.clone() + suffix));
        assert!(doc.normalize(&P2Sections).is_err(), "{suffix}");
    }
}

#[test]
fn trunk_removed_leaf_keys_are_unknown() {
    let raw = config(3, "[]", "flop, turn, river { checkdown }");
    let effective: toml::Table = document(&raw)
        .normalize(&P2Sections)
        .unwrap()
        .parse()
        .unwrap();
    let leaves = effective["solver"]["leaves"].as_table().unwrap();
    for (key, value) in [("preset", "recommended"), ("runout", "none")] {
        assert!(!leaves.contains_key(key));
        let input = format!("{raw}[solver.leaves]\n{key} = '{value}'\n");
        assert_eq!(
            document(&input).normalize(&P2Sections).unwrap_err(),
            spot::SpotError::new(
                spot::Code::NLH002,
                format!("solver.leaves.{key}"),
                "unknown key"
            )
        );
    }
}

#[test]
fn trunk_hand_accepts_only_the_product_splits() {
    let raw = config(3, "[]", "flop, turn, river { checkdown }");
    let input = |hand| format!("{raw}[solver.leaves]\nhand = '{hand}'\n");
    for hand in ["none", "draws", "pairs", "draws,pairs", "pairs,draws"] {
        assert_eq!(lower_saved(&input(hand)).trunk.leaves.hand, hand);
    }
    for hand in [
        "made:2",
        "potential:2",
        "category",
        "category:2",
        "flop-draws",
        "draws,backdoor",
        "draws,gutshot",
        "none,draws",
        "draws,draws",
        "pairs,pairs",
        "draws, pairs",
        "",
    ] {
        assert_eq!(
            saved_document(&input(hand))
                .normalize(&P2Sections)
                .unwrap_err(),
            spot::SpotError::new(
                spot::Code::NLH003,
                "solver.leaves.hand",
                "expected none, or a comma list of draws and pairs",
            ),
            "{hand:?}"
        );
    }
}

#[test]
fn trunk_prize_target_uses_total_prize_pool() {
    let raw = config(3, "[]", "flop, turn, river { checkdown }")
        + "[economics]\nkind = 'tournament'\npayouts = [100, 60, 0]\n[solver.stop]\ntarget = '1%prizes'\n";
    let lowered = lower(&raw);
    assert_eq!(lowered.trunk.stop.target, Some(1.6));
}

#[test]
fn trunk_bunching_defaults_to_true_for_chips_and_prizes() {
    let cash = config(3, "[]", "flop, turn, river { checkdown }");
    let icm = cash.clone() + "[economics]\nkind = 'tournament'\npayouts = [100, 60, 0]\n";
    for raw in [cash, icm] {
        let normalized = document(&raw).normalize(&P2Sections).unwrap();
        assert!(normalized.contains("bunching = true"), "{normalized}");
        assert_eq!(
            lower(&normalized).trunk.bunching,
            input::Bunching::Boolean(true)
        );
        let off = raw + "[solver]\nbunching = false\n";
        let normalized = document(&off).normalize(&P2Sections).unwrap();
        assert!(normalized.contains("bunching = false"), "{normalized}");
        assert_eq!(
            lower(&normalized).trunk.bunching,
            input::Bunching::Boolean(false)
        );
    }
}

#[test]
fn ordered_bunching_round_trips_as_a_named_mode() {
    let raw =
        config(3, "[]", "flop, turn, river { checkdown }") + "[solver]\nbunching = 'ordered'\n";
    let effective = saved_document(&raw).normalize(&P2Sections).unwrap();
    assert!(effective.contains("bunching = \"ordered\""), "{effective}");
    assert_eq!(
        saved_document(&effective).normalize(&P2Sections).unwrap(),
        effective
    );
    assert_eq!(
        lower_saved(&effective).trunk.bunching,
        input::Bunching::Mode(input::BunchingMode::Ordered)
    );

    for (literal, code) in [
        ("'true'", spot::Code::NLH003),
        ("'unknown'", spot::Code::NLH003),
        ("1", spot::Code::NLH002),
    ] {
        let invalid = raw.replace("'ordered'", literal);
        let error = saved_document(&invalid).normalize(&P2Sections).unwrap_err();
        assert_eq!(
            error,
            spot::SpotError::new(
                code,
                "solver.bunching",
                "expected true, false, or \"ordered\""
            )
        );
    }
}

#[test]
fn public_tree_depth_boundary_includes_root() {
    for (stack, expected) in [(300, 302), (510, 512)] {
        let raw = format!(
            "schema = 'solvers.nlh/v1'\n[table]\nplayers = 2\nstack = {stack}\n[tree]\nscript = 'preflop {{ replace raise [min] }} flop, turn, river {{ checkdown }}'"
        );
        let p = mw_preflop::prepare::prepare(&raw, Path::new("depth.toml")).unwrap();
        let game =
            mw_preflop::HoldemGame::new(&p.lowered.game, &p.lowered.utility, &p.lowered.rake)
                .unwrap();
        let tree = mw_preflop::trunk::l0::Tree::build_with(
            &game,
            mw_preflop::trunk::l0::FlopValues::JOINT,
        )
        .unwrap();
        let mut depths = vec![1; tree.nodes.len()];
        for (z, node) in tree.nodes.iter().enumerate() {
            if let Some((parent, _)) = node.parent {
                depths[z] = depths[parent] + 1;
            }
        }
        assert_eq!(depths.into_iter().max().unwrap(), expected, "stack={stack}");
    }
    let raw = "schema = 'solvers.nlh/v1'\n[table]\nplayers = 2\nstack = 511\n[tree]\nscript = 'preflop { replace raise [min] } flop, turn, river { checkdown }'";
    let p = mw_preflop::prepare::prepare(raw, Path::new("depth.toml")).unwrap();
    let error = mw_preflop::trunk_run::validate_providers(&p.lowered).unwrap_err();
    assert!(error.downcast_ref::<spot::SpotError>().is_some());
    assert!(
        error
            .to_string()
            .contains("exceeds the maximum tree depth of 512")
    );
}
