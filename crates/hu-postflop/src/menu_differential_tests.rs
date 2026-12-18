//! Equal-stack HU. Replay preflop in the seat table, but supply the expected
//! closed-street facts directly to the compact postflop builder.
use super::*;
use nlh::betting::{BettingState, Move, NoStreetPolicy};
use nlh::script::{RulePlayer, TreeVar, VarSource, apply_rules};
use nlh::{SeatId, SeatVec, TableSetup};

fn fixture(stack: u64, preflop_to: u64, source: &str) -> (PostflopConfig, BettingState) {
    let setup = TableSetup {
        button: SeatId(1),
        starting_stacks: SeatVec::try_new(vec![MwChips(stack + preflop_to); 2]).unwrap(),
        forced_antes: SeatVec::try_new(vec![MwChips::ZERO; 2]).unwrap(),
        common_ante: MwChips::ZERO,
        forced_blinds: SeatVec::try_new(vec![MwChips(1000), MwChips(500)]).unwrap(),
        straddles: vec![],
        nominal_big_blind: MwChips(1000),
        preflop_first_to_act: SeatId(1),
        chip_rounding: nlh::Rounding::Nearest,
    };
    let mut shared = BettingState::new(&setup, &NoStreetPolicy).unwrap();
    let raised = preflop_to > 1000;
    let moves = if raised {
        [Move::RaiseTo(MwChips(preflop_to)), Move::Call]
    } else {
        [Move::Call, Move::Check]
    };
    for mv in moves {
        shared
            .apply_action(shared.resolve_move(mv).unwrap(), &NoStreetPolicy)
            .unwrap();
    }
    let script = nlh::script::Script::compile(source, &Default::default(), &spot::NLH_V1).unwrap();
    let player = |position| RulePlayer {
        position,
        limpers: u8::from(!raised),
        flats: u8::from(raised),
        preflop_participant: raised || position == "BTN",
        last_preflop_aggressor_position: if raised { "BTN" } else { "" },
        ..Default::default()
    };
    let street = |street| {
        let mut tree = crate::test_support::from_script(street, &script.rules, stack as u32);
        tree.nlh_rules.players = PerPlayer::new(player("BB"), player("BTN"));
        tree
    };
    let config = PostflopConfig {
        board: "As Kd 7c"
            .split_whitespace()
            .map(|c| c.parse().unwrap())
            .collect(),
        pot: Chips(2 * preflop_to as u32),
        effective_stack: Chips(stack as u32),
        min_bet: Chips(1000),
        scale: setup.scale(),
        streets: PerStreet {
            flop: street(Street::Flop),
            turn: street(Street::Turn),
            river: street(Street::River),
        },
        preflop_aggressor: raised.then_some(Player::P1),
        ..Default::default()
    };
    (config, shared)
}

fn compare_menus(config: &PostflopConfig, line: &LineState, shared: &BettingState) -> Vec<Action> {
    let actor = shared.actor().unwrap();
    assert_eq!(shared.street, line.street);
    assert_eq!(actor.index(), line.to_act.index());
    let mut hits = rule_hits_for(config);
    let left = node_actions(line, config, &mut hits);
    let (_, compact) = decision_inputs(line, config);
    let table = RuleContext::from_state(shared, actor);
    for &var in TreeVar::BOARD_INDEPENDENT {
        assert_eq!(
            compact.value(var),
            table.value(var),
            "{var:?} on {:?}",
            line.street
        );
    }
    let rules = &config.streets[line.street].nlh_rules.rules;
    let matched = rules.iter().enumerate().filter_map(|(index, rule)| {
        let matches = rule.condition.eval(&table);
        assert_eq!(matches, hits[line.street][index], "{}", rule.condition);
        matches.then_some((rule.effect, rule.action, rule.sizes.as_slice()))
    });
    let right = apply_rules(&BettingMenuState::from_state(shared, actor), matched).unwrap();
    assert_eq!(left, right);
    left
}

#[test]
fn facing_pct_at_exactly_thirty_uses_chips_before_bb_conversion() {
    let (config, mut shared) = fixture(
        20_000,
        3150,
        "flop {
        when unopened { force bet [2.7bb] }
        when pot == 9 && to_call == 2.7 && facing_pct <= 30 { force call [] }
    }",
    );
    let line = LineState::root(&config);
    let actions = compare_menus(&config, &line, &shared);
    let [
        bet @ Action::BetTo {
            to: MwChips(2700), ..
        },
    ] = actions.as_slice()
    else {
        panic!("expected one 2.7 BB bet");
    };
    let ChildStep::Betting(facing) = child_step(&line, bet) else {
        panic!("expected a decision facing the bet");
    };
    shared.apply_action(bet.clone(), &NoStreetPolicy).unwrap();
    assert_eq!(shared.pot_size(), MwChips(9000));
    assert_eq!(
        compare_menus(&config, &facing, &shared),
        [Action::Call {
            amount: MwChips(2700),
            all_in: false
        }]
    );
}

#[test]
fn menus_and_transitions_agree_on_random_lines() {
    let scripts = [
        "add bet [0.5bb, 50%, min, a, 25%stack, e] add raise [2x, min, a]",
        "add bet [1bb, 2bb, 3bb] add raise [2x, 3x] jam bet >= 2bb jam raise > min",
        "add bet [25%, 50%, 75%, a] add raise [min, 2x, a] merge bet within 20% merge raise within 0.2bb",
        "replace bet [2.5bb, 2.8bb] replace raise [2.5bb, 2.8bb]",
        "when unopened && (in_position || donk || limpers > 0) { add bet [1bb, 50%] }
         when cbet && preflop_participant { add bet [75%] }
         when facing_pct <= 30 && to_call > 0 && spr > 0.5 { add raise [min] }
         when aggressions == 1 && pot >= 3 && !in_position { add raise [a] }",
    ];
    let mut seed = 0x8d19_b37a_u64;
    let mut visited = 0;
    for source in scripts {
        let source = format!("flop, turn, river {{ {source} }}");
        for stack in [3000, 7000, 20000] {
            for preflop_to in [1000, 3150] {
                let (config, root) = fixture(stack, preflop_to, &source);
                for _ in 0..50 {
                    let mut shared = root.clone();
                    let mut line = LineState::root(&config);
                    loop {
                        let actions = compare_menus(&config, &line, &shared);
                        visited += 1;
                        seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1);
                        let action = &actions[(seed >> 32) as usize % actions.len()];
                        shared
                            .apply_action(action.clone(), &NoStreetPolicy)
                            .unwrap();
                        match child_step(&line, action) {
                            ChildStep::Betting(next) => line = next,
                            ChildStep::StreetEnd(next) => {
                                if next.street == Street::River
                                    || shared.phase != nlh::betting::HandPhase::Betting
                                {
                                    break;
                                }
                                let card = if next.street == Street::Flop {
                                    "2h"
                                } else {
                                    "3s"
                                }
                                .parse()
                                .unwrap();
                                line = next.dealt(card);
                            }
                            ChildStep::Fold => break,
                        }
                    }
                }
            }
        }
    }
    assert!(visited > 1000);
}
