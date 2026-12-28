//! Common-input dispatch; each product owns its CLI adapter.
pub(crate) mod p1;
pub(crate) mod p2;

use anyhow::{Context, Result};
use spot::require_artifact_config;
use std::io::ErrorKind;
use std::path::{Path, PathBuf};
pub const SCHEMA: &str = "solvers.nlh/v1";
pub(crate) use p1::{print_artifact, print_done};

#[derive(Debug)]
pub(crate) struct InvalidArtifact(pub(crate) String);

impl std::fmt::Display for InvalidArtifact {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}

impl std::error::Error for InvalidArtifact {}

pub(crate) fn embedded_config_error(error: anyhow::Error, product: &str) -> anyhow::Error {
    if error.chain().any(|cause| cause.is::<std::io::Error>()) {
        error
    } else {
        error.context(InvalidArtifact(format!(
            "invalid embedded {product} checkpoint config"
        )))
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum ArtifactKind {
    PostflopSolution,
    PreflopSolution,
    PostflopCheckpoint,
    PreflopCheckpoint,
}

impl ArtifactKind {
    pub(crate) const SOLUTIONS: [Self; 2] = [Self::PreflopSolution, Self::PostflopSolution];
    pub(crate) const CHECKPOINTS: [Self; 2] = [Self::PreflopCheckpoint, Self::PostflopCheckpoint];

    pub(crate) fn of(path: &Path) -> Option<Self> {
        match path.extension()?.to_str()? {
            "sol" => Some(Self::PostflopSolution),
            "mwsol" => Some(Self::PreflopSolution),
            "ckpt" => Some(Self::PostflopCheckpoint),
            "mwckpt" => Some(Self::PreflopCheckpoint),
            _ => None,
        }
    }

    fn file(self) -> &'static str {
        match self {
            Self::PostflopSolution => runfiles::RUN_HU_SOLUTION_FILE,
            Self::PreflopSolution => runfiles::RUN_SOLUTION_FILE,
            Self::PostflopCheckpoint => runfiles::RUN_HU_CHECKPOINT_FILE,
            Self::PreflopCheckpoint => runfiles::RUN_CHECKPOINT_FILE,
        }
    }
}

pub(crate) fn find_run_artifact(
    directory: &Path,
    kinds: &[ArtifactKind],
) -> Result<Option<PathBuf>> {
    for kind in kinds {
        let path = directory.join(kind.file());
        match path.try_exists() {
            Ok(true) => return Ok(Some(path)),
            Ok(false) => {}
            Err(error) => return Err(error).with_context(|| format!("reading {}", path.display())),
        }
    }
    Ok(None)
}

pub(crate) fn read_artifact_run_config(directory: &Path) -> Result<Option<String>> {
    let path = directory.join(runfiles::RUN_CONFIG_FILE);
    match std::fs::read_to_string(&path) {
        Ok(raw) => {
            require_artifact_config(&raw).with_context(|| format!("reading {}", path.display()))?;
            Ok(Some(raw))
        }
        Err(error) if error.kind() == ErrorKind::NotFound => Ok(None),
        Err(error) if error.kind() == ErrorKind::InvalidData => {
            Err(error).context(InvalidArtifact(format!("{} is not UTF-8", path.display())))
        }
        Err(error) => Err(error).with_context(|| format!("reading {}", path.display())),
    }
}

pub(crate) fn require_postflop_checkpoint_config(
    checkpoint: &hu_postflop::checkpoint::CheckpointReader,
) -> Result<&str> {
    let raw = checkpoint.config_toml.as_deref().ok_or_else(|| {
        InvalidArtifact("removed config family solvers.postflop/v1 checkpoint: re-solve from a solvers.nlh/v1 config (docs/nlh-input-v1.jp.md)".into())
    })?;
    require_artifact_config(raw)?;
    Ok(raw)
}

fn require_current_file(path: &Path, kind: ArtifactKind) -> Result<()> {
    match kind {
        ArtifactKind::PostflopSolution => {
            require_artifact_config(&hu_postflop::sol::read_sol_config(path)?)?;
            Ok(())
        }
        ArtifactKind::PreflopSolution => {
            let reader = mw_preflop::mwsol::MwSolReader::open(path)?;
            require_artifact_config(&reader.metadata().config_toml)?;
            Ok(())
        }
        ArtifactKind::PostflopCheckpoint => {
            let checkpoint = hu_postflop::checkpoint::CheckpointReader::open(path)?;
            require_postflop_checkpoint_config(&checkpoint).map(|_| ())
        }
        ArtifactKind::PreflopCheckpoint => {
            let (metadata, _) = mw_preflop::checkpoint::TrunkCheckpoint::open(path)?;
            require_artifact_config(&metadata.config_toml)?;
            Ok(())
        }
    }
}

/// Report the same format and embedded-config diagnostics for an artifact
/// whether it was supplied directly or selected from a run directory.
pub fn require_current_artifact(path: &Path) -> Result<()> {
    if path.is_dir() {
        let kinds = [
            ArtifactKind::PreflopSolution,
            ArtifactKind::PostflopSolution,
            ArtifactKind::PreflopCheckpoint,
            ArtifactKind::PostflopCheckpoint,
        ];
        if let Some(file) = find_run_artifact(path, &kinds)? {
            require_current_file(&file, ArtifactKind::of(&file).expect("known artifact file"))?;
        }
        read_artifact_run_config(path)?;
    } else if let Some(kind) = ArtifactKind::of(path) {
        require_current_file(path, kind)?;
    }
    Ok(())
}

pub(crate) fn solution_artifact(path: &Path) -> Result<(ArtifactKind, std::borrow::Cow<'_, Path>)> {
    use ArtifactKind::*;
    use std::borrow::Cow;
    let file = if path.is_dir() {
        match find_run_artifact(path, &ArtifactKind::SOLUTIONS)? {
            Some(file) => Cow::Owned(file),
            None => {
                require_current_artifact(path)?;
                let error =
                    std::io::Error::new(ErrorKind::NotFound, "run directory has no solution");
                return Err(error).with_context(|| format!("reading {}", path.display()));
            }
        }
    } else {
        Cow::Borrowed(path)
    };
    let kind = match ArtifactKind::of(&file) {
        Some(kind @ (PostflopSolution | PreflopSolution)) => kind,
        Some(kind) => {
            require_current_file(&file, kind)?;
            return Err(InvalidArtifact("expected a solution, not a checkpoint".into()).into());
        }
        None => PostflopSolution,
    };
    Ok((kind, file))
}

/// Readers validate the embedded config on the handle they actually use.
/// A run can additionally carry a separately edited config.
pub(crate) fn require_solution_run_config(path: &Path, file: &Path) -> Result<()> {
    if path != file {
        read_artifact_run_config(path)?;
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
    let document = spot::Document::parse(raw, path)?;
    match document.spot.product {
        spot::Product::HuPostflop => p1::validate(document, format, show, write, resources),
        spot::Product::MultiwayPreflop => p2::validate(document, format, show, write, resources),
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
    let raw = crate::resume::Overrides {
        threads,
        memory,
        max_time,
        ..Default::default()
    }
    .apply(raw)?;
    let document = spot::Document::parse(&raw, path)?;
    match document.spot.product {
        spot::Product::HuPostflop => p1::solve(document, out),
        spot::Product::MultiwayPreflop => p2::solve(document, out),
    }
}

fn validation_json(
    summary: &impl serde::Serialize,
    document: &spot::Document,
    game_kind: &str,
    utility: &str,
    effective: &str,
) -> Result<serde_json::Value> {
    use serde_json::json;
    let mut value = serde_json::to_value(summary)?;
    crate::validate::diagnostic_bb(&mut value, document.spot.table.setup.scale());
    value["icm"] = serde_json::to_value(spot::icm_summary(&document.spot))?;
    value["status"] = json!("valid");
    value["schema"] = json!(SCHEMA);
    value["gameKind"] = json!(game_kind);
    value["configHash"] = json!(runfiles::config_hash_hex(&runfiles::config_hash(
        effective.as_bytes()
    )));
    value["amountUnit"] = json!("BB");
    value["utilityUnit"] = json!(utility);
    Ok(value)
}

/// The display values of a run, as the daemon derives them from `validate`.
fn run_display(
    document: &spot::Document,
    game_kind: &str,
    utility: &str,
    effective: &str,
    resources: serde_json::Value,
) -> Result<runfiles::RunDisplay> {
    let mut summary =
        validation_json(&document.summary(), document, game_kind, utility, effective)?;
    summary["resources"] = resources;
    let config: toml::Value = toml::from_str(effective)?;
    Ok(runfiles::RunDisplay::from_config(
        &serde_json::to_value(config)?,
        &summary,
    ))
}

fn write_validation(
    value: &mut serde_json::Value,
    format: crate::validate::ValidationFormat,
    show: bool,
    write: Option<&Path>,
    effective: &str,
    effective_value: Option<&toml::Value>,
) -> Result<bool> {
    if let Some(path) = write {
        std::fs::write(path, effective)
            .with_context(|| format!("writing effective config {}", path.display()))?;
    }
    if matches!(format, crate::validate::ValidationFormat::Json) {
        if show {
            value["effectiveConfig"] = match effective_value {
                Some(parsed) => serde_json::to_value(parsed)?,
                None => serde_json::to_value(toml::from_str::<toml::Value>(effective)?)?,
            };
        }
        println!("{}", serde_json::to_string_pretty(value)?);
        return Ok(true);
    }
    Ok(false)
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
