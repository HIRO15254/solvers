//! Request handling, independent of the HTTP layer.
//!
//! Every handler takes a parsed request and returns a value or an
//! [`ErrorResponse`], so the routing in `http.rs` stays a translation of
//! paths and status codes, and these can be tested without a socket.

use std::fs::File;
use std::path::Path;
use std::process::{Command, Output};

use protocol::{
    ArtifactEntry, ArtifactListResponse, CreateRunRequest, CreateRunResponse, ErrorCode,
    ErrorResponse, EventPage, InspectView, LineRequest, PROTOCOL_VERSION, ProgressPage,
    RelockRequest, RunListResponse, RunSummary, ServerInfo, SolutionView, TreeRequest,
    ValidateRequest, ValidateResponse,
};
use runfiles::{RunDisplay, RunEventLog, RunManifest, RunState, read_events, read_progress};

use crate::jobs::{CancelOutcome, JobCommand, JobRunner};
use crate::runs::RunsRoot;

pub type ApiResult<T> = std::result::Result<T, ErrorResponse>;

/// What a solution view request asks of `solvers export` beyond the view.
pub struct SolutionQuery {
    pub csv: bool,
    /// Node selectors, in request order.
    pub nodes: Vec<String>,
    /// P1: re-solve the river nodes a `no-rivers` artifact does not store.
    pub resolve_rivers: bool,
    /// P1: follow each selected node with the rest of its street's action nodes.
    pub rest_of_street: bool,
}

pub struct Api {
    pub runs: RunsRoot,
    pub jobs: JobRunner,
    /// The `solvers` binary. The daemon shells out for config work too, so
    /// there is exactly one implementation of the config contract (R4) and
    /// no solver config semantics are duplicated here.
    pub solver: std::path::PathBuf,
}

fn internal(error: impl std::fmt::Display) -> ErrorResponse {
    ErrorResponse::new(ErrorCode::Internal, error.to_string())
}

/// Reject client-selected host files before invoking any CLI parser.
fn reject_external_paths(config: &str) -> ApiResult<()> {
    let Ok(document) = config.parse::<toml::Value>() else {
        // The CLI reports malformed TOML; it cannot resolve a path from it.
        return Ok(());
    };
    if document
        .get("tree")
        .and_then(|tree| tree.get("source"))
        .is_some()
    {
        return Err(ErrorResponse::new(
            ErrorCode::ConfigNotSelfContained,
            "tree.source refers to a file on the daemon host; submit the effective config \
             (solvers validate --write-effective)",
        ));
    }
    if document
        .get("profile")
        .and_then(|profile| profile.get("freeze_upstream"))
        .is_some()
    {
        return Err(ErrorResponse::new(
            ErrorCode::ConfigNotSelfContained,
            "profile.freeze_upstream refers to a file on the daemon host",
        ));
    }
    Ok(())
}

fn display_metadata(config: &toml::Value, summary: &serde_json::Value) -> RunDisplay {
    let get = |keys: &[&str]| keys.iter().try_fold(config, |value, &key| value.get(key));
    let text = |keys: &[&str]| get(keys).and_then(toml::Value::as_str).map(str::to_owned);
    let numeric = |value: &toml::Value| {
        value
            .as_float()
            .or_else(|| value.as_integer().map(|n| n as f64))
    };
    let prize_pool = get(&["economics", "payouts"])
        .and_then(toml::Value::as_array)
        .map(|payouts| serde_json::json!(payouts.iter().filter_map(numeric).sum::<f64>()));
    let rake = get(&["economics", "rake", "rate"])
        .and_then(numeric)
        .map(|rate| serde_json::json!(rate));
    let stack = get(&["table", "stack"]).and_then(|value| serde_json::to_value(value).ok());
    RunDisplay {
        name: text(&["meta", "name"]),
        line: text(&["spot", "line"]),
        board: text(&["spot", "board"]),
        bb_chips: get(&["table", "bb_chips"])
            .and_then(toml::Value::as_integer)
            .and_then(|n| u64::try_from(n).ok()),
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
        stack,
        rake,
        economics: text(&["economics", "kind"]),
        prize_pool,
        general_sum: ["incentive", "frequency"].iter().any(|&key| {
            get(&["profile", key])
                .and_then(toml::Value::as_array)
                .is_some_and(|items| !items.is_empty())
        }),
    }
}

fn solution_output(output: Output) -> ApiResult<Vec<u8>> {
    if output.status.success() {
        Ok(output.stdout)
    } else {
        Err(ErrorResponse::new(
            if output.status.code() == Some(2) {
                ErrorCode::InvalidRequest
            } else {
                ErrorCode::Internal
            },
            String::from_utf8_lossy(&output.stderr).trim().to_string(),
        ))
    }
}

impl Api {
    pub fn info(&self) -> ServerInfo {
        ServerInfo {
            protocol_version: PROTOCOL_VERSION,
            cli_version: env!("CARGO_PKG_VERSION").to_string(),
            max_concurrent_runs: self.jobs.max_concurrent(),
        }
    }

    /// Normalizes a config by running `solvers validate` over a temporary
    /// copy of the submitted text.
    ///
    /// Reject external paths before the CLI can resolve them.
    pub fn validate(&self, request: &ValidateRequest) -> ApiResult<ValidateResponse> {
        let mut response = self.validate_config(request)?;
        if request.freeze_base_run_id.is_some() {
            let mut config: toml_edit::DocumentMut =
                response.effective_config_toml.parse().map_err(internal)?;
            if let Some(profile) = config
                .get_mut("profile")
                .and_then(toml_edit::Item::as_table_mut)
            {
                profile.remove("freeze_upstream");
            }
            response.effective_config_toml = config.to_string();
        }
        Ok(response)
    }

    fn validate_config(&self, request: &ValidateRequest) -> ApiResult<ValidateResponse> {
        reject_external_paths(&request.config_toml)?;
        let config_text = if let Some(run_id) = request.freeze_base_run_id.as_deref() {
            let (_, solution) = self.freeze_source(run_id)?;
            let mut config: toml::Value =
                request
                    .config_toml
                    .parse()
                    .map_err(|error: toml::de::Error| {
                        ErrorResponse::new(ErrorCode::InvalidConfig, error.to_string())
                    })?;
            let table = config.as_table_mut().ok_or_else(|| {
                ErrorResponse::new(ErrorCode::InvalidConfig, "config must be a table")
            })?;
            let profile = table
                .entry("profile")
                .or_insert_with(|| toml::Value::Table(Default::default()));
            let profile = profile.as_table_mut().ok_or_else(|| {
                ErrorResponse::new(ErrorCode::InvalidConfig, "profile must be a table")
            })?;
            let mut freeze = toml::map::Map::new();
            let path = solution.to_str().ok_or_else(|| {
                ErrorResponse::new(
                    ErrorCode::InvalidRequest,
                    "source solution path is not valid UTF-8",
                )
            })?;
            freeze.insert(
                "solution".to_string(),
                toml::Value::String(path.to_string()),
            );
            profile.insert("freeze_upstream".to_string(), toml::Value::Table(freeze));
            toml::to_string(&config).map_err(internal)?
        } else {
            request.config_toml.clone()
        };
        self.validate_trusted_config(&config_text, request.resources)
    }

    /// The input has either passed external-path checks or come from the
    /// daemon's own CLI. Relock can contain its managed freeze path.
    fn validate_trusted_config(
        &self,
        config_text: &str,
        resources: bool,
    ) -> ApiResult<ValidateResponse> {
        let scratch = tempfile::tempdir().map_err(internal)?;
        let config = scratch.path().join("submitted.toml");
        std::fs::write(&config, config_text).map_err(internal)?;
        let effective = scratch.path().join("effective.toml");

        let mut command = Command::new(&self.solver);
        command
            .arg("validate")
            .arg(&config)
            .arg("--format")
            .arg("json")
            .arg("--write-effective")
            .arg(&effective);
        if resources {
            command.arg("--resources");
        }
        let output = command.output().map_err(internal)?;
        if !output.status.success() {
            return Err(ErrorResponse::new(
                ErrorCode::InvalidConfig,
                String::from_utf8_lossy(&output.stderr).trim().to_string(),
            ));
        }
        let summary = serde_json::from_slice(&output.stdout).map_err(internal)?;
        let effective_config_toml = std::fs::read_to_string(&effective).map_err(internal)?;
        Ok(ValidateResponse {
            effective_config_toml,
            summary,
        })
    }

    /// Delegates table-only line replay to the CLI and passes its JSON through.
    pub fn line(&self, request: &LineRequest) -> ApiResult<serde_json::Value> {
        reject_external_paths(&request.config_toml)?;
        let scratch = tempfile::tempdir().map_err(internal)?;
        let config = scratch.path().join("submitted.toml");
        std::fs::write(&config, &request.config_toml).map_err(internal)?;
        let mut command = Command::new(&self.solver);
        command.arg("line").arg(&config).arg("--format").arg("json");
        if let Some(moves) = &request.moves {
            command.arg("--moves").arg(moves.join(","));
        }
        let output = command.output().map_err(internal)?;
        if !output.status.success() {
            return Err(ErrorResponse::new(
                ErrorCode::InvalidConfig,
                String::from_utf8_lossy(&output.stderr).trim().to_string(),
            ));
        }
        serde_json::from_slice(&output.stdout).map_err(internal)
    }

    /// Builds a config's tree through the CLI and passes its JSON rows through.
    pub fn tree(&self, request: &TreeRequest) -> ApiResult<serde_json::Value> {
        reject_external_paths(&request.config_toml)?;
        let scratch = tempfile::tempdir().map_err(internal)?;
        let config = scratch.path().join("submitted.toml");
        std::fs::write(&config, &request.config_toml).map_err(internal)?;
        let mut command = Command::new(&self.solver);
        command.arg("tree").arg(&config).arg("--format").arg("json");
        for node in &request.nodes {
            command.arg("--node").arg(node);
        }
        if request.rest_of_street {
            command.arg("--rest-of-street");
        }
        let output = command.output().map_err(internal)?;
        if !output.status.success() {
            return Err(ErrorResponse::new(
                ErrorCode::InvalidConfig,
                String::from_utf8_lossy(&output.stderr).trim().to_string(),
            ));
        }
        serde_json::from_slice(&output.stdout).map_err(internal)
    }

    pub fn list_runs(&self) -> ApiResult<RunListResponse> {
        let runs = self.runs.list().map_err(internal)?;
        Ok(RunListResponse { runs })
    }

    pub fn run(&self, run_id: &str) -> ApiResult<RunSummary> {
        if !self.runs.exists(run_id) {
            return Err(ErrorResponse::new(
                ErrorCode::NotFound,
                format!("no run {run_id:?}"),
            ));
        }
        self.runs.summary(run_id).map_err(internal)
    }

    /// Creates a run directory, writes the config into it, and submits the
    /// job.
    ///
    /// The config is normalized first; external paths are rejected before
    /// the CLI is started.
    pub fn create_run(&self, request: &CreateRunRequest) -> ApiResult<CreateRunResponse> {
        if let Some(run_id) = request.run_id.as_deref() {
            crate::runs::validate_run_id(run_id).map_err(|error| {
                ErrorResponse::new(ErrorCode::InvalidRequest, error.to_string())
            })?;
        }
        let effective = self.validate_config(&ValidateRequest {
            config_toml: request.config_toml.clone(),
            resources: true,
            freeze_base_run_id: request.freeze_base_run_id.clone(),
        })?;

        self.submit_config(
            effective,
            request.run_id.as_deref(),
            request.freeze_base_run_id.as_deref(),
        )
    }

    fn freeze_source(&self, run_id: &str) -> ApiResult<(std::path::PathBuf, std::path::PathBuf)> {
        let directory = self
            .runs
            .directory(run_id)
            .map_err(|error| ErrorResponse::new(ErrorCode::InvalidRequest, error.to_string()))?;
        let root = self.runs.path().canonicalize().map_err(internal)?;
        let source = match directory.canonicalize() {
            Ok(path) => path,
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
                return Err(ErrorResponse::new(
                    ErrorCode::NotFound,
                    format!("no run {run_id:?}"),
                ));
            }
            Err(error) => return Err(internal(error)),
        };
        if !source.starts_with(&root) {
            return Err(ErrorResponse::new(
                ErrorCode::InvalidRequest,
                "source is outside the runs root",
            ));
        }
        let summary = self.run(run_id)?;
        let solution_path = source.join(runfiles::RUN_HU_SOLUTION_FILE);
        if !matches!(
            summary.state,
            RunState::Completed | RunState::Canceled | RunState::Interrupted
        ) || summary.game_kind != "hu-postflop"
            || !solution_path.is_file()
        {
            return Err(ErrorResponse::new(
                ErrorCode::Conflict,
                "source must be a stopped P1 run with a solution",
            ));
        }
        let solution = solution_path.canonicalize().map_err(internal)?;
        if !solution.starts_with(&source) {
            return Err(ErrorResponse::new(
                ErrorCode::InvalidRequest,
                "source solution is outside the run directory",
            ));
        }
        Ok((source, solution))
    }

    /// Merge through the CLI using a daemon-managed source.
    pub fn relock(&self, run_id: &str, request: &RelockRequest) -> ApiResult<CreateRunResponse> {
        let (source, _) = self.freeze_source(run_id)?;
        reject_external_paths(&request.profile_toml)?;
        let scratch = tempfile::tempdir().map_err(internal)?;
        let fragment = scratch.path().join("profile.toml");
        std::fs::write(&fragment, &request.profile_toml).map_err(internal)?;
        let mut command = Command::new(&self.solver);
        command
            .arg("relock")
            .arg(&source)
            .arg("--add")
            .arg(&fragment)
            .arg("--print-config");
        if request.replace {
            command.arg("--replace");
        }
        if request.clear_profile {
            command.arg("--clear-profile");
        }
        if request.freeze_upstream {
            command.arg("--freeze-upstream");
        }
        let output = command.output().map_err(internal)?;
        if !output.status.success() {
            return Err(ErrorResponse::new(
                ErrorCode::InvalidConfig,
                String::from_utf8_lossy(&output.stderr).trim().to_string(),
            ));
        }
        let config = String::from_utf8(output.stdout).map_err(internal)?;
        let effective = self.validate_trusted_config(&config, true)?;
        self.submit_config(effective, None, Some(run_id))
    }

    fn submit_config(
        &self,
        effective: ValidateResponse,
        requested_id: Option<&str>,
        relocked_from: Option<&str>,
    ) -> ApiResult<CreateRunResponse> {
        let ValidateResponse {
            effective_config_toml: config,
            summary,
        } = effective;
        let document: toml::Value = config.parse().map_err(internal)?;
        let game = summary["gameKind"]
            .as_str()
            .ok_or_else(|| internal("validated configuration has no gameKind"))?;
        let schema = summary["schema"]
            .as_str()
            .ok_or_else(|| internal("validated configuration has no schema"))?;
        // The CLI hashes the exact executable config. A written effective
        // config may still request automatic storage (resolved at adoption).
        let config_hash = summary["configHash"]
            .as_str()
            .ok_or_else(|| internal("validated configuration has no configHash"))?;
        let display = display_metadata(&document, &summary);
        let directory = self
            .runs
            .allocate(requested_id, runfiles::unix_millis())
            .map_err(|error| {
                if error.downcast_ref::<std::io::Error>().is_some() {
                    internal(error)
                } else {
                    ErrorResponse::new(ErrorCode::Conflict, error.to_string())
                }
            })?;
        if let Err(error) = std::fs::write(directory.join(runfiles::RUN_CONFIG_FILE), config) {
            let _ = std::fs::remove_dir_all(&directory);
            return Err(internal(error));
        }

        let run_id = directory
            .file_name()
            .map(|name| name.to_string_lossy().into_owned())
            .unwrap_or_default();
        // A queued run has no process yet, so nothing has written its
        // manifest. Write it here so the run is visible -- and correctly
        // reported as queued -- from the moment it is accepted.
        let mut manifest = RunManifest::new(
            run_id.clone(),
            game,
            Some(schema.to_owned()),
            config_hash,
            vec!["solve".to_string(), run_id.clone()],
        );
        manifest.display = Some(display);
        manifest.state = RunState::Queued;
        manifest.pid = 0;
        manifest.relocked_from = relocked_from.map(str::to_owned);
        manifest.started_unix_ms = None;
        if let Err(error) = manifest.write_atomic(&directory) {
            let _ = std::fs::remove_dir_all(&directory);
            return Err(internal(error));
        }

        let started = self
            .jobs
            .submit(&run_id, &directory, JobCommand::Solve)
            .map_err(internal)?;
        let state = if started {
            RunState::Running
        } else {
            self.run(&run_id)?.state
        };
        Ok(CreateRunResponse { run_id, state })
    }

    /// A page of a run's event log, starting at `from` bytes.
    pub fn events(&self, run_id: &str, from: u64) -> ApiResult<EventPage> {
        let directory = self.run_directory(run_id)?;
        // Observe terminal state before reading the log: the writer appends
        // final events before publishing the terminal manifest.
        let manifest = RunManifest::read(&directory).map_err(internal)?;
        let terminal = manifest.observed_state().is_terminal();
        let path = RunEventLog::path_in(&directory);
        let (events, next_offset) = match read_events(&path, from) {
            Ok(page) => page,
            // A run accepted a moment ago may not have written its first
            // event yet; the only valid offset in a missing log is zero.
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => (Vec::new(), 0),
            Err(error) => return Err(internal(error)),
        };
        Ok(EventPage {
            events,
            next_offset,
            terminal,
        })
    }

    pub fn progress(&self, run_id: &str, from: u64) -> ApiResult<ProgressPage> {
        let directory = self.run_directory(run_id)?;
        // The CLI publishes terminal state after all progress rows.
        let stopped = RunManifest::read(&directory)
            .map_err(internal)?
            .observed_state()
            .is_terminal();
        let (rows, next_offset, end_of_snapshot) =
            read_progress(&directory, from).map_err(internal)?;
        Ok(ProgressPage {
            rows,
            next_offset,
            terminal: stopped && end_of_snapshot,
        })
    }

    pub fn cancel(&self, run_id: &str) -> ApiResult<RunSummary> {
        let summary = self.run(run_id)?;
        if summary.state.is_terminal() {
            return Err(ErrorResponse::new(
                ErrorCode::Conflict,
                format!(
                    "run {run_id:?} already stopped ({})",
                    summary.state.as_str()
                ),
            ));
        }
        let outcome = self
            .jobs
            .cancel(run_id)
            .map_err(|error| internal(format!("{error:#}")))?;
        match outcome {
            CancelOutcome::Signalled | CancelOutcome::Dequeued => self.run(run_id),
            CancelOutcome::NotRunning => Err(ErrorResponse::new(
                ErrorCode::Conflict,
                format!("run {run_id:?} is not being run by this daemon"),
            )),
        }
    }

    pub fn resume(&self, run_id: &str) -> ApiResult<CreateRunResponse> {
        let summary = self.run(run_id)?;
        if !summary.resumable {
            return Err(ErrorResponse::new(
                ErrorCode::Conflict,
                format!(
                    "run {run_id:?} is {} with no checkpoint to resume from",
                    summary.state.as_str()
                ),
            ));
        }
        let directory = self.runs.directory(run_id).map_err(internal)?;
        let started = self
            .jobs
            .submit(run_id, &directory, JobCommand::Resume)
            .map_err(|error| ErrorResponse::new(ErrorCode::Conflict, error.to_string()))?;
        Ok(CreateRunResponse {
            run_id: run_id.to_string(),
            state: if started {
                RunState::Running
            } else {
                self.run(run_id)?.state
            },
        })
    }

    /// The files a run has produced, of those the contract defines.
    ///
    /// The list is an allow-list rather than a directory listing: a run
    /// directory holds whatever the solver wrote there, and a client that
    /// could name any path would turn the daemon into a file server.
    pub fn artifacts(&self, run_id: &str) -> ApiResult<ArtifactListResponse> {
        let directory = self.run_directory(run_id)?;
        let mut artifacts = Vec::new();
        for name in ARTIFACTS {
            if let Ok(metadata) = std::fs::metadata(directory.join(name))
                && metadata.is_file()
            {
                artifacts.push(ArtifactEntry {
                    name: (*name).to_string(),
                    bytes: metadata.len(),
                });
            }
        }
        Ok(ArtifactListResponse { artifacts })
    }

    /// Open an artifact once; the HTTP response streams this handle.
    pub fn artifact(&self, run_id: &str, name: &str) -> ApiResult<(File, u64, &'static str)> {
        let directory = self.run_directory(run_id)?;
        if !ARTIFACTS.contains(&name) {
            return Err(ErrorResponse::new(
                ErrorCode::NotFound,
                format!("{name:?} is not a run artifact"),
            ));
        }
        let path = directory.join(name);
        let file = File::open(&path).map_err(|error| {
            if error.kind() == std::io::ErrorKind::NotFound {
                ErrorResponse::new(
                    ErrorCode::Unavailable,
                    format!("run {run_id:?} has not produced {name:?}"),
                )
            } else {
                internal(error)
            }
        })?;
        let metadata = file.metadata().map_err(internal)?;
        if !metadata.is_file() {
            return Err(ErrorResponse::new(
                ErrorCode::Unavailable,
                format!("run {run_id:?} has not produced {name:?}"),
            ));
        }
        Ok((file, metadata.len(), content_type(name)))
    }

    /// Renders a view of a finished run's solution artifact.
    ///
    /// Shelling out to `solvers export` keeps one implementation of what a
    /// view means, so the daemon and the CLI cannot drift into showing
    /// different numbers for the same solve (R4, R5). `resolve_rivers`
    /// re-solves the river nodes a `no-rivers` P1 artifact does not store,
    /// with the CLI's default budget, in that one export process.
    pub fn solution_view(
        &self,
        run_id: &str,
        view: SolutionView,
        query: &SolutionQuery,
    ) -> ApiResult<(Vec<u8>, &'static str)> {
        let directory = self.run_directory(run_id)?;
        let postflop = directory.join(runfiles::RUN_HU_SOLUTION_FILE);
        let multiway = directory.join(runfiles::RUN_SOLUTION_FILE);
        let (solution, is_postflop) = if postflop.is_file() {
            (postflop, true)
        } else if multiway.is_file() {
            (multiway, false)
        } else {
            return Err(ErrorResponse::new(
                ErrorCode::Unavailable,
                format!(
                    "run {run_id:?} has no {} or {}",
                    runfiles::RUN_HU_SOLUTION_FILE,
                    runfiles::RUN_SOLUTION_FILE
                ),
            ));
        };
        let postflop_only =
            query.resolve_rivers || query.rest_of_street || view == SolutionView::Decision;
        if !is_postflop && postflop_only {
            return Err(ErrorResponse::new(
                ErrorCode::InvalidRequest,
                "restOfStreet, river re-solves and the decision view are \
                 supported only for postflop solution.sol artifacts",
            ));
        }
        let mut command = Command::new(&self.solver);
        command
            .arg("export")
            .arg(&solution)
            .arg(view.as_str())
            .arg("--format")
            .arg(if query.csv { "csv" } else { "json" });
        for node in &query.nodes {
            command.arg("--node").arg(node);
        }
        if query.rest_of_street {
            command.arg("--rest-of-street");
        }
        if query.resolve_rivers {
            command.arg("--resolve-rivers");
        }
        Ok((
            solution_output(command.output().map_err(internal)?)?,
            if query.csv {
                "text/csv"
            } else {
                "application/json"
            },
        ))
    }

    /// A single Preflop node or summary through the CLI's artifact reader.
    /// Passing the .mwsol (not the run directory) reads stored EV only.
    pub fn inspect_preflop(
        &self,
        run_id: &str,
        view: InspectView,
        node: Option<&str>,
        actor: Option<&str>,
    ) -> ApiResult<Vec<u8>> {
        let directory = self.run_directory(run_id)?;
        let solution = directory.join(runfiles::RUN_SOLUTION_FILE);
        if !solution.is_file() {
            let (code, reason) = if directory.join(runfiles::RUN_HU_SOLUTION_FILE).is_file() {
                (
                    ErrorCode::InvalidRequest,
                    "inspect views require a Preflop run",
                )
            } else {
                (
                    ErrorCode::Unavailable,
                    "run has no Preflop solution artifact",
                )
            };
            return Err(ErrorResponse::new(code, reason));
        }
        if node.is_some() && view == InspectView::Summary {
            return Err(ErrorResponse::new(
                ErrorCode::InvalidRequest,
                "summary does not take a node",
            ));
        }
        if actor.is_some() && !matches!(view, InspectView::Node | InspectView::Strategy) {
            return Err(ErrorResponse::new(
                ErrorCode::InvalidRequest,
                "actor requires the node or strategy view",
            ));
        }
        let mut command = Command::new(&self.solver);
        command
            .arg("inspect")
            .arg(solution)
            .arg("--view")
            .arg(view.as_str());
        if let Some(node) = node {
            command.arg("--node").arg(node);
        }
        if let Some(actor) = actor {
            command.arg("--actor").arg(actor);
        }
        solution_output(command.output().map_err(internal)?)
    }

    fn run_directory(&self, run_id: &str) -> ApiResult<std::path::PathBuf> {
        let directory = self
            .runs
            .directory(run_id)
            .map_err(|error| ErrorResponse::new(ErrorCode::NotFound, error.to_string()))?;
        if !runfiles::is_run_directory(&directory) {
            return Err(ErrorResponse::new(
                ErrorCode::NotFound,
                format!("no run {run_id:?}"),
            ));
        }
        Ok(directory)
    }

    /// Restores live children before rebuilding the persisted FIFO queue.
    pub fn recover(&self) -> anyhow::Result<Recovered> {
        let mut recovered = Recovered::default();
        let mut queued = Vec::new();
        for directory in self.runs.directories()? {
            let manifest = match RunManifest::read(&directory) {
                Ok(manifest) => manifest,
                Err(error) => {
                    eprintln!(
                        "warning: skipping recovery of {}: {error}",
                        directory.display()
                    );
                    continue;
                }
            };
            if let Err(error) = crate::runs::check_manifest_id(&directory, &manifest.run_id) {
                eprintln!("warning: skipping recovery: {error}");
                continue;
            }
            match manifest.observed_state() {
                RunState::Queued => queued.push((directory, manifest)),
                RunState::Running => self.jobs.restore(&directory, &manifest),
                RunState::Interrupted => recovered.interrupted.push(manifest.run_id),
                _ => {}
            }
        }
        queued.sort_by(|a, b| {
            a.1.queue_sequence
                .unwrap_or(a.1.created_unix_ms)
                .cmp(&b.1.queue_sequence.unwrap_or(b.1.created_unix_ms))
                .then_with(|| a.1.run_id.cmp(&b.1.run_id))
        });
        for (directory, manifest) in queued {
            self.jobs.restore(&directory, &manifest);
            recovered.requeued.push(manifest.run_id);
        }
        self.pump();
        Ok(recovered)
    }

    /// Restarts anything the finished jobs made room for.
    pub fn pump(&self) {
        self.jobs.pump();
    }
}

/// What a restart found waiting for it.
#[derive(Debug, Default)]
pub struct Recovered {
    /// Runs resubmitted because they never started.
    pub requeued: Vec<String>,
    /// Runs whose previous process died mid-solve. Reported, not restarted.
    pub interrupted: Vec<String>,
}

/// The files a client may download, in the order a listing reports them.
///
/// Every name comes from the run-directory contract; nothing else in the
/// directory is reachable.
const ARTIFACTS: &[&str] = &[
    runfiles::RUN_MANIFEST_FILE,
    runfiles::RUN_CONFIG_FILE,
    runfiles::RUN_RESULT_FILE,
    runfiles::RUN_PROGRESS_FILE,
    runfiles::RUN_EVENTS_FILE,
    runfiles::RUN_SOLUTION_FILE,
    runfiles::RUN_PASS1_PROFILE_FILE,
    runfiles::RUN_HU_SOLUTION_FILE,
    runfiles::RUN_CHECKPOINT_FILE,
    runfiles::RUN_HU_CHECKPOINT_FILE,
    "stdout.log",
];

fn content_type(name: &str) -> &'static str {
    match name.rsplit('.').next() {
        Some("json") => "application/json",
        // JSON Lines is not JSON: served as plain text so a client streams
        // it line by line rather than trying to parse the whole file.
        Some("jsonl") | Some("log") => "text/plain",
        Some("toml") => "text/plain",
        _ => "application/octet-stream",
    }
}

/// Where the daemon looks for the CLI when it was not told.
pub fn default_solver_path() -> std::path::PathBuf {
    std::env::current_exe()
        .ok()
        .and_then(|exe| exe.parent().map(|dir| dir.join("solvers")))
        .filter(|candidate| candidate.is_file())
        .unwrap_or_else(|| Path::new("solvers").to_path_buf())
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Nothing outside the contract is downloadable, however it is spelled.
    #[test]
    fn only_contract_file_names_are_artifacts() {
        assert!(ARTIFACTS.contains(&"manifest.json"));
        assert!(ARTIFACTS.contains(&"solution.mwsol"));
        for outside in ["../../etc/passwd", ".cache", "run.toml.bak", "run.lock", ""] {
            assert!(!ARTIFACTS.contains(&outside), "{outside:?} is reachable");
        }
    }

    #[test]
    fn content_types_follow_the_file_kind() {
        assert_eq!(content_type("manifest.json"), "application/json");
        assert_eq!(content_type("events.jsonl"), "text/plain");
        assert_eq!(content_type("solution.mwsol"), "application/octet-stream");
    }
}
