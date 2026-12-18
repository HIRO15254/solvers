//! Stop configuration shared by the NLH products.
use crate::{Code, Spot, SpotError};
use economics::UtilityConfig;
use serde::{Deserialize, Serialize};

pub const NO_TARGET_WARNING: &str = "no stop target: runs until max_iterations or max_time";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum StopReason {
    TargetReached,
    MaxIterations,
    TimeLimit,
    Cancelled,
}

impl StopReason {
    const ALL: [Self; 4] = [
        Self::TargetReached,
        Self::MaxIterations,
        Self::TimeLimit,
        Self::Cancelled,
    ];

    pub fn is_known(text: &str) -> bool {
        Self::ALL.iter().any(|reason| reason.as_str() == text)
    }

    pub const fn as_str(self) -> &'static str {
        match self {
            Self::TargetReached => "target-reached",
            Self::MaxIterations => "max-iterations",
            Self::TimeLimit => "time-limit",
            Self::Cancelled => "cancelled",
        }
    }

    /// The reason reported when several stop facts hold at one boundary. A
    /// cancel outranks the time limit: the evaluation a cancel triggers may
    /// itself run past the limit, and that must not hide the cancel.
    pub fn pick(target: bool, iterations: bool, cancel: bool, time: bool) -> Option<Self> {
        if target {
            Some(Self::TargetReached)
        } else if iterations {
            Some(Self::MaxIterations)
        } else if cancel {
            Some(Self::Cancelled)
        } else if time {
            Some(Self::TimeLimit)
        } else {
            None
        }
    }
}

/// Evaluation cadence, with `auto` interpreted by each product.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum CheckEvery {
    #[default]
    Auto,
    Fixed(u64),
}

impl Serialize for CheckEvery {
    fn serialize<S: serde::Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        match self {
            Self::Auto => serializer.serialize_str("auto"),
            Self::Fixed(interval) => serializer.serialize_u64(*interval),
        }
    }
}

impl<'de> Deserialize<'de> for CheckEvery {
    fn deserialize<D: serde::Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        struct Visitor;
        impl serde::de::Visitor<'_> for Visitor {
            type Value = CheckEvery;

            fn expecting(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
                formatter.write_str("a positive integer or the string \"auto\"")
            }

            fn visit_str<E: serde::de::Error>(self, value: &str) -> Result<Self::Value, E> {
                if value == "auto" {
                    Ok(CheckEvery::Auto)
                } else {
                    Err(E::invalid_value(serde::de::Unexpected::Str(value), &self))
                }
            }

            fn visit_u64<E: serde::de::Error>(self, value: u64) -> Result<Self::Value, E> {
                if value > 0 {
                    Ok(CheckEvery::Fixed(value))
                } else {
                    Err(E::invalid_value(
                        serde::de::Unexpected::Unsigned(value),
                        &self,
                    ))
                }
            }

            fn visit_i64<E: serde::de::Error>(self, value: i64) -> Result<Self::Value, E> {
                match u64::try_from(value) {
                    Ok(value) => self.visit_u64(value),
                    Err(_) => Err(E::invalid_value(
                        serde::de::Unexpected::Signed(value),
                        &self,
                    )),
                }
            }
        }
        deserializer.deserialize_any(Visitor)
    }
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Stop<const DEFAULT_ITERATIONS: u64> {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub target: Option<String>,
    #[serde(default = "default_iterations::<DEFAULT_ITERATIONS>")]
    pub max_iterations: u64,
    #[serde(default)]
    pub check_every: CheckEvery,
}

fn default_iterations<const N: u64>() -> u64 {
    N
}

impl<const DEFAULT_ITERATIONS: u64> Default for Stop<DEFAULT_ITERATIONS> {
    fn default() -> Self {
        Self {
            target: None,
            max_iterations: DEFAULT_ITERATIONS,
            check_every: CheckEvery::Auto,
        }
    }
}

pub fn check_every(table: &toml::Table) -> Result<CheckEvery, SpotError> {
    let path = "solver.stop.check_every";
    match table.get("check_every") {
        None => Ok(CheckEvery::Auto),
        Some(toml::Value::String(s)) if s == "auto" => Ok(CheckEvery::Auto),
        Some(toml::Value::Integer(n)) if *n > 0 => Ok(CheckEvery::Fixed(*n as u64)),
        Some(toml::Value::Integer(_)) => {
            Err(SpotError::new(Code::NLH003, path, "must be positive"))
        }
        Some(_) => Err(SpotError::new(
            Code::NLH002,
            path,
            "expected a positive integer or the string \"auto\"",
        )),
    }
}

pub fn max_iterations(table: &toml::Table, default: u64) -> Result<u64, SpotError> {
    let path = "solver.stop.max_iterations";
    let value: u64 = match table.get("max_iterations") {
        None => default,
        Some(v) if v.is_integer() => v
            .clone()
            .try_into()
            .map_err(|e: toml::de::Error| SpotError::new(Code::NLH003, path, e.to_string()))?,
        Some(_) => return Err(SpotError::new(Code::NLH002, path, "wrong TOML type")),
    };
    if value == 0 {
        return Err(SpotError::new(Code::NLH003, path, "must be positive"));
    }
    Ok(value)
}

pub fn target(table: &toml::Table) -> Result<Option<String>, SpotError> {
    table
        .get("target")
        .map(|v| {
            v.as_str().map(str::to_owned).ok_or_else(|| {
                SpotError::new(Code::NLH002, "solver.stop.target", "wrong TOML type")
            })
        })
        .transpose()
}

/// Resolve a target to the utility unit (BB or the unit of the payouts).
pub fn resolve_target(spot: &Spot, text: &str) -> Result<f64, SpotError> {
    let amount_and_basis = match &spot.economics.utility {
        UtilityConfig::ChipEv => text
            .strip_suffix("%pot")
            .map(|s| (s, spot.table.setup.scale().to_bb(spot.context.pot) / 100.0))
            .or_else(|| text.strip_suffix("bb").map(|s| (s, 1.0))),
        UtilityConfig::TournamentIcm { payouts, .. } => text
            .strip_suffix("%prizes")
            .map(|s| (s, payouts.iter().sum::<f64>() / 100.0))
            .or_else(|| text.strip_suffix("prizes").map(|s| (s, 1.0))),
    };
    if let Some((s, basis)) = amount_and_basis {
        let mut parts = s.split('.');
        let digits = |s: &str| !s.is_empty() && s.bytes().all(|c| c.is_ascii_digit());
        let decimal = digits(parts.next().unwrap_or_default())
            && parts.next().is_none_or(digits)
            && parts.next().is_none();
        if decimal && let Ok(value) = s.parse::<f64>() {
            let threshold = value * basis;
            if value > 0.0 && threshold.is_finite() && threshold > 0.0 {
                return Ok(threshold);
            }
        }
    }
    Err(SpotError::new(
        Code::NLH003,
        "solver.stop.target",
        "expected a positive plain-decimal target: cash N%pot or Nbb, tournament N%prizes or Nprizes",
    ))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn stop_literals() {
        for (literal, code, message) in [
            (
                "'foo'",
                Code::NLH002,
                "expected a positive integer or the string \"auto\"",
            ),
            (
                "1.5",
                Code::NLH002,
                "expected a positive integer or the string \"auto\"",
            ),
            ("0", Code::NLH003, "must be positive"),
            ("-5", Code::NLH003, "must be positive"),
        ] {
            let t = format!("check_every = {literal}")
                .parse::<toml::Table>()
                .unwrap();
            let err = check_every(&t).unwrap_err();
            assert_eq!(
                err.to_string(),
                format!("{code:?}: solver.stop.check_every: {message}")
            );
        }
    }

    #[test]
    fn target_units_match_only_their_utility() {
        let raw = "schema = 'solvers.nlh/v1'\n[table]\nplayers = 3\nstack = 10\nante = 0.25\n";
        let path = std::path::Path::new("spot.toml");
        let cash = crate::Document::parse(raw, path).unwrap().spot;
        let icm = crate::Document::parse(
            &format!("{raw}[economics]\nkind = 'tournament'\npayouts = [100, 60, 40]\n"),
            path,
        )
        .unwrap()
        .spot;
        for (spot, good, bad, unit) in [
            (
                &cash,
                [("10%pot", 0.225), ("0.05bb", 0.05)],
                ["1%prizes", "1prizes"],
                "bb",
            ),
            (
                &icm,
                [("10%prizes", 20.0), ("0.05prizes", 0.05)],
                ["1%pot", "1bb"],
                "prizes",
            ),
        ] {
            for (text, expected) in good {
                assert!((resolve_target(spot, text).unwrap() - expected).abs() < 1e-12);
            }
            for text in bad.into_iter().chain(["1", "1c", "1%", "1BB"]) {
                assert_eq!(resolve_target(spot, text).unwrap_err().code, Code::NLH003);
            }
            for n in ["1e-2", "+0.05", "-1", "0", "1.", ".1", "1.2.3", " 1", "NaN"] {
                assert_eq!(
                    resolve_target(spot, &format!("{n}{unit}"))
                        .unwrap_err()
                        .code,
                    Code::NLH003
                );
            }
        }
        let mut huge = icm;
        let UtilityConfig::TournamentIcm { payouts, .. } = &mut huge.economics.utility else {
            unreachable!()
        };
        *payouts = vec![1e308, 9e307, 0.0];
        assert!(resolve_target(&huge, "1%prizes").is_err());
    }
}
