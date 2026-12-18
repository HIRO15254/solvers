//! Reading run directories: `status`, `watch`, and `runs ls`.
//!
//! Nothing here talks to the solver. A run directory is the whole interface,
//! which is what lets these commands report on a run this process did not
//! start -- including one that is still going. The daemon uses the same
//! runfiles readers for these views over HTTP.

use std::io::Write;
use std::path::Path;
use std::time::Duration;

use anyhow::{Context, Result};
use clap::ValueEnum;
use runfiles::{RunEvent, RunEventLog, RunManifest, RunSummary, is_run_directory, read_events};
use serde::Serialize;

#[derive(Clone, Copy, Debug, Default, ValueEnum)]
pub enum ReportFormat {
    #[default]
    Human,
    Json,
}

fn read_status(directory: &Path) -> Result<RunSummary> {
    RunSummary::read(directory)
        .with_context(|| format!("reading run status in {}", directory.display()))
}

pub fn status(directory: &Path, format: ReportFormat) -> Result<()> {
    let status = read_status(directory)?;
    match format {
        ReportFormat::Json => println!("{}", serde_json::to_string_pretty(&status)?),
        ReportFormat::Human => {
            print!("{} {}", status.run_id, status.state.as_str());
            if let Some(recorded) = status.recorded_state {
                print!(
                    " (manifest says {}; its process is gone)",
                    recorded.as_str()
                );
            }
            if let Some(progress) = status.progress {
                print!(" progress={progress}");
            }
            if let Some(elapsed) = status.elapsed_secs {
                print!(" elapsed={elapsed:.1}s");
            }
            if let Some(completion) = &status.completion {
                print!(" completion={completion}");
            }
            if status.resumable {
                print!(" resumable");
            }
            println!();
            if let Some(failure) = &status.failure {
                println!("failure: {failure}");
            }
        }
    }
    Ok(())
}

/// Follows a run's event log until the run stops.
///
/// `from` is a byte offset into `events.jsonl`, so a client that was
/// disconnected resumes exactly where it left off. The final line reports
/// the offset to resume from next time.
pub fn watch(
    directory: &Path,
    from: u64,
    poll: Duration,
    format: ReportFormat,
    cancel: &std::sync::atomic::AtomicBool,
) -> Result<()> {
    if !is_run_directory(directory) {
        anyhow::bail!(
            "{} is not a run directory (no {})",
            directory.display(),
            runfiles::RUN_MANIFEST_FILE
        );
    }
    let events_path = RunEventLog::path_in(directory);
    let mut offset = from;
    loop {
        let (events, next) = match read_events(&events_path, offset) {
            Ok(read) => read,
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => (Vec::new(), 0),
            Err(error) => {
                return Err(error).with_context(|| format!("reading {}", events_path.display()));
            }
        };
        offset = next;
        for event in &events {
            print_event(event, format)?;
        }

        let manifest = RunManifest::read(directory)
            .with_context(|| format!("reading the run manifest in {}", directory.display()))?;
        if manifest.observed_state().is_terminal() {
            // One last read: the owner may have appended its closing events
            // between the read above and the manifest rewrite.
            let (tail, next) = match read_events(&events_path, offset) {
                Ok(read) => read,
                Err(error) if error.kind() == std::io::ErrorKind::NotFound => (Vec::new(), 0),
                Err(error) => return Err(error.into()),
            };
            offset = next;
            for event in &tail {
                print_event(event, format)?;
            }
            if matches!(format, ReportFormat::Human) {
                println!(
                    "run {} is {}; resume watching from offset {offset}",
                    manifest.run_id,
                    manifest.observed_state().as_str()
                );
            }
            return Ok(());
        }
        if cancel.load(std::sync::atomic::Ordering::SeqCst) {
            if matches!(format, ReportFormat::Human) {
                println!("stopped watching; resume from offset {offset}");
            }
            return Ok(());
        }
        std::thread::sleep(poll);
    }
}

fn print_event(event: &RunEvent, format: ReportFormat) -> Result<()> {
    match format {
        ReportFormat::Json => println!("{}", serde_json::to_string(event)?),
        ReportFormat::Human => println!(
            "[{:>4}] {}",
            event.seq,
            serde_json::to_string(&event.payload)?
        ),
    }
    std::io::stdout().flush()?;
    Ok(())
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
struct RunListing {
    runs: Vec<RunSummary>,
}

/// Lists the run directories directly under `root`.
///
/// Only one level down: run directories are not nested, and recursing would
/// make an accidental `runs ls /` walk a whole filesystem.
pub fn list(root: &Path, format: ReportFormat) -> Result<()> {
    let mut directories: Vec<_> = std::fs::read_dir(root)
        .with_context(|| format!("reading {}", root.display()))?
        .filter_map(Result::ok)
        .map(|entry| entry.path())
        .filter(|path| is_run_directory(path))
        .collect();
    directories.sort();

    let mut runs = Vec::new();
    for directory in &directories {
        match read_status(directory) {
            Ok(run) => runs.push(run),
            Err(error) => eprintln!("warning: skipping run: {error:#}"),
        }
    }
    match format {
        ReportFormat::Json => println!("{}", serde_json::to_string_pretty(&RunListing { runs })?),
        ReportFormat::Human => {
            if runs.is_empty() {
                println!("no run directories under {}", root.display());
            }
            for run in &runs {
                println!(
                    "{:<28} {:<12} progress={:<10} {}",
                    run.run_id,
                    run.state.as_str(),
                    run.progress
                        .map_or_else(|| "-".to_string(), |progress| progress.to_string()),
                    run.completion.as_deref().unwrap_or("")
                );
            }
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use runfiles::{RunEventPayload, RunState};

    fn finished_run(directory: &Path, state: RunState, checkpoint: bool) {
        std::fs::create_dir_all(directory).unwrap();
        let mut manifest = RunManifest::new(
            directory.file_name().unwrap().to_string_lossy().to_string(),
            "mw-preflop",
            Some("solvers.nlh/v1".into()),
            "aa",
            vec!["solve".into()],
        );
        manifest.finish(state, Some("target-reached".into()));
        manifest.write_atomic(directory).unwrap();
        let mut events = RunEventLog::create_or_append(directory).unwrap();
        events.state(RunState::Running).unwrap();
        events.state(state).unwrap();
        if checkpoint {
            std::fs::write(directory.join(runfiles::RUN_CHECKPOINT_FILE), b"x").unwrap();
        }
        std::fs::write(
            directory.join(runfiles::RUN_PROGRESS_FILE),
            "{\"iteration\":42,\"elapsed_secs\":1.5}\n",
        )
        .unwrap();
    }

    #[test]
    fn status_reports_progress_and_an_events_offset() {
        let root = tempfile::tempdir().unwrap();
        let run = root.path().join("run-a");
        finished_run(&run, RunState::Completed, false);

        let status = read_status(&run).unwrap();
        assert_eq!(status.state, RunState::Completed);
        assert_eq!(status.progress, Some(42));
        assert_eq!(status.elapsed_secs, Some(1.5));
        assert!(status.events_offset > 0);
        assert!(!status.resumable);
        assert!(status.recorded_state.is_none());
    }

    #[test]
    fn status_offsets_and_progress_exclude_incomplete_tails() {
        use std::io::Write;
        let root = tempfile::tempdir().unwrap();
        let run = root.path().join("partial");
        finished_run(&run, RunState::Completed, false);
        let boundary = std::fs::metadata(RunEventLog::path_in(&run)).unwrap().len();
        for name in [runfiles::RUN_EVENTS_FILE, runfiles::RUN_PROGRESS_FILE] {
            std::fs::OpenOptions::new()
                .append(true)
                .open(run.join(name))
                .unwrap()
                .write_all(b"{\"partial\":")
                .unwrap();
        }
        let status = read_status(&run).unwrap();
        assert_eq!(status.events_offset, boundary);
        assert_eq!(status.progress, Some(42));
        assert_eq!(status.elapsed_secs, Some(1.5));
    }

    #[test]
    fn hu_elapsed_time_uses_the_metrics_row_field() {
        let root = tempfile::tempdir().unwrap();
        let run = root.path().join("hu");
        finished_run(&run, RunState::Completed, false);
        std::fs::write(
            run.join(runfiles::RUN_PROGRESS_FILE),
            "{\"iteration\":12,\"elapsed_secs\":2.5}\n",
        )
        .unwrap();
        let status = read_status(&run).unwrap();
        assert_eq!(status.progress, Some(12));
        assert_eq!(status.elapsed_secs, Some(2.5));
    }

    /// A stopped run with a checkpoint is the case `resume` exists for.
    #[test]
    fn a_canceled_run_with_a_checkpoint_is_resumable() {
        let root = tempfile::tempdir().unwrap();
        let run = root.path().join("run-b");
        finished_run(&run, RunState::Canceled, true);
        assert!(read_status(&run).unwrap().resumable);
    }

    /// A manifest left claiming `running` by a dead process must not be
    /// reported as live, and must say what it literally recorded.
    #[cfg(unix)]
    #[test]
    fn an_abandoned_run_reports_interrupted_and_keeps_the_recorded_state() {
        let root = tempfile::tempdir().unwrap();
        let run = root.path().join("run-c");
        std::fs::create_dir_all(&run).unwrap();
        let mut manifest =
            RunManifest::new("run-c", "mw-preflop", None, "aa", vec!["solve".into()]);
        manifest.pid = 0;
        manifest.write_atomic(&run).unwrap();
        std::fs::write(run.join(runfiles::RUN_CHECKPOINT_FILE), b"x").unwrap();

        let status = read_status(&run).unwrap();
        assert_eq!(status.state, RunState::Interrupted);
        assert_eq!(status.recorded_state, Some(RunState::Running));
        assert!(status.resumable);
    }

    #[test]
    fn listing_finds_run_directories_and_ignores_other_entries() {
        let root = tempfile::tempdir().unwrap();
        finished_run(&root.path().join("run-a"), RunState::Completed, false);
        finished_run(&root.path().join("run-b"), RunState::Failed, false);
        std::fs::create_dir_all(root.path().join("not-a-run")).unwrap();
        std::fs::write(root.path().join("stray.txt"), "x").unwrap();

        let found: Vec<_> = std::fs::read_dir(root.path())
            .unwrap()
            .filter_map(Result::ok)
            .map(|entry| entry.path())
            .filter(|path| is_run_directory(path))
            .collect();
        assert_eq!(found.len(), 2);
        let corrupt = root.path().join("run-corrupt");
        std::fs::create_dir(&corrupt).unwrap();
        std::fs::write(corrupt.join(runfiles::RUN_MANIFEST_FILE), "malformed").unwrap();
        list(root.path(), ReportFormat::Json).unwrap();
    }

    /// Watching a run that has already stopped must drain its events and
    /// return rather than poll forever.
    #[test]
    fn watching_a_finished_run_returns_immediately() {
        let root = tempfile::tempdir().unwrap();
        let run = root.path().join("run-d");
        finished_run(&run, RunState::Completed, false);
        let cancel = std::sync::atomic::AtomicBool::new(false);
        watch(
            &run,
            0,
            Duration::from_millis(10),
            ReportFormat::Json,
            &cancel,
        )
        .unwrap();
    }

    /// A watcher that resumes from a saved offset sees only what is new.
    #[test]
    fn watching_from_an_offset_skips_what_was_already_read() {
        let root = tempfile::tempdir().unwrap();
        let run = root.path().join("run-e");
        finished_run(&run, RunState::Completed, false);
        let path = RunEventLog::path_in(&run);

        let (first, offset) = read_events(&path, 0).unwrap();
        assert_eq!(first.len(), 2);
        let mut events = RunEventLog::create_or_append(&run).unwrap();
        events
            .info(RunEventPayload::Notice {
                message: "late".into(),
            })
            .unwrap();

        let (tail, _) = read_events(&path, offset).unwrap();
        assert_eq!(tail.len(), 1);
        assert_eq!(tail[0].seq, 2);
    }
}
