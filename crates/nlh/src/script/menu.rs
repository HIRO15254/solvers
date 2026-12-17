//! Common source-ordered menu edits. Conditions are evaluated by the caller.
use super::{ActionKind, Effect};
use crate::betting::{Action, BettingState};
use crate::{MwChips, SeatId, SizeSpec};

/// State/action adapter. Targets are street totals; sizing retains the caller's
/// chip precision. `wager` returns None when wagering rights are closed.
pub trait Menu {
    type Action: Clone + Eq;
    fn base(&self) -> Vec<Self::Action>;
    fn key(&self, action: &Self::Action) -> (ActionKind, u64);
    fn wager(&self, target: u64) -> Option<Self::Action>;
    fn wager_kind(&self) -> ActionKind;
    fn resolve(&self, size: SizeSpec) -> u64;
    fn threshold(&self, size: SizeSpec) -> u64;
    fn width(&self, size: SizeSpec) -> u64;
    fn maximum(&self) -> u64;
}

/// Apply matching rules in source order. Malformed compiled rules are reported
/// consistently; consumers with compiled-rule invariants may assert success.
pub fn apply_rules<'a, M: Menu>(
    menu: &M,
    rules: impl IntoIterator<Item = (Effect, Option<ActionKind>, &'a [SizeSpec])>,
) -> Result<Vec<M::Action>, String> {
    let base = menu.base();
    let mut actions = base.clone();
    for (effect, kind, sizes) in rules {
        if effect == Effect::Checkdown {
            actions = base
                .iter()
                .filter(|a| matches!(menu.key(a).0, ActionKind::Check | ActionKind::Fold))
                .cloned()
                .collect();
        } else {
            let kind = kind.ok_or("non-checkdown rule requires action")?;
            match effect {
                Effect::Jam(bound) => {
                    let [size] = sizes else {
                        return Err("jam requires exactly one threshold".into());
                    };
                    if kind == menu.wager_kind() {
                        let threshold = menu.threshold(*size);
                        for action in &mut actions {
                            let (k, target) = menu.key(action);
                            if k == kind
                                && bound.holds(target, threshold)
                                && let Some(all_in) = menu.wager(menu.maximum())
                            {
                                *action = all_in;
                            }
                        }
                    }
                }
                Effect::Merge => {
                    let [size] = sizes else {
                        return Err("merge requires exactly one width".into());
                    };
                    if kind == menu.wager_kind() {
                        let mut targets = actions
                            .iter()
                            .filter_map(|a| {
                                let (k, t) = menu.key(a);
                                (k == kind).then_some(t)
                            })
                            .collect();
                        crate::merge_targets(&mut targets, menu.width(*size));
                        actions.retain(|a| {
                            let (k, t) = menu.key(a);
                            k != kind || targets.contains(&t)
                        });
                    }
                }
                _ => {
                    let candidates = if matches!(kind, ActionKind::Bet | ActionKind::Raise) {
                        if kind == menu.wager_kind() {
                            sizes
                                .iter()
                                .filter_map(|s| menu.wager(menu.resolve(*s)))
                                .collect()
                        } else {
                            Vec::new()
                        }
                    } else {
                        base.iter()
                            .filter(|a| menu.key(a).0 == kind)
                            .cloned()
                            .collect()
                    };
                    match effect {
                        Effect::Add => actions.extend(candidates),
                        Effect::Remove => actions.retain(|a| menu.key(a).0 != kind),
                        Effect::Replace => {
                            actions.retain(|a| menu.key(a).0 != kind);
                            actions.extend(candidates);
                        }
                        Effect::Force => actions = candidates,
                        _ => unreachable!(),
                    }
                }
            }
        }
        actions.sort_by_key(|a| {
            let (kind, target) = menu.key(a);
            (
                match kind {
                    ActionKind::Fold => 0,
                    ActionKind::Check => 1,
                    ActionKind::Call => 2,
                    ActionKind::Bet | ActionKind::Raise => 3,
                },
                target,
            )
        });
        actions.dedup();
    }
    Ok(actions)
}

/// The menu of one seat of the shared n-player betting state (P2's trees).
pub struct BettingMenuState<'a> {
    pub state: &'a BettingState,
    pub actor: SeatId,
}
impl Menu for BettingMenuState<'_> {
    type Action = Action;
    fn base(&self) -> Vec<Action> {
        if self.state.amount_to_call(self.actor) == MwChips::ZERO {
            vec![Action::Check]
        } else {
            vec![Action::Fold, self.state.call_action(self.actor)]
        }
    }
    fn wager_kind(&self) -> super::ActionKind {
        if self.state.bet_to_match == MwChips::ZERO {
            super::ActionKind::Bet
        } else {
            super::ActionKind::Raise
        }
    }
    fn key(&self, action: &Action) -> (super::ActionKind, u64) {
        use super::ActionKind as K;
        match action {
            Action::Fold => (K::Fold, 0),
            Action::Check => (K::Check, 0),
            Action::Call { .. } => (K::Call, 0),
            Action::BetTo { to, .. } => (K::Bet, to.raw()),
            Action::RaiseTo { to, .. } => (K::Raise, to.raw()),
        }
    }
    fn wager(&self, target: u64) -> Option<Action> {
        self.state
            .can_raise(self.actor)
            .then(|| self.state.action_for_target(self.actor, MwChips(target)))
            .flatten()
    }
    fn resolve(&self, size: SizeSpec) -> u64 {
        self.state.resolve_size(self.actor, &size).raw()
    }
    fn threshold(&self, size: SizeSpec) -> u64 {
        self.state.jam_threshold(self.actor, &size).raw()
    }
    fn width(&self, size: SizeSpec) -> u64 {
        self.state.merge_width(self.actor, &size).raw()
    }
    fn maximum(&self) -> u64 {
        self.state.maximum_target(self.actor).raw()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{Rounding, SizeContext};
    #[derive(Clone, PartialEq, Eq, Debug)]
    struct Action(ActionKind, u64);
    struct TestMenu {
        facing: bool,
        context: SizeContext,
    }
    impl Menu for TestMenu {
        type Action = Action;
        fn base(&self) -> Vec<Action> {
            if self.facing {
                vec![Action(ActionKind::Fold, 0), Action(ActionKind::Call, 0)]
            } else {
                vec![Action(ActionKind::Check, 0)]
            }
        }
        fn key(&self, a: &Action) -> (ActionKind, u64) {
            (a.0, a.1)
        }
        fn wager_kind(&self) -> ActionKind {
            if self.facing {
                ActionKind::Raise
            } else {
                ActionKind::Bet
            }
        }
        fn wager(&self, t: u64) -> Option<Action> {
            (t > self.context.previous_bet).then_some(Action(self.wager_kind(), t))
        }
        fn resolve(&self, s: SizeSpec) -> u64 {
            self.context.resolve_u64(s)
        }
        fn threshold(&self, s: SizeSpec) -> u64 {
            self.context.threshold_u64(s)
        }
        fn width(&self, s: SizeSpec) -> u64 {
            self.context.merge_width_u64(s)
        }
        fn maximum(&self) -> u64 {
            self.context.maximum
        }
    }
    fn menu() -> TestMenu {
        TestMenu {
            facing: false,
            context: SizeContext {
                big_blind: 100,
                called_to: 0,
                pot_after_call: 200,
                previous_bet: 0,
                minimum: 100,
                maximum: 1000,
                effective_stack: 1000,
                streets_remaining: 3,
                rounding: Rounding::Nearest,
            },
        }
    }
    fn chips(values: &[u64]) -> Vec<SizeSpec> {
        values
            .iter()
            .map(|&value| SizeSpec::ToChips { value })
            .collect()
    }
    #[test]
    fn edits_sort_dedup_and_restore_passive_candidates() {
        use ActionKind::*;
        use Effect::*;
        let sizes = chips(&[300, 100, 300, 200]);
        let other = chips(&[500]);
        let m = menu();
        let run = |rules: Vec<_>| apply_rules(&m, rules).unwrap();
        assert_eq!(
            run(vec![(Add, Some(Bet), sizes.as_slice())]),
            vec![
                Action(Check, 0),
                Action(Bet, 100),
                Action(Bet, 200),
                Action(Bet, 300)
            ]
        );
        assert_eq!(
            run(vec![
                (Add, Some(Bet), &sizes),
                (Replace, Some(Bet), &other),
                (Remove, Some(Check), &[]),
                (Add, Some(Check), &[])
            ]),
            vec![Action(Check, 0), Action(Bet, 500)]
        );
        assert_eq!(
            run(vec![(Add, Some(Bet), &sizes), (Remove, Some(Bet), &[])]),
            vec![Action(Check, 0)]
        );
        assert_eq!(
            run(vec![(Force, Some(Bet), &other)]),
            vec![Action(Bet, 500)]
        );
        assert_eq!(
            run(vec![(Add, Some(Raise), &sizes), (Checkdown, None, &[])]),
            vec![Action(Check, 0)]
        );
        let mut m = menu();
        m.facing = true;
        assert_eq!(
            apply_rules(&m, [(Checkdown, None, &[][..])]).unwrap(),
            vec![Action(Fold, 0)]
        );
    }
    #[test]
    fn jam_bounds_merge_and_short_stack_lift() {
        use super::super::JamBound::*;
        use ActionKind::*;
        use Effect::*;
        let sizes = chips(&[100, 180, 200, 300]);
        let threshold = chips(&[200]);
        let width = chips(&[100]);
        let m = menu();
        for (bound, expected) in [
            (
                AtLeast,
                vec![
                    Action(Check, 0),
                    Action(Bet, 100),
                    Action(Bet, 180),
                    Action(Bet, 1000),
                ],
            ),
            (
                Above,
                vec![
                    Action(Check, 0),
                    Action(Bet, 100),
                    Action(Bet, 180),
                    Action(Bet, 200),
                    Action(Bet, 1000),
                ],
            ),
        ] {
            assert_eq!(
                apply_rules(
                    &m,
                    [
                        (Add, Some(Bet), sizes.as_slice()),
                        (Jam(bound), Some(Bet), threshold.as_slice())
                    ]
                )
                .unwrap(),
                expected
            );
        }
        assert_eq!(
            apply_rules(
                &m,
                [
                    (Add, Some(Bet), sizes.as_slice()),
                    (Merge, Some(Bet), width.as_slice())
                ]
            )
            .unwrap(),
            vec![Action(Check, 0), Action(Bet, 180), Action(Bet, 300)]
        );
        let mut m = menu();
        m.context.minimum = 1200;
        assert_eq!(m.threshold(SizeSpec::MinRaise), 1000);
        assert_eq!(
            apply_rules(&m, [(Add, Some(Bet), sizes.as_slice())]).unwrap(),
            vec![Action(Check, 0), Action(Bet, 1000)]
        );
    }
    #[test]
    fn malformed_rules_are_errors() {
        assert!(apply_rules(&menu(), [(Effect::Add, None, &[][..])]).is_err());
        assert!(
            apply_rules(
                &menu(),
                [(
                    Effect::Jam(super::super::JamBound::Above),
                    Some(ActionKind::Bet),
                    &[][..]
                )]
            )
            .is_err()
        );
        assert!(apply_rules(&menu(), [(Effect::Merge, Some(ActionKind::Bet), &[][..])]).is_err());
    }
}
