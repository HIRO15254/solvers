//! Script conditions evaluated on the live betting state and actual P2 menus.
use crate::trunk::l0::game_from_config;
use nlh::betting::{Action, BettingState, Move};
use nlh::script::{Condition, RuleContext, TreeVar, Value, VarSource};
use nlh::{MwChips, NoStreetPolicy, SeatId, Street};
use std::path::Path;

fn game(players: usize, script: &str) -> crate::HoldemGame {
    let config = format!(
        "schema = 'solvers.nlh/v1'\n[table]\nplayers = {players}\nstack = 100\n\
         [tree]\nscript = '''\n{script}\n'''\n"
    );
    game_from_config(&config, Path::new("rules.toml")).unwrap()
}

fn matches(condition: &str, state: &BettingState, actor: SeatId) -> bool {
    Condition::parse(condition, &spot::NLH_V1)
        .unwrap()
        .eval(&RuleContext::from_state(state, actor))
}

#[test]
fn selector_parser_supports_position_counts_flags_and_spr() {
    let state = game(6, "").root_state();
    let actor = state.actor().unwrap();
    assert!(matches(
        "unopened && position in [\"UTG\", \"HJ\"] && players == 6 && spr > 1",
        &state,
        actor,
    ));
    assert!(matches("!squeeze && flats == 0", &state, actor));
}

#[test]
fn exact_thirty_percent_call_matches_in_the_live_menu() {
    let game = game(
        2,
        "flop when pot == 9 && to_call == 2.7 && facing_pct <= 30 { force call [] }",
    );
    let mut state = game.root_state();
    for mv in [
        Move::RaiseTo(MwChips(3150)),
        Move::Call,
        Move::BetTo(MwChips(2700)),
    ] {
        state
            .apply_action(state.resolve_move(mv).unwrap(), &NoStreetPolicy)
            .unwrap();
    }
    assert_eq!(state.pot_size(), MwChips(9000));
    assert_eq!(
        game.legal_actions(&state),
        [Action::Call {
            amount: MwChips(2700),
            all_in: false
        }]
    );
}

#[test]
fn flop_players_stays_fixed_after_a_flop_fold() {
    let game = game(
        3,
        "preflop { replace raise [2bb] } flop when flop_players == 3 { replace bet [50%] }",
    );
    let step = |state: &BettingState, predicate: fn(&Action) -> bool| {
        let actions = game.legal_actions(state);
        let a = actions.iter().position(predicate).unwrap();
        game.next_state_with(state, &actions, a)
    };
    let passive = |a: &Action| matches!(a, Action::Check | Action::Call { .. });
    let fold = |a: &Action| matches!(a, Action::Fold);
    let mut flop = game.root_state();
    let ctx = |state: &BettingState, var| {
        RuleContext::from_state(state, state.actor().unwrap()).value(var)
    };
    assert_eq!(ctx(&flop, TreeVar::FlopPlayers), Value::Number(0.0));
    let mut heads_up = step(&flop, fold);
    while heads_up.street == Street::Preflop {
        heads_up = step(&heads_up, passive);
    }
    assert_eq!(game.legal_actions(&heads_up), [Action::Check]);
    while flop.street == Street::Preflop {
        flop = step(&flop, passive);
    }
    let facing = step(&flop, |a| matches!(a, Action::BetTo { .. }));
    let folded = step(&facing, fold);
    assert_eq!(ctx(&folded, TreeVar::Players), Value::Number(2.0));
    assert_eq!(ctx(&folded, TreeVar::FlopPlayers), Value::Number(3.0));
}

#[test]
fn preflop_selectors_track_pairwise_position_participation_and_cold_calls() {
    let mut state = game(6, "").root_state();
    // Fixed postflop order is SB(1), BB(2), UTG(3), HJ(4), CO(5), BTN(0).
    state.last_preflop_aggressor = Some(SeatId(3));
    let ip = "in_position_to_last_aggressor";
    assert!(matches(ip, &state, SeatId(5)));
    state.last_preflop_aggressor = Some(SeatId(0));
    let opener = "last_preflop_aggressor_position == \"BTN\"";
    assert!(matches(opener, &state, SeatId(1)));
    for actor in [SeatId(1), SeatId(2)] {
        assert!(!matches(ip, &state, actor));
    }
    state.street = Street::Flop;
    assert!(matches(opener, &state, SeatId(1)));
    assert!(!matches(ip, &state, SeatId(0)));
    state.last_preflop_aggressor = None;
    assert!(matches(
        "last_preflop_aggressor_position == \"\"",
        &state,
        SeatId(1)
    ));
    state.street = Street::Preflop;
    state.preflop_participants.insert(SeatId(3));
    state.preflop_open_cold_calls = 2;
    assert!(matches(
        "preflop_participant && open_cold_calls == 2",
        &state,
        SeatId(3)
    ));
    assert!(!matches("preflop_participant", &state, SeatId(4)));
}
