//! Preparation and resource validation for the P2 run and view APIs.
use crate::input::{self, Lowered, P2Sections, Settings};
use anyhow::{Result, bail};
use std::path::Path;

/// Parsed common input, normalized artifact text, and typed P2 settings.
pub struct Prepared {
    pub document: spot::Document,
    pub lowered: Lowered,
    pub effective: String,
}

/// Parse, validate, normalize and lower common input into a prepared P2 run.
pub fn prepare(raw: &str, path: &Path) -> Result<Prepared> {
    let mut document = spot::Document::parse(raw, path)?;
    let settings = Settings::parse(&document.spot, &document.solver, &document.output)?;
    let effective = document.normalize(&P2Sections)?;
    let lowered = input::lower(&document.spot, &settings)?;
    if lowered.trunk.stop.target.is_none() {
        document
            .warnings
            .push("no stop target: runs until max_iterations or max_time".into());
    }
    Ok(Prepared {
        document,
        lowered,
        effective,
    })
}

/// Return the display unit for the prepared run utility.
pub fn utility_unit(p: &Prepared) -> &'static str {
    if matches!(p.lowered.utility, crate::UtilityConfig::ChipEv) {
        "BB"
    } else {
        "prizes"
    }
}

/// Reject embedded input that requires a removed family before artifact computation.
pub(crate) fn require_artifact_config(raw: &str) -> Result<()> {
    let value: toml::Value = toml::from_str(raw)?;
    let schema = value
        .get("schema")
        .and_then(toml::Value::as_str)
        .unwrap_or("missing schema");
    if schema != "solvers.nlh/v1" {
        bail!(
            "removed config family {schema}: re-solve from a solvers.nlh/v1 config (docs/nlh-input-v1.jp.md)"
        );
    }
    Ok(())
}
