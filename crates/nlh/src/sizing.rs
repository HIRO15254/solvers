//! Bet-size literal grammar shared by every config family that lowers bet
//! and raise trees.
//!
//! Bare decimals and `bb` denote big blinds, `c` denotes chips, and `%`
//! denotes a pot fraction. Other suffixes express stack fractions, multiples
//! of the wager faced, or geometric sizes.

use crate::Rounding;
use serde::{Deserialize, Serialize};

/// A single configured bet/raise size, before it is resolved against a
/// concrete betting state.
///
/// Both TOML (`kind` tag) and the JSON game fingerprint identify variants by
/// name, not by declaration order, so appending a new variant at the end is
/// always compatible with existing configs and fingerprints.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "kebab-case", deny_unknown_fields)]
pub enum SizeSpec {
    ToBb {
        value: f64,
    },
    PotAfterCall {
        fraction: f64,
    },
    PreviousBetMultiple {
        factor: f64,
    },
    /// Resolves to the smaller of the all-in and minimum full raise/bet target for the
    /// current node (`BettingState::minimum_full_target`). Appended after the
    /// original three variants: both TOML (`kind` tag) and the JSON game
    /// fingerprint identify variants by name, so this ordering is purely
    /// cosmetic and does not break existing configs or fingerprints.
    MinRaise,
    /// Resolves to `fraction` of the acting seat's maximum possible target
    /// (`actor_wager + remaining stack`), i.e. a fraction of an effective
    /// all-in. Appended after the original three variants for the same
    /// name-tagged-serialization reason as `MinRaise`.
    StackFraction {
        fraction: f64,
    },
    AllIn,
    EffectiveStackFraction {
        fraction: f64,
    },
    GeometricAllIn {
        streets: u8,
    },
    /// Exact absolute target in chips.
    ToChips {
        value: u64,
    },
    /// Pio's bare `e`: geometric over however many betting streets are left
    /// from the one being resolved (three on the flop, two on the turn, one
    /// on the river). A separate variant rather than
    /// `GeometricAllIn { streets: Option<u8> }` so the existing variant's
    /// serialized shape — which multiway game fingerprints hash — is
    /// untouched.
    GeometricAllInRemaining,
}

/// Historical caller unit, retained in the API; both absolute units are
/// accepted regardless of the caller.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum SizeUnit {
    Bb,
    Chips,
}

/// A bet-size literal that does not match the grammar, or whose number is
/// out of range for its suffix (non-finite, non-positive, or a raise
/// multiple that is not strictly greater than one).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ParseSizeError(pub String);

impl std::fmt::Display for ParseSizeError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}", self.0)
    }
}

impl std::error::Error for ParseSizeError {}

impl SizeSpec {
    /// Parses a size literal. Bare decimals and `bb` are BB, `c` is chips,
    /// and `%` is a percentage of the pot.
    pub fn parse(source: &str, _unit: SizeUnit) -> Result<SizeSpec, ParseSizeError> {
        let source = source.trim();
        if source == "min" {
            return Ok(SizeSpec::MinRaise);
        }
        if source == "a" {
            return Ok(SizeSpec::AllIn);
        }
        if source == "e" {
            return Ok(SizeSpec::GeometricAllInRemaining);
        }
        let (number, kind) = ["%effective", "%stack", "%", "bb", "c", "x", "e", ""]
            .into_iter()
            .find_map(|suffix| source.strip_suffix(suffix).map(|number| (number, suffix)))
            .ok_or_else(|| ParseSizeError(format!("invalid tree size literal {source:?}")))?;
        let (whole, fraction) = number.split_once('.').unwrap_or((number, ""));
        if whole.is_empty()
            || (number.contains('.') && fraction.is_empty())
            || !whole
                .bytes()
                .chain(fraction.bytes())
                .all(|b| b.is_ascii_digit())
        {
            return Err(ParseSizeError(format!(
                "invalid number in tree size {source:?}"
            )));
        }
        if kind == "c" {
            if number.contains('.') || (number.len() > 1 && number.starts_with('0')) {
                return Err(ParseSizeError(format!(
                    "chip size must be an integer: {source:?}"
                )));
            }
            let value = number
                .parse::<u64>()
                .map_err(|_| ParseSizeError(format!("chip size is out of range: {source:?}")))?;
            if value == 0 {
                return Err(ParseSizeError(format!(
                    "tree size must be positive: {source:?}"
                )));
            }
            return Ok(SizeSpec::ToChips { value });
        }
        let value = number.parse::<f64>().map_err(|_| {
            // With the empty suffix nothing was recognized at all, so say
            // that rather than blaming a number the author never wrote.
            if kind.is_empty() {
                ParseSizeError(format!("invalid tree size literal {source:?}"))
            } else {
                ParseSizeError(format!("invalid number in tree size {source:?}"))
            }
        })?;
        if !value.is_finite() || value <= 0.0 {
            return Err(ParseSizeError(format!(
                "tree size must be finite and positive: {source:?}"
            )));
        }
        Ok(match kind {
            "bb" | "" => SizeSpec::ToBb { value },
            "%" if value >= 1.0 => SizeSpec::PotAfterCall {
                fraction: value / 100.0,
            },
            "%" => {
                return Err(ParseSizeError(format!(
                    "pot percentage must be at least one: {source:?}"
                )));
            }
            "e" if !number.contains('.')
                && value >= 1.0
                && value.fract() == 0.0
                && value <= f64::from(u8::MAX) =>
            {
                SizeSpec::GeometricAllIn {
                    streets: value as u8,
                }
            }
            "e" => {
                return Err(ParseSizeError(format!(
                    "geometric street count must be a whole number of at least one: {source:?}"
                )));
            }
            "x" if value > 1.0 => SizeSpec::PreviousBetMultiple { factor: value },
            "x" => {
                return Err(ParseSizeError(format!(
                    "current-bet multiple must be greater than one: {source:?}"
                )));
            }
            "%effective" => SizeSpec::EffectiveStackFraction {
                fraction: value / 100.0,
            },
            "%stack" => SizeSpec::StackFraction {
                fraction: value / 100.0,
            },
            _ => unreachable!(),
        })
    }

    /// Renders a size in the literal grammar.
    pub fn render(self, _unit: SizeUnit) -> String {
        match self {
            SizeSpec::ToBb { value } => {
                format!("{value}bb")
            }
            SizeSpec::ToChips { value } => format!("{value}c"),
            SizeSpec::PotAfterCall { fraction } => format!("{}%", render_percent(fraction)),
            SizeSpec::PreviousBetMultiple { factor } => format!("{factor}x"),
            SizeSpec::MinRaise => "min".into(),
            SizeSpec::AllIn => "a".into(),
            SizeSpec::EffectiveStackFraction { fraction } => {
                format!("{}%effective", render_percent(fraction))
            }
            SizeSpec::StackFraction { fraction } => {
                format!("{}%stack", render_percent(fraction))
            }
            SizeSpec::GeometricAllIn { streets } => format!("{streets}e"),
            SizeSpec::GeometricAllInRemaining => "e".into(),
        }
    }

    /// Whether a `merge` statement can read this literal as a width: an
    /// amount of the pot after call, BB, chips, or the stack. Literals that
    /// only name a target (`3x`, `min`, `a`, `e`, `3e`) have no width.
    pub fn is_merge_width(self) -> bool {
        matches!(
            self,
            SizeSpec::PotAfterCall { .. }
                | SizeSpec::ToBb { .. }
                | SizeSpec::ToChips { .. }
                | SizeSpec::StackFraction { .. }
                | SizeSpec::EffectiveStackFraction { .. }
        )
    }
}

/// Renders a fraction as a percentage, shortest first.
///
/// `fraction * 100.0` is not exact in binary — `0.29 * 100.0` is
/// `28.999999999999996` — and printing that would put a 17-digit artifact
/// into every effective config that spelled a size as a bare fraction. This
/// walks precisions upward and returns the first one that reads back as the
/// same `f64`, so the rendered literal is both short and exact.
fn render_percent(fraction: f64) -> String {
    let scaled = fraction * 100.0;
    for precision in 0..=17 {
        let text = format!("{scaled:.precision$}");
        if text.parse::<f64>().map(|value| value / 100.0) == Ok(fraction) {
            return text;
        }
    }
    format!("{scaled}")
}

/// Target wager that reaches `maximum` in `streets` equal geometric raises,
/// with the increment snapped to a whole chip by `rounding`. `called_to` is
/// the amount already put in by the acting seat if this raise is called;
/// `pot_after_call` is the pot size once that call is made.
pub fn geometric_allin_target(
    called_to: u64,
    pot_after_call: u64,
    maximum: u64,
    streets: u8,
    rounding: Rounding,
) -> u64 {
    let remaining = maximum.saturating_sub(called_to);
    if remaining == 0 || pot_after_call == 0 {
        return maximum;
    }
    let steps = f64::from(streets.max(1));
    let growth = 1.0 + 2.0 * remaining as f64 / pot_after_call as f64;
    let fraction = (growth.powf(1.0 / steps) - 1.0) / 2.0;
    // The geometric root is computed in binary floating point, not from a
    // decimal input. Preserve the historical whole-chip noise allowance here.
    let exact = pot_after_call as f64 * fraction;
    let nearest = exact.round();
    let increment = if (exact - nearest).abs() <= 1e-9 * nearest.abs().max(1.0) {
        nearest.max(0.0) as u64
    } else {
        rounding.snap(exact)
    };
    called_to
        .checked_add(increment)
        .expect("geometric all-in target overflow")
}

/// The `merge` effect's rule on a candidate target list: walking from the
/// largest target down, keep a target only when it is more than `width`
/// below the last kept one. Leaves the kept targets in descending order.
pub fn merge_targets(targets: &mut Vec<u64>, width: u64) {
    targets.sort_unstable_by(|a, b| b.cmp(a));
    targets.dedup();
    let mut kept = 0;
    for index in 0..targets.len() {
        if kept == 0 || targets[kept - 1] - targets[index] > width {
            targets[kept] = targets[index];
            kept += 1;
        }
    }
    targets.truncate(kept);
}

/// Unit-free inputs for resolving one size to a legal street-relative target.
///
/// Amounts are table chips; `big_blind` is the table's chips per BB.
/// Engines supply their own effective-stack and minimum-full-raise policy.
/// Resolution retains each product's bounds: P1 saturates pot-size addition
/// on `u32`; P2 checks addition on `u64`. Both snap the increment to a whole
/// chip with `rounding` before adding the called wager, then bump the minimum
/// and clamp the stack.
/// Resolution and `min` thresholds always use `minimum.min(maximum)`, including
/// when the stack cannot reach a full wager.
#[derive(Clone, Copy, Debug)]
pub struct SizeContext {
    pub big_blind: u64,
    pub called_to: u64,
    pub pot_after_call: u64,
    pub previous_bet: u64,
    pub minimum: u64,
    /// The actor's street all-in target.
    pub maximum: u64,
    /// The street target the opponents can match: `maximum`, or below it
    /// when every opponent left has less. `%effective` scales it, and `e`/`Ne`
    /// aim at it.
    pub effective_stack: u64,
    pub streets_remaining: u8,
    pub rounding: Rounding,
}
impl SizeContext {
    /// Resolve within P1's `u32` chip range.
    pub fn resolve_u32(self, size: SizeSpec) -> u32 {
        self.bound(self.propose(size, u32::MAX as u64)) as u32
    }

    /// Resolve within P2's `u64` chip range.
    pub fn resolve_u64(self, size: SizeSpec) -> u64 {
        self.bound(self.propose(size, u64::MAX))
    }

    /// A `jam` threshold within P1's `u32` range: the literal's street target,
    /// neither bumped to the minimum nor capped at the stack.
    pub fn threshold_u32(self, size: SizeSpec) -> u32 {
        self.propose(size, u32::MAX as u64) as u32
    }

    /// A `jam` threshold within P2's `u64` range; see [`Self::threshold_u32`].
    pub fn threshold_u64(self, size: SizeSpec) -> u64 {
        self.propose(size, u64::MAX)
    }

    /// A `merge` width within P1's `u32` range: the literal read as an amount
    /// rather than a target. Panics unless [`SizeSpec::is_merge_width`].
    pub fn merge_width_u32(self, size: SizeSpec) -> u32 {
        self.width(size, u32::MAX as u64) as u32
    }

    /// A `merge` width within P2's `u64` range; see [`Self::merge_width_u32`].
    pub fn merge_width_u64(self, size: SizeSpec) -> u64 {
        self.width(size, u64::MAX)
    }

    fn width(self, size: SizeSpec, limit: u64) -> u64 {
        match size {
            SizeSpec::PotAfterCall { fraction } => {
                self.scale_percent(limit, self.pot_after_call, fraction)
            }
            SizeSpec::ToBb { .. }
            | SizeSpec::ToChips { .. }
            | SizeSpec::StackFraction { .. }
            | SizeSpec::EffectiveStackFraction { .. } => self.propose(size, limit),
            _ => panic!("{size:?} is not a merge width"),
        }
    }

    fn bound(self, proposed: u64) -> u64 {
        proposed
            .max(self.minimum.min(self.maximum))
            .min(self.maximum)
    }

    /// Snap a scaled chip amount to a whole chip, capped at `limit`: P1's
    /// `u32` range (`limit == u32::MAX`) or P2's `u64` range.
    fn scale(self, limit: u64, amount: u64, factor: f64) -> u64 {
        crate::decimal::rounded_product(amount, factor, 1, self.rounding)
            .unwrap_or(u64::MAX)
            .min(limit)
    }

    fn scale_percent(self, limit: u64, amount: u64, fraction: f64) -> u64 {
        let percent = render_percent(fraction)
            .parse::<f64>()
            .unwrap_or(f64::INFINITY);
        crate::decimal::rounded_product(amount, percent, 100, self.rounding)
            .unwrap_or(u64::MAX)
            .min(limit)
    }

    fn propose(self, size: SizeSpec, limit: u64) -> u64 {
        let scale = |amount: u64, factor| self.scale(limit, amount, factor);
        match size {
            SizeSpec::ToBb { value } => scale(self.big_blind, value),
            SizeSpec::ToChips { value } => value.min(limit),
            SizeSpec::PotAfterCall { fraction } => {
                let increment = self.scale_percent(limit, self.pot_after_call, fraction);
                if limit == u32::MAX as u64 {
                    self.called_to.saturating_add(increment).min(limit)
                } else {
                    self.called_to
                        .checked_add(increment)
                        .expect("multiway chip addition overflow")
                }
            }
            SizeSpec::PreviousBetMultiple { factor } => scale(self.previous_bet, factor),
            SizeSpec::MinRaise => self.minimum.min(self.maximum),
            SizeSpec::AllIn => self.maximum,
            SizeSpec::StackFraction { fraction } => {
                self.scale_percent(limit, self.maximum, fraction)
            }
            SizeSpec::EffectiveStackFraction { fraction } => {
                self.scale_percent(limit, self.effective_stack, fraction)
            }
            SizeSpec::GeometricAllIn { .. } | SizeSpec::GeometricAllInRemaining => {
                let streets = match size {
                    SizeSpec::GeometricAllIn { streets } => streets,
                    _ => self.streets_remaining,
                };
                let target = geometric_allin_target(
                    self.called_to,
                    self.pot_after_call,
                    self.effective_stack,
                    streets,
                    self.rounding,
                );
                // Reaching the matched stack is the actor's all-in, so `e` on
                // the river and `a` stay one action.
                let target = if target >= self.effective_stack {
                    self.maximum
                } else {
                    target
                };
                if limit == u32::MAX as u64 {
                    u64::from(target as u32)
                } else {
                    target
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn decimal_size_literals_round_exactly() {
        let mut context = SizeContext {
            big_blind: 1,
            called_to: 0,
            pot_after_call: 5250,
            previous_bet: 1505,
            minimum: 0,
            maximum: 5250,
            effective_stack: 5250,
            streets_remaining: 1,
            rounding: Rounding::Nearest,
        };
        let parse = |text| SizeSpec::parse(text, SizeUnit::Bb).unwrap();
        assert_eq!(context.threshold_u64(parse("35%")), 1838);
        assert_eq!(context.threshold_u64(parse("35%stack")), 1838);
        assert_eq!(context.threshold_u64(parse("35%effective")), 1838);
        assert_eq!(context.threshold_u64(parse("2.3x")), 3462);
        context.pot_after_call = 90;
        assert_eq!(context.threshold_u64(parse("35%")), 32);
        assert_eq!(
            parse("35.1%"),
            SizeSpec::PotAfterCall {
                fraction: 35.1 / 100.0
            }
        );
        context.pot_after_call = 1_000_000_001;
        context.rounding = Rounding::Up;
        assert_eq!(context.threshold_u64(parse("50%")), 500_000_001);
        context.rounding = Rounding::Down;
        assert_eq!(context.threshold_u64(parse("50%")), 500_000_000);
    }

    #[test]
    fn percentage_literals_preserve_stored_fractions_and_rendering() {
        for (literal, expected) in [
            (
                "33.3%",
                SizeSpec::PotAfterCall {
                    fraction: 33.3 / 100.0,
                },
            ),
            (
                "33.3%stack",
                SizeSpec::StackFraction {
                    fraction: 33.3 / 100.0,
                },
            ),
            (
                "33.3%effective",
                SizeSpec::EffectiveStackFraction {
                    fraction: 33.3 / 100.0,
                },
            ),
        ] {
            let size = SizeSpec::parse(literal, SizeUnit::Bb).unwrap();
            assert_eq!(size, expected);
            assert_eq!(size.render(SizeUnit::Bb), literal);
        }
    }

    #[test]
    fn geometric_down_retains_integral_all_in() {
        assert_eq!(
            geometric_allin_target(0, 30_000, 20_000, 1, Rounding::Down),
            20_000
        );
    }

    #[test]
    fn geometric_sizes_aim_at_the_matched_stack() {
        // A 25.5 BB flop pot where the actor has 7 BB behind and the opponent 3 BB.
        let covering = SizeContext {
            big_blind: 1_000,
            called_to: 0,
            pot_after_call: 25_500,
            previous_bet: 0,
            minimum: 1_000,
            maximum: 7_000,
            effective_stack: 3_000,
            streets_remaining: 3,
            rounding: Rounding::Nearest,
        };
        let covered = SizeContext {
            maximum: 3_000,
            ..covering
        };
        let e = SizeSpec::GeometricAllInRemaining;
        // `e` grows the pot to the 3 BB both can put in: 930 chips, bumped to the minimum bet.
        assert_eq!(covering.resolve_u64(e), 1_000);
        assert_eq!(covering.resolve_u64(e), covered.resolve_u64(e));
        let two = SizeSpec::GeometricAllIn { streets: 2 };
        assert_eq!(covering.resolve_u64(two), 1_421);
        assert_eq!(covering.resolve_u64(two), covered.resolve_u64(two));
        // Reaching the matched stack is each actor's own all-in.
        let one = SizeSpec::GeometricAllIn { streets: 1 };
        assert_eq!(covering.resolve_u64(one), 7_000);
        assert_eq!(covering.threshold_u64(one), 7_000);
        assert_eq!(covered.resolve_u32(one), 3_000);
    }

    #[test]
    fn scaling_preserves_grid_bounds_and_rounding() {
        let context = |limit_maximum| SizeContext {
            big_blind: 1,
            called_to: 0,
            pot_after_call: 3,
            previous_bet: 1,
            minimum: 0,
            maximum: limit_maximum,
            effective_stack: 3,
            streets_remaining: 1,
            rounding: Rounding::Nearest,
        };
        let half = SizeSpec::StackFraction { fraction: 0.5 };
        assert_eq!(context(3).resolve_u32(half), 2);
        assert_eq!(context(3).resolve_u64(half), 2);
        let double = SizeSpec::StackFraction { fraction: 2.0 };
        assert_eq!(context(u32::MAX as u64).threshold_u32(double), u32::MAX);
        assert_eq!(context(u64::MAX).threshold_u64(double), u64::MAX);
    }

    #[test]
    fn coarse_chips_snap_each_literal_with_its_mode() {
        // Ten chips per BB; pot after call 3.3 BB, facing nothing, 50 BB behind.
        let context = |rounding| SizeContext {
            big_blind: 10,
            called_to: 0,
            pot_after_call: 33,
            previous_bet: 0,
            minimum: 10,
            maximum: 500,
            effective_stack: 500,
            streets_remaining: 3,
            rounding,
        };
        let third = SizeSpec::PotAfterCall { fraction: 0.33 };
        let geometric = SizeSpec::GeometricAllInRemaining;
        let stack = SizeSpec::StackFraction { fraction: 0.333 };
        let chips = SizeSpec::ToChips { value: 7 };
        let bb = SizeSpec::ToBb { value: 2.5 };
        for (rounding, expected) in [
            (Rounding::Down, [10, 10, 35, 166, 10, 25]),
            (Rounding::Nearest, [11, 11, 36, 167, 10, 25]),
            (Rounding::Up, [11, 11, 36, 167, 10, 25]),
        ] {
            let context = context(rounding);
            assert_eq!(
                [
                    context.resolve_u64(third),
                    context.threshold_u64(third),
                    context.resolve_u64(geometric),
                    context.resolve_u64(stack),
                    context.resolve_u64(chips),
                    context.resolve_u64(bb),
                ],
                expected,
                "{rounding:?}"
            );
        }
        // An exact chip stays put whatever the mode.
        let exact = SizeSpec::PotAfterCall { fraction: 0.29 };
        let context = SizeContext {
            pot_after_call: 100,
            ..context(Rounding::Down)
        };
        assert_eq!(context.resolve_u64(exact), 29);
        assert_eq!(context.threshold_u64(chips), 7);
    }

    #[test]
    fn merge_compares_with_the_last_kept_target_and_keeps_the_larger() {
        // 1500 - 1000 > 90 keeps 1000; 925 is within 90 of 1000 (drop),
        // 850 is 150 below the kept 1000 (keep) even though only 75 below
        // the dropped 925, so a chain of close sizes never collapses whole.
        let mut targets = vec![850, 1000, 1500, 925, 750, 1000];
        merge_targets(&mut targets, 90);
        assert_eq!(targets, [1500, 1000, 850, 750]);
        // The width is inclusive: a gap of exactly 90 merges.
        let mut targets = vec![100, 190, 280];
        merge_targets(&mut targets, 90);
        assert_eq!(targets, [280, 100]);
    }

    #[test]
    fn size_resolution_rounds_before_adding_then_clamps() {
        let context = SizeContext {
            big_blind: 1,
            called_to: 1,
            pot_after_call: 3,
            previous_bet: 1,
            minimum: 1,
            maximum: 10,
            effective_stack: 6,
            streets_remaining: 1,
            rounding: Rounding::Nearest,
        };
        let pot = SizeSpec::PotAfterCall { fraction: 0.5 };
        assert_eq!(context.resolve_u32(pot), 3);
        assert_eq!(context.resolve_u64(pot), 3);
        let effective = SizeSpec::EffectiveStackFraction { fraction: 0.5 };
        assert_eq!(context.resolve_u32(effective), 3);
        assert_eq!(context.resolve_u64(effective), 3);
        let saturated = SizeContext {
            called_to: u32::MAX as u64 - 1,
            pot_after_call: u32::MAX as u64,
            maximum: u32::MAX as u64,
            ..context
        };
        assert_eq!(saturated.resolve_u32(pot), u32::MAX);
        let minimum = SizeContext {
            minimum: 4,
            ..context
        };
        assert_eq!(minimum.resolve_u64(pot), 4);
        let capped = SizeContext {
            maximum: 2,
            ..minimum
        };
        assert_eq!(capped.resolve_u32(pot), 2);
    }

    #[test]
    #[should_panic(expected = "multiway chip addition overflow")]
    fn multiway_pot_increment_remains_checked() {
        SizeContext {
            big_blind: 1,
            called_to: u64::MAX,
            pot_after_call: 2,
            previous_bet: 1,
            minimum: 1,
            maximum: u64::MAX,
            effective_stack: u64::MAX,
            streets_remaining: 1,
            rounding: Rounding::Nearest,
        }
        .resolve_u64(SizeSpec::PotAfterCall { fraction: 1.0 });
    }

    /// Size variants retain their tagged serde representation.
    #[test]
    fn serde_json_shape_is_unchanged() {
        assert_eq!(
            serde_json::to_string(&SizeSpec::ToBb { value: 2.5 }).unwrap(),
            r#"{"kind":"to-bb","value":2.5}"#
        );
        assert_eq!(
            serde_json::to_string(&SizeSpec::PotAfterCall { fraction: 0.5 }).unwrap(),
            r#"{"kind":"pot-after-call","fraction":0.5}"#
        );
        assert_eq!(
            serde_json::to_string(&SizeSpec::PreviousBetMultiple { factor: 3.0 }).unwrap(),
            r#"{"kind":"previous-bet-multiple","factor":3.0}"#
        );
        assert_eq!(
            serde_json::to_string(&SizeSpec::MinRaise).unwrap(),
            r#"{"kind":"min-raise"}"#
        );
        assert_eq!(
            serde_json::to_string(&SizeSpec::StackFraction { fraction: 0.6 }).unwrap(),
            r#"{"kind":"stack-fraction","fraction":0.6}"#
        );
        assert_eq!(
            serde_json::to_string(&SizeSpec::AllIn).unwrap(),
            r#"{"kind":"all-in"}"#
        );
        assert_eq!(
            serde_json::to_string(&SizeSpec::EffectiveStackFraction { fraction: 0.8 }).unwrap(),
            r#"{"kind":"effective-stack-fraction","fraction":0.8}"#
        );
        assert_eq!(
            serde_json::to_string(&SizeSpec::GeometricAllIn { streets: 2 }).unwrap(),
            r#"{"kind":"geometric-all-in","streets":2}"#
        );
        assert_eq!(
            serde_json::to_string(&SizeSpec::ToChips { value: 40 }).unwrap(),
            r#"{"kind":"to-chips","value":40}"#
        );
    }

    fn bb_specs() -> Vec<SizeSpec> {
        vec![
            SizeSpec::ToBb { value: 2.5 },
            SizeSpec::PotAfterCall { fraction: 0.5 },
            SizeSpec::PreviousBetMultiple { factor: 3.0 },
            SizeSpec::MinRaise,
            SizeSpec::StackFraction { fraction: 0.6 },
            SizeSpec::AllIn,
            SizeSpec::EffectiveStackFraction { fraction: 0.8 },
            SizeSpec::GeometricAllIn { streets: 2 },
            SizeSpec::GeometricAllInRemaining,
        ]
    }

    fn chips_specs() -> Vec<SizeSpec> {
        vec![
            SizeSpec::ToChips { value: 40 },
            SizeSpec::PotAfterCall { fraction: 0.5 },
            SizeSpec::PreviousBetMultiple { factor: 3.0 },
            SizeSpec::MinRaise,
            SizeSpec::StackFraction { fraction: 0.6 },
            SizeSpec::AllIn,
            SizeSpec::EffectiveStackFraction { fraction: 0.8 },
            SizeSpec::GeometricAllIn { streets: 2 },
            SizeSpec::GeometricAllInRemaining,
        ]
    }

    #[test]
    fn round_trips_every_variant_in_bb_unit() {
        for spec in bb_specs() {
            let rendered = spec.render(SizeUnit::Bb);
            assert_eq!(SizeSpec::parse(&rendered, SizeUnit::Bb), Ok(spec));
        }
    }

    /// Percentages render without binary floating-point artifacts.
    #[test]
    fn percentages_render_short_and_exact() {
        for (fraction, expected) in [
            (0.29, "29%"),
            (0.33, "33%"),
            (0.075, "7.5%"),
            (1.0, "100%"),
            (0.6666, "66.66%"),
        ] {
            let spec = SizeSpec::PotAfterCall { fraction };
            let rendered = spec.render(SizeUnit::Chips);
            assert_eq!(rendered, expected);
            assert_eq!(SizeSpec::parse(&rendered, SizeUnit::Chips), Ok(spec));
        }
    }

    #[test]
    fn round_trips_every_variant_in_chips_unit() {
        for spec in chips_specs() {
            let rendered = spec.render(SizeUnit::Chips);
            assert_eq!(SizeSpec::parse(&rendered, SizeUnit::Chips), Ok(spec));
        }
    }

    #[test]
    fn rejects_bad_literals() {
        for source in [
            "0%pot",
            "50%pot",
            "allin",
            "0.5%",
            "2.5c",
            "1e3",
            "0",
            "1x",
            "-2bb",
            "nanbb",
            "geometric(allin,0)",
            "0e",
            "2.5e",
            "not-a-size",
        ] {
            assert!(
                SizeSpec::parse(source, SizeUnit::Bb).is_err(),
                "expected {source:?} to be rejected"
            );
        }
    }

    #[test]
    fn size_spellings_parse() {
        for (source, expected) in [
            ("33%", SizeSpec::PotAfterCall { fraction: 0.33 }),
            ("75%", SizeSpec::PotAfterCall { fraction: 0.75 }),
            ("150%", SizeSpec::PotAfterCall { fraction: 1.5 }),
            ("0.33", SizeSpec::ToBb { value: 0.33 }),
            ("2.5bb", SizeSpec::ToBb { value: 2.5 }),
            ("20c", SizeSpec::ToChips { value: 20 }),
            ("2x", SizeSpec::PreviousBetMultiple { factor: 2.0 }),
            ("a", SizeSpec::AllIn),
            ("e", SizeSpec::GeometricAllInRemaining),
            ("3e", SizeSpec::GeometricAllIn { streets: 3 }),
            ("1e", SizeSpec::GeometricAllIn { streets: 1 }),
        ] {
            assert_eq!(
                SizeSpec::parse(source, SizeUnit::Chips),
                Ok(expected),
                "{source:?}"
            );
        }
    }

    #[test]
    fn chip_literals_preserve_full_u64_precision() {
        let size = SizeSpec::parse("9007199254740993c", SizeUnit::Bb).unwrap();
        assert_eq!(
            size,
            SizeSpec::ToChips {
                value: 9_007_199_254_740_993
            }
        );
        assert_eq!(size.render(SizeUnit::Chips), "9007199254740993c");
        assert!(SizeSpec::parse("18446744073709551616c", SizeUnit::Bb).is_err());
    }

    #[test]
    fn geometric_all_in_matches_hand_computed_target() {
        // Doubling the pot exactly once should land on the maximum.
        let grid = Rounding::Nearest;
        let target = geometric_allin_target(1_000, 2_000, 5_000, 1, grid);
        assert_eq!(target, 5_000);
        // Zero remaining or zero pot short-circuits to `maximum`.
        assert_eq!(geometric_allin_target(5_000, 2_000, 5_000, 3, grid), 5_000);
        assert_eq!(geometric_allin_target(1_000, 0, 5_000, 3, grid), 5_000);
    }
}
