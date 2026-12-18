//! P2 action-menu and street-transition policy over the shared NLH state.
use crate::config::BettingConfig;
use nlh::betting::{Action, BettingError, BettingState, HandPhase};
use nlh::script::{BettingMenuState, Condition, Effect, Rule, RuleContext, TreeVar};
use nlh::{MwChips, SeatId, StreetPolicy};

/// Street filtering and checkdown's fast path need no seat scans. Materialize
/// the common facts once, only if a condition actually needs evaluating.
fn matcher(state: &BettingState, actor: SeatId) -> impl FnMut(&Rule<TreeVar>) -> bool + '_ {
    let mut context = None;
    move |rule| {
        rule.street == state.street
            && match &rule.condition {
                Condition::Const(value) => *value,
                condition => condition
                    .eval(context.get_or_insert_with(|| RuleContext::from_state(state, actor))),
            }
    }
}

impl StreetPolicy for BettingConfig {
    fn forced_action(&self, state: &BettingState, actor: SeatId) -> Option<Action> {
        // Scan once, evaluating conditions only for checkdown rules until one
        // matches. A later matching edit requires the ordinary final menu.
        let mut checkdown = false;
        let mut later_edit = false;
        let mut matches = matcher(state, actor);
        for rule in &self.nlh_rules {
            if (checkdown || rule.effect == Effect::Checkdown) && matches(rule) {
                if rule.effect == Effect::Checkdown {
                    checkdown = true;
                    later_edit = false;
                } else {
                    later_edit = true;
                }
            }
        }
        if !checkdown {
            return None;
        }
        let action = check_or_fold(state, actor);
        if !later_edit
            || state
                .legal_actions(self)
                .is_ok_and(|menu| menu == [action.clone()])
        {
            Some(action)
        } else {
            None
        }
    }
}

/// P2 menu expansion and checked application of menu actions.
pub trait BettingMenu: Sized {
    fn legal_actions(&self, config: &BettingConfig) -> Result<Vec<Action>, BettingError>;
    fn apply(&mut self, action: Action, config: &BettingConfig) -> Result<(), BettingError>;
    /// `actions` must be the exact menu for this state, not a stale list.
    /// The transition policy must agree with the validated table policy.
    fn apply_from_actions(
        &mut self,
        action: Action,
        actions: &[Action],
        betting: &BettingConfig,
    ) -> Result<(), BettingError>;
}

impl BettingMenu for BettingState {
    fn legal_actions(&self, config: &BettingConfig) -> Result<Vec<Action>, BettingError> {
        if self.phase != HandPhase::Betting {
            return Ok(Vec::new());
        }
        let actor = self.actor()?;
        let mut matches = matcher(self, actor);
        let matched = config
            .nlh_rules
            .iter()
            .filter(|rule| matches(rule))
            .map(|rule| (rule.effect, rule.action, rule.sizes.as_slice()));
        nlh::script::apply_rules(&BettingMenuState::from_state(self, actor), matched)
            .map_err(BettingError::TreeRule)
    }
    fn apply(&mut self, action: Action, config: &BettingConfig) -> Result<(), BettingError> {
        let actions = self.legal_actions(config)?;
        self.apply_from_actions(action, &actions, config)
    }
    fn apply_from_actions(
        &mut self,
        action: Action,
        actions: &[Action],
        betting: &BettingConfig,
    ) -> Result<(), BettingError> {
        let actor = self.to_act.ok_or(BettingError::MissingActor)?;
        if !actions.contains(&action) {
            return Err(BettingError::IllegalAction { actor, action });
        }
        self.apply_action(action, betting)
    }
}

fn check_or_fold(state: &BettingState, actor: SeatId) -> Action {
    if state.amount_to_call(actor) == MwChips::ZERO {
        Action::Check
    } else {
        Action::Fold
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use nlh::Street;
    use nlh::betting::SeatStatus;

    fn state(stack_bb: u16, players: usize) -> (BettingState, BettingConfig) {
        let raw = format!(
            "schema = 'solvers.nlh/v1'\n[table]\nplayers = {players}\nstack = {stack_bb}\n"
        );
        let doc = spot::Document::parse(&raw, std::path::Path::new("unit.toml")).unwrap();
        (doc.spot.start, BettingConfig::default())
    }

    fn with_script(betting: &mut BettingConfig, script: &str) {
        betting.nlh_rules =
            nlh::script::Script::compile(script, &Default::default(), &spot::NLH_V1)
                .unwrap()
                .rules;
    }

    #[test]
    fn huge_percentage_raise_caps_without_wrapping_a_jam_threshold() {
        let (state, mut betting) = state(20, 3);
        with_script(
            &mut betting,
            "preflop { replace raise [min, 100000000000000000000%] jam raise >= 100000000000000000000% }",
        );
        let actions = state.legal_actions(&betting).unwrap();
        assert!(matches!(
            actions.as_slice(),
            [
                Action::Fold,
                Action::Call { .. },
                Action::RaiseTo {
                    to: MwChips(2000),
                    all_in: false,
                    ..
                },
                Action::RaiseTo {
                    to: MwChips(20_000),
                    all_in: true,
                    ..
                },
            ]
        ));
    }

    #[test]
    fn a_script_can_stop_min_raises_at_256_aggressions() {
        let (mut state, mut betting) = state(300, 2);
        with_script(
            &mut betting,
            "preflop { if raises < 256 { force raise [min] } else { force call [] } }",
        );
        for _ in 0..256 {
            let actions = state.legal_actions(&betting).unwrap();
            let [raise @ Action::RaiseTo { .. }] = actions.as_slice() else {
                panic!("expected one minimum raise");
            };
            state
                .apply_from_actions(raise.clone(), &actions, &betting)
                .unwrap();
        }
        assert_eq!(state.aggressive_actions, 256);
        assert!(matches!(
            state.legal_actions(&betting).unwrap().as_slice(),
            [Action::Call { .. }]
        ));
    }

    #[test]
    fn short_stack_sizes_become_all_in_after_open() {
        let (mut state, mut betting) = state(3, 3);
        with_script(&mut betting, "preflop { replace raise [2.5bb, 2.8bb] }");
        let open = state
            .legal_actions(&betting)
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
        state.apply(open, &betting).unwrap();
        assert!(
            state
                .legal_actions(&betting)
                .unwrap()
                .iter()
                .any(|a| matches!(
                    a,
                    Action::RaiseTo {
                        to: MwChips(3000),
                        all_in: true,
                        full_raise: false
                    }
                ))
        );
    }

    #[test]
    fn baseline_is_passive_and_script_adds_wagers() {
        let (state, mut betting) = state(20, 3);
        assert!(
            !state
                .legal_actions(&betting)
                .unwrap()
                .iter()
                .any(Action::is_aggressive)
        );
        with_script(&mut betting, "preflop { add raise [2.5bb] }");

        let opening_actions = state.legal_actions(&betting).unwrap();
        assert!(opening_actions.iter().any(|action| matches!(
            action,
            Action::RaiseTo {
                to: MwChips(2_500),
                ..
            }
        )));
    }

    #[test]
    fn preflop_open_sizes_are_scripted() {
        let (mut state, mut betting) = state(20, 3);
        with_script(&mut betting, "preflop { add raise [2.5bb, 4bb] }");
        let opening_actions = state.legal_actions(&betting).unwrap();
        assert!(opening_actions.iter().any(|action| matches!(
            action,
            Action::RaiseTo {
                to: MwChips(2_500),
                ..
            }
        )));
        let limp = opening_actions
            .into_iter()
            .find(|action| matches!(action, Action::Call { .. }))
            .unwrap();
        state.apply(limp, &betting).unwrap();
        let isolation_actions = state.legal_actions(&betting).unwrap();
        assert!(isolation_actions.iter().any(|action| matches!(
            action,
            Action::RaiseTo {
                to: MwChips(4_000),
                ..
            }
        )));
    }

    fn state_with_bb_facing_a_raise(betting: &mut BettingConfig) -> BettingState {
        let (mut bb_state, _) = state(100, 3);
        let open_raise = bb_state
            .legal_actions(betting)
            .unwrap()
            .into_iter()
            .find(|action| {
                matches!(
                    action,
                    Action::RaiseTo {
                        to: MwChips(3_000),
                        ..
                    }
                )
            })
            .unwrap();
        bb_state.apply(open_raise, betting).unwrap();
        let call = bb_state
            .legal_actions(betting)
            .unwrap()
            .into_iter()
            .find(|action| matches!(action, Action::Call { .. }))
            .unwrap();
        bb_state.apply(call, betting).unwrap();
        assert_eq!(bb_state.to_act, Some(SeatId(2)));
        bb_state
    }

    #[test]
    fn min_raise_size_emits_exactly_the_minimum_full_raise_target() {
        let (_, mut betting) = state(100, 3);
        with_script(
            &mut betting,
            "preflop { add raise [3bb] } preflop when aggressions >= 1 { replace raise [min, 3x] }",
        );
        let bb_state = state_with_bb_facing_a_raise(&mut betting);

        // bet_to_match = 3bb, last_full_raise = 2bb, so the minimum full
        // raise target is 5bb; the 3x-previous-bet size is 9bb, distinct
        // from the minimum.
        let actions = bb_state.legal_actions(&betting).unwrap();
        assert!(actions.iter().any(|action| matches!(
            action,
            Action::RaiseTo {
                to: MwChips(5_000),
                full_raise: true,
                all_in: false,
            }
        )));
        assert!(actions.iter().any(|action| matches!(
            action,
            Action::RaiseTo {
                to: MwChips(9_000),
                ..
            }
        )));
    }

    #[test]
    fn stack_fraction_ladder_scales_off_the_actors_maximum() {
        let (_, mut betting) = state(100, 3);
        with_script(
            &mut betting,
            "preflop { add raise [3bb] } preflop when aggressions >= 1 { replace raise [25%stack, 50%stack] }",
        );
        let bb_state = state_with_bb_facing_a_raise(&mut betting);

        // BB's maximum = actor_wager (1bb already posted) + remaining stack
        // (99bb) = 100bb = 100_000 chips. Neither fraction is clipped by the
        // minimum (5bb) or the maximum (100bb).
        let actions = bb_state.legal_actions(&betting).unwrap();
        assert!(actions.iter().any(|action| matches!(
            action,
            Action::RaiseTo {
                to: MwChips(25_000),
                ..
            }
        )));
        assert!(actions.iter().any(|action| matches!(
            action,
            Action::RaiseTo {
                to: MwChips(50_000),
                ..
            }
        )));
    }

    #[test]
    fn jam_raise_above_a_third_of_the_stack_is_strict_and_deduplicates_all_in() {
        let actions_for = |raise_to_bb: f64, script: &str| {
            let (mut state, mut betting) = state(99, 3);
            with_script(
                &mut betting,
                &format!(
                    "preflop {{ add raise [3bb, a] }} preflop when aggressions >= 1 {{ replace raise [{raise_to_bb}bb, a] }} {script}"
                ),
            );

            let open = state
                .legal_actions(&betting)
                .unwrap()
                .into_iter()
                .find(|action| {
                    matches!(
                        action,
                        Action::RaiseTo {
                            to: MwChips(3_000),
                            ..
                        }
                    )
                })
                .unwrap();
            state.apply(open, &betting).unwrap();
            let call = state
                .legal_actions(&betting)
                .unwrap()
                .into_iter()
                .find(|action| matches!(action, Action::Call { .. }))
                .unwrap();
            state.apply(call, &betting).unwrap();
            assert_eq!(state.to_act, Some(SeatId(2)));
            state.legal_actions(&betting).unwrap()
        };
        let raise_to = |actions: &[Action], to: MwChips, all_in: bool| {
            actions
                .iter()
                .filter(|action| {
                    matches!(
                        action,
                        Action::RaiseTo { to: found, all_in: found_all_in, .. }
                            if *found == to && *found_all_in == all_in
                    )
                })
                .count()
        };
        // BB's M is 99 BB, so `33.333%stack` resolves to exactly 33 BB.
        let above = "preflop when aggressions >= 1 { jam raise > 33.333%stack }";
        for retained in [MwChips(32_999), MwChips(33_000)] {
            let actions = actions_for(nlh::ChipScale::DEFAULT.to_bb(retained), above);
            assert_eq!(raise_to(&actions, retained, false), 1);
            assert_eq!(raise_to(&actions, MwChips(99_000), true), 1);
        }
        let jammed = actions_for(33.001, above);
        assert_eq!(raise_to(&jammed, MwChips(33_001), false), 0);
        assert_eq!(raise_to(&jammed, MwChips(99_000), true), 1);

        let at_least = "preflop when aggressions >= 1 { jam raise >= 33.333%stack }";
        let jammed = actions_for(33.0, at_least);
        assert_eq!(raise_to(&jammed, MwChips(33_000), false), 0);
        assert_eq!(raise_to(&jammed, MwChips(99_000), true), 1);

        // The condition keeps the threshold away from an opening size, even
        // when that open is above one third of the stack.
        let (opening_state, mut opening_betting) = state(99, 3);
        with_script(
            &mut opening_betting,
            &format!("preflop {{ add raise [40bb] }} {above}"),
        );
        let opening = opening_state.legal_actions(&opening_betting).unwrap();
        assert_eq!(raise_to(&opening, MwChips(40_000), false), 1);
    }

    #[test]
    fn merge_raise_keeps_the_larger_target_with_a_pot_or_bb_width() {
        let raises_for = |script: &str| {
            let (state, mut betting) = state(99, 3);
            with_script(
                &mut betting,
                &format!("preflop {{ add raise [2bb, 2.5bb, 3bb, a] }} {script}"),
            );
            let actions = state.legal_actions(&betting).unwrap();
            assert!(actions.contains(&Action::Fold));
            actions
                .iter()
                .filter_map(|action| match action {
                    Action::RaiseTo { to, .. } => Some(to.raw()),
                    _ => None,
                })
                .collect::<Vec<_>>()
        };
        assert_eq!(raises_for(""), [2_000, 2_500, 3_000, 99_000]);
        // 2.5 is within 0.5 BB of the kept 3 (inclusive); 2 is 1 BB below it.
        assert_eq!(
            raises_for("preflop { merge raise within 0.5bb }"),
            [2_000, 3_000, 99_000]
        );
        // The pot after the 1 BB call is 2.5 BB, so 20% of it is 0.5 BB.
        assert_eq!(
            raises_for("preflop { merge raise within 20% }"),
            [2_000, 3_000, 99_000]
        );
        assert_eq!(
            raises_for("preflop { merge raise within 100%stack }"),
            [99_000]
        );
        assert_eq!(
            raises_for("preflop { merge bet within 100%stack }"),
            [2_000, 2_500, 3_000, 99_000]
        );
    }

    #[test]
    fn tree_checkdown_skips_a_matching_street_without_decision_nodes() {
        let (mut state, mut betting) = state(20, 3);
        with_script(&mut betting, "flop when players >= 3 { checkdown }");
        while state.street == Street::Preflop {
            let actions = state.legal_actions(&betting).unwrap();
            let action = actions
                .into_iter()
                .find(|action| matches!(action, Action::Call { .. } | Action::Check))
                .unwrap();
            state.apply(action, &betting).unwrap();
        }
        assert_eq!(state.street, Street::Turn);
        assert_eq!(state.phase, HandPhase::Betting);
    }

    fn flop(script: &str, players: usize) -> (BettingState, BettingConfig) {
        let (mut state, mut betting) = state(20, players);
        with_script(&mut betting, script);
        while state.street == Street::Preflop {
            let action = state
                .legal_actions(&betting)
                .unwrap()
                .into_iter()
                .find(|a| matches!(a, Action::Call { .. } | Action::Check))
                .unwrap();
            state.apply(action, &betting).unwrap();
        }
        (state, betting)
    }

    #[test]
    fn conditional_checkdown_checks_only_button_and_folds_facing_a_bet() {
        let (mut state, betting) = flop(
            "flop { add bet [1bb] } flop when position == BTN { checkdown }",
            3,
        );
        assert_eq!(state.to_act, Some(SeatId(1)));
        assert!(state.legal_actions(&betting).unwrap().len() > 1);
        state.apply(Action::Check, &betting).unwrap();
        assert_eq!(state.to_act, Some(SeatId(2)));
        assert!(state.legal_actions(&betting).unwrap().len() > 1);
        state.apply(Action::Check, &betting).unwrap();
        assert_eq!(state.street, Street::Turn); // BTN's check was elided.
        assert_eq!(state.seats[SeatId(0)].status, SeatStatus::Active);

        let (mut state, betting) = flop(
            "flop { add bet [1bb] } flop when position == BTN { checkdown }",
            3,
        );
        let bet = state
            .legal_actions(&betting)
            .unwrap()
            .into_iter()
            .find(|a| matches!(a, Action::BetTo { .. }))
            .unwrap();
        state.apply(bet, &betting).unwrap();
        assert_eq!(state.to_act, Some(SeatId(2)));
        state.apply(Action::Fold, &betting).unwrap();
        assert_eq!(state.seats[SeatId(0)].status, SeatStatus::Folded);
        assert_eq!(state.phase, HandPhase::Uncontested { winner: SeatId(1) });
        assert_eq!(state.to_act, None);
        assert!(state.pending.is_empty());
        assert_eq!(state.players_on_street(Street::Flop), 1);
    }

    #[test]
    fn later_matching_edits_decide_whether_checkdown_turn_is_elided() {
        let (mut state, betting) = flop("flop when position == BTN { checkdown add bet [1bb] }", 2);
        state.apply(Action::Check, &betting).unwrap();
        assert_eq!(state.street, Street::Flop);
        assert_eq!(state.to_act, Some(SeatId(0)));
        let menu = state.legal_actions(&betting).unwrap();
        assert!(matches!(
            menu.as_slice(),
            [
                Action::Check,
                Action::BetTo {
                    to: MwChips(1000),
                    ..
                }
            ]
        ));

        // Matching but inapplicable raise adds nothing: final check is forced.
        let (mut state, betting) =
            flop("flop when position == BTN { checkdown add raise [1bb] }", 2);
        state.apply(Action::Check, &betting).unwrap();
        assert_eq!(state.street, Street::Turn);
    }
}
