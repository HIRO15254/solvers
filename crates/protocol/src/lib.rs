//! Wire types for the job daemon.
//!
//! The daemon does not solve anything: it creates run directories, spawns
//! `solvers solve --out` into them, and serves what those directories say
//! (`docs/app-architecture.md` R1, R2). So the wire types here are mostly a
//! projection of the run-directory contract in `runfiles`, reused rather than
//! restated -- a second definition of `RunState` would be a second thing to
//! keep in sync.
//!
//! What this crate adds is the shape of the *conversation*: which requests
//! exist, what a client must send, and how a client resumes an event stream
//! it was disconnected from.

pub use runfiles::RunSummary;
use runfiles::{RunEvent, RunState};
use serde::{Deserialize, Serialize};

/// Bumped when a change would break an existing client.
///
/// Adding an optional response field does not; removing one, renaming one,
/// or changing what an endpoint does with the same input, does.
pub const PROTOCOL_VERSION: u16 = 1;

/// `GET /v1` -- what this daemon is and what it can run.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ServerInfo {
    pub protocol_version: u16,
    /// The CLI version bundled with this daemon build.
    pub cli_version: String,
    /// How many runs may execute at once. Beyond this, runs queue.
    pub max_concurrent_runs: usize,
}

/// `POST /v1/validate` -- parse and normalize a config without running it.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ValidateRequest {
    /// The config, as text. There is no path: the daemon must not read a
    /// file the client named (R10).
    pub config_toml: String,
    /// Also build the public tree and report the arena it would need. Costs
    /// a tree walk, so it is opt-in.
    #[serde(default)]
    pub resources: bool,
    /// Daemon-managed stopped Postflop run whose solution freezes upstream play.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub freeze_base_run_id: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ValidateResponse {
    /// Normalized self-contained input for `POST /v1/runs`. If a freeze base
    /// was requested, resupply its ID; the host-local path is not returned.
    pub effective_config_toml: String,
    /// The `solvers validate --format json` summary, passed through.
    pub summary: serde_json::Value,
}

/// `POST /v1/line` -- replay a line prefix using only the table configuration.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct LineRequest {
    /// Submitted TOML text, never a client-selected filesystem path.
    pub config_toml: String,
    /// Explicit prefix; absent uses the config's strict `spot.line` replay.
    /// An empty list explicitly starts at the initial table state.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub moves: Option<Vec<String>>,
}

/// `POST /v1/tree` -- inspect a Postflop config's public tree without solving.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct TreeRequest {
    /// Submitted TOML text, never a client-selected filesystem path.
    pub config_toml: String,
    /// Node selectors in request order; absent or empty selects the root.
    #[serde(default)]
    pub nodes: Vec<String>,
    /// Follow each selected node with the action nodes after it on its street.
    #[serde(default)]
    pub rest_of_street: bool,
}

/// `POST /v1/runs` -- create a run and start it (or queue it).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct CreateRunRequest {
    /// Self-contained config text. Use `freezeBaseRunId` instead of a
    /// client-selected filesystem path (R10).
    pub config_toml: String,
    /// Optional name for the run directory. The daemon assigns one when
    /// absent, and rejects a name that is not a single path component.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub run_id: Option<String>,
    /// Daemon-managed stopped Postflop run whose solution freezes upstream play.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub freeze_base_run_id: Option<String>,
}

/// `POST /v1/runs/{id}/relock` -- derive a run from a Postflop solution.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct RelockRequest {
    pub profile_toml: String,
    #[serde(default)]
    pub replace: bool,
    #[serde(default)]
    pub freeze_upstream: bool,
    #[serde(default)]
    pub clear_profile: bool,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct CreateRunResponse {
    pub run_id: String,
    pub state: RunState,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct RunListResponse {
    pub runs: Vec<RunSummary>,
}

/// `GET /v1/runs/{id}/events?from=OFFSET` -- a page of the event log.
///
/// The offset is a byte position in `events.jsonl`, which is append-only, so
/// a client that keeps `next_offset` picks up exactly where it stopped even
/// after a disconnect of any length. `seq` continuity is the client's check
/// that nothing was skipped.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct EventPage {
    pub events: Vec<RunEvent>,
    pub next_offset: u64,
    /// The run has stopped: this page is the end of the stream.
    pub terminal: bool,
}

/// `GET /v1/runs/{id}/progress?from=OFFSET` -- complete progress rows.
/// Product-specific fields are unchanged. Use the cursor to fetch the next
/// page of at most 1024 rows; a terminal page means the stopped run's last row
/// has been read. Poll from `nextOffset` even if a nonterminal page is empty.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ProgressPage {
    pub rows: Vec<serde_json::Value>,
    pub next_offset: u64,
    pub terminal: bool,
}

/// One downloadable file in a run directory.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ArtifactEntry {
    pub name: String,
    pub bytes: u64,
}

/// `GET /v1/runs/{id}/artifacts` -- what the run has produced so far.
///
/// Only files the run-directory contract defines are listed. A run
/// directory is not a general file share, and a client that could name any
/// path would turn the daemon into one.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ArtifactListResponse {
    pub artifacts: Vec<ArtifactEntry>,
}

/// Views a solved artifact can be rendered as, matching `solvers export`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum SolutionView {
    Strategy,
    Actions,
    Range,
    Ev,
    Tree,
    Summary,
    Decision,
}

impl SolutionView {
    pub fn parse(value: &str) -> Option<Self> {
        Some(match value {
            "strategy" => Self::Strategy,
            "actions" => Self::Actions,
            "range" => Self::Range,
            "ev" => Self::Ev,
            "tree" => Self::Tree,
            "summary" => Self::Summary,
            "decision" => Self::Decision,
            _ => return None,
        })
    }

    pub fn as_str(self) -> &'static str {
        match self {
            Self::Strategy => "strategy",
            Self::Actions => "actions",
            Self::Range => "range",
            Self::Ev => "ev",
            Self::Tree => "tree",
            Self::Summary => "summary",
            Self::Decision => "decision",
        }
    }
}

/// `GET /v1/runs/{id}/inspect/{view}` -- read one stored Preflop artifact view.
/// `node` defaults to the root and is not applicable to `summary`; `actor`
/// is accepted by `node` and `strategy` only. Returns the CLI's inspect JSON.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum InspectView {
    Node,
    Summary,
    Strategy,
    Range,
    Ev,
}

impl InspectView {
    pub fn parse(value: &str) -> Option<Self> {
        Some(match value {
            "node" => Self::Node,
            "summary" => Self::Summary,
            "strategy" => Self::Strategy,
            "range" => Self::Range,
            "ev" => Self::Ev,
            _ => return None,
        })
    }

    pub fn as_str(self) -> &'static str {
        match self {
            Self::Node => "node",
            Self::Summary => "summary",
            Self::Strategy => "strategy",
            Self::Range => "range",
            Self::Ev => "ev",
        }
    }
}

/// Every failure the daemon reports, with a code a client can branch on.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ErrorResponse {
    pub code: ErrorCode,
    pub message: String,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum ErrorCode {
    /// The bearer token was missing or wrong.
    Unauthorized,
    /// No run by that id.
    NotFound,
    /// The config did not parse, normalize, or validate.
    InvalidConfig,
    /// A path component, query parameter, or view option is invalid.
    InvalidRequest,
    /// The config carries a path the daemon refuses to resolve (R10).
    ConfigNotSelfContained,
    /// The request was well-formed but not applicable -- cancelling a run
    /// that already stopped, resuming one with no checkpoint.
    Conflict,
    /// The run exists but has not produced what was asked for -- a
    /// solution view of a run that has not finished, say.
    Unavailable,
    /// The JSON request body exceeded the server limit.
    PayloadTooLarge,
    /// The daemon has reached its concurrent request limit.
    ServerBusy,
    /// The daemon failed at something that was not the client's fault.
    Internal,
}

impl ErrorResponse {
    pub fn new(code: ErrorCode, message: impl Into<String>) -> Self {
        Self {
            code,
            message: message.into(),
        }
    }

    /// The HTTP status this error is served with.
    pub fn http_status(&self) -> u16 {
        match self.code {
            ErrorCode::Unauthorized => 401,
            ErrorCode::NotFound => 404,
            ErrorCode::InvalidConfig
            | ErrorCode::InvalidRequest
            | ErrorCode::ConfigNotSelfContained => 400,
            ErrorCode::Conflict => 409,
            ErrorCode::Unavailable => 409,
            ErrorCode::PayloadTooLarge => 413,
            ErrorCode::ServerBusy => 503,
            ErrorCode::Internal => 500,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A client reads `state` and `runId`; renaming either breaks it. The
    /// wire names are camelCase and this test is what says so.
    #[test]
    fn a_run_summary_uses_stable_camel_case_names() {
        let summary = RunSummary {
            run_id: "run-1".into(),
            relocked_from: Some("source".into()),
            state: RunState::Running,
            recorded_state: None,
            game_kind: "mw-preflop".into(),
            config_schema: Some("solvers.nlh/v1".into()),
            config_hash: "aa".into(),
            created_unix_ms: 5,
            display: None,
            completion: None,
            failure: None,
            progress: Some(12),
            elapsed_secs: Some(1.5),
            last_progress: Some(serde_json::json!({"sweeps": 12, "elapsed_secs": 1.5})),
            events_offset: 256,
            resumable: false,
        };
        let json = serde_json::to_value(&summary).unwrap();
        assert_eq!(json["runId"], "run-1");
        assert_eq!(json["relockedFrom"], "source");
        assert_eq!(json["state"], "running");
        assert_eq!(json["eventsOffset"], 256);
        assert_eq!(json["createdUnixMs"], 5);
        assert_eq!(json["lastProgress"]["sweeps"], 12);
        // Absent rather than null, so a client can treat presence as meaning.
        assert!(json.get("completion").is_none());
        assert_eq!(serde_json::from_value::<RunSummary>(json).unwrap(), summary);
        let mut old_json = serde_json::to_value(&summary).unwrap();
        old_json.as_object_mut().unwrap().remove("lastProgress");
        assert!(
            serde_json::from_value::<RunSummary>(old_json)
                .unwrap()
                .last_progress
                .is_none()
        );
    }

    /// Adding an optional field must not break a client that never sends it.
    #[test]
    fn a_create_request_needs_only_a_config() {
        let request: CreateRunRequest =
            serde_json::from_str(r#"{"configToml":"schema = \"x\"\n"}"#).unwrap();
        assert!(request.run_id.is_none());
    }

    #[test]
    fn relock_request_defaults_to_whole_tree_and_append() {
        let request: RelockRequest = serde_json::from_str(r#"{"profileToml":""}"#).unwrap();
        assert!(!request.replace);
        assert!(!request.clear_profile);
        assert!(!request.freeze_upstream);
        let json = serde_json::to_value(request).unwrap();
        assert_eq!(json["profileToml"], "");
        assert_eq!(json["freezeUpstream"], false);
    }

    #[test]
    fn error_codes_map_to_the_statuses_clients_branch_on() {
        for (code, status) in [
            (ErrorCode::Unauthorized, 401),
            (ErrorCode::NotFound, 404),
            (ErrorCode::InvalidConfig, 400),
            (ErrorCode::InvalidRequest, 400),
            (ErrorCode::ConfigNotSelfContained, 400),
            (ErrorCode::Conflict, 409),
            (ErrorCode::Unavailable, 409),
            (ErrorCode::PayloadTooLarge, 413),
            (ErrorCode::ServerBusy, 503),
            (ErrorCode::Internal, 500),
        ] {
            assert_eq!(ErrorResponse::new(code, "x").http_status(), status);
        }
    }

    #[test]
    fn resource_limit_errors_have_stable_wire_codes() {
        for (code, wire) in [
            (ErrorCode::PayloadTooLarge, "payload-too-large"),
            (ErrorCode::ServerBusy, "server-busy"),
        ] {
            let error = ErrorResponse::new(code, "limit");
            let json = serde_json::to_value(&error).unwrap();
            assert_eq!(json["code"], wire);
            assert_eq!(
                serde_json::from_value::<ErrorResponse>(json).unwrap(),
                error
            );
        }
    }

    #[test]
    fn invalid_request_is_an_additive_version_one_error() {
        assert_eq!(PROTOCOL_VERSION, 1);
        let error = ErrorResponse::new(ErrorCode::InvalidRequest, "invalid node");
        let json = serde_json::to_value(&error).unwrap();
        assert_eq!(json["code"], "invalid-request");
        assert_eq!(
            serde_json::from_value::<ErrorResponse>(json).unwrap(),
            error
        );
    }

    #[test]
    fn external_profile_paths_have_a_stable_client_error() {
        let error = ErrorResponse::new(
            ErrorCode::ConfigNotSelfContained,
            "profile.freeze_upstream refers to a file on the daemon host",
        );
        let json = serde_json::to_value(&error).unwrap();
        assert_eq!(json["code"], "config-not-self-contained");
        assert_eq!(error.http_status(), 400);
        assert_eq!(
            serde_json::from_value::<ErrorResponse>(json).unwrap(),
            error
        );
    }

    /// The view names are the client's vocabulary and must match the CLI's.
    #[test]
    fn solution_views_round_trip_through_their_names() {
        for view in [
            SolutionView::Strategy,
            SolutionView::Actions,
            SolutionView::Range,
            SolutionView::Ev,
            SolutionView::Tree,
            SolutionView::Summary,
            SolutionView::Decision,
        ] {
            assert_eq!(SolutionView::parse(view.as_str()), Some(view));
        }
        assert_eq!(SolutionView::parse("nonsense"), None);
    }

    #[test]
    fn an_event_page_carries_the_offset_to_resume_from() {
        let page = EventPage {
            events: Vec::new(),
            next_offset: 1024,
            terminal: false,
        };
        let json = serde_json::to_value(&page).unwrap();
        assert_eq!(json["nextOffset"], 1024);
        assert_eq!(json["terminal"], false);
    }
}
