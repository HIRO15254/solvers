//! Shared literal readers; products retain defaults and target units.
use crate::{Code, SpotError};

pub fn check_every(table: &toml::Table) -> Result<Option<u64>, SpotError> {
    let path = "solver.stop.check_every";
    match table.get("check_every") {
        None => Ok(None),
        Some(toml::Value::String(s)) if s == "auto" => Ok(None),
        Some(toml::Value::Integer(n)) if *n > 0 => Ok(Some(*n as u64)),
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

pub fn resolve_target(
    amount_and_basis: Option<(&str, f64)>,
    message: &str,
) -> Result<f64, SpotError> {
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
    Err(SpotError::new(Code::NLH003, "solver.stop.target", message))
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
        for s in ["1e-2", "+0.05", "-1", "0", "1.", ".1", "1.2.3"] {
            assert!(resolve_target(Some((s, 1.0)), "bad target").is_err(), "{s}");
        }
        assert_eq!(
            resolve_target(Some(("0.05", 2.0)), "bad target").unwrap(),
            0.1
        );
    }
}
