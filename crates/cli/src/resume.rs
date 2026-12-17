//! Resume a self-contained common-input checkpoint or its run directory.
use anyhow::{Context, Result, anyhow};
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
    #[cfg(not(feature = "p2"))]
    crate::product_support::require_artifact(run_directory)?;
    let checkpoint = resolve_checkpoint(run_directory);
    // An incompatible P2 checkpoint takes precedence over the directory
    // config. Without one, keep the directory's config-family diagnostic.
    if !matches!(&checkpoint, Ok(path) if path.extension().is_some_and(|ext| ext == "mwckpt")) {
        require_directory_config(run_directory)?;
    }
    let checkpoint = checkpoint?;
    if checkpoint
        .extension()
        .is_some_and(|extension| extension == "mwckpt")
    {
        #[cfg(not(feature = "p2"))]
        return Err(crate::product_support::artifact_error());
        #[cfg(feature = "p2")]
        {
            let (metadata, _) = mw_preflop::checkpoint::TrunkCheckpoint::open(&checkpoint)
                .with_context(|| format!("reading {}", checkpoint.display()))?;
            require_directory_config(run_directory)?;
            crate::nlh_v1::require_artifact_config(&metadata.config_toml)?;
            let config = run_directory.join(runfiles::RUN_CONFIG_FILE);
            let raw = if run_directory.is_dir() && config.is_file() {
                merge_preflop_config(
                    &metadata.config_toml,
                    &std::fs::read_to_string(&config)?,
                    &config,
                )?
            } else {
                metadata.config_toml
            };
            return crate::nlh_v1::p2::resume(
                &raw,
                &checkpoint,
                out,
                threads,
                memory,
                max_time,
                max_iterations,
                stop_target,
                checkpoint_interval,
            );
        }
    }
    let payload = hu_postflop::checkpoint::CheckpointReader::open(&checkpoint)
        .with_context(|| format!("reading {}", checkpoint.display()))?;
    let embedded = payload.config_toml.as_deref().ok_or_else(||
        anyhow!("removed config family solvers.postflop/v1 checkpoint; re-solve from a solvers.nlh/v1 config (docs/nlh-input-v1.jp.md)"))?;
    crate::nlh_v1::require_artifact_config(embedded)?;
    let directory = if run_directory.is_dir() {
        run_directory
    } else {
        checkpoint
            .parent()
            .filter(|p| !p.as_os_str().is_empty())
            .unwrap_or_else(|| Path::new("."))
    };
    let raw = if run_directory.is_dir() {
        std::fs::read_to_string(directory.join(runfiles::RUN_CONFIG_FILE))?
    } else {
        embedded.to_owned()
    };
    drop(payload);
    crate::nlh_v1::require_artifact_config(&raw)?;
    if max_iterations.is_some() || stop_target.is_some() {
        return Err(anyhow!(
            "NLH003: solver overrides are not accepted for P1 resume; only [run] overrides are allowed"
        ));
    }
    crate::nlh_v1::resume(
        &raw,
        directory,
        &checkpoint,
        out,
        threads,
        memory,
        max_time,
        checkpoint_interval,
    )
}

fn require_directory_config(path: &Path) -> Result<()> {
    if path.is_dir() {
        let config = path.join(runfiles::RUN_CONFIG_FILE);
        if config.is_file() {
            crate::nlh_v1::require_artifact_config(&std::fs::read_to_string(config)?)?;
        }
    }
    Ok(())
}

/// Accepts either a run directory or a checkpoint file.
///
/// A run directory is the documented input -- it is what `solve --out`
/// produces and what `status`/`watch` read -- so pointing `resume` at one is
/// the normal case. A bare `.mwckpt` still works for a checkpoint that was
/// moved out of its directory.
fn resolve_checkpoint(path: &Path) -> Result<std::path::PathBuf> {
    if !path.is_dir() {
        return Ok(path.to_path_buf());
    }
    // Which checkpoint a run left behind identifies its engine, so the
    // caller routes on the extension rather than re-parsing the config.
    for name in [
        runfiles::RUN_CHECKPOINT_FILE,
        runfiles::RUN_HU_CHECKPOINT_FILE,
    ] {
        let checkpoint = path.join(name);
        if checkpoint.is_file() {
            return Ok(checkpoint);
        }
    }
    let omitted = std::fs::read_to_string(path.join(runfiles::RUN_CONFIG_FILE))
        .ok()
        .and_then(|raw| spot::Document::parse(&raw, &path.join(runfiles::RUN_CONFIG_FILE)).ok())
        .is_some_and(|document| {
            document.spot.product == spot::Product::HuPostflop
                && !document.spot.run.final_checkpoint
        });
    if omitted {
        return Err(anyhow!(
            "run directory {} has no checkpoint; no resumable state was saved (final_checkpoint = false may omit it); re-solve from run.toml",
            path.display()
        ));
    }
    Err(anyhow!(
        "run directory {} has no checkpoint; it never reached its first one",
        path.display()
    ))
}

#[cfg(test)]
mod tests {
    use super::*;

    /// `resume` takes a run directory. Pointing it at one that never
    /// checkpointed must say so rather than failing deeper in.
    #[test]
    fn a_run_directory_without_a_checkpoint_is_rejected() {
        let directory = tempfile::tempdir().unwrap();
        let error = resolve_checkpoint(directory.path())
            .unwrap_err()
            .to_string();
        assert!(error.contains("never reached its first one"), "{error}");
    }

    #[test]
    fn missing_p2_checkpoint_keeps_the_existing_diagnostic() {
        let directory = tempfile::tempdir().unwrap();
        std::fs::write(
            directory.path().join(runfiles::RUN_CONFIG_FILE),
            "schema = 'solvers.nlh/v1'\n[table]\nplayers = 6\nstack = 100\n",
        )
        .unwrap();
        assert_eq!(
            resolve_checkpoint(directory.path())
                .unwrap_err()
                .to_string(),
            format!(
                "run directory {} has no checkpoint; it never reached its first one",
                directory.path().display()
            )
        );
    }

    /// A checkpoint file that was moved out of its run directory is still
    /// accepted directly, since a self-contained `.mwckpt` carries its config.
    #[test]
    fn a_checkpoint_file_path_is_passed_through() {
        let directory = tempfile::tempdir().unwrap();
        let checkpoint = directory.path().join("moved.mwckpt");
        std::fs::write(&checkpoint, b"x").unwrap();
        assert_eq!(resolve_checkpoint(&checkpoint).unwrap(), checkpoint);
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
        let resolved = resolve_checkpoint(directory.path()).unwrap();
        assert_eq!(resolved.extension().unwrap(), "ckpt");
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

    #[cfg(feature = "p2")]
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
    fn removed_family_hu_run_directories_are_refused_before_loading_the_checkpoint() {
        let directory = tempfile::tempdir().unwrap();
        let family = "solvers.postflop/v1";
        std::fs::write(
            directory.path().join(runfiles::RUN_CONFIG_FILE),
            format!("schema = '{family}'"),
        )
        .unwrap();
        let checkpoint = directory.path().join(runfiles::RUN_HU_CHECKPOINT_FILE);
        std::fs::write(&checkpoint, b"unused").unwrap();
        refused(directory.path(), family);
        std::fs::remove_file(checkpoint).unwrap();
        refused(directory.path(), family);
    }

    #[cfg(feature = "p2")]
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

#[cfg(feature = "p2")]
#[derive(Debug)]
pub(crate) struct ConfigMismatch(String);
#[cfg(feature = "p2")]
impl std::fmt::Display for ConfigMismatch {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(
            f,
            "checkpoint config does not match run.toml at {}; refusing to resume. Only [run], [meta], solver.stop.max_iterations and solver.stop.target may change; restore run.toml or re-solve from the config",
            self.0
        )
    }
}
#[cfg(feature = "p2")]
impl std::error::Error for ConfigMismatch {}

#[cfg(feature = "p2")]
fn merge_preflop_config(embedded: &str, edited: &str, path: &Path) -> Result<String> {
    const KEYS: &[&[&str]] = &[
        &["run"],
        &["meta"],
        &["solver", "stop", "max_iterations"],
        &["solver", "stop", "target"],
    ];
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
    let mut a: toml::Value = mw_preflop::prepare::prepare(embedded, path)?
        .effective
        .parse()?;
    let mut b: toml::Value = mw_preflop::prepare::prepare(edited, path)?
        .effective
        .parse()?;
    for keys in KEYS {
        take(&mut a, keys);
        take(&mut b, keys);
    }
    if let Some(key) = difference(&a, &b, "") {
        return Err(ConfigMismatch(key).into());
    }
    let mut merged: toml::Value = embedded.parse()?;
    let mut edited: toml::Value = edited.parse()?;
    for keys in KEYS {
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

#[cfg(all(test, feature = "p2"))]
mod preflop_config_tests {
    use super::*;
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
