//! Common source-ordered menu edits. Conditions are evaluated by the caller.
use super::{ActionKind, Effect};
use crate::betting::{Action, BettingState, wager_action};
use crate::{MwChips, SeatId, SizeContext, SizeSpec};

/// Street-relative view of one decision. HU fills this directly from its compact
/// line state; no seat table or action history is needed for menu expansion.
pub struct BettingMenuState {
    pub actor_wager: MwChips,
    pub sizing: SizeContext,
    pub can_raise: bool,
}

impl BettingMenuState {
    pub fn from_state(state: &BettingState, actor: SeatId) -> Self {
        Self {
            actor_wager: state.current_wager(actor),
            sizing: state.size_context(actor),
            can_raise: state.can_raise(actor),
        }
    }

    fn facing(&self) -> bool {
        self.actor_wager.raw() < self.sizing.previous_bet
    }

    fn wager_kind(&self) -> ActionKind {
        // A live blind may check or raise even though there is no call due.
        if self.sizing.previous_bet == 0 {
            ActionKind::Bet
        } else {
            ActionKind::Raise
        }
    }

    fn call(&self) -> Action {
        Action::Call {
            amount: MwChips(self.sizing.called_to) - self.actor_wager,
            all_in: self.sizing.called_to == self.sizing.maximum,
        }
    }

    fn wager(&self, target: u64) -> Option<Action> {
        wager_action(
            MwChips(self.sizing.previous_bet),
            MwChips(self.sizing.minimum),
            MwChips(self.sizing.maximum),
            MwChips(target),
        )
    }

    fn add(&self, actions: &mut Vec<Action>, kind: ActionKind, sizes: &[SizeSpec]) {
        match kind {
            ActionKind::Check if !self.facing() => actions.push(Action::Check),
            ActionKind::Fold if self.facing() => actions.push(Action::Fold),
            ActionKind::Call if self.facing() => actions.push(self.call()),
            _ if self.can_raise && kind == self.wager_kind() => {
                actions.extend(
                    sizes
                        .iter()
                        .filter_map(|s| self.wager(self.sizing.resolve_u64(*s))),
                );
            }
            _ => {}
        }
    }
}

fn key(action: &Action) -> (ActionKind, u64) {
    match action {
        Action::Fold => (ActionKind::Fold, 0),
        Action::Check => (ActionKind::Check, 0),
        Action::Call { .. } => (ActionKind::Call, 0),
        Action::BetTo { to, .. } => (ActionKind::Bet, to.raw()),
        Action::RaiseTo { to, .. } => (ActionKind::Raise, to.raw()),
    }
}

/// Apply matching rules in source order. Recreate legal passive candidates
/// directly instead of cloning the base menu and allocating a list per edit.
pub fn apply_rules<'a>(
    menu: &BettingMenuState,
    rules: impl IntoIterator<Item = (Effect, Option<ActionKind>, &'a [SizeSpec])>,
) -> Result<Vec<Action>, String> {
    let mut actions = if menu.facing() {
        vec![Action::Fold, menu.call()]
    } else {
        vec![Action::Check]
    };
    for (effect, kind, sizes) in rules {
        if effect == Effect::Checkdown {
            actions.clear();
            actions.push(if menu.facing() {
                Action::Fold
            } else {
                Action::Check
            });
            continue;
        }
        let kind = kind.ok_or("non-checkdown rule requires action")?;
        match effect {
            Effect::Jam(bound) => {
                let [size] = sizes else {
                    return Err("jam requires exactly one threshold".into());
                };
                if menu.can_raise && kind == menu.wager_kind() {
                    let threshold = menu.sizing.threshold_u64(*size);
                    for action in &mut actions {
                        let (k, target) = key(action);
                        if k == kind && bound.holds(target, threshold) {
                            *action = menu.wager(menu.sizing.maximum).expect("legal all-in");
                        }
                    }
                }
            }
            Effect::Merge => {
                let [size] = sizes else {
                    return Err("merge requires exactly one width".into());
                };
                if menu.can_raise && kind == menu.wager_kind() {
                    let mut targets = actions
                        .iter()
                        .filter_map(|a| {
                            let (k, t) = key(a);
                            (k == kind).then_some(t)
                        })
                        .collect();
                    crate::merge_targets(&mut targets, menu.sizing.merge_width_u64(*size));
                    actions.retain(|a| {
                        let (k, t) = key(a);
                        k != kind || targets.contains(&t)
                    });
                }
                continue;
            }
            Effect::Add | Effect::Remove | Effect::Replace | Effect::Force => {
                if effect == Effect::Force {
                    actions.clear();
                } else if effect != Effect::Add {
                    actions.retain(|a| key(a).0 != kind);
                }
                if effect == Effect::Remove {
                    continue;
                }
                menu.add(&mut actions, kind, sizes);
            }
            Effect::Checkdown => unreachable!(),
        }
        actions.sort_unstable_by_key(|a| {
            let (kind, target) = key(a);
            (kind as u8, target)
        });
        actions.dedup();
    }
    Ok(actions)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::Rounding;

    fn menu() -> BettingMenuState {
        BettingMenuState {
            actor_wager: MwChips::ZERO,
            can_raise: true,
            sizing: SizeContext {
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

    fn keys<'a>(
        menu: &BettingMenuState,
        rules: impl IntoIterator<Item = (Effect, Option<ActionKind>, &'a [SizeSpec])>,
    ) -> Vec<(ActionKind, u64)> {
        apply_rules(menu, rules).unwrap().iter().map(key).collect()
    }

    #[test]
    fn edits_sort_dedup_and_restore_passive_candidates() {
        use ActionKind::*;
        use Effect::*;
        let sizes = chips(&[300, 100, 300, 200]);
        let other = chips(&[500]);
        let m = menu();
        let run = |rules: Vec<_>| keys(&m, rules);
        assert_eq!(
            run(vec![(Add, Some(Bet), sizes.as_slice())]),
            [(Check, 0), (Bet, 100), (Bet, 200), (Bet, 300)]
        );
        assert_eq!(
            run(vec![
                (Add, Some(Bet), &sizes),
                (Replace, Some(Bet), &other),
                (Remove, Some(Check), &[]),
                (Add, Some(Check), &[]),
            ]),
            [(Check, 0), (Bet, 500)]
        );
        assert_eq!(
            run(vec![(Add, Some(Bet), &sizes), (Remove, Some(Bet), &[])]),
            [(Check, 0)]
        );
        assert_eq!(run(vec![(Force, Some(Bet), &other)]), [(Bet, 500)]);
        assert_eq!(
            run(vec![(Add, Some(Raise), &sizes), (Checkdown, None, &[])]),
            [(Check, 0)]
        );
        let mut m = menu();
        m.sizing.previous_bet = 100;
        m.sizing.called_to = 100;
        assert_eq!(keys(&m, [(Checkdown, None, &[][..])]), [(Fold, 0)]);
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
                vec![(Check, 0), (Bet, 100), (Bet, 180), (Bet, 1000)],
            ),
            (
                Above,
                vec![(Check, 0), (Bet, 100), (Bet, 180), (Bet, 200), (Bet, 1000)],
            ),
        ] {
            assert_eq!(
                keys(
                    &m,
                    [
                        (Add, Some(Bet), sizes.as_slice()),
                        (Jam(bound), Some(Bet), threshold.as_slice()),
                    ]
                ),
                expected
            );
        }
        assert_eq!(
            keys(
                &m,
                [
                    (Add, Some(Bet), sizes.as_slice()),
                    (Merge, Some(Bet), width.as_slice()),
                ]
            ),
            [(Check, 0), (Bet, 180), (Bet, 300)]
        );
        let mut m = menu();
        m.sizing.minimum = 1200;
        assert_eq!(m.sizing.threshold_u64(SizeSpec::MinRaise), 1000);
        assert_eq!(
            keys(&m, [(Add, Some(Bet), sizes.as_slice())]),
            [(Check, 0), (Bet, 1000)]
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
