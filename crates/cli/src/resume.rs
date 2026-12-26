//! Resume a self-contained common-input checkpoint or its run directory.
use anyhow::{Context, Result};
use std::path::Path;

#[allow(clippy::too_many_arguments)]
pub fn run(
    run_directory: &Path,
    out: Option<&Path>,
    threads: Option<usize>,
    memory: Option<&str>,
    max_time: Option<&str>,
    max_iterations: Option<u64>,
    stop_target: Option<&str>,
    checkpoint_interval: Option<&str>,
) -> Result<()> {
    use crate::nlh_v1::{self, ArtifactKind};

    let is_directory = match std::fs::metadata(run_directory) {
        Ok(metadata) => metadata.is_dir(),
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => false,
        Err(error) => {
            return Err(error).with_context(|| format!("reading {}", run_directory.display()));
        }
    };
    let directory = if is_directory {
        run_directory
    } else {
        parent(run_directory)
    };
    let _lock = if out.is_none() {
        Some(runfiles::RunLock::acquire(directory)?)
    } else {
        None
    };
    let checkpoint = resolve_checkpoint(run_directory, is_directory)?;
    let overrides = Overrides {
        threads,
        memory,
        max_time,
        max_iterations,
        target: stop_target,
        interval: checkpoint_interval,
    };
    match ArtifactKind::of(&checkpoint) {
        Some(ArtifactKind::PreflopCheckpoint) => {
            let (metadata, file) = mw_preflop::checkpoint::TrunkCheckpoint::open(&checkpoint)
                .with_context(|| format!("reading {}", checkpoint.display()))?;
            spot::require_artifact_config(&metadata.config_toml)?;
            let edited = if is_directory {
                nlh_v1::read_artifact_run_config(directory)?
            } else {
                None
            };
            nlh_v1::p2::resume(
                &checkpoint,
                directory,
                out,
                metadata,
                file,
                edited.as_deref(),
                overrides,
            )
        }
        Some(ArtifactKind::PostflopCheckpoint) | None => {
            let payload = hu_postflop::checkpoint::CheckpointReader::open(&checkpoint)
                .with_context(|| format!("reading {}", checkpoint.display()))?;
            nlh_v1::p1::resume(payload, is_directory, directory, out, overrides)
        }
        _ => Err(
            nlh_v1::InvalidArtifact("resume requires a checkpoint, not a solution".into()).into(),
        ),
    }
}

fn parent(path: &Path) -> &Path {
    path.parent()
        .filter(|p| !p.as_os_str().is_empty())
        .unwrap_or_else(|| Path::new("."))
}

#[derive(Default)]
pub(crate) struct Overrides<'a> {
    pub(crate) threads: Option<usize>,
    pub(crate) memory: Option<&'a str>,
    pub(crate) max_time: Option<&'a str>,
    pub(crate) max_iterations: Option<u64>,
    pub(crate) target: Option<&'a str>,
    pub(crate) interval: Option<&'a str>,
}

impl Overrides<'_> {
    pub(crate) fn apply<'a>(&self, raw: &'a str) -> Result<std::borrow::Cow<'a, str>> {
        let run = [
            ("memory", self.memory),
            ("max_time", self.max_time),
            ("checkpoint_interval", self.interval),
        ];
        let replace_run = self.threads.is_some() || run.iter().any(|(_, value)| value.is_some());
        let replace_stop = self.max_iterations.is_some() || self.target.is_some();
        if !replace_run && !replace_stop {
            return Ok(std::borrow::Cow::Borrowed(raw));
        }
        let mut doc: toml_edit::DocumentMut =
            raw.parse()
                .map_err(|error: toml_edit::TomlError| spot::SpotError {
                    code: spot::Code::NLH002,
                    key: None,
                    message: error.to_string(),
                })?;
        if replace_run {
            if !doc.contains_key("run") {
                doc["run"] = toml_edit::Item::Table(toml_edit::Table::new());
            }
            if doc["run"].as_table_like().is_none() {
                return Err(
                    spot::SpotError::new(spot::Code::NLH002, "run", "expected a table").into(),
                );
            }
            if let Some(threads) = self.threads {
                let threads = i64::try_from(threads).map_err(|_| {
                    spot::SpotError::new(spot::Code::NLH003, "run.threads", "exceeds integer limit")
                })?;
                doc["run"]["threads"] = toml_edit::value(threads);
            }
            for (key, value) in run {
                let Some(value) = value else { continue };
                doc["run"][key] = if key == "memory"
                    && !value.is_empty()
                    && value.bytes().all(|b| b.is_ascii_digit())
                {
                    toml_edit::value(value.parse::<i64>().map_err(|_| {
                        spot::SpotError::new(
                            spot::Code::NLH003,
                            "run.memory",
                            "exceeds integer limit",
                        )
                    })?)
                } else {
                    toml_edit::value(value)
                };
            }
        }
        if replace_stop {
            apply_stop_overrides(&mut doc, self.max_iterations, self.target)?;
        }
        Ok(std::borrow::Cow::Owned(doc.to_string()))
    }
}

/// Accepts either a run directory or a checkpoint file.
///
/// A run directory is the documented input -- it is what `solve --out`
/// produces and what `status`/`watch` read -- so pointing `resume` at one is
/// the normal case. A bare `.mwckpt` still works for a checkpoint that was
/// moved out of its directory.
fn resolve_checkpoint(path: &Path, is_directory: bool) -> Result<std::path::PathBuf> {
    if !is_directory {
        return Ok(path.to_path_buf());
    }
    if let Some(checkpoint) =
        crate::nlh_v1::find_run_artifact(path, &crate::nlh_v1::ArtifactKind::CHECKPOINTS)?
    {
        return Ok(checkpoint);
    }
    let omitted = crate::nlh_v1::read_artifact_run_config(path)?
        .and_then(|raw| {
            spot::Document::parse_saved(&raw, &path.join(runfiles::RUN_CONFIG_FILE)).ok()
        })
        .is_some_and(|document| !document.spot.run.final_checkpoint);
    let reason = if omitted {
        "no resumable state was saved (final_checkpoint = false may omit it); re-solve from run.toml"
    } else {
        "it never reached its first one"
    };
    Err(std::io::Error::new(
        std::io::ErrorKind::NotFound,
        format!(
            "run directory {} has no checkpoint; {reason}",
            path.display()
        ),
    )
    .into())
}

#[cfg(test)]
mod tests {
    use super::*;

    /// `resume` takes a run directory. Pointing it at one that never
    /// checkpointed must say so rather than failing deeper in.
    #[test]
    fn a_run_directory_without_a_checkpoint_is_rejected() {
        let directory = tempfile::tempdir().unwrap();
        let error = resolve_checkpoint(directory.path(), true)
            .unwrap_err()
            .to_string();
        assert!(error.contains("never reached its first one"), "{error}");
    }

    #[test]
    fn missing_preflop_checkpoint_distinguishes_disabled_final_save() {
        let directory = tempfile::tempdir().unwrap();
        std::fs::write(
            directory.path().join(runfiles::RUN_CONFIG_FILE),
            "schema = 'solvers.nlh/v1'\n[table]\nplayers = 6\nstack = 100\n",
        )
        .unwrap();
        let message = resolve_checkpoint(directory.path(), true)
            .unwrap_err()
            .to_string();
        assert!(message.contains("never reached its first one"), "{message}");
        let config = directory.path().join(runfiles::RUN_CONFIG_FILE);
        let raw = std::fs::read_to_string(&config).unwrap();
        std::fs::write(config, format!("{raw}\n[run]\nfinal_checkpoint = false\n")).unwrap();
        let message = resolve_checkpoint(directory.path(), true)
            .unwrap_err()
            .to_string();
        assert!(message.contains("final_checkpoint = false"), "{message}");
        assert!(message.contains("re-solve from run.toml"), "{message}");
    }

    /// A checkpoint file that was moved out of its run directory is still
    /// accepted directly, since a self-contained `.mwckpt` carries its config.
    #[test]
    fn a_checkpoint_file_path_is_passed_through() {
        let directory = tempfile::tempdir().unwrap();
        let checkpoint = directory.path().join("moved.mwckpt");
        std::fs::write(&checkpoint, b"x").unwrap();
        assert_eq!(resolve_checkpoint(&checkpoint, false).unwrap(), checkpoint);
    }

    /// The multiway branch is chosen by the checkpoint's extension, so a
    /// heads-up run directory must not route into it.
    #[test]
    fn a_heads_up_run_directory_resolves_to_its_ckpt() {
        let directory = tempfile::tempdir().unwrap();
        std::fs::write(
            directory.path().join(runfiles::RUN_HU_CHECKPOINT_FILE),
            b"x",
        )
        .unwrap();
        let resolved = resolve_checkpoint(directory.path(), true).unwrap();
        assert_eq!(resolved.extension().unwrap(), "ckpt");
    }

    #[test]
    fn resume_distinguishes_missing_from_malformed_checkpoints() {
        for name in [
            runfiles::RUN_HU_CHECKPOINT_FILE,
            runfiles::RUN_CHECKPOINT_FILE,
        ] {
            let dir = tempfile::tempdir().unwrap();
            let checkpoint = dir.path().join(name);
            let exit = |path: &Path| {
                let error = run(path, None, None, None, None, None, None, None).unwrap_err();
                crate::error_exit_code(&error)
            };
            assert_eq!(exit(dir.path()), 1);
            assert_eq!(exit(&checkpoint), 1);
            std::fs::write(&checkpoint, b"short").unwrap();
            assert_eq!(exit(dir.path()), 3);
            assert_eq!(exit(&checkpoint), 3);
        }
    }

    fn refused(path: &Path, family: &str) {
        let errors = [
            run(path, None, None, None, None, None, None, None).unwrap_err(),
            crate::nlh_v1::require_current_artifact(path).unwrap_err(),
        ];
        for error in errors {
            let message = format!("{error:#}");
            assert!(message.contains(family), "{message}");
            assert!(
                message.contains("re-solve from a solvers.nlh/v1 config"),
                "{message}"
            );
            assert!(message.contains("docs/nlh-input-v1.jp.md"), "{message}");
            assert_eq!(crate::error_exit_code(&error), 3);
        }
    }

    fn hu_state() -> hu_engine::SolverState {
        hu_engine::SolverState {
            iteration: 0,
            storage: hu_engine::StorageState::F32 {
                regrets: Vec::new(),
                strategy_sum: Vec::new(),
            },
        }
    }

    #[test]
    fn frozen_line_resume_is_refused_even_without_the_base_solution() {
        let dir = tempfile::tempdir().unwrap();
        let checkpoint = dir.path().join(runfiles::RUN_HU_CHECKPOINT_FILE);
        let raw = r#"
schema = "solvers.nlh/v1"
[table]
players = 2
stack = 5
[spot]
line = "BTN c, BB x / BB x, BTN x / BB x, BTN x"
board = "Ks 7h 2d 3c 9s"
[ranges]
BTN = "AhAd"
BB = "JhJd"
[profile]
freeze_upstream = { solution = "missing.sol", line = true }
[[profile.lock]]
node = "root"
strategy = { check = 1.0 }
"#;
        hu_postflop::checkpoint::write_checkpoint_with_config(
            &checkpoint,
            [0; 32],
            &hu_state(),
            raw,
            0.0,
        )
        .unwrap();
        let fork = dir.path().join("fork");
        let error = run(dir.path(), Some(&fork), None, None, None, None, None, None).unwrap_err();
        assert_eq!(crate::error_exit_code(&error), 2);
        assert!(
            error
                .to_string()
                .contains("a freeze_upstream.line run cannot be resumed")
        );
        assert!(!fork.exists());
        assert!(!dir.path().join(runfiles::RUN_LOCK_FILE).exists());
    }

    #[test]
    fn removed_family_hu_checkpoints_are_refused_embedded_or_legacy() {
        let directory = tempfile::tempdir().unwrap();
        let checkpoint = directory.path().join("checkpoint.ckpt");
        let family = "solvers.postflop/v1";
        hu_postflop::checkpoint::write_checkpoint_with_config(
            &checkpoint,
            [0; 32],
            &hu_state(),
            &format!("schema = '{family}'"),
            0.0,
        )
        .unwrap();
        refused(&checkpoint, family);
        hu_postflop::checkpoint::write_checkpoint(&checkpoint, [0; 32], &hu_state()).unwrap();
        refused(&checkpoint, family);
    }

    #[test]
    fn removed_family_multiway_checkpoint_is_refused() {
        let directory = tempfile::tempdir().unwrap();
        let checkpoint = directory.path().join("checkpoint.mwckpt");
        use mw_preflop::checkpoint::{
            TrunkCheckpoint, TrunkCheckpointMetadata, TrunkCheckpointPhase,
        };

        let family = "solvers.multiway-preflop/v1";
        TrunkCheckpoint::write_atomic(
            &checkpoint,
            &TrunkCheckpointMetadata {
                method: "trunk-dcfr".into(),
                config_toml: format!("schema = '{family}'"),
                phase: TrunkCheckpointPhase::FinalPass,
                pass1_iterations: 0,
                pass1_profile_hash: None,
                pass1_profile_json: None,
                t2_hash: [0; 32],
                t3_hash: [0; 32],
                elapsed_secs: 0.0,
            },
            |_| Ok(()),
        )
        .unwrap();
        refused(&checkpoint, family);
    }

    #[test]
    fn removed_family_hu_run_directories_are_refused_with_or_without_a_checkpoint() {
        let directory = tempfile::tempdir().unwrap();
        let family = "solvers.postflop/v1";
        std::fs::write(
            directory.path().join(runfiles::RUN_CONFIG_FILE),
            format!("schema = '{family}'"),
        )
        .unwrap();
        let checkpoint = directory.path().join(runfiles::RUN_HU_CHECKPOINT_FILE);
        hu_postflop::checkpoint::write_checkpoint_with_config(
            &checkpoint,
            [0; 32],
            &hu_state(),
            &format!("schema = '{family}'"),
            0.0,
        )
        .unwrap();
        refused(directory.path(), family);
        std::fs::remove_file(checkpoint).unwrap();
        refused(directory.path(), family);
    }

    #[test]
    fn retired_checkpoint_in_a_run_directory_reports_its_version() {
        let dir = tempfile::tempdir().unwrap();
        std::fs::write(
            dir.path().join(runfiles::RUN_CONFIG_FILE),
            "schema = 'solvers.multiway-preflop/v1'",
        )
        .unwrap();
        let checkpoint = dir.path().join(runfiles::RUN_CHECKPOINT_FILE);
        std::fs::write(&checkpoint, b"SLVRMWCP\x07\x00").unwrap();
        for path in [dir.path(), checkpoint.as_path()] {
            let error = run(path, None, None, None, None, None, None, None).unwrap_err();
            assert_eq!(crate::error_exit_code(&error), 3);
            assert_eq!(
                error.root_cause().to_string(),
                "checkpoint version 7 is no longer supported; re-solve from the current configuration"
            );
        }
    }
}

#[derive(Clone, Copy, Debug)]
pub(crate) enum Product {
    Postflop,
    Preflop,
}

impl Product {
    fn allowed_keys(self) -> impl Iterator<Item = &'static [&'static str]> {
        const SHARED: &[&[&str]] = &[
            &["run"],
            &["meta"],
            &["solver", "stop", "max_iterations"],
            &["solver", "stop", "target"],
        ];
        let extra: &[&[&str]] = match self {
            Self::Postflop if cfg!(feature = "research") => &[&["solver", "cfr_precision"]],
            _ => &[],
        };
        SHARED.iter().chain(extra).copied()
    }
}

#[derive(Debug)]
pub(crate) struct ConfigMismatch {
    key: String,
    product: Product,
}

impl std::fmt::Display for ConfigMismatch {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(
            f,
            "checkpoint config does not match run.toml at {}; refusing to resume. Only ",
            self.key
        )?;
        let mut keys = self.product.allowed_keys().peekable();
        let mut first = true;
        while let Some(path) = keys.next() {
            if !first {
                f.write_str(if keys.peek().is_some() { ", " } else { " and " })?;
            }
            first = false;
            if let [table] = path {
                write!(f, "[{table}]")?;
            } else {
                f.write_str(&path.join("."))?;
            }
        }
        f.write_str(" may change; restore run.toml or re-solve from the config")
    }
}
impl std::error::Error for ConfigMismatch {}

pub(crate) fn merge_config(
    product: Product,
    embedded: &str,
    edited: &str,
    embedded_effective: &str,
    edited_effective: &str,
) -> Result<String> {
    fn take(value: &mut toml::Value, keys: &[&str]) -> Option<toml::Value> {
        let (last, parents) = keys.split_last()?;
        let mut table = value;
        for key in parents {
            table = table.get_mut(*key)?;
        }
        table.as_table_mut()?.remove(*last)
    }
    fn difference(a: &toml::Value, b: &toml::Value, prefix: &str) -> Option<String> {
        if a == b {
            return None;
        }
        if let (Some(a), Some(b)) = (a.as_table(), b.as_table()) {
            let keys: std::collections::BTreeSet<_> = a.keys().chain(b.keys()).collect();
            for key in keys {
                let name = if prefix.is_empty() {
                    key.clone()
                } else {
                    format!("{prefix}.{key}")
                };
                match (a.get(key), b.get(key)) {
                    (Some(a), Some(b)) => {
                        if let Some(key) = difference(a, b, &name) {
                            return Some(key);
                        }
                    }
                    _ => return Some(name),
                }
            }
        }
        Some(prefix.to_owned())
    }
    let mut a: toml::Value = embedded_effective.parse()?;
    let mut b: toml::Value = edited_effective.parse()?;
    for keys in product.allowed_keys() {
        take(&mut a, keys);
        take(&mut b, keys);
    }
    if let Some(key) = difference(&a, &b, "") {
        return Err(ConfigMismatch { key, product }.into());
    }
    let mut merged: toml::Value = embedded.parse()?;
    let mut edited: toml::Value = edited.parse()?;
    for keys in product.allowed_keys() {
        take(&mut merged, keys);
        if let Some(value) = take(&mut edited, keys) {
            let (last, parents) = keys.split_last().unwrap();
            let mut table = &mut merged;
            for key in parents {
                table = table
                    .as_table_mut()
                    .unwrap()
                    .entry(*key)
                    .or_insert_with(|| toml::Value::Table(Default::default()));
            }
            table.as_table_mut().unwrap().insert((*last).into(), value);
        }
    }
    Ok(toml::to_string(&merged)?)
}

fn apply_stop_overrides(
    doc: &mut toml_edit::DocumentMut,
    max_iterations: Option<u64>,
    target: Option<&str>,
) -> Result<()> {
    if !doc.contains_key("solver") {
        doc["solver"] = toml_edit::Item::Table(toml_edit::Table::new());
    }
    if doc["solver"].as_table_like().is_none() {
        return Err(spot::SpotError::new(spot::Code::NLH002, "solver", "expected a table").into());
    }
    if doc["solver"].get("stop").is_none() {
        doc["solver"]["stop"] = toml_edit::Item::Table(toml_edit::Table::new());
    }
    if doc["solver"]["stop"].as_table_like().is_none() {
        return Err(
            spot::SpotError::new(spot::Code::NLH002, "solver.stop", "expected a table").into(),
        );
    }
    if let Some(value) = max_iterations {
        let value = i64::try_from(value).map_err(|_| {
            spot::SpotError::new(
                spot::Code::NLH003,
                "--max-iterations",
                "exceeds integer limit",
            )
        })?;
        doc["solver"]["stop"]["max_iterations"] = toml_edit::value(value);
    }
    if let Some(value) = target {
        doc["solver"]["stop"]["target"] = toml_edit::value(value);
    }
    Ok(())
}

pub(crate) fn iteration_limit_key(max_iterations: Option<u64>) -> &'static str {
    if max_iterations.is_some() {
        "--max-iterations"
    } else {
        "solver.stop.max_iterations"
    }
}

pub(crate) fn check_iteration_limit(
    limit: u64,
    iteration: u64,
    max_iterations: Option<u64>,
) -> Result<()> {
    if limit < iteration {
        let key = iteration_limit_key(max_iterations);
        return Err(spot::SpotError {
            code: spot::Code::NLH003,
            key: None,
            message: format!("{key} is below the checkpoint iteration ({iteration})"),
        }
        .into());
    }
    Ok(())
}

#[cfg(test)]
mod preflop_config_tests {
    use super::*;

    fn merge_preflop_config(embedded: &str, edited: &str, path: &Path) -> Result<String> {
        let prepare = |raw| mw_preflop::prepare::prepare(raw, path);
        merge_config(
            Product::Preflop,
            embedded,
            edited,
            &prepare(embedded)?.effective,
            &prepare(edited)?.effective,
        )
    }

    #[test]
    fn normalized_comparison_and_absent_overrides() {
        let raw = "schema = 'solvers.nlh/v1'\n[table]\nplayers = 3\nstack = 10\n[tree]\nscript = 'flop, turn, river { checkdown }'\n";
        let edited = format!("{raw}[solver.stop]\nmax_iterations = 4\n[meta]\nname = 'edited'\n");
        let merged = merge_preflop_config(raw, &edited, Path::new("run.toml")).unwrap();
        let value: toml::Value = merged.parse().unwrap();
        assert_eq!(
            value["solver"]["stop"]["max_iterations"].as_integer(),
            Some(4)
        );
        let removed = merge_preflop_config(&merged, raw, Path::new("run.toml")).unwrap();
        let value: toml::Value = removed.parse().unwrap();
        assert!(value.get("meta").is_none());
        assert!(value["solver"]["stop"].get("max_iterations").is_none());
        let bad = raw.replace("checkdown", "checkdown ");
        let error = merge_preflop_config(raw, &bad, Path::new("run.toml")).unwrap_err();
        assert_eq!(crate::error_exit_code(&error), 3);
        assert!(error.to_string().contains("tree.script"));
    }
}
