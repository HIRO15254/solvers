//! The run registry: run directories under one root.
//!
//! There is no database. A run directory is the run (R2), so listing runs
//! means listing directories, and reading one means reading its manifest.
//! That is what lets the daemon restart without losing track of anything,
//! and what lets `solvers status` and the daemon agree without talking to
//! each other.

use std::path::{Path, PathBuf};

use anyhow::{Context, Result};
use runfiles::{RunSummary, is_run_directory};

/// The directory holding every run this daemon knows about.
pub struct RunsRoot {
    path: PathBuf,
}

impl RunsRoot {
    pub fn new(path: &Path) -> Result<Self> {
        std::fs::create_dir_all(path)
            .with_context(|| format!("creating the runs root {}", path.display()))?;
        Ok(Self {
            path: path.to_path_buf(),
        })
    }

    pub fn path(&self) -> &Path {
        &self.path
    }

    /// Resolves a run id to its directory.
    ///
    /// Ids are single path components: anything with a separator or a parent
    /// reference is refused, so a request cannot address a directory outside
    /// the root.
    pub fn directory(&self, run_id: &str) -> Result<PathBuf> {
        validate_run_id(run_id)?;
        Ok(self.path.join(run_id))
    }

    pub fn exists(&self, run_id: &str) -> bool {
        self.directory(run_id)
            .map(|directory| is_run_directory(&directory))
            .unwrap_or(false)
    }

    /// Read each run independently. Inspection of a corrupt run is still an
    /// error, but must not prevent returning the other runs.
    pub fn list(&self) -> Result<Vec<RunSummary>> {
        let mut runs = Vec::new();
        for directory in self.directories()? {
            match read_summary(&directory) {
                Ok(run) => runs.push(run),
                Err(error) => eprintln!("warning: skipping run {}: {error}", directory.display()),
            }
        }
        runs.sort_unstable_by(|a, b| {
            (a.created_unix_ms, &a.run_id).cmp(&(b.created_unix_ms, &b.run_id))
        });
        Ok(runs)
    }

    pub fn directories(&self) -> Result<impl Iterator<Item = PathBuf>> {
        let entries = std::fs::read_dir(&self.path)
            .with_context(|| format!("reading {}", self.path.display()))?;
        Ok(entries.filter_map(|entry| match entry {
            Ok(entry) => Some(entry.path()).filter(|path| is_run_directory(path)),
            Err(error) => {
                eprintln!("warning: skipping unreadable runs-root entry: {error}");
                None
            }
        }))
    }

    pub fn summary(&self, run_id: &str) -> Result<RunSummary> {
        let directory = self.directory(run_id)?;
        read_summary(&directory)
            .with_context(|| format!("reading status in {}", directory.display()))
    }

    /// Atomically reserves an unused directory name for a new run.
    ///
    /// `requested` is validated the same way as any other id. The generated
    /// form sorts chronologically, since the listing is ordered by name.
    pub fn allocate(&self, requested: Option<&str>, now_unix_ms: u64) -> Result<PathBuf> {
        if let Some(requested) = requested {
            let directory = self.directory(requested)?;
            match std::fs::create_dir(&directory) {
                Ok(()) => return Ok(directory),
                Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => {
                    anyhow::bail!("run {requested:?} already exists");
                }
                Err(error) => return Err(error.into()),
            }
        }
        for suffix in 0..1000 {
            let candidate = if suffix == 0 {
                format!("run-{now_unix_ms}")
            } else {
                format!("run-{now_unix_ms}-{suffix}")
            };
            let directory = self.path.join(&candidate);
            match std::fs::create_dir(&directory) {
                Ok(()) => return Ok(directory),
                Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => continue,
                Err(error) => return Err(error.into()),
            }
        }
        anyhow::bail!(
            "could not find an unused run id under {}",
            self.path.display()
        )
    }
}

fn read_summary(directory: &Path) -> Result<RunSummary> {
    let summary = RunSummary::read(directory)?;
    check_manifest_id(directory, &summary.run_id)?;
    Ok(summary)
}

pub(crate) fn check_manifest_id(directory: &Path, run_id: &str) -> Result<()> {
    anyhow::ensure!(
        directory.file_name().and_then(|name| name.to_str()) == Some(run_id),
        "{}: directory and manifest IDs differ",
        directory.display()
    );
    Ok(())
}

pub(crate) fn validate_run_id(run_id: &str) -> Result<()> {
    let mut components = Path::new(run_id).components();
    anyhow::ensure!(
        !run_id.contains(['/', '\\', '\0', ':'])
            && matches!(components.next(), Some(std::path::Component::Normal(_)))
            && components.next().is_none(),
        "run id {run_id:?} must be a single path component"
    );
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use runfiles::{RunManifest, RunState};

    fn root() -> (tempfile::TempDir, RunsRoot) {
        let directory = tempfile::tempdir().unwrap();
        let root = RunsRoot::new(directory.path()).unwrap();
        (directory, root)
    }

    fn write_run(root: &RunsRoot, id: &str, state: RunState) {
        let directory = root.directory(id).unwrap();
        std::fs::create_dir_all(&directory).unwrap();
        let mut manifest = RunManifest::new(
            id,
            "mw-preflop",
            Some("solvers.nlh/v1".into()),
            "aa",
            vec!["solve".into()],
        );
        if state.is_terminal() {
            manifest.finish(state, Some("target-reached".into()));
        }
        manifest.write_atomic(&directory).unwrap();
        std::fs::write(
            directory.join(runfiles::RUN_PROGRESS_FILE),
            "{\"iteration\":7,\"elapsed_secs\":0.5}\n",
        )
        .unwrap();
    }

    /// A run id must not be able to address anything outside the root.
    #[test]
    fn ids_that_escape_the_root_are_refused() {
        let (_guard, root) = root();
        for bad in ["../escape", "a/b", "/absolute", "", ".", ".."] {
            assert!(root.directory(bad).is_err(), "{bad:?} was accepted");
        }
        assert!(root.directory("run-1").is_ok());
    }

    #[test]
    fn listing_reports_each_run_directory_once() {
        let (_guard, root) = root();
        write_run(&root, "run-a", RunState::Completed);
        write_run(&root, "run-b", RunState::Running);
        std::fs::create_dir_all(root.path().join("not-a-run")).unwrap();

        let runs = root.list().unwrap();
        assert_eq!(runs.len(), 2);
        assert_eq!(runs[0].run_id, "run-a");
        assert_eq!(runs[0].state, RunState::Completed);
        assert_eq!(runs[0].progress, Some(7));
    }

    #[test]
    fn listing_is_in_creation_order() {
        let (_guard, root) = root();
        for (id, created) in [("a-newest", 30), ("m-oldest", 10), ("z-middle", 20)] {
            write_run(&root, id, RunState::Completed);
            let directory = root.directory(id).unwrap();
            let mut manifest = RunManifest::read(&directory).unwrap();
            manifest.created_unix_ms = created;
            manifest.write_atomic(&directory).unwrap();
        }
        let ids: Vec<_> = root
            .list()
            .unwrap()
            .into_iter()
            .map(|run| run.run_id)
            .collect();
        assert_eq!(ids, ["m-oldest", "z-middle", "a-newest"]);
    }

    #[test]
    fn event_offset_excludes_partial_records() {
        let (_guard, root) = root();
        write_run(&root, "run-a", RunState::Completed);
        assert_eq!(root.summary("run-a").unwrap().events_offset, 0);
        let path = runfiles::RunEventLog::path_in(&root.directory("run-a").unwrap());
        std::fs::write(&path, b"first\npartial").unwrap();
        assert_eq!(root.summary("run-a").unwrap().events_offset, 6);
        std::fs::write(&path, b"first\nsecond\n").unwrap();
        assert_eq!(root.summary("run-a").unwrap().events_offset, 13);
    }

    #[test]
    fn hu_elapsed_time_uses_the_metrics_row_field() {
        let (_guard, root) = root();
        write_run(&root, "hu", RunState::Completed);
        std::fs::write(
            root.directory("hu")
                .unwrap()
                .join(runfiles::RUN_PROGRESS_FILE),
            "{\"iteration\":12,\"elapsed_secs\":2.5}\n",
        )
        .unwrap();
        let summary = root.summary("hu").unwrap();
        assert_eq!(summary.progress, Some(12));
        assert_eq!(summary.elapsed_secs, Some(2.5));
    }

    /// A run whose owner died reports `interrupted`, not `running`, and the
    /// daemon must serve that resolved state rather than the recorded one.
    #[cfg(unix)]
    #[test]
    fn an_abandoned_run_is_reported_as_interrupted() {
        let (_guard, root) = root();
        let directory = root.directory("run-c").unwrap();
        std::fs::create_dir_all(&directory).unwrap();
        let mut manifest = RunManifest::new("run-c", "postflop", None, "aa", vec!["solve".into()]);
        manifest.pid = 0;
        manifest.write_atomic(&directory).unwrap();
        std::fs::write(directory.join(runfiles::RUN_HU_CHECKPOINT_FILE), b"x").unwrap();

        let summary = root.summary("run-c").unwrap();
        assert_eq!(summary.state, RunState::Interrupted);
        assert!(summary.resumable);
    }

    #[test]
    fn allocate_refuses_an_existing_id_and_generates_a_free_one() {
        let (_guard, root) = root();
        write_run(&root, "taken", RunState::Completed);
        assert!(root.allocate(Some("taken"), 1).is_err());
        assert_eq!(
            root.allocate(Some("fresh"), 1).unwrap(),
            root.path().join("fresh")
        );
        assert!(root.allocate(Some("fresh"), 1).is_err());

        let generated = root.allocate(None, 1_700_000_000_000).unwrap();
        assert!(
            generated
                .file_name()
                .unwrap()
                .to_string_lossy()
                .starts_with("run-1700000000000")
        );
        assert_ne!(generated, root.allocate(None, 1_700_000_000_000).unwrap());
    }
}
