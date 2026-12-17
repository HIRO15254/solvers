//! Common-input dispatch; each product owns its CLI adapter.
mod p1;
#[cfg(feature = "p2")]
pub(crate) mod p2;

use anyhow::{Result, bail};
use std::path::Path;
pub const SCHEMA: &str = "solvers.nlh/v1";
pub use p1::{compatibility_hash, resume};
pub(crate) use p1::{print_artifact, print_done};

/// Reject artifacts that require a removed input family before rebuilding a game.
pub fn require_artifact_config(raw: &str) -> Result<()> {
    let value: toml::Value = toml::from_str(raw)?;
    let schema = value
        .get("schema")
        .and_then(toml::Value::as_str)
        .unwrap_or("missing schema");
    if schema != SCHEMA {
        bail!(
            "removed config family {schema}: re-solve from a solvers.nlh/v1 config (docs/nlh-input-v1.jp.md)"
        );
    }
    Ok(())
}

/// Check embedded input when a reader receives a checkpoint or run directory.
/// Current artifacts continue to the command's normal reader.
pub fn require_current_artifact(path: &Path) -> Result<()> {
    #[cfg(not(feature = "p2"))]
    crate::product_support::require_artifact(path)?;
    if path.extension().is_some_and(|e| e == "sol") {
        require_artifact_config(&hu_postflop::sol::read_sol_config(path)?)?;
    } else if path.extension().is_some_and(|e| e == "mwsol") {
        #[cfg(feature = "p2")]
        {
            let reader = mw_preflop::mwsol::MwSolReader::open(path)?;
            require_artifact_config(&reader.metadata().config_toml)?;
        }
    } else if path.is_dir() {
        let config = path.join(runfiles::RUN_CONFIG_FILE);
        if config.is_file() {
            let result = require_artifact_config(&std::fs::read_to_string(config)?);
            #[cfg(feature = "p2")]
            if result.is_err() {
                // Report the artifact version before the incompatible config
                // family in directories produced by an older P2 solver.
                let solution = path.join(runfiles::RUN_SOLUTION_FILE);
                if solution.is_file() {
                    mw_preflop::mwsol::MwSolReader::open(&solution)?;
                } else {
                    let checkpoint = path.join(runfiles::RUN_CHECKPOINT_FILE);
                    if checkpoint.is_file() {
                        mw_preflop::checkpoint::TrunkCheckpoint::open(&checkpoint)?;
                    }
                }
            }
            result?;
        }
    } else if path.extension().is_some_and(|e| e == "ckpt") {
        let checkpoint = hu_postflop::checkpoint::CheckpointReader::open(path)?;
        let raw = checkpoint.config_toml.as_deref().ok_or_else(|| anyhow::anyhow!(
            "removed config family solvers.postflop/v1 checkpoint: re-solve from a solvers.nlh/v1 config (docs/nlh-input-v1.jp.md)"
        ))?;
        require_artifact_config(raw)?;
    } else if path.extension().is_some_and(|e| e == "mwckpt") {
        #[cfg(feature = "p2")]
        {
            let (metadata, _) = mw_preflop::checkpoint::TrunkCheckpoint::open(path)?;
            require_artifact_config(&metadata.config_toml)?;
        }
    }
    Ok(())
}

pub fn validate(
    raw: &str,
    path: &Path,
    format: crate::validate::ValidationFormat,
    show: bool,
    write: Option<&Path>,
    resources: bool,
) -> Result<()> {
    match spot::Document::parse(raw, path)?.spot.product {
        spot::Product::HuPostflop => p1::validate(raw, path, format, show, write, resources),
        #[cfg(feature = "p2")]
        spot::Product::MultiwayPreflop => p2::validate(raw, path, format, show, write, resources),
        #[cfg(not(feature = "p2"))]
        spot::Product::MultiwayPreflop => Err(crate::product_support::input_error()),
    }
}

pub fn solve(
    raw: &str,
    path: &Path,
    out: &Path,
    threads: Option<usize>,
    memory: Option<&str>,
    max_time: Option<&str>,
) -> Result<()> {
    match spot::Document::parse(raw, path)?.spot.product {
        spot::Product::HuPostflop => p1::solve(raw, path, out, threads, memory, max_time),
        #[cfg(feature = "p2")]
        spot::Product::MultiwayPreflop => p2::solve(raw, path, out, threads, memory, max_time),
        #[cfg(not(feature = "p2"))]
        spot::Product::MultiwayPreflop => Err(crate::product_support::input_error()),
    }
}

fn economics_description(spot: &spot::Spot, economics: &toml::Value) -> String {
    if let Some(icm) = spot::icm_summary(spot) {
        return format!(
            "economics: tournament ICM table players={} field players={} {}",
            spot.table.positions.len(),
            icm.field_players,
            icm.mode
        );
    }
    if let Some(rake) = economics.get("rake") {
        let number = |v: &toml::Value| {
            v.as_float()
                .map(|v| v.to_string())
                .unwrap_or_else(|| v.to_string())
        };
        format!(
            "economics: cash with rake rate={} cap={} when={}",
            number(&rake["rate"]),
            rake.get("cap")
                .map(|v| hu_postflop::prepare::bb(
                    v.as_str()
                        .expect("chip cap")
                        .trim_end_matches('c')
                        .parse()
                        .expect("chip cap"),
                    spot.table.setup.scale()
                ))
                .unwrap_or_else(|| "none".into()),
            rake["when"].as_str().unwrap()
        )
    } else {
        "economics: cash without rake".into()
    }
}
