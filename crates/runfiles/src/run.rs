//! The run directory: the only durable record of a solve.
//!
//! A run directory is self-describing. `manifest.json` says what the run is
//! and what state it is in; `progress.jsonl` carries periodic metric
//! samples; `events.jsonl` carries the discrete lifecycle events; the
//! remaining files are the config it ran and the artifacts it produced.
//!
//! Two rules make a run watchable by a process that did not start it, and
//! that can attach long after it began:
//!
//! * `manifest.json` is only ever replaced atomically (write a sibling
//!   temporary file, then rename), so a reader never observes half a state
//!   transition.
//! * `events.jsonl` is append-only with a monotonic `seq`. A reader keeps a
//!   byte offset, resumes from it, and uses `seq` continuity to detect a
//!   gap. Nothing rewrites an existing line.

use std::fs::{File, OpenOptions};
use std::io::{self, BufRead, BufReader, Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

use serde::{Deserialize, Serialize, de::DeserializeOwned};

pub const RUN_MANIFEST_VERSION: u16 = 1;

/// Files that make up a run directory. Every producer and reader resolves
/// names through these constants rather than spelling them out.
pub const RUN_MANIFEST_FILE: &str = "manifest.json";
pub const RUN_EVENTS_FILE: &str = "events.jsonl";
pub const RUN_PROGRESS_FILE: &str = "progress.jsonl";
pub const RUN_RESULT_FILE: &str = "run.json";
pub const RUN_CONFIG_FILE: &str = "run.toml";
pub const RUN_LOCK_FILE: &str = "run.lock";

/// Exclusive ownership of a run directory. A leftover file is harmless:
/// only the operating-system lock, released when the handle closes, matters.
#[derive(Debug)]
pub struct RunLock {
    _file: File,
}

#[derive(Debug)]
pub enum RunLockError {
    Busy { directory: PathBuf, pid: u32 },
    Io(io::Error),
}

impl std::fmt::Display for RunLockError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Busy { directory, pid } => write!(
                f,
                "run directory {} is already locked (manifest pid {pid})",
                directory.display()
            ),
            Self::Io(error) => error.fmt(f),
        }
    }
}

impl std::error::Error for RunLockError {
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        match self {
            Self::Io(error) => Some(error),
            Self::Busy { .. } => None,
        }
    }
}

impl RunLock {
    /// Acquire before writing any run files; the directory must exist.
    pub fn acquire(directory: &Path) -> Result<Self, RunLockError> {
        let file = OpenOptions::new()
            .create(true)
            .truncate(false)
            .read(true)
            .write(true)
            .open(directory.join(RUN_LOCK_FILE))
            .map_err(RunLockError::Io)?;
        match file.try_lock() {
            Ok(()) => Ok(Self { _file: file }),
            Err(std::fs::TryLockError::WouldBlock) => Err(RunLockError::Busy {
                directory: directory.to_path_buf(),
                pid: RunManifest::read(directory).map_or(0, |manifest| manifest.pid),
            }),
            Err(std::fs::TryLockError::Error(error)) => Err(RunLockError::Io(error)),
        }
    }
}
/// Multiway artifacts. The heads-up engine writes its own formats, so its
/// two artifacts have distinct names inside the same directory layout.
pub const RUN_CHECKPOINT_FILE: &str = "checkpoint.mwckpt";
pub const RUN_SOLUTION_FILE: &str = "solution.mwsol";
pub const RUN_PASS1_PROFILE_FILE: &str = "pass1.profile.json";
pub const RUN_HU_CHECKPOINT_FILE: &str = "checkpoint.ckpt";
pub const RUN_HU_SOLUTION_FILE: &str = "solution.sol";

/// Where a run is in its lifecycle.
///
/// `Interrupted` is not written by the process that owns the run -- a killed
/// process writes nothing. It is what a reader concludes when the manifest
/// still says `Running` but the recorded pid is gone; see
/// [`RunManifest::is_stale`].
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum RunState {
    /// Accepted but not started. Only a scheduler produces this; a direct
    /// `solvers solve` goes straight to `Running`.
    Queued,
    Running,
    Completed,
    Failed,
    /// Stopped on request, either before starting or during execution.
    Canceled,
    /// The owning process died without recording an outcome.
    Interrupted,
}

impl RunState {
    pub fn is_terminal(self) -> bool {
        matches!(
            self,
            RunState::Completed | RunState::Failed | RunState::Canceled | RunState::Interrupted
        )
    }

    pub fn as_str(self) -> &'static str {
        match self {
            RunState::Queued => "queued",
            RunState::Running => "running",
            RunState::Completed => "completed",
            RunState::Failed => "failed",
            RunState::Canceled => "canceled",
            RunState::Interrupted => "interrupted",
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct RunManifest {
    pub schema_version: u16,
    /// The run directory's own name. Kept in the file too so a manifest
    /// stays self-describing after being copied somewhere else.
    pub run_id: String,
    /// Source run identifier for a daemon-created relock.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub relocked_from: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub display: Option<RunDisplay>,
    /// Durable daemon queue ordering and operation, present while queued.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub queue_sequence: Option<u64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub queued_command: Option<String>,
    pub state: RunState,
    pub game_kind: String,
    /// The input schema. Old manifests may not record it.
    pub config_schema: Option<String>,
    /// Hex BLAKE3 of the effective config, not a checkpoint compatibility key.
    pub config_hash: String,
    pub cli_version: String,
    /// Argv tail that produced the run, for reproducing it by hand.
    pub command: Vec<String>,
    pub pid: u32,
    pub created_unix_ms: u64,
    pub started_unix_ms: Option<u64>,
    pub finished_unix_ms: Option<u64>,
    /// Set when `state` is `Failed`.
    pub failure: Option<String>,
    /// Terminal reason reported by the solver, e.g. `target-reached`.
    pub completion: Option<String>,
}

impl RunManifest {
    pub fn new(
        run_id: impl Into<String>,
        game_kind: impl Into<String>,
        config_schema: Option<String>,
        config_hash: impl Into<String>,
        command: Vec<String>,
    ) -> Self {
        let now = unix_millis();
        Self {
            schema_version: RUN_MANIFEST_VERSION,
            run_id: run_id.into(),
            relocked_from: None,
            display: None,
            queue_sequence: None,
            queued_command: None,
            state: RunState::Running,
            game_kind: game_kind.into(),
            config_schema,
            config_hash: config_hash.into(),
            cli_version: env!("CARGO_PKG_VERSION").to_string(),
            command,
            pid: std::process::id(),
            created_unix_ms: now,
            started_unix_ms: Some(now),
            finished_unix_ms: None,
            failure: None,
            completion: None,
        }
    }

    pub fn path_in(directory: &Path) -> PathBuf {
        directory.join(RUN_MANIFEST_FILE)
    }

    pub fn read(directory: &Path) -> io::Result<Self> {
        let raw = std::fs::read_to_string(Self::path_in(directory))?;
        serde_json::from_str(&raw).map_err(io::Error::other)
    }

    /// Writes the manifest through a temporary sibling and renames it into
    /// place, so a concurrent reader sees either the old or the new file and
    /// never a partial one.
    pub fn write_atomic(&self, directory: &Path) -> io::Result<()> {
        let final_path = Self::path_in(directory);
        let temporary = directory.join(format!(".{RUN_MANIFEST_FILE}.tmp"));
        let mut json = serde_json::to_string_pretty(self).map_err(io::Error::other)?;
        json.push('\n');
        {
            let mut file = File::create(&temporary)?;
            file.write_all(json.as_bytes())?;
            file.sync_all()?;
        }
        std::fs::rename(&temporary, &final_path)
    }

    pub fn finish(&mut self, state: RunState, completion: Option<String>) {
        self.state = state;
        self.completion = completion;
        self.finished_unix_ms = Some(unix_millis());
    }

    pub fn fail(&mut self, message: impl Into<String>) {
        self.state = RunState::Failed;
        self.failure = Some(message.into());
        self.finished_unix_ms = Some(unix_millis());
    }

    /// True when the manifest claims the run is live but its process is not.
    ///
    /// Only meaningful on the host that produced the run: a pid from another
    /// machine says nothing here, so callers that read run directories over
    /// a network must not use this.
    pub fn is_stale(&self) -> bool {
        self.state == RunState::Running
            && !process_is_alive(
                self.pid,
                self.started_unix_ms.unwrap_or(self.created_unix_ms),
            )
    }

    /// [`Self::state`], resolved through [`Self::is_stale`].
    pub fn observed_state(&self) -> RunState {
        if self.is_stale() {
            RunState::Interrupted
        } else {
            self.state
        }
    }
}

/// Display metadata captured from the accepted config when the run is queued or
/// started, without revalidating it on list/detail requests. Older runs may not
/// have it.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", default)]
pub struct RunDisplay {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub name: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub line: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub board: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub bb_chips: Option<u64>,
    /// The product validation summary's start state, with monetary fields in BB.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub start: Option<serde_json::Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub utility_unit: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub target: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub threads: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub resources: Option<serde_json::Value>,
    /// Uniform configured stack, in the effective TOML's amount syntax.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub stack: Option<serde_json::Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub rake: Option<serde_json::Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub economics: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub prize_pool: Option<serde_json::Value>,
    pub general_sum: bool,
}

impl RunDisplay {
    /// Reads the display values from an effective config and the product's
    /// validation summary, both as JSON.
    pub fn from_config(config: &serde_json::Value, summary: &serde_json::Value) -> Self {
        let get = |keys: &[&str]| keys.iter().try_fold(config, |value, &key| value.get(key));
        let text = |keys: &[&str]| get(keys).and_then(|v| v.as_str()).map(str::to_owned);
        Self {
            name: text(&["meta", "name"]),
            line: text(&["spot", "line"]),
            board: text(&["spot", "board"]),
            bb_chips: get(&["table", "bb_chips"]).and_then(|v| v.as_u64()),
            start: summary
                .get("start")
                .filter(|value| !value.is_null())
                .cloned(),
            utility_unit: summary["utilityUnit"].as_str().map(str::to_owned),
            target: text(&["solver", "stop", "target"]),
            threads: get(&["run", "threads"]).map(|value| {
                value
                    .as_str()
                    .map_or_else(|| value.to_string(), str::to_owned)
            }),
            resources: summary.get("resources").cloned(),
            stack: get(&["table", "stack"]).cloned(),
            rake: get(&["economics", "rake", "rate"])
                .and_then(|v| v.as_f64())
                .map(Into::into),
            economics: text(&["economics", "kind"]),
            prize_pool: get(&["economics", "payouts"])
                .and_then(|v| v.as_array())
                .map(|payouts| {
                    payouts
                        .iter()
                        .filter_map(|v| v.as_f64())
                        .sum::<f64>()
                        .into()
                }),
            general_sum: ["incentive", "frequency"].iter().any(|&key| {
                get(&["profile", key])
                    .and_then(|v| v.as_array())
                    .is_some_and(|items| !items.is_empty())
            }),
        }
    }
}

/// One run as observed by both local status and the daemon.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct RunSummary {
    pub run_id: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub relocked_from: Option<String>,
    pub state: RunState,
    /// The manifest state when it differs from the observed state.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub recorded_state: Option<RunState>,
    pub game_kind: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub config_schema: Option<String>,
    pub config_hash: String,
    /// When the run was accepted. A resume keeps it.
    #[serde(default)]
    pub created_unix_ms: u64,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub display: Option<RunDisplay>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub completion: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub failure: Option<String>,
    /// Solver iterations, including the legacy multiway `sweeps` spelling.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub progress: Option<u64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub elapsed_secs: Option<f64>,
    /// The most recent raw row. Product-specific metrics are not translated.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub last_progress: Option<serde_json::Value>,
    /// The byte offset after the most recent complete event.
    pub events_offset: u64,
    pub resumable: bool,
}

impl RunSummary {
    pub fn read(directory: &Path) -> io::Result<Self> {
        let manifest = RunManifest::read(directory)?;
        let state = manifest.observed_state();
        let last_progress = last_progress_row(directory)?;
        let events_offset = missing_file(
            complete_record_boundary(&RunEventLog::path_in(directory)),
            0,
        )?;
        let resumable = matches!(
            state,
            RunState::Canceled | RunState::Interrupted | RunState::Failed
        ) && (directory.join(RUN_CHECKPOINT_FILE).is_file()
            || directory.join(RUN_HU_CHECKPOINT_FILE).is_file());
        Ok(Self {
            run_id: manifest.run_id,
            relocked_from: manifest.relocked_from,
            state,
            recorded_state: (state != manifest.state).then_some(manifest.state),
            game_kind: manifest.game_kind,
            config_schema: manifest.config_schema,
            config_hash: manifest.config_hash,
            created_unix_ms: manifest.created_unix_ms,
            display: manifest.display,
            completion: manifest.completion,
            failure: manifest.failure,
            progress: last_progress.as_ref().and_then(|row| {
                row.get("iteration")
                    .and_then(serde_json::Value::as_u64)
                    .or_else(|| row.get("sweeps")?.as_u64())
            }),
            elapsed_secs: last_progress
                .as_ref()
                .and_then(|row| row.get("elapsed_secs")?.as_f64()),
            last_progress,
            events_offset,
            resumable,
        })
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum RunEventLevel {
    Info,
    Warn,
    Error,
}

/// One discrete lifecycle event.
///
/// Periodic metrics stay in `progress.jsonl`; their schema depends on the
/// product. Mixing events into that file would force readers to filter.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct RunEvent {
    pub seq: u64,
    pub unix_ms: u64,
    pub level: RunEventLevel,
    #[serde(flatten)]
    pub payload: RunEventPayload,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "kebab-case")]
pub enum RunEventPayload {
    /// The run entered `state`.
    State { state: RunState },
    /// A checkpoint was written and the run is resumable from it.
    Checkpoint { sweeps: u64 },
    /// The solver stopped for `reason` (its completion status).
    Stop { reason: String },
    /// Something worth surfacing that did not stop the run.
    Notice { message: String },
    /// The run failed.
    Failure { message: String },
}

/// Append-only writer for `events.jsonl`.
pub struct RunEventLog {
    writer: JsonlWriter,
    next_seq: u64,
    failed: bool,
}

impl RunEventLog {
    pub fn path_in(directory: &Path) -> PathBuf {
        directory.join(RUN_EVENTS_FILE)
    }

    /// Opens the log, continuing the sequence if one is already there (a
    /// resumed run appends to the same file rather than restarting at 0).
    pub fn create_or_append(directory: &Path) -> io::Result<Self> {
        let path = Self::path_in(directory);
        let next_seq = match read_events(&path, 0) {
            Ok((events, _)) => events.last().map_or(0, |event| event.seq.saturating_add(1)),
            Err(error) if error.kind() == io::ErrorKind::NotFound => 0,
            Err(error) => return Err(error),
        };
        Ok(Self {
            writer: JsonlWriter::create_or_append(&path)?,
            next_seq,
            failed: false,
        })
    }

    pub fn append(&mut self, level: RunEventLevel, payload: RunEventPayload) -> io::Result<()> {
        if self.failed {
            return Err(io::Error::other(
                "run event log disabled after an earlier write failure",
            ));
        }
        let event = RunEvent {
            seq: self.next_seq,
            unix_ms: unix_millis(),
            level,
            payload,
        };
        if let Err(error) = self.writer.append(&event) {
            self.failed = true;
            eprintln!("warning: run event log disabled after write failure: {error}");
            return Err(error);
        }
        self.next_seq = self.next_seq.saturating_add(1);
        Ok(())
    }

    pub fn info(&mut self, payload: RunEventPayload) -> io::Result<()> {
        self.append(RunEventLevel::Info, payload)
    }

    pub fn state(&mut self, state: RunState) -> io::Result<()> {
        self.info(RunEventPayload::State { state })
    }
}

/// Byte boundary after the last complete JSONL record, without parsing records.
pub fn complete_record_boundary(path: &Path) -> io::Result<u64> {
    file_record_boundary(&mut File::open(path)?)
}

fn file_record_boundary(file: &mut File) -> io::Result<u64> {
    let end = file.metadata()?.len();
    previous_boundary(file, end, |byte| byte == b'\n')
}

/// Search backwards within a captured length, returning the byte after the
/// match (or zero). Appends after `end` never affect the result.
fn previous_boundary(file: &mut File, mut end: u64, test: impl Fn(u8) -> bool) -> io::Result<u64> {
    let mut buffer = [0u8; 8192];
    while end != 0 {
        let start = end.saturating_sub(buffer.len() as u64);
        let length = (end - start) as usize;
        file.seek(SeekFrom::Start(start))?;
        file.read_exact(&mut buffer[..length])?;
        if let Some(index) = buffer[..length].iter().rposition(|&byte| test(byte)) {
            return Ok(start + index as u64 + 1);
        }
        end = start;
    }
    Ok(0)
}

/// Reopen a JSONL writer, removing only an unterminated final record.
fn open_jsonl_append(path: &Path) -> io::Result<File> {
    let mut file = OpenOptions::new()
        .create(true)
        .read(true)
        .write(true)
        .truncate(false)
        .open(path)?;
    let boundary = file_record_boundary(&mut file)?;
    file.set_len(boundary)?;
    // Windows append-only handles cannot truncate. Recover with a writable
    // handle, then use native append semantics for the actual writer.
    drop(file);
    OpenOptions::new().append(true).open(path)
}

/// Appends a whole serialized record and flushes it to observers.
pub struct JsonlWriter {
    file: File,
    line: Vec<u8>,
}

impl JsonlWriter {
    pub fn create_or_append(path: &Path) -> io::Result<Self> {
        Ok(Self {
            file: open_jsonl_append(path)?,
            line: Vec::new(),
        })
    }

    pub fn append(&mut self, row: &impl Serialize) -> io::Result<()> {
        self.line.clear();
        serde_json::to_writer(&mut self.line, row).map_err(io::Error::other)?;
        self.line.push(b'\n');
        self.file.write_all(&self.line)?;
        self.file.flush()
    }
}

/// Reads complete events from `from_offset`, leaving a partial row for the next
/// poll. Use one snapshot length for both reading and clamping a stale offset.
pub fn read_events(path: &Path, from_offset: u64) -> io::Result<(Vec<RunEvent>, u64)> {
    let (rows, next, _) = read_jsonl(path, from_offset, usize::MAX)?;
    Ok((rows, next))
}

/// At most 1024 progress rows per page. The offset excludes any partial row.
pub fn read_progress(
    directory: &Path,
    from_offset: u64,
) -> io::Result<(Vec<serde_json::Value>, u64, bool)> {
    missing_file(
        read_jsonl(&directory.join(RUN_PROGRESS_FILE), from_offset, 1024),
        (Vec::new(), 0, true),
    )
}

fn missing_file<T>(result: io::Result<T>, default: T) -> io::Result<T> {
    match result {
        Err(error) if error.kind() == io::ErrorKind::NotFound => Ok(default),
        result => result,
    }
}

fn read_jsonl<T: DeserializeOwned>(
    path: &Path,
    from: u64,
    limit: usize,
) -> io::Result<(Vec<T>, u64, bool)> {
    let file = File::open(path)?;
    let length = file.metadata()?.len();
    read_jsonl_snapshot(file, length, from, limit)
}

fn read_jsonl_snapshot<T: DeserializeOwned>(
    mut file: File,
    length: u64,
    from: u64,
    limit: usize,
) -> io::Result<(Vec<T>, u64, bool)> {
    if from == length {
        return Ok((Vec::new(), from, true));
    }
    if from > length {
        return Ok((
            Vec::new(),
            previous_boundary(&mut file, length, |byte| byte == b'\n')?,
            true,
        ));
    }
    file.seek(SeekFrom::Start(from))?;
    let mut reader = BufReader::new(file.take(length - from));
    let mut line = Vec::new();
    let mut rows = Vec::new();
    let mut next = from;
    while rows.len() < limit {
        reader.read_until(b'\n', &mut line)?;
        if line.last() != Some(&b'\n') {
            return Ok((rows, next, true));
        }
        next += line.len() as u64;
        if !line.iter().all(u8::is_ascii_whitespace) {
            rows.push(serde_json::from_slice(&line).map_err(io::Error::other)?);
        }
        line.clear();
    }
    Ok((rows, next, next == length))
}

/// Reads only the most recent nonblank complete row, even if older rows are
/// corrupt. A malformed latest complete row is still an error.
pub fn last_progress_row(directory: &Path) -> io::Result<Option<serde_json::Value>> {
    let mut file = match File::open(directory.join(RUN_PROGRESS_FILE)) {
        Ok(file) => file,
        Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(None),
        Err(error) => return Err(error),
    };
    let end = file_record_boundary(&mut file)?;
    let data_end = previous_boundary(&mut file, end, |byte| !byte.is_ascii_whitespace())?;
    if data_end == 0 {
        return Ok(None);
    }
    let start = previous_boundary(&mut file, data_end, |byte| byte == b'\n')?;
    file.seek(SeekFrom::Start(start))?;
    let mut row = Vec::new();
    file.take(data_end - start).read_to_end(&mut row)?;
    serde_json::from_slice(&row)
        .map(Some)
        .map_err(io::Error::other)
}

/// True when `directory` looks like a run directory.
pub fn is_run_directory(directory: &Path) -> bool {
    RunManifest::path_in(directory).is_file()
}

pub fn unix_millis() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|elapsed| elapsed.as_millis() as u64)
        .unwrap_or(0)
}

/// Check whether the run owner is still live on the current host.
#[cfg(unix)]
pub fn process_is_alive(pid: u32, _started_unix_ms: u64) -> bool {
    // Non-positive values address process groups (or all permitted processes)
    // rather than one process. Reject both zero and out-of-range manifest pids.
    let Ok(pid) = libc::pid_t::try_from(pid) else {
        return false;
    };
    if pid == 0 {
        return false;
    }
    // Signal 0 performs the permission and existence checks without
    // delivering anything. EPERM means the process exists but belongs to
    // someone else, which still counts as alive.
    let result = unsafe { libc::kill(pid, 0) };
    if result == 0 {
        return true;
    }
    io::Error::last_os_error().raw_os_error() == Some(libc::EPERM)
}

/// Check whether the recorded pid still identifies a live process on this host.
#[cfg(windows)]
pub fn process_is_alive(pid: u32, started_unix_ms: u64) -> bool {
    use windows_sys::Win32::Foundation::{
        CloseHandle, ERROR_ACCESS_DENIED, ERROR_INVALID_PARAMETER, FILETIME, GetLastError,
        STILL_ACTIVE,
    };
    use windows_sys::Win32::System::Threading::{
        GetExitCodeProcess, GetProcessTimes, OpenProcess, PROCESS_QUERY_LIMITED_INFORMATION,
    };
    if pid == 0 {
        return false;
    }
    // A query handle cannot change the target process. Always close it after
    // querying, even when the owner exits between OpenProcess and the query.
    unsafe {
        let handle = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
        if handle.is_null() {
            return match GetLastError() {
                ERROR_INVALID_PARAMETER => false,
                ERROR_ACCESS_DENIED => true,
                _ => true,
            };
        }
        let mut exit_code = 0;
        let mut alive =
            GetExitCodeProcess(handle, &mut exit_code) == 0 || exit_code == STILL_ACTIVE as u32;
        if alive {
            let mut creation: FILETIME = std::mem::zeroed();
            let mut exit: FILETIME = std::mem::zeroed();
            let mut kernel: FILETIME = std::mem::zeroed();
            let mut user: FILETIME = std::mem::zeroed();
            if GetProcessTimes(handle, &mut creation, &mut exit, &mut kernel, &mut user) != 0 {
                // FILETIME counts 100ns ticks since 1601; the manifest uses
                // Unix milliseconds. Allow one second for timestamp rounding.
                let ticks =
                    (u64::from(creation.dwHighDateTime) << 32) | u64::from(creation.dwLowDateTime);
                let created_ms = (ticks / 10_000).saturating_sub(11_644_473_600_000);
                alive = created_ms <= started_unix_ms.saturating_add(1_000);
            }
        }
        CloseHandle(handle);
        alive
    }
}

/// Conservatively keeps the run live on hosts without a liveness probe.
#[cfg(not(any(unix, windows)))]
pub fn process_is_alive(_pid: u32, _started_unix_ms: u64) -> bool {
    // Other platforms have no liveness probe; conservatively keep running.
    true
}

#[cfg(test)]
mod tests {
    use super::*;

    fn manifest() -> RunManifest {
        RunManifest::new(
            "run-1",
            "mw-preflop",
            Some("solvers.nlh/v1".into()),
            "abc123",
            vec!["solve".into(), "config.toml".into()],
        )
    }

    #[test]
    fn manifest_round_trips_through_the_run_directory() {
        let directory = tempfile::tempdir().unwrap();
        let original = manifest();
        original.write_atomic(directory.path()).unwrap();
        assert_eq!(RunManifest::read(directory.path()).unwrap(), original);
        assert!(is_run_directory(directory.path()));
    }

    #[test]
    fn relock_provenance_is_optional_and_round_trips() {
        let mut original = manifest();
        let old = serde_json::to_value(&original).unwrap();
        assert!(old.get("relockedFrom").is_none());
        assert_eq!(
            serde_json::from_value::<RunManifest>(old).unwrap(),
            original
        );
        original.relocked_from = Some("source".into());
        let json = serde_json::to_value(&original).unwrap();
        assert_eq!(json["relockedFrom"], "source");
        assert_eq!(
            serde_json::from_value::<RunManifest>(json).unwrap(),
            original
        );
    }

    #[test]
    fn manifest_rewrite_leaves_no_temporary_behind() {
        let directory = tempfile::tempdir().unwrap();
        let mut current = manifest();
        current.write_atomic(directory.path()).unwrap();
        current.finish(RunState::Completed, Some("target-reached".into()));
        current.write_atomic(directory.path()).unwrap();

        let entries: Vec<_> = std::fs::read_dir(directory.path())
            .unwrap()
            .map(|entry| entry.unwrap().file_name().to_string_lossy().into_owned())
            .collect();
        assert_eq!(entries, vec![RUN_MANIFEST_FILE.to_string()]);
        let reloaded = RunManifest::read(directory.path()).unwrap();
        assert_eq!(reloaded.state, RunState::Completed);
        assert_eq!(reloaded.completion.as_deref(), Some("target-reached"));
        assert!(reloaded.finished_unix_ms.is_some());
    }

    /// A manifest owned by this very process must read as running.
    #[test]
    fn a_manifest_owned_by_a_live_process_is_not_stale() {
        let current = manifest();
        assert_eq!(current.pid, std::process::id());
        assert!(!current.is_stale());
        assert_eq!(current.observed_state(), RunState::Running);
    }

    #[cfg(windows)]
    #[test]
    fn windows_liveness_current_process_is_alive() {
        assert!(process_is_alive(std::process::id(), unix_millis()));
    }

    #[cfg(windows)]
    #[test]
    fn windows_liveness_killed_child_is_dead_and_run_is_interrupted() {
        let mut child = std::process::Command::new("powershell.exe")
            .args(["-NoProfile", "-Command", "Start-Sleep -Seconds 60"])
            .spawn()
            .unwrap();
        let mut current = manifest();
        current.pid = child.id();
        assert!(process_is_alive(
            current.pid,
            current.started_unix_ms.unwrap()
        ));
        child.kill().unwrap();
        child.wait().unwrap();
        assert!(!process_is_alive(
            current.pid,
            current.started_unix_ms.unwrap()
        ));
        assert!(current.is_stale());
        assert_eq!(current.observed_state(), RunState::Interrupted);
    }

    #[cfg(windows)]
    #[test]
    fn windows_liveness_reused_pid_is_not_the_run_owner() {
        let mut current = manifest();
        current.started_unix_ms = Some(1);
        assert!(current.is_stale());
        assert_eq!(current.observed_state(), RunState::Interrupted);
    }

    #[test]
    fn run_lock_is_exclusive_and_a_stale_file_does_not_block() {
        let directory = tempfile::tempdir().unwrap();
        let current = manifest();
        current.write_atomic(directory.path()).unwrap();
        let lock = RunLock::acquire(directory.path()).unwrap();
        let error = RunLock::acquire(directory.path()).unwrap_err();
        assert!(matches!(error, RunLockError::Busy { pid, .. } if pid == current.pid));
        drop(lock);
        assert!(directory.path().join(RUN_LOCK_FILE).exists());
        RunLock::acquire(directory.path()).unwrap();
    }

    /// A `Running` manifest whose process is gone is what `Interrupted`
    /// means; nothing writes that state, a reader derives it.
    #[cfg(unix)]
    #[test]
    fn a_running_manifest_without_its_process_reads_as_interrupted() {
        let mut current = manifest();
        // pid 0 addresses the caller's process group rather than a process,
        // so it stands in for "no owning process was recorded".
        current.pid = 0;
        assert!(current.is_stale());
        assert_eq!(current.observed_state(), RunState::Interrupted);
    }

    #[cfg(unix)]
    #[test]
    fn out_of_range_pid_does_not_probe_a_process_group() {
        let mut current = manifest();
        current.pid = u32::MAX;
        assert_eq!(current.observed_state(), RunState::Interrupted);
    }

    /// Staleness only applies to a run that still claims to be running: a
    /// finished run's pid is expected to be gone.
    #[test]
    fn a_finished_manifest_is_never_stale() {
        let mut current = manifest();
        current.pid = 0;
        current.finish(RunState::Completed, None);
        assert!(!current.is_stale());
        assert_eq!(current.observed_state(), RunState::Completed);
    }

    #[test]
    fn failed_event_write_disables_later_appends() {
        let directory = tempfile::tempdir().unwrap();
        let path = RunEventLog::path_in(directory.path());
        let mut log = RunEventLog::create_or_append(directory.path()).unwrap();
        log.state(RunState::Running).unwrap();
        log.writer.file = File::open(&path).unwrap();
        assert!(log.state(RunState::Completed).is_err());
        log.writer.file = OpenOptions::new().append(true).open(&path).unwrap();
        assert!(log.state(RunState::Failed).is_err());
        let (events, _) = read_events(&path, 0).unwrap();
        assert_eq!(events.len(), 1);
        assert_eq!(
            events[0].payload,
            RunEventPayload::State {
                state: RunState::Running
            }
        );
    }

    #[test]
    fn events_resume_from_a_byte_offset_without_gaps() {
        let directory = tempfile::tempdir().unwrap();
        let path = RunEventLog::path_in(directory.path());
        let mut log = RunEventLog::create_or_append(directory.path()).unwrap();
        log.state(RunState::Running).unwrap();
        log.info(RunEventPayload::Checkpoint { sweeps: 100 })
            .unwrap();

        let (first, offset) = read_events(&path, 0).unwrap();
        assert_eq!(first.len(), 2);
        assert_eq!(first[0].seq, 0);
        assert_eq!(first[1].seq, 1);

        // Nothing new yet.
        let (none, same_offset) = read_events(&path, offset).unwrap();
        assert!(none.is_empty());
        assert_eq!(same_offset, offset);

        log.info(RunEventPayload::Stop {
            reason: "target-reached".into(),
        })
        .unwrap();
        let (tail, _) = read_events(&path, offset).unwrap();
        assert_eq!(tail.len(), 1);
        assert_eq!(tail[0].seq, 2);
        assert_eq!(
            tail[0].payload,
            RunEventPayload::Stop {
                reason: "target-reached".into()
            }
        );
    }

    #[test]
    fn a_reopened_log_continues_the_sequence() {
        let directory = tempfile::tempdir().unwrap();
        {
            let mut log = RunEventLog::create_or_append(directory.path()).unwrap();
            log.state(RunState::Running).unwrap();
        }
        OpenOptions::new()
            .append(true)
            .open(RunEventLog::path_in(directory.path()))
            .unwrap()
            .write_all(b"{\"seq\":1,\xff")
            .unwrap();
        let mut resumed = RunEventLog::create_or_append(directory.path()).unwrap();
        resumed.state(RunState::Completed).unwrap();

        let (events, _) = read_events(&RunEventLog::path_in(directory.path()), 0).unwrap();
        assert_eq!(events.len(), 2);
        assert_eq!(events[1].seq, 1);
    }

    /// A reader must not consume a line the writer has not finished, and
    /// must pick it up whole on the next read.
    #[test]
    fn a_partial_trailing_line_is_not_returned() {
        let directory = tempfile::tempdir().unwrap();
        let path = RunEventLog::path_in(directory.path());
        {
            let mut log = RunEventLog::create_or_append(directory.path()).unwrap();
            log.state(RunState::Running).unwrap();
        }
        let complete = std::fs::read_to_string(&path).unwrap();
        std::fs::write(&path, format!("{complete}{{\"seq\":1,\"unixM")).unwrap();

        let (events, offset) = read_events(&path, 0).unwrap();
        assert_eq!(events.len(), 1);
        assert_eq!(
            complete_record_boundary(&path).unwrap(),
            complete.len() as u64
        );
        assert_eq!(offset, complete.len() as u64);

        std::fs::write(
            &path,
            format!("{complete}{{\"seq\":1,\"unixMs\":0,\"level\":\"info\",\"kind\":\"state\",\"state\":\"completed\"}}\n"),
        )
        .unwrap();
        let (tail, _) = read_events(&path, offset).unwrap();
        assert_eq!(tail.len(), 1);
        assert_eq!(tail[0].seq, 1);
    }

    #[test]
    fn an_event_appended_at_the_snapshot_eof_remains_unread() {
        let directory = tempfile::tempdir().unwrap();
        let path = RunEventLog::path_in(directory.path());
        let mut log = RunEventLog::create_or_append(directory.path()).unwrap();
        log.state(RunState::Running).unwrap();
        let reader = File::open(&path).unwrap();
        let eof = reader.metadata().unwrap().len();
        log.state(RunState::Completed).unwrap();

        let (events, next, _) =
            read_jsonl_snapshot::<RunEvent>(reader, eof, eof, usize::MAX).unwrap();
        assert!(events.is_empty());
        assert_eq!(next, eof);
        let (events, _) = read_events(&path, next).unwrap();
        assert_eq!(events[0].seq, 1);

        // An out-of-range cursor is clamped to this same snapshot, not the
        // newer end of the file that the next poll still needs to read.
        let (events, next, _) =
            read_jsonl_snapshot::<RunEvent>(File::open(&path).unwrap(), eof, u64::MAX, usize::MAX)
                .unwrap();
        assert!(events.is_empty());
        assert_eq!(next, eof);
        assert_eq!(read_events(&path, next).unwrap().0[0].seq, 1);
    }

    #[test]
    fn progress_tail_uses_the_last_complete_row_across_scan_blocks() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join(RUN_PROGRESS_FILE);
        let row = serde_json::json!({"iteration": 2, "extra": "x".repeat(20_000)});
        let mut file = File::create(&path).unwrap();
        writeln!(file, "corrupt interior row\n{row}\n ").unwrap();
        write!(file, "{{\"partial\":\"{}", "y".repeat(20_000)).unwrap();

        assert_eq!(last_progress_row(directory.path()).unwrap(), Some(row));
        writeln!(file).unwrap();
        assert!(last_progress_row(directory.path()).is_err());
    }

    #[test]
    fn malformed_complete_events_are_not_ignored_or_truncated() {
        let directory = tempfile::tempdir().unwrap();
        let path = RunEventLog::path_in(directory.path());
        let bytes = b"not json\n{\"partial\":";
        std::fs::write(&path, bytes).unwrap();
        assert!(read_events(&path, 0).is_err());
        assert!(RunEventLog::create_or_append(directory.path()).is_err());
        assert_eq!(std::fs::read(path).unwrap(), bytes);
    }
}
