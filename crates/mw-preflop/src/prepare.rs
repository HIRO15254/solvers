//! Preparation and resource validation for the P2 run and view APIs.
use crate::input::{self, Lowered, Settings};
use crate::trunk::classes::Classes;
use anyhow::Result;
use std::path::Path;

/// Parsed common input, normalized artifact text, and typed P2 settings.
pub struct Prepared {
    pub document: spot::Document,
    pub lowered: Lowered,
    pub effective: String,
    /// Suit-asymmetric starting ranges, reported with their table positions.
    pub range_warnings: Vec<String>,
}

/// Parse, validate, normalize and lower common input into a prepared P2 run.
pub fn prepare(raw: &str, path: &Path) -> Result<Prepared> {
    prepare_document(spot::Document::parse(raw, path)?)
}

/// [`prepare`] for the config of an existing run or artifact.
pub fn prepare_saved(raw: &str, path: &Path) -> Result<Prepared> {
    prepare_document(spot::Document::parse_saved(raw, path)?)
}

/// Prepare a document already parsed for product dispatch.
pub fn prepare_document(mut document: spot::Document) -> Result<Prepared> {
    let settings = Settings::parse(&document.spot, &document.solver, &document.output)?;
    let effective = document.normalize(&settings)?;
    let lowered = input::lower(&document.spot, &settings)?;
    if lowered.trunk.stop.target.is_none() {
        document.warnings.push(spot::stop::NO_TARGET_WARNING.into());
    }
    let classes = Classes::get();
    let positions = &document.spot.table.positions;
    let mut range_warnings = Vec::new();
    for seat in positions.seats() {
        range_warnings.extend(
            classes
                .weights(&document.spot.ranges[seat].range)
                .warnings
                .iter()
                .map(|warning| format!("range {}: {warning}", positions[seat])),
        );
    }
    Ok(Prepared {
        document,
        lowered,
        effective,
        range_warnings,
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
