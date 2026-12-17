//! Equal-stack HU, no antes/rake; board-independent conditions are evaluated
//! once by P1. Both engines play every betting street, including preflop.
use super::*;
use nlh::betting::{Action, BettingState, NoStreetPolicy};
use nlh::script::{BettingMenuState, Menu, apply_rules};
use nlh::{MwChips, SeatId, SeatVec, TableSetup};

#[test]
fn menus_and_transitions_agree_on_random_lines() {
    let scripts = [
        "add bet [0.5bb, 50%, min, a, 25%stack, e] add raise [2x, min, a]",
        "add bet [1bb, 2bb, 3bb] add raise [2x, 3x] jam bet >= 2bb jam raise > min",
        "add bet [25%, 50%, 75%, a] add raise [min, 2x, a] merge bet within 20% merge raise within 0.2bb",
        "replace bet [2.5bb, 2.8bb] replace raise [2.5bb, 2.8bb]",
    ];
    let mut seed = 0x8d19_b37a_u64;
    let mut visited = 0;
    for source in scripts {
        let source = format!("flop {{ {source} }} turn {{ {source} }} river {{ {source} }}");
        let script =
            nlh::script::Script::compile(&source, &Default::default(), &spot::NLH_V1).unwrap();
        for stack in [3000, 7000, 20000] {
            for _ in 0..100 {
                let setup = TableSetup {
                    button: SeatId(1),
                    starting_stacks: SeatVec::try_new(vec![MwChips(stack + 1000); 2]).unwrap(),
                    forced_antes: SeatVec::try_new(vec![MwChips::ZERO; 2]).unwrap(),
                    common_ante: MwChips::ZERO,
                    forced_blinds: SeatVec::try_new(vec![MwChips(1000), MwChips(500)]).unwrap(),
                    straddles: vec![],
                    nominal_big_blind: MwChips(1000),
                    preflop_first_to_act: SeatId(1),
                    chip_rounding: nlh::Rounding::Nearest,
                };
                let mut shared = BettingState::new(&setup, &NoStreetPolicy).unwrap();
                let actor = shared.actor().unwrap();
                shared
                    .apply_action(shared.call_action(actor), &NoStreetPolicy)
                    .unwrap();
                shared.apply_action(Action::Check, &NoStreetPolicy).unwrap();
                let config = PostflopConfig {
                    board: "As Kd 7c"
                        .split_whitespace()
                        .map(|c| c.parse().unwrap())
                        .collect(),
                    pot: Chips(2000),
                    effective_stack: Chips(stack as u32),
                    min_bet: Chips(1000),
                    streets: PerStreet {
                        flop: crate::test_support::from_script(
                            Street::Flop,
                            &script.rules,
                            stack as u32,
                        ),
                        turn: crate::test_support::from_script(
                            Street::Turn,
                            &script.rules,
                            stack as u32,
                        ),
                        river: crate::test_support::from_script(
                            Street::River,
                            &script.rules,
                            stack as u32,
                        ),
                    },
                    ..Default::default()
                };
                let mut line = LineState::root(&config);
                for _ in 0..100 {
                    assert_eq!(shared.street, line.street);
                    assert_eq!(shared.actor().unwrap().0, line.to_act.index() as u8);
                    assert_eq!(
                        shared.pot_size().raw(),
                        u64::from(
                            (config.pot + line.contrib[Player::P0] + line.contrib[Player::P1]).0
                        )
                    );
                    let rules = &config.streets[line.street].nlh_rules;
                    let ctx = crate::input::NlhContext {
                        common: rule_context(&line, &config),
                        player: &rules.players[line.to_act],
                    };
                    let matched: Vec<_> = rules
                        .rules
                        .iter()
                        .filter(|r| r.condition.eval(&ctx))
                        .map(|r| (r.effect, r.action, r.sizes.as_slice()))
                        .collect();
                    let p1 = PostflopMenu::new(&line, &config);
                    let p2 = BettingMenuState {
                        state: &shared,
                        actor: shared.actor().unwrap(),
                    };
                    let left = apply_rules(&p1, matched.iter().copied()).unwrap();
                    let right = apply_rules(&p2, matched.iter().copied()).unwrap();
                    assert_eq!(
                        left.iter().map(|a| p1.key(a)).collect::<Vec<_>>(),
                        right.iter().map(|a| p2.key(a)).collect::<Vec<_>>(),
                        "{source}, stack {stack}"
                    );
                    visited += 1;
                    if left.is_empty() {
                        break;
                    }
                    seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1);
                    let index = (seed >> 32) as usize % left.len();
                    shared
                        .apply_action(right[index].clone(), &NoStreetPolicy)
                        .unwrap();
                    match child_step(&line, left[index]) {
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
    assert!(visited > 1000);
}
