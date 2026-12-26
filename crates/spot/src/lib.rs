//! Strict `solvers.nlh/v1` document parsing and normalization.
//! Product implementations own solver/output validation through `ProductSections`.
mod cursor;
pub mod derive;
mod dialect;
mod error;
mod ir;
mod normalize;
mod parse;
mod profile;
mod relock;
mod removed;
mod replay;
pub mod stop;
mod summary;

pub use cursor::{LineCursor, LineNext, LineOption, LineOptionKind, LineSeat, line_cursor};
pub use dialect::{NLH_V1, TreeVar, parse_size_literal};
pub use error::{Code, SpotError};
pub use ir::*;
/// The table chip denomination, so `cli` reaches it without depending on `nlh`.
pub use nlh::ChipScale;
pub use relock::{RelockEdits, relock_config};
pub use removed::omit_fixed;
use std::path::Path;

/// Schema failures in a saved artifact are not user input errors.
#[derive(Debug, thiserror::Error)]
pub enum ArtifactConfigError {
    #[error("invalid artifact configuration TOML: {0}")]
    Invalid(#[from] toml::de::Error),
    #[error(
        "removed config family {0}: re-solve from a solvers.nlh/v1 config (docs/nlh-input-v1.jp.md)"
    )]
    Removed(String),
}

/// Check the embedded family before attempting product-specific deserialization.
pub fn require_artifact_config(raw: &str) -> Result<(), ArtifactConfigError> {
    #[derive(serde::Deserialize)]
    struct Header {
        schema: Option<String>,
    }
    let header: Header = toml::from_str(raw)?;
    match header.schema {
        Some(schema) if schema == "solvers.nlh/v1" => Ok(()),
        other => Err(ArtifactConfigError::Removed(
            other.unwrap_or_else(|| "missing schema".into()),
        )),
    }
}

/// Parsed common IR plus uninterpreted product-owned tables.
pub struct Document {
    pub spot: Spot,
    pub solver: toml::Table,
    pub output: toml::Table,
    pub warnings: Vec<String>,
}

/// Product-owned validation returns insertion-ordered tables with every default explicit.
/// Products may serialize typed settings with `toml_edit::ser` to retain field order.
/// The common parser never inspects method-specific solver or output settings.
pub trait ProductSections {
    fn normalize(
        &self,
        spot: &Spot,
        solver: &toml::Table,
        output: &toml::Table,
    ) -> Result<(toml_edit::Table, toml_edit::Table), SpotError>;
}

/// A diagnostic for a setting belonging to the other product.
pub fn other_product_key(spot: &Spot, key: impl Into<String>) -> SpotError {
    SpotError::new(
        Code::NLH002,
        key,
        format!(
            "this spot is solved by {}; this key belongs to the other product",
            spot.product.name()
        ),
    )
}

impl Document {
    /// Resolve tree source paths relative to this config file (no environment expansion).
    pub fn parse(text: &str, config_path: &Path) -> Result<Self, SpotError> {
        parse::document(text, config_path, parse::Origin::User)
    }
    /// Parse the config of an existing run, which may spell keys that
    /// [`Self::parse`] no longer accepts.
    pub fn parse_saved(text: &str, config_path: &Path) -> Result<Self, SpotError> {
        parse::document(text, config_path, parse::Origin::Saved)
    }
    /// [`Self::parse_saved`] without accessing the config's base solution.
    pub fn parse_embedded(text: &str, config_path: &Path) -> Result<Self, SpotError> {
        parse::document(text, config_path, parse::Origin::Embedded)
    }

    /// Deterministic self-contained TOML; product defaults are supplied by the hook.
    pub fn normalize(&self, product: &impl ProductSections) -> Result<String, SpotError> {
        normalize::document(self, product, normalize::AmountSpelling::Chips)
    }

    /// The normalized document with amounts and line amounts in the table's
    /// display form (BB numbers on tables whose chips all have a terminating
    /// BB decimal) for people to edit. Reading it back gives the same chips
    /// without rounding warnings; run artifacts keep using [`Self::normalize`].
    pub fn normalize_display(&self, product: &impl ProductSections) -> Result<String, SpotError> {
        normalize::document(self, product, normalize::AmountSpelling::Display)
    }

    /// Common validation evidence; products may add their own operating warnings.
    pub fn summary(&self) -> ValidateSummary {
        summary::document(self)
    }
}

/// Calculator mode exposed by both products' validation summaries.
#[derive(serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub struct IcmSummary {
    pub field_players: usize,
    pub paid_places: usize,
    pub mode: &'static str,
    pub quadrature_nodes: Option<usize>,
}
pub fn icm_summary(spot: &Spot) -> Option<IcmSummary> {
    let economics::UtilityConfig::TournamentIcm {
        outside_field,
        payouts,
    } = &spot.economics.utility
    else {
        return None;
    };
    let field_players = spot.table.positions.len() + outside_field.len();
    let total = spot
        .table
        .stacks
        .iter()
        .map(|v| u128::from(v.raw()))
        .sum::<u128>()
        + outside_field
            .iter()
            .map(|v| u128::from(v.stack_chips))
            .sum::<u128>();
    let (mode, quadrature_nodes) = match economics::icm_mode(field_players, total) {
        economics::IcmMode::Exact => ("exact", None),
        economics::IcmMode::Quadrature { nodes } => ("quadrature", Some(nodes)),
    };
    Some(IcmSummary {
        field_players,
        paid_places: payouts.iter().filter(|p| **p > 0.0).count(),
        mode,
        quadrature_nodes,
    })
}
