//! Run-directory lifecycle: create it, record what happens in it, close it.
//!
//! The solver itself knows nothing about run directories. This module owns
//! the contract described in `docs/app-architecture.md` §5, so `solve` and
//! `resume` record identical state, and so a watcher can attach to either.

use std::path::{Path, PathBuf};

use anyhow::{Context, Result};
use runfiles::{
    RUN_CHECKPOINT_FILE, RUN_CONFIG_FILE, RUN_HU_CHECKPOINT_FILE, RUN_HU_SOLUTION_FILE,
    RUN_MANIFEST_FILE, RUN_PROGRESS_FILE, RUN_RESULT_FILE, RUN_SOLUTION_FILE, RunEventLevel,
    RunEventLog, RunEventPayload, RunManifest, RunState,
};

/// The artifact paths inside one run directory.
///
/// The layout is the same for every game; only the two engine-specific
/// artifacts differ, because the heads-up engine and the multiway engine
/// write different checkpoint and solution formats.
pub struct RunPaths {
    pub directory: PathBuf,
    pub result: PathBuf,
    pub progress: PathBuf,
    pub checkpoint: PathBuf,
    pub solution: PathBuf,
}

impl RunPaths {
    /// Layout for the multiway preflop solver (`.mwckpt` / `.mwsol`).
    pub fn multiway(directory: &Path) -> Self {
        Self::new(directory, RUN_CHECKPOINT_FILE, RUN_SOLUTION_FILE)
    }

    /// Layout for the exact heads-up engine (`.ckpt` / `.sol`).
    pub fn heads_up(directory: &Path) -> Self {
        Self::new(directory, RUN_HU_CHECKPOINT_FILE, RUN_HU_SOLUTION_FILE)
    }

    fn new(directory: &Path, checkpoint: &str, solution: &str) -> Self {
        Self {
            directory: directory.to_path_buf(),
            result: directory.join(RUN_RESULT_FILE),
            progress: directory.join(RUN_PROGRESS_FILE),
            checkpoint: directory.join(checkpoint),
            solution: directory.join(solution),
        }
    }
}

/// Prepares `directory` to receive a run: absent, empty, or queued.
///
/// A run directory is the run's identity, so a populated one is refused --
/// two runs writing into one directory would interleave their events and
/// artifacts. The one exception is a directory a scheduler prepared: a
/// `queued` manifest and the config to run, and nothing else. Queued runs
/// have to exist on disk, because that is the only place the daemon keeps
/// state, and a daemon restart has to find them again. The caller owns the
/// returned lock through manifest finalization.
pub fn create_or_adopt(directory: &Path) -> Result<runfiles::RunLock> {
    std::fs::create_dir_all(directory)
        .with_context(|| format!("creating {}", directory.display()))?;
    let lock = runfiles::RunLock::acquire(directory)?;
    let entries =
        std::fs::read_dir(directory).with_context(|| format!("reading {}", directory.display()))?;
    let mut has_entries = false;
    let mut only_prepared = true;
    for entry in entries {
        let name = entry
            .with_context(|| format!("reading {}", directory.display()))?
            .file_name();
        if name == runfiles::RUN_LOCK_FILE {
            continue;
        }
        has_entries = true;
        // The scheduler opens stdout.log before the run starts.
        if !matches!(
            name.to_str(),
            Some(RUN_MANIFEST_FILE | RUN_CONFIG_FILE | "stdout.log")
        ) {
            only_prepared = false;
            break;
        }
    }
    if !has_entries
        || (only_prepared
            && read_manifest(directory)?.is_some_and(|manifest| manifest.state == RunState::Queued))
    {
        return Ok(lock);
    }
    anyhow::bail!(
        "run output directory {} is not empty, and is not a queued run to adopt",
        directory.display()
    )
}

fn read_manifest(directory: &Path) -> Result<Option<RunManifest>> {
    match RunManifest::read(directory) {
        Ok(manifest) => Ok(Some(manifest)),
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => Ok(None),
        Err(error) => Err(error)
            .with_context(|| format!("reading the run manifest in {}", directory.display())),
    }
}

#[derive(Clone, Copy)]
pub(crate) enum RunAction {
    Solve,
    Resume,
    Fork,
}

/// Owns a run's `manifest.json` and `events.jsonl` for the duration of a
/// solve, and closes both out with a terminal state.
pub struct RunRecorder {
    directory: PathBuf,
    manifest: RunManifest,
    events: RunEventLog,
}

impl RunRecorder {
    /// Opens a run directory for recording, writing `run.toml`, the initial
    /// `Running` manifest, and the opening event.
    pub fn start(
        directory: &Path,
        game_kind: &str,
        config_schema: Option<String>,
        config_hash: [u8; 32],
        effective_config: &str,
        command: Vec<String>,
    ) -> Result<Self> {
        let queued =
            read_manifest(directory)?.filter(|manifest| manifest.state == RunState::Queued);
        let run_id = directory
            .file_name()
            .map(|name| name.to_string_lossy().into_owned())
            .unwrap_or_else(|| directory.display().to_string());
        let mut manifest = RunManifest::new(
            run_id,
            game_kind,
            config_schema,
            runfiles::config_hash_hex(&config_hash),
            command,
        );
        // Adopting a queued run keeps the moment it was accepted, so a
        // client sees the wait it actually had rather than the wait after
        // a slot opened.
        if let Some(queued) = queued {
            let legacy = queued.display.is_none()
                && queued.config_schema.is_none()
                && queued.game_kind == "pending"
                && queued.config_hash == "pending";
            if !legacy {
                for (field, accepted, effective) in [
                    (
                        "gameKind",
                        Some(queued.game_kind.as_str()),
                        Some(manifest.game_kind.as_str()),
                    ),
                    (
                        "configSchema",
                        queued.config_schema.as_deref(),
                        manifest.config_schema.as_deref(),
                    ),
                    (
                        "configHash",
                        Some(queued.config_hash.as_str()),
                        Some(manifest.config_hash.as_str()),
                    ),
                ] {
                    if accepted != effective {
                        return Err(crate::nlh_v1::InvalidArtifact(format!(
                            "queued run {field} mismatch in {}: accepted {accepted:?}, prepared {effective:?}",
                            directory.display()
                        )).into());
                    }
                }
            }
            manifest.run_id = queued.run_id;
            manifest.created_unix_ms = queued.created_unix_ms;
            manifest.relocked_from = queued.relocked_from;
            manifest.display = queued.display;
        }
        Self::open_events(directory, effective_config, manifest)
    }

    /// Reopens an existing run directory for another segment.
    ///
    /// A resumed run keeps its identity: the same `run_id`, the same
    /// `createdUnixMs`, and the same event sequence, with this process
    /// recorded as the new owner. If the directory has no manifest (a run
    /// directory produced before manifests existed), one is started fresh.
    pub fn reopen(
        directory: &Path,
        game_kind: &str,
        config_schema: Option<String>,
        config_hash: [u8; 32],
        effective_config: &str,
        command: Vec<String>,
    ) -> Result<Self> {
        let Some(previous) = read_manifest(directory)? else {
            return Self::start(
                directory,
                game_kind,
                config_schema,
                config_hash,
                effective_config,
                command,
            );
        };
        let mut manifest = RunManifest::new(
            previous.run_id,
            game_kind,
            config_schema,
            runfiles::config_hash_hex(&config_hash),
            command,
        );
        manifest.created_unix_ms = previous.created_unix_ms;
        manifest.relocked_from = previous.relocked_from;
        manifest.display = previous.display;
        if let Some(display) = &mut manifest.display {
            let config: toml::Value = toml::from_str(effective_config)?;
            display.target = config
                .get("solver")
                .and_then(|solver| solver.get("stop"))
                .and_then(|stop| stop.get("target"))
                .and_then(toml::Value::as_str)
                .map(str::to_owned);
            display.name = config
                .get("meta")
                .and_then(|meta| meta.get("name"))
                .and_then(toml::Value::as_str)
                .map(str::to_owned);
            display.threads = config
                .get("run")
                .and_then(|run| run.get("threads"))
                .map(|threads| {
                    threads
                        .as_str()
                        .map_or_else(|| threads.to_string(), str::to_owned)
                });
        }
        Self::open_events(directory, effective_config, manifest)
    }

    fn open_events(
        directory: &Path,
        effective_config: &str,
        mut manifest: RunManifest,
    ) -> Result<Self> {
        std::fs::write(directory.join(RUN_CONFIG_FILE), effective_config)
            .with_context(|| format!("writing {RUN_CONFIG_FILE} in {}", directory.display()))?;
        manifest
            .write_atomic(directory)
            .with_context(|| format!("writing the run manifest in {}", directory.display()))?;
        let opened = (|| -> Result<RunEventLog> {
            let mut events = RunEventLog::create_or_append(directory)
                .with_context(|| format!("opening the run event log in {}", directory.display()))?;
            events
                .state(RunState::Running)
                .context("writing the opening run event")?;
            Ok(events)
        })();
        match opened {
            Ok(events) => Ok(Self {
                directory: directory.to_path_buf(),
                manifest,
                events,
            }),
            Err(error) => {
                manifest.fail(format!("{error:#}"));
                manifest.write_atomic(directory).with_context(|| {
                    format!("closing the failed run manifest in {}", directory.display())
                })?;
                Err(error)
            }
        }
    }

    /// The run's single event writer.
    ///
    /// Everything that appends to `events.jsonl` must go through this one
    /// handle: two writers would each keep their own `seq` counter and
    /// produce duplicate sequence numbers, which is exactly what a reader
    /// uses to detect a gap.
    pub fn events_mut(&mut self) -> &mut RunEventLog {
        &mut self.events
    }

    pub(crate) fn begin(
        paths: &RunPaths,
        game_kind: &str,
        effective: &str,
        action: RunAction,
    ) -> Result<(Self, [u8; 32])> {
        let open = if matches!(action, RunAction::Resume) {
            Self::reopen
        } else {
            Self::start
        };
        let command = match action {
            RunAction::Solve => "solve",
            RunAction::Resume | RunAction::Fork => "resume",
        };
        let hash = runfiles::config_hash(effective.as_bytes());
        let recorder = open(
            &paths.directory,
            game_kind,
            Some(crate::nlh_v1::SCHEMA.into()),
            hash,
            effective,
            vec![command.into(), paths.directory.display().to_string()],
        )?;
        Ok((recorder, hash))
    }

    pub(crate) fn finish_segment(self, outcome: Result<String>) -> Result<()> {
        match outcome {
            Ok(completion) => {
                let cancelled = completion == spot::stop::StopReason::Cancelled.as_str();
                self.finish(Ok(()), Some(completion))?;
                if cancelled {
                    crate::CLI_EXIT_CODE.store(130, std::sync::atomic::Ordering::SeqCst);
                }
                Ok(())
            }
            Err(error) => self.finish(Err(error), None),
        }
    }

    /// Records the outcome of the solve and closes the manifest.
    ///
    /// `completion` is the solver's terminal status (`target-reached`,
    /// `cancelled`, ...). A `cancelled` status closes the run as `Canceled`.
    /// Resumability depends on a saved checkpoint; P1 can omit its final one.
    pub fn finish(mut self, outcome: Result<()>, completion: Option<String>) -> Result<()> {
        match outcome {
            Ok(()) => {
                let state = match completion.as_deref() {
                    Some("cancelled") => RunState::Canceled,
                    _ => RunState::Completed,
                };
                self.manifest.finish(state, completion);
                let _ = self.events.state(state);
            }
            Err(ref error) => {
                let message = format!("{error:#}");
                self.manifest.fail(message.clone());
                let _ = self
                    .events
                    .append(RunEventLevel::Error, RunEventPayload::Failure { message });
                let _ = self.events.state(RunState::Failed);
            }
        }
        self.manifest
            .write_atomic(&self.directory)
            .with_context(|| format!("closing the run manifest in {}", self.directory.display()))?;
        outcome
    }
}

/// Publish a complete `run.json` without exposing partial JSON to readers.
pub(crate) fn write_result(paths: &RunPaths, result: &serde_json::Value) -> Result<()> {
    use std::io::{BufWriter, Write};

    let mut temporary = tempfile::NamedTempFile::new_in(&paths.directory)?;
    {
        let mut writer = BufWriter::new(temporary.as_file_mut());
        serde_json::to_writer_pretty(&mut writer, result)?;
        writer.write_all(b"\n")?;
        writer.flush()?;
    }
    temporary.as_file().sync_all()?;
    temporary
        .persist(&paths.result)
        .map_err(|error| error.error)?;
    Ok(())
}

pub(crate) fn copy_if_present(source: &Path, destination: &Path) -> Result<()> {
    let mut source_file = match std::fs::File::open(source) {
        Ok(file) => file,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(()),
        Err(error) => return Err(error).with_context(|| format!("reading {}", source.display())),
    };
    let mut destination_file = std::fs::File::create(destination)
        .with_context(|| format!("creating {}", destination.display()))?;
    std::io::copy(&mut source_file, &mut destination_file)
        .with_context(|| format!("copying {} to {}", source.display(), destination.display()))?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_populated_directory_is_refused() {
        let directory = tempfile::tempdir().unwrap();
        let run = directory.path().join("run");
        std::fs::create_dir(&run).unwrap();
        std::fs::write(run.join("stray.txt"), "x").unwrap();
        let error = create_or_adopt(&run).err().unwrap().to_string();
        assert!(error.contains("not empty"), "{error}");
    }

    #[test]
    fn reopening_a_corrupt_manifest_preserves_existing_files() {
        let directory = tempfile::tempdir().unwrap();
        let manifest = directory.path().join(RUN_MANIFEST_FILE);
        let config = directory.path().join(RUN_CONFIG_FILE);
        std::fs::write(&manifest, b"invalid json").unwrap();
        std::fs::write(&config, b"original config").unwrap();
        assert!(
            RunRecorder::reopen(
                directory.path(),
                "hu-postflop",
                None,
                [0; 32],
                "new",
                vec![]
            )
            .is_err()
        );
        assert_eq!(std::fs::read(manifest).unwrap(), b"invalid json");
        assert_eq!(std::fs::read(config).unwrap(), b"original config");
    }

    #[test]
    fn event_open_failure_marks_started_and_resumed_runs_failed() {
        for resumed in [false, true] {
            let directory = tempfile::tempdir().unwrap();
            if resumed {
                let mut previous = RunManifest::new("run", "hu-postflop", None, "aa", vec![]);
                previous.finish(RunState::Completed, Some("max-iterations".into()));
                previous.write_atomic(directory.path()).unwrap();
            }
            std::fs::write(RunEventLog::path_in(directory.path()), b"invalid json\n").unwrap();
            let result = if resumed {
                RunRecorder::reopen(directory.path(), "hu-postflop", None, [0; 32], "", vec![])
            } else {
                RunRecorder::start(directory.path(), "hu-postflop", None, [0; 32], "", vec![])
            };
            assert!(result.is_err());
            let manifest = RunManifest::read(directory.path()).unwrap();
            assert_eq!(manifest.state, RunState::Failed);
            assert!(manifest.failure.unwrap().contains("event log"));
        }
    }

    #[test]
    fn a_leftover_lock_file_does_not_populate_a_run_directory() {
        let directory = tempfile::tempdir().unwrap();
        std::fs::write(directory.path().join(runfiles::RUN_LOCK_FILE), "").unwrap();
        create_or_adopt(directory.path()).unwrap();
    }

    /// A scheduler writes the manifest and config before a slot frees up,
    /// so the run is visible while it waits. The solve then adopts that
    /// directory instead of refusing it.
    #[test]
    fn a_queued_run_directory_is_adopted_and_keeps_its_identity() {
        let directory = tempfile::tempdir().unwrap();
        let run = directory.path().join("queued-run");
        std::fs::create_dir(&run).unwrap();
        let mut prepared = RunManifest::new(
            "queued-run",
            "pending",
            None,
            "pending",
            vec!["solve".into()],
        );
        prepared.state = RunState::Queued;
        prepared.created_unix_ms = 1_700_000_000_000;
        prepared.write_atomic(&run).unwrap();
        std::fs::write(run.join(RUN_CONFIG_FILE), "schema = \"x\"\n").unwrap();

        let _lock = create_or_adopt(&run).expect("a queued directory must be adoptable");
        let recorder = RunRecorder::start(
            &run,
            "hu-postflop",
            Some("solvers.nlh/v1".into()),
            [1; 32],
            "schema = \"solvers.nlh/v1\"\n",
            vec!["solve".into()],
        )
        .unwrap();
        recorder.finish(Ok(()), Some("completed".into())).unwrap();

        let manifest = RunManifest::read(&run).unwrap();
        assert_eq!(manifest.state, RunState::Completed);
        assert_eq!(manifest.game_kind, "hu-postflop");
        assert_eq!(
            manifest.created_unix_ms, 1_700_000_000_000,
            "the queued moment must survive adoption"
        );
    }

    /// A directory holding a finished run is not a queued one, and must not
    /// be silently reused.
    #[test]
    fn a_finished_run_directory_is_not_adopted() {
        let directory = tempfile::tempdir().unwrap();
        let run = directory.path().join("done");
        std::fs::create_dir(&run).unwrap();
        let mut manifest =
            RunManifest::new("done", "hu-postflop", None, "aa", vec!["solve".into()]);
        manifest.finish(RunState::Completed, None);
        manifest.write_atomic(&run).unwrap();
        assert!(create_or_adopt(&run).is_err());
    }

    #[test]
    fn a_completed_run_closes_its_manifest_and_events() {
        let directory = tempfile::tempdir().unwrap();
        let run = directory.path().join("run");
        let _lock = create_or_adopt(&run).unwrap();
        let recorder = RunRecorder::start(
            &run,
            "mw-preflop",
            Some("solvers.nlh/v1".into()),
            [7; 32],
            "schema = \"solvers.nlh/v1\"\n",
            vec!["solve".into()],
        )
        .unwrap();
        recorder
            .finish(Ok(()), Some("target-reached".into()))
            .unwrap();

        let manifest = RunManifest::read(&run).unwrap();
        assert_eq!(manifest.state, RunState::Completed);
        assert_eq!(manifest.completion.as_deref(), Some("target-reached"));
        assert_eq!(manifest.config_hash, "07".repeat(32));
        assert_eq!(manifest.run_id, "run");
        assert!(run.join(RUN_CONFIG_FILE).is_file());

        let (events, _) = runfiles::read_events(&RunEventLog::path_in(&run), 0).unwrap();
        assert_eq!(
            events.first().unwrap().payload,
            RunEventPayload::State {
                state: RunState::Running
            }
        );
        assert_eq!(
            events.last().unwrap().payload,
            RunEventPayload::State {
                state: RunState::Completed
            }
        );
    }

    /// Cancelling is a resumable stop, not a failure.
    #[test]
    fn a_cancelled_run_closes_as_canceled() {
        let directory = tempfile::tempdir().unwrap();
        let run = directory.path().join("run");
        let _lock = create_or_adopt(&run).unwrap();
        let recorder =
            RunRecorder::start(&run, "mw-preflop", None, [0; 32], "", Vec::new()).unwrap();
        recorder.finish(Ok(()), Some("cancelled".into())).unwrap();
        assert_eq!(RunManifest::read(&run).unwrap().state, RunState::Canceled);
    }

    #[test]
    fn a_failed_run_records_the_error_and_returns_it() {
        let directory = tempfile::tempdir().unwrap();
        let run = directory.path().join("run");
        let _lock = create_or_adopt(&run).unwrap();
        let recorder =
            RunRecorder::start(&run, "mw-preflop", None, [0; 32], "", Vec::new()).unwrap();
        let error = recorder
            .finish(
                Err(anyhow::anyhow!("strategy table allocation failed")),
                None,
            )
            .unwrap_err()
            .to_string();
        assert!(error.contains("strategy table"), "{error}");

        let manifest = RunManifest::read(&run).unwrap();
        assert_eq!(manifest.state, RunState::Failed);
        assert!(
            manifest
                .failure
                .as_deref()
                .is_some_and(|failure| failure.contains("strategy table"))
        );
        let (events, _) = runfiles::read_events(&RunEventLog::path_in(&run), 0).unwrap();
        assert!(events.iter().any(|event| matches!(
            &event.payload,
            RunEventPayload::Failure { message } if message.contains("strategy table")
        )));
    }
}
