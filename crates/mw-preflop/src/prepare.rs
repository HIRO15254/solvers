//! Preparation and resource validation for the P2 run and view APIs.
use crate::input::{self, Lowered, Settings};
use anyhow::Result;
use std::path::Path;

/// Parsed common input, normalized artifact text, and typed P2 settings.
pub struct Prepared {
    pub document: spot::Document,
    pub lowered: Lowered,
    pub effective: String,
}

/// Parse, validate, normalize and lower common input into a prepared P2 run.
pub fn prepare(raw: &str, path: &Path) -> Result<Prepared> {
    prepare_document(spot::Document::parse(raw, path)?)
}

/// Prepare a document already parsed for product dispatch.
pub fn prepare_document(mut document: spot::Document) -> Result<Prepared> {
    let settings = Settings::parse(&document.spot, &document.solver, &document.output)?;
    let effective = document.normalize(&settings)?;
    let lowered = input::lower(&document.spot, &settings)?;
    if lowered.trunk.stop.target.is_none() {
        document.warnings.push(spot::stop::NO_TARGET_WARNING.into());
    }
    Ok(Prepared {
        document,
        lowered,
        effective,
    })
}

/// Return the display unit for the prepared run utility.
pub fn utility_unit(p: &Prepared) -> &'static str {
    if matches!(p.lowered.utility, economics::UtilityConfig::ChipEv) {
        "BB"
    } else {
        "prizes"
    }
}
