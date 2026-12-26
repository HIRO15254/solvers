//! End-to-end tests over real sockets.
//!
//! A native stub covers process orchestration cheaply. The solution-view
//! contract also uses the real CLI to solve and export a small P1 artifact.

use std::io::{Read, Write};
use std::net::TcpStream;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::OnceLock;

/// Build the std-only native `solvers` stand-in once for this test process.
/// A native helper keeps the process orchestration assertions portable and,
/// unlike a shell script, can be spawned and killed directly on Windows.
fn stub_solver() -> &'static Path {
    struct StubSolver {
        _directory: tempfile::TempDir,
        executable: PathBuf,
    }

    static STUB: OnceLock<StubSolver> = OnceLock::new();
    &STUB
        .get_or_init(|| {
            let directory = tempfile::tempdir().expect("stub build directory");
            let source = directory.path().join("solver_stub.rs");
            std::fs::write(&source, include_str!("support/solver_stub.rs"))
                .expect("write solver stub source");
            let executable = directory
                .path()
                .join(format!("solver-stub{}", std::env::consts::EXE_SUFFIX));
            let rustc = std::env::var_os("RUSTC").unwrap_or_else(|| "rustc".into());
            let status = Command::new(rustc)
                .arg("--edition=2024")
                .arg(&source)
                .arg("-o")
                .arg(&executable)
                .stdin(Stdio::null())
                .stdout(Stdio::null())
                .stderr(Stdio::inherit())
                .status()
                .expect("spawn rustc for solver stub");
            assert!(status.success(), "compile solver stub");
            StubSolver {
                _directory: directory,
                executable,
            }
        })
        .executable
}

/// The real CLI must be built in the same profile before these tests, or
/// supplied explicitly through `SOLVERS_TEST_SOLVER`.
fn real_solver() -> PathBuf {
    let executable = std::env::var_os("SOLVERS_TEST_SOLVER")
        .map(PathBuf::from)
        .unwrap_or_else(|| {
            Path::new(env!("CARGO_BIN_EXE_solversd"))
                .with_file_name(format!("solvers{}", std::env::consts::EXE_SUFFIX))
        });
    assert!(
        executable.is_file(),
        "real CLI missing at {}; build it with `cargo build -p cli` (add `--release` for release tests), or set SOLVERS_TEST_SOLVER to its path",
        executable.display()
    );
    executable
}

fn poll_until<T>(description: &str, mut poll: impl FnMut() -> Option<T>) -> T {
    let deadline = std::time::Instant::now() + std::time::Duration::from_secs(60);
    loop {
        if let Some(value) = poll() {
            return value;
        }
        assert!(
            std::time::Instant::now() < deadline,
            "timed out after 60 seconds waiting for {description}"
        );
        std::thread::sleep(std::time::Duration::from_millis(25));
    }
}

fn stub_invocations(directory: &Path) -> Vec<u32> {
    std::fs::read_to_string(directory.join("stub-invocations"))
        .unwrap_or_default()
        .lines()
        .map(|line| line.parse().expect("stub invocation pid"))
        .collect()
}

fn wait_for_running_manifest(directory: &Path) -> u32 {
    poll_until("stub to publish its running manifest", || {
        let bytes = std::fs::read(directory.join("manifest.json")).ok()?;
        let manifest: serde_json::Value = serde_json::from_slice(&bytes).ok()?;
        (manifest["state"] == "running").then(|| manifest["pid"].as_u64().unwrap() as u32)
    })
}

struct Daemon {
    child: Child,
    port: u16,
    /// Kept alive for the daemon's lifetime when this instance owns it. A
    /// restart test supplies its own directory instead, so the runs root
    /// and the stub survive the first daemon.
    #[allow(dead_code)]
    home: Option<tempfile::TempDir>,
    runs: PathBuf,
}

impl Drop for Daemon {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

impl Daemon {
    fn start(max_concurrent: usize) -> Self {
        let home = tempfile::tempdir().expect("temp home");
        let mut daemon = Self::start_in(home.path(), max_concurrent);
        daemon.home = Some(home);
        daemon
    }

    /// Starts a daemon over `home`. Restarting means calling this twice.
    fn start_in(home: &Path, max_concurrent: usize) -> Self {
        Self::start_with_solver(home, max_concurrent, stub_solver())
    }

    fn start_with_solver(home: &Path, max_concurrent: usize, solver: &Path) -> Self {
        let runs = home.join("runs");

        // Port 0 asks the OS for a free port, which the daemon prints.
        let mut child = Command::new(env!("CARGO_BIN_EXE_solversd"))
            .args(["--bind", "127.0.0.1:0", "--token", "test-token"])
            .arg("--runs")
            .arg(&runs)
            .arg("--solver")
            .arg(solver)
            .arg("--max-concurrent")
            .arg(max_concurrent.to_string())
            .stdout(Stdio::piped())
            .spawn()
            .expect("spawn solversd");

        let port = read_port(&mut child);

        Self {
            child,
            port,
            home: None,
            runs,
        }
    }

    fn request(
        &self,
        method: &str,
        path: &str,
        token: Option<&str>,
        body: Option<&str>,
    ) -> (u16, String) {
        let mut stream = TcpStream::connect(("127.0.0.1", self.port)).expect("connect");
        let body = body.unwrap_or("");
        let mut request = format!(
            "{method} {path} HTTP/1.1\r\nHost: localhost\r\nConnection: close, TE\r\n\
             TE: identity\r\nContent-Type: application/json\r\nContent-Length: {}\r\n",
            body.len()
        );
        if let Some(token) = token {
            request.push_str(&format!("Authorization: Bearer {token}\r\n"));
        }
        request.push_str("\r\n");
        request.push_str(body);
        stream.write_all(request.as_bytes()).expect("write request");

        let mut response = String::new();
        stream
            .read_to_string(&mut response)
            .expect("read the response");
        let status = response
            .split_whitespace()
            .nth(1)
            .and_then(|code| code.parse().ok())
            .unwrap_or(0);
        let body = response
            .split_once("\r\n\r\n")
            .map(|(_, body)| body.to_string())
            .unwrap_or_default();
        (status, body)
    }

    fn get(&self, path: &str) -> (u16, serde_json::Value) {
        let (status, body) = self.request("GET", path, Some("test-token"), None);
        (status, parse(&body))
    }

    fn post(&self, path: &str, body: &str) -> (u16, serde_json::Value) {
        let (status, body) = self.request("POST", path, Some("test-token"), Some(body));
        (status, parse(&body))
    }

    /// Polls until a run reaches a terminal state.
    fn await_terminal(&self, run_id: &str) -> serde_json::Value {
        poll_until(&format!("run {run_id} to finish"), || {
            let (_, run) = self.get(&format!("/v1/runs/{run_id}"));
            if run["state"] == "completed" || run["state"] == "failed" || run["state"] == "canceled"
            {
                Some(run)
            } else {
                None
            }
        })
    }
}

/// The daemon prints the port it bound, which is how a test finds an
/// OS-assigned one.
///
/// Read line by line rather than in one chunk: the daemon prints more after
/// the banner, and a fixed read could split a line in half.
fn read_port(child: &mut Child) -> u16 {
    let stdout = child.stdout.as_mut().expect("daemon stdout");
    let mut reader = std::io::BufReader::new(stdout);
    let mut line = String::new();
    for _ in 0..10 {
        line.clear();
        let read = std::io::BufRead::read_line(&mut reader, &mut line).expect("read a banner line");
        assert!(read > 0, "the daemon exited before announcing a port");
        if let Some(port) = line
            .split("(port ")
            .nth(1)
            .and_then(|rest| rest.split(')').next())
            .and_then(|port| port.parse().ok())
        {
            return port;
        }
    }
    panic!("no port in the daemon's first lines: {line:?}");
}

fn parse(body: &str) -> serde_json::Value {
    serde_json::from_str(body).unwrap_or_else(|error| panic!("not JSON: {body:?} ({error})"))
}

#[test]
fn oversized_json_body_is_rejected_before_upload() {
    let daemon = Daemon::start(1);
    let mut stream = TcpStream::connect(("127.0.0.1", daemon.port)).unwrap();
    stream
        .set_read_timeout(Some(std::time::Duration::from_secs(10)))
        .unwrap();
    write!(
        stream,
        "POST /v1/validate HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer test-token\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
        64 * 1024 * 1024 + 1
    )
    .unwrap();
    let mut reader = std::io::BufReader::new(stream);
    let mut status = String::new();
    std::io::BufRead::read_line(&mut reader, &mut status).unwrap();
    assert!(status.starts_with("HTTP/1.1 413"), "{status}");
    let mut length = None;
    loop {
        let mut line = String::new();
        std::io::BufRead::read_line(&mut reader, &mut line).unwrap();
        assert!(!line.is_empty(), "response ended before its headers");
        if line == "\r\n" {
            break;
        }
        if let Some((name, value)) = line.split_once(':')
            && name.eq_ignore_ascii_case("content-length")
        {
            length = Some(value.trim().parse::<usize>().unwrap());
        }
    }
    let mut body = vec![0; length.expect("response content-length")];
    reader.read_exact(&mut body).unwrap();
    assert_eq!(
        parse(std::str::from_utf8(&body).unwrap())["code"],
        "payload-too-large"
    );
}

#[test]
fn huge_declared_body_disconnect_does_not_stop_the_daemon() {
    let daemon = Daemon::start(1);
    let mut stream = TcpStream::connect(("127.0.0.1", daemon.port)).unwrap();
    stream
        .set_read_timeout(Some(std::time::Duration::from_secs(10)))
        .unwrap();
    stream
        .write_all(b"POST /v1/validate HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer test-token\r\nContent-Length: 1099511627776\r\nConnection: close\r\n\r\n")
        .unwrap();
    let mut reader = std::io::BufReader::new(stream);
    let mut status = String::new();
    std::io::BufRead::read_line(&mut reader, &mut status).unwrap();
    assert!(status.starts_with("HTTP/1.1 413"), "{status}");
    drop(reader);

    let response = poll_until(
        "the daemon to respond after the oversized disconnect",
        || {
            let mut stream = TcpStream::connect(("127.0.0.1", daemon.port)).ok()?;
            stream
                .set_read_timeout(Some(std::time::Duration::from_secs(2)))
                .ok()?;
            stream
            .write_all(b"GET /v1 HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer test-token\r\nConnection: close\r\n\r\n")
            .ok()?;
            let mut response = String::new();
            stream.read_to_string(&mut response).ok()?;
            response.starts_with("HTTP/1.1 200").then_some(response)
        },
    );
    let (_, body) = response.split_once("\r\n\r\n").unwrap();
    assert_eq!(parse(body)["protocolVersion"], 1);
}

#[test]
fn saturated_slow_requests_receive_server_busy() {
    let daemon = Daemon::start(1);
    // tiny_http buffers bodies up to 1 KiB before yielding the request, so a
    // larger declared body is needed for each handler to block reading it.
    // Only these uploads use the daemon: 64 of them fill the handler slots
    // until the 60-second read timeout, so exactly one is refused, whichever
    // reaches the request loop last.
    let slow: Vec<TcpStream> = (0..65)
        .map(|_| {
            let mut stream = TcpStream::connect(("127.0.0.1", daemon.port)).unwrap();
            stream
                .write_all(b"POST /v1/validate HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer test-token\r\nContent-Length: 4096\r\nConnection: close\r\n\r\n{")
                .unwrap();
            stream.set_nonblocking(true).unwrap();
            stream
        })
        .collect();
    let answered = |stream: &TcpStream| match stream.peek(&mut [0]) {
        Ok(_) => true,
        Err(error) if error.kind() == std::io::ErrorKind::WouldBlock => false,
        Err(error) => panic!("reading a slow request failed: {error}"),
    };
    let refused = poll_until("the daemon to refuse one slow request", || {
        slow.iter().position(answered)
    });
    for (index, stream) in slow.iter().enumerate() {
        assert!(
            index == refused || !answered(stream),
            "request {index} was answered while 64 handlers should be busy"
        );
    }
    let mut stream = &slow[refused];
    stream.set_nonblocking(false).unwrap();
    stream
        .set_read_timeout(Some(std::time::Duration::from_secs(10)))
        .unwrap();
    let mut response = String::new();
    stream.read_to_string(&mut response).unwrap();
    assert!(response.starts_with("HTTP/1.1 503"), "{response}");
    let (_, body) = response.split_once("\r\n\r\n").unwrap();
    assert_eq!(parse(body)["code"], "server-busy");
}

#[test]
fn config_tree_preview_delegates_to_real_cli() {
    let home = tempfile::tempdir().expect("temp home");
    let daemon = Daemon::start_with_solver(home.path(), 1, &real_solver());
    let config = include_str!("../../../examples/hu-postflop/river_small.toml");
    let body = serde_json::json!({ "configToml": config }).to_string();
    let (status, rows) = daemon.post("/v1/tree", &body);
    assert_eq!(status, 200, "{rows}");
    assert_eq!(rows.as_array().unwrap().len(), 1);
    assert_eq!(rows[0]["history"], "");
    assert_eq!(rows[0]["kind"], "action");
    assert_eq!(rows[0]["street"], "river");
    assert_eq!(rows[0]["actor"], "oop");
    assert!(rows[0]["pot"].as_f64().unwrap() > 0.0);
    assert_eq!(rows[0].as_object().unwrap().len(), 8);
    assert!(rows[0].get("stored").is_none());
    let child = rows[0]["children"][0].as_str().unwrap();
    let body = serde_json::json!({ "configToml": config, "nodes": [child] }).to_string();
    let (status, selected) = daemon.post("/v1/tree", &body);
    assert_eq!(status, 200, "{selected}");
    assert_eq!(selected[0]["history"], child);
    let body = serde_json::json!({ "configToml": config, "restOfStreet": true }).to_string();
    let (status, street) = daemon.post("/v1/tree", &body);
    assert_eq!(status, 200, "{street}");
    let histories: Vec<&str> = street
        .as_array()
        .unwrap()
        .iter()
        .map(|row| row["history"].as_str().unwrap())
        .collect();
    assert_eq!(histories, ["", "x", "xr1", "xr1r2.5", "r1", "r1r2.5"]);
    let (status, error) = daemon.post("/v1/tree", r#"{"configToml":"not valid TOML"}"#);
    assert_eq!(status, 400, "{error}");
    assert_eq!(error["code"], "invalid-config");
    assert!(error["message"].as_str().unwrap().contains("NLH"));
    let body = serde_json::json!({ "configToml": config, "nodes": ["not-a-node"] }).to_string();
    let (status, error) = daemon.post("/v1/tree", &body);
    assert_eq!(status, 400, "{error}");
    assert_eq!(error["code"], "invalid-config");
    assert!(error["message"].as_str().unwrap().contains("not-a-node"));
    assert!(!daemon.runs.exists() || std::fs::read_dir(&daemon.runs).unwrap().next().is_none());
}

fn config(marker: &str) -> String {
    serde_json::json!({ "configToml": format!("schema = \"solvers.nlh/v1\"\n# {marker}\n") })
        .to_string()
}

#[test]
fn a_request_without_the_token_is_refused() {
    let daemon = Daemon::start(1);
    let (status, _) = daemon.request("GET", "/v1", None, None);
    assert_eq!(status, 401);
    let (status, _) = daemon.request("GET", "/v1", Some("wrong"), None);
    assert_eq!(status, 401);
    let (status, info) = daemon.get("/v1");
    assert_eq!(status, 200);
    assert_eq!(info["protocolVersion"], 1);
}

#[test]
fn line_passes_cli_json_and_preserves_optional_prefixes() {
    let daemon = Daemon::start(1);
    for (moves, expected) in [
        (None, serde_json::Value::Null),
        (Some(vec![]), serde_json::json!("")),
        (Some(vec!["r3", "c"]), serde_json::json!("r3,c")),
    ] {
        let mut body = serde_json::json!({"configToml": "# submitted table\n"});
        if let Some(moves) = moves {
            body["moves"] = serde_json::json!(moves);
        }
        let (status, cursor) = daemon.post("/v1/line", &body.to_string());
        assert_eq!(status, 200, "{cursor}");
        assert_eq!(cursor["receivedMoves"], expected);
        assert_eq!(cursor["pot"], 1.5);
        assert_eq!(cursor["complete"], false);
        assert!(cursor.get("summary").is_none(), "JSON must not be wrapped");
    }
}

#[test]
fn line_invalid_config_preserves_cli_diagnostic() {
    let daemon = Daemon::start(1);
    let (status, error) = daemon.post("/v1/line", &config("REJECT"));
    assert_eq!(status, 400);
    assert_eq!(error["code"], "invalid-config");
    assert_eq!(error["message"], "NLH004: illegal move at index 1");
}

#[test]
fn line_requires_the_same_bearer_token_as_validate() {
    let daemon = Daemon::start(1);
    for token in [None, Some("wrong")] {
        let (status, body) = daemon.request("POST", "/v1/line", token, Some(&config("auth")));
        assert_eq!(status, 401);
        assert_eq!(parse(&body)["code"], "unauthorized");
    }
}

/// The whole point of the daemon: hand it a config, get a run directory
/// that every other reader -- `solvers status`, a GUI -- can read too.
#[test]
fn a_submitted_config_becomes_a_run_directory() {
    let daemon = Daemon::start(1);
    let (status, created) = daemon.post("/v1/runs", &config("first"));
    assert_eq!(status, 200, "{created}");
    let run_id = created["runId"].as_str().unwrap().to_string();

    let finished = daemon.await_terminal(&run_id);
    assert_eq!(finished["state"], "completed");
    assert_eq!(finished["progress"], 42);
    assert_eq!(
        finished["lastProgress"],
        serde_json::json!({"iteration": 42, "elapsed_secs": 0.5})
    );
    let (_, listed) = daemon.get("/v1/runs");
    let listed_run = listed["runs"]
        .as_array()
        .unwrap()
        .iter()
        .find(|run| run["runId"] == run_id)
        .unwrap();
    assert_eq!(listed_run["lastProgress"], finished["lastProgress"]);

    // The daemon holds no state of its own: everything it served is on disk.
    let directory = daemon.runs.join(&run_id);
    assert!(directory.join("manifest.json").is_file());
    assert!(directory.join("run.toml").is_file());
    assert!(directory.join("events.jsonl").is_file());
}

#[test]
fn events_resume_from_the_offset_the_previous_page_reported() {
    let daemon = Daemon::start(1);
    let (_, created) = daemon.post("/v1/runs", &config("events"));
    let run_id = created["runId"].as_str().unwrap().to_string();
    daemon.await_terminal(&run_id);

    let (status, page) = daemon.get(&format!("/v1/runs/{run_id}/events?from=0"));
    assert_eq!(status, 200);
    let seqs: Vec<u64> = page["events"]
        .as_array()
        .unwrap()
        .iter()
        .map(|event| event["seq"].as_u64().unwrap())
        .collect();
    assert_eq!(seqs, vec![0, 1]);
    assert_eq!(page["terminal"], true);

    let offset = page["nextOffset"].as_u64().unwrap();
    let (_, empty) = daemon.get(&format!("/v1/runs/{run_id}/events?from={offset}"));
    assert!(empty["events"].as_array().unwrap().is_empty());
    assert_eq!(empty["nextOffset"], offset);
}

#[test]
fn tree_source_is_rejected_before_any_config_endpoint_invokes_cli() {
    let daemon = Daemon::start(1);
    for config in [
        "[tree]\nsource = '/host/secret.tree'\n",
        "tree.source = '../../secret.tree'\n",
        "['tree']\n'source' = 'secret.tree'\n",
    ] {
        let body = serde_json::json!({ "configToml": config }).to_string();
        for endpoint in ["/v1/validate", "/v1/line", "/v1/tree", "/v1/runs"] {
            let (status, error) = daemon.post(endpoint, &body);
            assert_eq!(status, 400, "{endpoint}: {error}");
            assert_eq!(
                error["code"], "config-not-self-contained",
                "{endpoint}: {error}"
            );
        }
    }
}

#[test]
fn upstream_profile_paths_are_rejected_before_any_config_endpoint_invokes_cli() {
    let daemon = Daemon::start(1);
    for config in [
        "[profile]\nfreeze_upstream = { solution = '/host/secret.sol' }\n",
        "profile.freeze_upstream.solution = '/host/secret.sol'\n",
        "[profile.'freeze_upstream']\nsolution = '/host/secret.sol'\n",
    ] {
        let body = serde_json::json!({ "configToml": config }).to_string();
        for endpoint in ["/v1/validate", "/v1/line", "/v1/tree", "/v1/runs"] {
            let (status, error) = daemon.post(endpoint, &body);
            assert_eq!(status, 400, "{endpoint}: {error}");
            assert_eq!(
                error["code"], "config-not-self-contained",
                "{endpoint}: {error}"
            );
        }
    }
}

#[test]
fn relock_rejects_runs_without_a_p1_solution() {
    let daemon = Daemon::start(1);
    let (_, created) = daemon.post("/v1/runs", &config("no-solution"));
    let run_id = created["runId"].as_str().unwrap();
    daemon.await_terminal(run_id);
    let body = serde_json::json!({"profileToml": ""}).to_string();
    let (status, error) = daemon.post(&format!("/v1/runs/{run_id}/relock"), &body);
    assert_eq!(status, 409, "{error}");
    assert_eq!(error["code"], "conflict");
    let request = serde_json::json!({
        "configToml": "schema = \"solvers.nlh/v1\"\n",
        "freezeBaseRunId": run_id
    })
    .to_string();
    for endpoint in ["/v1/validate", "/v1/runs"] {
        let (status, error) = daemon.post(endpoint, &request);
        assert_eq!(status, 409, "{error}");
        assert_eq!(error["code"], "conflict");
    }
}

#[cfg(unix)]
#[test]
fn freeze_rejects_symlinked_source_outside_runs_root() {
    use std::os::unix::fs::symlink;

    let daemon = Daemon::start(1);
    let outside = tempfile::tempdir().unwrap();
    symlink(outside.path(), daemon.runs.join("outside")).unwrap();
    let request = serde_json::json!({
        "configToml": "schema = \"solvers.nlh/v1\"\n",
        "freezeBaseRunId": "outside"
    })
    .to_string();
    for endpoint in ["/v1/validate", "/v1/runs"] {
        let (status, error) = daemon.post(endpoint, &request);
        assert_eq!(status, 400, "{error}");
        assert_eq!(error["code"], "invalid-request");
    }
}

#[test]
fn an_invalid_config_is_refused_before_a_run_directory_exists() {
    let daemon = Daemon::start(1);
    let body =
        serde_json::json!({ "configToml": "schema = \"solvers.nlh/v1\"\n# REJECT\n" }).to_string();
    let (status, error) = daemon.post("/v1/runs", &body);
    assert_eq!(status, 400);
    assert_eq!(error["code"], "invalid-config");
    assert!(
        std::fs::read_dir(&daemon.runs)
            .map(|entries| entries.count() == 0)
            .unwrap_or(true),
        "a rejected config must not leave a run directory behind"
    );
}

#[test]
fn unknown_runs_and_routes_report_not_found() {
    let daemon = Daemon::start(1);
    let (status, error) = daemon.get("/v1/runs/nope");
    assert_eq!(status, 404);
    assert_eq!(error["code"], "not-found");

    let (status, _) = daemon.get("/v1/nothing-here");
    assert_eq!(status, 404);

    // A run id must not be able to address anything outside the runs root.
    for id in [
        "..%2Fescape",
        "nested%5Cescape",
        "%2E%2E",
        "run%00suffix",
        "run%FF",
        "run%",
    ] {
        let (status, error) = daemon.get(&format!("/v1/runs/{id}"));
        assert_eq!(status, 400, "{id}: {error}");
        assert_eq!(error["code"], "invalid-request");
    }
}

#[test]
fn audited_runs_decode_ids_once_without_form_decoding() {
    let daemon = Daemon::start(1);
    let request = serde_json::json!({
        "configToml": "schema = \"solvers.nlh/v1\"\n",
        "runId": "手 run+%2F"
    });
    let (status, created) = daemon.post("/v1/runs", &request.to_string());
    assert_eq!(status, 200, "{created}");
    let encoded = "/v1/runs/%E6%89%8B%20run+%252F";
    let run = poll_until("encoded run to complete", || {
        let (status, run) = daemon.get(encoded);
        assert_eq!(status, 200, "{run}");
        (run["state"] == "completed").then_some(run)
    });
    assert_eq!(run["runId"], "手 run+%2F");
    let (status, events) = daemon.get(&format!("{encoded}/events"));
    assert_eq!(status, 200, "{events}");
    assert_eq!(events["events"].as_array().unwrap().len(), 2);
    let (status, _) = daemon.get("/v1/runs/%E6%89%8B%20run%20%252F");
    assert_eq!(status, 404);
}

#[test]
fn both_products_persist_validated_metadata_while_queued_and_after_cancel() {
    let home = tempfile::tempdir().unwrap();
    // Keep the only slot occupied by a recovered live owner. Exercise the real
    // validators, but do not start either solve or build any Preflop tables.
    let occupied = home.path().join("runs").join("occupied");
    std::fs::create_dir_all(&occupied).unwrap();
    runfiles::RunManifest::new("occupied", "hu-postflop", None, "aa", vec![])
        .write_atomic(&occupied)
        .unwrap();
    let daemon = Daemon::start_with_solver(home.path(), 1, &real_solver());
    let fixtures = [
        (
            "hu-postflop",
            include_str!("../../../examples/hu-postflop/tournament_icm.toml"),
            "5000c",
            5.0,
            2,
        ),
        (
            "mw-preflop",
            include_str!("../../../examples/mw-preflop/tournament_icm.toml"),
            "2000c",
            1.5,
            3,
        ),
    ];
    for (kind, config, stack, pot, seats) in fixtures {
        let config = config.replace("[solver.stop]", "[solver.stop]\ntarget = \"0.1%prizes\"");
        let request = serde_json::json!({"configToml": config, "runId": kind}).to_string();
        let validation = serde_json::json!({"configToml": config, "resources": true}).to_string();
        let (status, validated) = daemon.post("/v1/validate", &validation);
        assert_eq!(status, 200, "{validated}");
        let (status, created) = daemon.post("/v1/runs", &request);
        assert_eq!(status, 200, "{created}");
        assert_eq!(created["state"], "queued");
        let path = format!("/v1/runs/{kind}");
        let (status, queued) = daemon.get(&path);
        assert_eq!(status, 200, "{queued}");
        assert_eq!(queued["gameKind"], kind);
        assert_eq!(queued["configHash"], validated["summary"]["configHash"]);
        assert_eq!(queued["configHash"].as_str().unwrap().len(), 64);
        assert_eq!(queued["configSchema"], "solvers.nlh/v1");
        let display = &queued["display"];
        assert_eq!(display["start"]["pot"].as_f64(), Some(pot));
        assert_eq!(display["start"]["seats"].as_array().unwrap().len(), seats);
        assert_eq!(display["start"], validated["summary"]["start"]);
        assert!(display["resources"]["nodes"].as_u64().unwrap() > 0);
        assert_eq!(display["resources"], validated["summary"]["resources"]);
        assert_eq!(display["stack"], stack);
        assert_eq!(display["bbChips"], 1000);
        assert_eq!(display["economics"], "tournament");
        assert_eq!(display["utilityUnit"], "prizes");
        assert_eq!(display["prizePool"].as_f64(), Some(160.0));
        assert_eq!(display["target"], "0.1%prizes");
        assert_eq!(display["threads"], "1");

        let (_, empty) = daemon.get(&format!("{path}/events?from=100"));
        assert_eq!(empty["nextOffset"], 0);
        assert_eq!(empty["terminal"], false);
        let (status, canceled) = daemon.post(&format!("{path}/cancel"), "");
        assert_eq!(status, 200, "{canceled}");
        assert_eq!(canceled["state"], "canceled");
        assert_eq!(canceled["display"], *display);
        assert_eq!(canceled["configHash"], queued["configHash"]);
    }
}

#[test]
fn cancelling_a_finished_run_is_a_conflict() {
    let daemon = Daemon::start(1);
    let (_, created) = daemon.post("/v1/runs", &config("cancel"));
    let run_id = created["runId"].as_str().unwrap().to_string();
    daemon.await_terminal(&run_id);

    let (status, error) = daemon.post(&format!("/v1/runs/{run_id}/cancel"), "");
    assert_eq!(status, 409);
    assert_eq!(error["code"], "conflict");
}

/// A run the client named twice must not silently reuse the first one's
/// directory.
#[test]
fn a_duplicate_run_id_is_a_conflict() {
    let daemon = Daemon::start(1);
    let body = serde_json::json!({
        "configToml": "schema = \"solvers.nlh/v1\"\n",
        "runId": "named"
    })
    .to_string();
    let (status, _) = daemon.post("/v1/runs", &body);
    assert_eq!(status, 200);
    daemon.await_terminal("named");

    let (status, error) = daemon.post("/v1/runs", &body);
    assert_eq!(status, 409);
    assert_eq!(error["code"], "conflict");
}

fn run_ids(daemon: &Daemon) -> Vec<String> {
    let (_, listing) = daemon.get("/v1/runs");
    listing["runs"]
        .as_array()
        .unwrap()
        .iter()
        .map(|run| run["runId"].as_str().unwrap().to_string())
        .collect()
}

#[test]
fn the_listing_reports_every_run_the_root_holds() {
    let daemon = Daemon::start(1);
    for marker in ["a", "b", "c"] {
        let (_, created) = daemon.post("/v1/runs", &config(marker));
        daemon.await_terminal(created["runId"].as_str().unwrap());
    }
    assert_eq!(run_ids(&daemon).len(), 3);
}

/// Beyond the concurrency limit a run waits, and a waiting run is already
/// on disk -- that is what lets a restarted daemon find it again.
#[test]
fn a_run_past_the_limit_is_queued_and_visible() {
    let daemon = Daemon::start(1);
    let (_, first) = daemon.post("/v1/runs", &config("BLOCK"));
    assert_eq!(first["state"], "running");
    let (_, second) = daemon.post("/v1/runs", &config("waits"));
    assert_eq!(second["state"], "queued");

    let waiting = second["runId"].as_str().unwrap();
    let (_, run) = daemon.get(&format!("/v1/runs/{waiting}"));
    assert_eq!(run["state"], "queued");
    assert!(
        Path::new(&daemon.runs)
            .join(waiting)
            .join("run.toml")
            .is_file(),
        "a queued run must already be on disk"
    );
}

#[test]
fn audited_runs_page_progress_without_replaying_previous_rows() {
    let daemon = Daemon::start(1);
    let (_, created) = daemon.post("/v1/runs", &config("progress"));
    let run_id = created["runId"].as_str().unwrap();
    daemon.await_terminal(run_id);
    let path = daemon.runs.join(run_id).join(runfiles::RUN_PROGRESS_FILE);
    let rows = r#"{"sweeps":1,"auxiliary_nash_conv":0.5}"#.to_owned() + "\n";
    let mut contents = rows.repeat(1024);
    let boundary = contents.len();
    contents.push_str("{\"sweeps\":2,\"auxiliary_nash_conv\":0.25}\n{\"partial\":");
    std::fs::write(path, &contents).unwrap();
    let endpoint = format!("/v1/runs/{run_id}/progress");
    let (status, first) = daemon.get(&endpoint);
    assert_eq!(status, 200, "{first}");
    assert_eq!(first["rows"].as_array().unwrap().len(), 1024);
    assert_eq!(first["nextOffset"], boundary);
    assert_eq!(first["terminal"], false);
    let (status, tail) = daemon.get(&format!("{endpoint}?from={boundary}"));
    assert_eq!(status, 200, "{tail}");
    assert_eq!(
        tail["rows"],
        serde_json::json!([{"sweeps": 2, "auxiliary_nash_conv": 0.25}])
    );
    assert_eq!(tail["nextOffset"], contents.rfind('\n').unwrap() + 1);
    assert_eq!(tail["terminal"], true);
    let (_, summary) = daemon.get(&format!("/v1/runs/{run_id}"));
    assert_eq!(summary["progress"], 2);
    assert_eq!(summary["lastProgress"], tail["rows"][0]);
    assert_eq!(daemon.get(&format!("{endpoint}?from=bad")).0, 400);
}

/// A client needs the run's outputs, not just its status. The listing is an
/// allow-list of the contract's file names, so a run directory never
/// becomes a general file share.
#[test]
fn artifacts_are_listed_and_downloadable_by_contract_name() {
    let daemon = Daemon::start(1);
    let (_, created) = daemon.post("/v1/runs", &config("artifacts"));
    let run_id = created["runId"].as_str().unwrap().to_string();
    daemon.await_terminal(&run_id);

    let (status, listing) = daemon.get(&format!("/v1/runs/{run_id}/artifacts"));
    assert_eq!(status, 200);
    let names: Vec<&str> = listing["artifacts"]
        .as_array()
        .unwrap()
        .iter()
        .map(|entry| entry["name"].as_str().unwrap())
        .collect();
    assert!(names.contains(&"manifest.json"), "{names:?}");
    assert!(names.contains(&"run.toml"), "{names:?}");
    assert!(names.contains(&"events.jsonl"), "{names:?}");
    // Only files that exist are listed, with their real size. An empty
    // `stdout.log` is a legitimate entry -- a run that printed nothing.
    assert!(!names.contains(&"solution.mwsol"), "{names:?}");
    let manifest = listing["artifacts"]
        .as_array()
        .unwrap()
        .iter()
        .find(|entry| entry["name"] == "manifest.json")
        .unwrap();
    assert_eq!(
        manifest["bytes"].as_u64().unwrap(),
        std::fs::metadata(daemon.runs.join(&run_id).join("manifest.json"))
            .unwrap()
            .len()
    );

    let (status, body) = daemon.request(
        "GET",
        &format!("/v1/runs/{run_id}/artifacts/run.toml"),
        Some("test-token"),
        None,
    );
    assert_eq!(status, 200);
    assert!(body.contains("solvers.nlh/v1"), "{body:?}");
}

#[test]
fn audited_runs_stream_binary_artifacts_to_the_client() {
    let daemon = Daemon::start(1);
    let (_, created) = daemon.post("/v1/runs", &config("artifact-stream"));
    let run_id = created["runId"].as_str().unwrap();
    daemon.await_terminal(run_id);
    let artifact = (0..=255u8).cycle().take(512 * 1024).collect::<Vec<_>>();
    std::fs::write(
        daemon.runs.join(run_id).join(runfiles::RUN_SOLUTION_FILE),
        &artifact,
    )
    .unwrap();
    let mut stream = TcpStream::connect(("127.0.0.1", daemon.port)).unwrap();
    write!(
        stream,
        "GET /v1/runs/{run_id}/artifacts/{} HTTP/1.0\r\nAuthorization: Bearer test-token\r\n\r\n",
        runfiles::RUN_SOLUTION_FILE,
    )
    .unwrap();
    let mut response = Vec::new();
    stream.read_to_end(&mut response).unwrap();
    let split = response
        .windows(4)
        .position(|window| window == b"\r\n\r\n")
        .unwrap();
    let headers = std::str::from_utf8(&response[..split])
        .unwrap()
        .to_ascii_lowercase();
    assert!(headers.contains("200 ok"), "{headers}");
    assert!(
        headers.contains("content-type: application/octet-stream"),
        "{headers}"
    );
    assert!(
        headers.contains(&format!("content-length: {}", artifact.len())),
        "{headers}"
    );
    assert_eq!(&response[split + 4..], artifact);
}

/// Anything outside the contract is not reachable, however it is spelled.
#[test]
fn an_artifact_outside_the_contract_is_not_found() {
    let daemon = Daemon::start(1);
    let (_, created) = daemon.post("/v1/runs", &config("allowlist"));
    let run_id = created["runId"].as_str().unwrap().to_string();
    daemon.await_terminal(&run_id);

    for name in ["..%2F..%2Fetc%2Fpasswd", ".cache", "run.toml.bak"] {
        let (status, _) = daemon.get(&format!("/v1/runs/{run_id}/artifacts/{name}"));
        assert_eq!(status, 404, "{name} was reachable");
    }
}

/// Asking for a file the run has not produced is not the same as asking for
/// one that does not exist in the contract.
#[test]
fn a_missing_artifact_is_reported_as_unavailable() {
    let daemon = Daemon::start(1);
    let (_, created) = daemon.post("/v1/runs", &config("missing"));
    let run_id = created["runId"].as_str().unwrap().to_string();
    daemon.await_terminal(&run_id);

    let (status, error) = daemon.get(&format!("/v1/runs/{run_id}/artifacts/solution.mwsol"));
    assert_eq!(status, 409);
    assert_eq!(error["code"], "unavailable");
}

#[test]
fn a_solution_view_of_a_run_without_one_is_unavailable() {
    let daemon = Daemon::start(1);
    let (_, created) = daemon.post("/v1/runs", &config("noview"));
    let run_id = created["runId"].as_str().unwrap().to_string();
    daemon.await_terminal(&run_id);

    let (status, error) = daemon.get(&format!("/v1/runs/{run_id}/solution/summary"));
    assert_eq!(status, 409);
    assert_eq!(error["code"], "unavailable");

    let (status, _) = daemon.get(&format!("/v1/runs/{run_id}/solution/nonsense"));
    assert_eq!(status, 404);
}

#[test]
fn postflop_solution_views_use_real_cli_and_ordered_decoded_nodes() {
    let home = tempfile::tempdir().expect("temp home");
    let daemon = Daemon::start_with_solver(home.path(), 1, &real_solver());
    let config = r#"
schema = "solvers.nlh/v1"
[table]
players = 2
stack = 90
ante = 9
[spot]
line = "BTN c, BB x / BB x, BTN x / BB x, BTN x"
board = "2c 7d 9h Js Qs"
[ranges]
BB = "AsAh"
BTN = "KsKh"
[tree]
script = '''river when unopened { force bet [50%] }'''
[solver]
storage = "f32"
[solver.stop]
max_iterations = 2
check_every = 1
[run]
threads = 1
"#;
    let body = serde_json::json!({ "configToml": config }).to_string();
    let (status, created) = daemon.post("/v1/runs", &body);
    assert_eq!(status, 200, "{created}");
    let run_id = created["runId"].as_str().unwrap();
    let finished = daemon.await_terminal(run_id);
    assert_eq!(finished["state"], "completed", "{finished}");
    let directory = daemon.runs.join(run_id);
    assert!(directory.join("solution.sol").is_file());
    let progress: serde_json::Value = std::fs::read_to_string(directory.join("progress.jsonl"))
        .unwrap()
        .lines()
        .last()
        .map(|row| serde_json::from_str(row).unwrap())
        .unwrap();
    assert_eq!(finished["lastProgress"], progress);
    assert_eq!(finished["progress"], progress["iteration"]);
    assert!(finished["lastProgress"]["nash_conv"].is_number());
    // Even when both names exist, P1 takes precedence.
    std::fs::write(directory.join("solution.mwsol"), b"not a multiway artifact").unwrap();

    let base = format!("/v1/runs/{run_id}/solution");
    let (status, summary) = daemon.get(&format!("{base}/summary"));
    assert_eq!(status, 200, "{summary}");
    assert!(summary.get("profile").is_none());
    assert!(summary.get("profile_config").is_none());
    let (status, tree) = daemon.get(&format!("{base}/tree?node=root"));
    assert_eq!(status, 200, "{tree}");
    let rows = tree.as_array().expect("tree rows");
    assert_eq!(rows.len(), 1);
    let root = &rows[0];
    assert_eq!(root["kind"], "action");
    assert_eq!(root["stored"], true);
    let body = serde_json::json!({ "configToml": config }).to_string();
    let (status, preview) = daemon.post("/v1/tree", &body);
    assert_eq!(status, 200, "{preview}");
    let mut expected = root.clone();
    expected.as_object_mut().unwrap().remove("stored");
    assert_eq!(preview[0], expected);
    assert!(root["pot"].as_f64().unwrap() > 0.0);
    let actions = root["actions"].as_array().unwrap();
    let children = root["children"].as_array().unwrap();
    let child_kinds = root["child_kinds"].as_array().unwrap();
    assert_eq!(children.len(), actions.len());
    assert_eq!(child_kinds.len(), actions.len());
    let bet = actions
        .iter()
        .position(|action| action == "bet 10")
        .unwrap();
    assert_eq!(child_kinds[bet], "action");

    let (status, selected) = daemon.get(&format!("{base}/tree?node=%62et%2010"));
    assert_eq!(status, 200, "{selected}");
    assert_eq!(selected[0]["history"], children[bet]);

    let (status, strategy) = daemon.get(&format!("{base}/strategy?node=root"));
    assert_eq!(status, 200, "{strategy}");
    let strategy_rows = strategy.as_array().expect("strategy rows");
    assert!(!strategy_rows.is_empty());
    assert!(
        strategy_rows
            .iter()
            .all(|row| row["history"] == root["history"])
    );

    let (status, repeated) = daemon.get(&format!(
        "{base}/tree?node=%62et%2010&node=%72oot&node=bet+10"
    ));
    assert_eq!(status, 200, "{repeated}");
    assert_eq!(repeated.as_array().unwrap().len(), 3);
    assert_eq!(repeated[0], selected[0]);
    assert_eq!(repeated[1], *root);
    assert_eq!(repeated[2], selected[0]);

    let (status, error) = daemon.get(&format!("{base}/strategy?node=not-a-node"));
    assert_eq!(status, 400, "{error}");
    assert_eq!(error["code"], "invalid-request");
    assert!(!error["message"].as_str().unwrap().is_empty());

    let (status, terminal) = daemon.get(&format!("{base}/tree?node=bet%2010%2Ffold"));
    assert_eq!(status, 200, "{terminal}");
    assert_eq!(terminal[0]["kind"], "terminal");
    let (status, error) = daemon.get(&format!("{base}/strategy?node=bet%2010%2Ffold"));
    assert_eq!(status, 400, "{error}");
    assert_eq!(error["code"], "invalid-request");
    assert!(!error["message"].as_str().unwrap().is_empty());

    for node in ["%ZZ", "%FF"] {
        let (status, error) = daemon.get(&format!("{base}/tree?node={node}"));
        assert_eq!(status, 400, "{error}");
        assert_eq!(error["code"], "invalid-request");
    }

    // Artifact parse/IO failures are not client selector errors.
    std::fs::write(directory.join("solution.sol"), b"not a postflop artifact").unwrap();
    let (status, error) = daemon.get(&format!("{base}/tree"));
    assert_eq!(status, 500, "{error}");
    assert_eq!(error["code"], "internal");
}

#[test]
fn postflop_profile_solution_views_preserve_locked_strategy() {
    let home = tempfile::tempdir().expect("temp home");
    let daemon = Daemon::start_with_solver(home.path(), 1, &real_solver());
    let config = r#"
schema = "solvers.nlh/v1"
[table]
players = 2
stack = 90
ante = 9
[spot]
line = "BTN c, BB x / BB x, BTN x / BB x, BTN x"
board = "2c 7d 9h Js Qs"
[ranges]
BB = "AsAh"
BTN = "KsKh"
[tree]
script = '''river when unopened { force bet [50%] }'''
[solver]
storage = "f32"
[solver.stop]
max_iterations = 2
check_every = 1
[run]
threads = 1
[[profile.lock]]
node = "root"
strategy = { "bet 10" = 1.0 }
confidence = 1.0
"#;
    let body = serde_json::json!({ "configToml": config }).to_string();
    let (status, created) = daemon.post("/v1/runs", &body);
    assert_eq!(status, 200, "{created}");
    let run_id = created["runId"].as_str().unwrap();
    let finished = daemon.await_terminal(run_id);
    assert_eq!(finished["state"], "completed", "{finished}");
    let base = format!("/v1/runs/{run_id}/solution");
    let (status, tree) = daemon.get(&format!("{base}/tree?node=root"));
    assert_eq!(status, 200, "{tree}");
    let (status, summary) = daemon.get(&format!("{base}/summary"));
    assert_eq!(status, 200, "{summary}");
    let resolved = summary["profile"]["summary"]["resolved_nodes"]
        .as_array()
        .unwrap();
    let lock = resolved
        .iter()
        .find(|entry| entry["kind"] == "lock")
        .unwrap();
    assert_eq!(lock["history"], tree[0]["history"]);
    assert_eq!(lock["node"], 0);
    assert_eq!(lock["entry"], 0);
    assert_eq!(
        summary["profile_config"]["lock"][0]["strategy"]["bet 10"],
        1.0
    );
    let actions = tree[0]["actions"].as_array().unwrap();
    let bet = actions
        .iter()
        .position(|action| action == "bet 10")
        .unwrap();
    let (status, strategy) = daemon.get(&format!("{base}/strategy?node=root"));
    assert_eq!(status, 200, "{strategy}");
    let rows = strategy.as_array().unwrap();
    assert!(!rows.is_empty());
    for row in rows {
        let probabilities = row["probabilities"].as_array().unwrap();
        assert_eq!(probabilities[bet], 1.0);
        assert!(
            probabilities
                .iter()
                .enumerate()
                .all(|(i, p)| i == bet || p == 0.0)
        );
    }

    let freeze_request = serde_json::json!({
        "configToml": config,
        "freezeBaseRunId": run_id
    })
    .to_string();
    let (status, validated) = daemon.post("/v1/validate", &freeze_request);
    assert_eq!(status, 200, "{validated}");
    let effective = validated["effectiveConfigToml"].as_str().unwrap();
    assert!(!effective.contains("freeze_upstream"), "{effective}");
    let positions: Vec<_> = ["[table]", "[spot]", "[ranges]", "[tree]"]
        .iter()
        .map(|section| effective.find(section).unwrap())
        .collect();
    assert!(
        positions.windows(2).all(|pair| pair[0] < pair[1]),
        "{effective}"
    );
    let lock = effective.split("[[profile.lock]]").nth(1).unwrap();
    let positions: Vec<_> = ["node =", "strategy =", "confidence ="]
        .iter()
        .map(|field| lock.find(field).unwrap())
        .collect();
    assert!(
        positions.windows(2).all(|pair| pair[0] < pair[1]),
        "{effective}"
    );
    let submit = serde_json::json!({
        "configToml": effective,
        "freezeBaseRunId": run_id
    })
    .to_string();
    let (status, frozen) = daemon.post("/v1/runs", &submit);
    assert_eq!(status, 200, "{frozen}");
    let frozen_id = frozen["runId"].as_str().unwrap();
    let finished = daemon.await_terminal(frozen_id);
    assert_eq!(finished["state"], "completed", "{finished}");
    assert_eq!(finished["relockedFrom"], run_id);
    let frozen_config =
        std::fs::read_to_string(daemon.runs.join(frozen_id).join("run.toml")).unwrap();
    assert!(frozen_config.contains("freeze_upstream"));
    let missing =
        serde_json::json!({"configToml": config, "freezeBaseRunId": "missing"}).to_string();
    for endpoint in ["/v1/validate", "/v1/runs"] {
        let (status, error) = daemon.post(endpoint, &missing);
        assert_eq!(status, 404, "{error}");
        let traversal =
            serde_json::json!({"configToml": config, "freezeBaseRunId": "../outside"}).to_string();
        let (status, error) = daemon.post(endpoint, &traversal);
        assert_eq!(status, 400, "{error}");
        let injected = serde_json::json!({"configToml": "[profile]\nfreeze_upstream = { solution = '/host/secret' }\n", "freezeBaseRunId": run_id}).to_string();
        let (status, error) = daemon.post(endpoint, &injected);
        assert_eq!(status, 400, "{error}");
        assert_eq!(error["code"], "config-not-self-contained");
    }

    let fragment =
        "[[profile.lock]]\nnode = \"root\"\nstrategy = { \"bet 10\" = 1.0 }\nconfidence = 0.5\n";
    let request = serde_json::json!({
        "profileToml": fragment,
        "replace": true,
        "freezeUpstream": true,
        "clearProfile": false
    })
    .to_string();
    let (status, created) = daemon.post(&format!("/v1/runs/{run_id}/relock"), &request);
    assert_eq!(status, 200, "{created}");
    let derived = created["runId"].as_str().unwrap();
    let finished = daemon.await_terminal(derived);
    assert_eq!(finished["state"], "completed", "{finished}");
    assert_eq!(finished["relockedFrom"], run_id);
    let (_, list) = daemon.get("/v1/runs");
    assert!(
        list["runs"]
            .as_array()
            .unwrap()
            .iter()
            .any(|run| run["runId"] == derived && run["relockedFrom"] == run_id)
    );
    let effective = std::fs::read_to_string(daemon.runs.join(derived).join("run.toml")).unwrap();
    assert!(effective.contains("freeze_upstream"));
    assert_eq!(finished["gameKind"], "hu-postflop");
    assert_eq!(finished["configSchema"], "solvers.nlh/v1");
    assert_eq!(
        finished["configHash"],
        runfiles::config_hash_hex(&runfiles::config_hash(effective.as_bytes()))
    );
    assert_eq!(finished["display"]["utilityUnit"], "BB");
    assert_eq!(finished["display"]["start"]["pot"].as_f64(), Some(20.0));
    assert!(
        finished["display"]["resources"]["memoryEstimateBytes"]
            .as_u64()
            .unwrap()
            > 0
    );
    let result: serde_json::Value =
        serde_json::from_slice(&std::fs::read(daemon.runs.join(derived).join("run.json")).unwrap())
            .unwrap();
    assert_eq!(result["profile"]["solve_scope"], "whole-tree");
    assert_eq!(result["profile"]["fallback_reason"], "root-target");
    let (status, summary) = daemon.get(&format!("/v1/runs/{derived}/solution/summary"));
    assert_eq!(status, 200, "{summary}");
    assert_eq!(summary["profile_config"]["lock"][0]["confidence"], 0.5);
    let (status, error) = daemon.post("/v1/runs/missing/relock", &request);
    assert_eq!(status, 404, "{error}");
    let bad = serde_json::json!({"profileToml": "[profile]\nfreeze_upstream = { solution = '/host/secret' }\n"}).to_string();
    let (status, error) = daemon.post(&format!("/v1/runs/{run_id}/relock"), &bad);
    assert_eq!(status, 400, "{error}");
    assert_eq!(error["code"], "config-not-self-contained");

    // A non-default research setting survives relock's saved-config path,
    // but an HTTP submission still has to pass user-config validation.
    let source_config = daemon.runs.join(run_id).join(runfiles::RUN_CONFIG_FILE);
    let mut source: toml::Value =
        toml::from_str(&std::fs::read_to_string(&source_config).unwrap()).unwrap();
    source["solver"]
        .as_table_mut()
        .unwrap()
        .insert("cfr_precision".into(), toml::Value::String("f64".into()));
    std::fs::write(source_config, toml::to_string(&source).unwrap()).unwrap();
    let (status, error) = daemon.post(&format!("/v1/runs/{run_id}/relock"), &request);
    assert_eq!(status, 400, "{error}");
    assert_eq!(error["code"], "invalid-config");
    let message = error["message"].as_str().unwrap();
    assert!(message.contains("solver.cfr_precision"), "{message}");
    assert!(message.contains("removed in 1.0.0"), "{message}");
}

/// Cancelling reaches the real solver on every platform: it stops at an
/// evaluation boundary and records a resumable `canceled` run, rather than
/// the request succeeding while the solve carries on.
#[test]
fn cancelling_a_running_postflop_solve_stops_it_resumably() {
    let home = tempfile::tempdir().expect("temp home");
    let daemon = Daemon::start_with_solver(home.path(), 1, &real_solver());
    let config = r#"
schema = "solvers.nlh/v1"
[table]
players = 2
stack = 90
ante = 9
[spot]
line = "BTN c, BB x / BB x, BTN x / BB x, BTN x"
board = "2c 7d 9h Js Qs"
[ranges]
BB = "AsAh"
BTN = "KsKh"
[tree]
script = '''river when unopened { force bet [50%] }'''
[solver]
storage = "f32"
[solver.stop]
max_iterations = 1000000000
check_every = 1000
[run]
threads = 1
"#;
    let body = serde_json::json!({ "configToml": config }).to_string();
    let (status, created) = daemon.post("/v1/runs", &body);
    assert_eq!(status, 200, "{created}");
    let run_id = created["runId"].as_str().unwrap();

    // A first progress row means the solver is past start-up and its
    // interrupt handler is installed.
    poll_until("the solve to report progress", || {
        let (_, run) = daemon.get(&format!("/v1/runs/{run_id}"));
        assert!(
            run["state"] == "queued" || run["state"] == "running",
            "{run}"
        );
        run["lastProgress"].is_object().then_some(())
    });

    let (status, cancelled) = daemon.post(&format!("/v1/runs/{run_id}/cancel"), "");
    assert_eq!(status, 200, "{cancelled}");
    let finished = daemon.await_terminal(run_id);
    assert_eq!(finished["state"], "canceled", "{finished}");
    assert_eq!(finished["resumable"], true, "{finished}");
    assert!(finished["progress"].as_u64().unwrap() < 1_000_000_000);
    assert_eq!(finished["completion"], "cancelled");
    let result: serde_json::Value =
        serde_json::from_slice(&std::fs::read(daemon.runs.join(run_id).join("run.json")).unwrap())
            .unwrap();
    assert_eq!(result["status"], "cancelled");
}

#[test]
fn audited_runs_inspect_one_preflop_artifact_view() {
    let daemon = Daemon::start(1);
    let (_, created) = daemon.post("/v1/runs", &config("inspect-preflop"));
    let run_id = created["runId"].as_str().unwrap();
    daemon.await_terminal(run_id);
    let path = format!("/v1/runs/{run_id}/inspect");
    assert_eq!(daemon.get(&format!("{path}/summary")).0, 409);
    std::fs::write(
        daemon.runs.join(run_id).join(runfiles::RUN_SOLUTION_FILE),
        b"stub artifact",
    )
    .unwrap();
    let (status, view) = daemon.get(&format!("{path}/node?node=raise+to+2.5%2Fcall&actor=SB"));
    assert_eq!(status, 200, "{view}");
    assert_eq!(
        view,
        serde_json::json!({"view": "node", "node": "raise to 2.5/call", "actor": "SB"})
    );
    assert_eq!(daemon.get(&format!("{path}/summary?node=root")).0, 400);
    assert_eq!(daemon.get(&format!("{path}/range?actor=SB")).0, 400);
}

#[test]
fn multiway_node_selectors_are_forwarded_and_p1_only_options_rejected() {
    let daemon = Daemon::start(1);
    let (_, created) = daemon.post("/v1/runs", &config("multiway-node"));
    let run_id = created["runId"].as_str().unwrap();
    daemon.await_terminal(run_id);
    // The stub echoes the selector; no valid artifact is needed to test routing.
    std::fs::write(
        daemon.runs.join(run_id).join("solution.mwsol"),
        b"placeholder",
    )
    .unwrap();
    for path in ["tree", "actions", "strategy", "range", "ev"] {
        let (status, body) = daemon.get(&format!("/v1/runs/{run_id}/solution/{path}?node=r2500c"));
        assert_eq!(status, 200, "{path}: {body}");
        assert_eq!(body["node"], "r2500c");
    }
    for path in [
        "tree?node=root&resolve=rivers",
        "tree?resolve=rivers",
        "tree?restOfStreet=true",
        "decision?resolve=rivers",
    ] {
        let (status, error) = daemon.get(&format!("/v1/runs/{run_id}/solution/{path}"));
        assert_eq!(status, 400, "{path}: {error}");
        assert_eq!(error["code"], "invalid-request");
    }
}

/// `resolve=rivers` lets the views answer river nodes a no-rivers run did
/// not store; without it they stay an export failure.
#[test]
fn postflop_solution_views_resolve_unstored_rivers_on_request() {
    let home = tempfile::tempdir().expect("temp home");
    let daemon = Daemon::start_with_solver(home.path(), 1, &real_solver());
    let config = r#"
schema = "solvers.nlh/v1"
[table]
players = 2
stack = 90
ante = 9
[spot]
line = "BTN c, BB x / BB x, BTN x"
board = "2c 7d 9h Js"
[ranges]
BB = "AsAh"
BTN = "KsKh"
[tree]
script = '''turn, river { replace bet [50%] replace raise [] }'''
[solver]
storage = "f32"
[solver.stop]
max_iterations = 2
check_every = 1
[run]
threads = 1
[output]
solution_streets = "no-rivers"
"#;
    let body = serde_json::json!({ "configToml": config }).to_string();
    let (status, created) = daemon.post("/v1/runs", &body);
    assert_eq!(status, 200, "{created}");
    let run_id = created["runId"].as_str().unwrap();
    let finished = daemon.await_terminal(run_id);
    assert_eq!(finished["state"], "completed", "{finished}");

    let base = format!("/v1/runs/{run_id}/solution");
    let (status, chance) = daemon.get(&format!("{base}/tree?node=xx"));
    assert_eq!(status, 200, "{chance}");
    let river = chance[0]["children"][0].as_str().unwrap();
    // The first dealt river card, by label path.
    let selector = format!("check/check/{}", chance[0]["actions"][0].as_str().unwrap());
    let (status, row) = daemon.get(&format!("{base}/tree?node={selector}"));
    assert_eq!(status, 200, "{row}");
    assert_eq!(row[0]["history"], river);
    assert_eq!(row[0]["stored"], false);

    let (status, error) = daemon.get(&format!("{base}/strategy?node={selector}"));
    assert_eq!(status, 500, "{error}");
    assert!(
        error["message"].as_str().unwrap().contains("no-rivers"),
        "{error}"
    );
    let (status, decision) = daemon.get(&format!("{base}/decision?node={selector}&resolve=rivers"));
    assert_eq!(status, 200, "{decision}");
    let rows = decision["strategy"].as_array().expect("strategy rows");
    assert_eq!(rows.len(), 1);
    assert_eq!(rows[0]["history"], river);
    assert_eq!(rows[0]["combo"], "AsAh");
    assert_eq!(
        decision["actions"].as_array().expect("action rows").len(),
        row[0]["actions"].as_array().unwrap().len()
    );
    let seats: Vec<_> = decision["ev"]
        .as_array()
        .expect("ev rows")
        .iter()
        .map(|value| {
            (
                value["seat"].as_str().unwrap(),
                value["combo"].as_str().unwrap(),
            )
        })
        .collect();
    assert_eq!(seats, [("oop", "AsAh"), ("ip", "KsKh")]);

    // restOfStreet: one re-solve also answers every river action node below.
    let (status, street) = daemon.get(&format!("{base}/tree?node={selector}&restOfStreet=true"));
    assert_eq!(status, 200, "{street}");
    let histories: Vec<&str> = street
        .as_array()
        .unwrap()
        .iter()
        .map(|row| row["history"].as_str().unwrap())
        .collect();
    assert!(histories.len() > 1, "{street}");
    let (status, subgame) = daemon.get(&format!(
        "{base}/decision?node={selector}&restOfStreet=true&resolve=rivers"
    ));
    assert_eq!(status, 200, "{subgame}");
    let mut covered: Vec<&str> = subgame["actions"]
        .as_array()
        .unwrap()
        .iter()
        .map(|row| row["history"].as_str().unwrap())
        .collect();
    covered.dedup();
    assert_eq!(covered, histories);

    for query in ["resolve=turns", "restOfStreet=yes"] {
        let (status, error) = daemon.get(&format!("{base}/strategy?node={selector}&{query}"));
        assert_eq!(status, 400, "{query}: {error}");
        assert_eq!(error["code"], "invalid-request");
    }
}

#[test]
fn solver_exit_before_manifest_is_reported_as_failed() {
    let daemon = Daemon::start(1);
    let (status, created) = daemon.post("/v1/runs", &config("EARLY_EXIT"));
    assert_eq!(status, 200, "{created}");
    let id = created["runId"].as_str().unwrap();
    let finished = daemon.await_terminal(id);
    assert_eq!(finished["state"], "failed", "{finished}");
}

#[test]
fn queued_resume_is_visible_cancellable_and_survives_restart() {
    let home = tempfile::tempdir().expect("temp home");
    let daemon = Daemon::start_in(home.path(), 1);
    let mut ids = Vec::new();
    for marker in ["resume-first", "resume-cancel"] {
        let (_, created) = daemon.post("/v1/runs", &config(marker));
        let id = created["runId"].as_str().unwrap().to_owned();
        assert_eq!(daemon.await_terminal(&id)["state"], "completed");
        let directory = daemon.runs.join(&id);
        let manifest_path = directory.join("manifest.json");
        let mut manifest: serde_json::Value =
            serde_json::from_slice(&std::fs::read(&manifest_path).unwrap()).unwrap();
        manifest["state"] = serde_json::json!("failed");
        std::fs::write(&manifest_path, serde_json::to_vec(&manifest).unwrap()).unwrap();
        std::fs::write(directory.join("checkpoint.ckpt"), b"stub checkpoint").unwrap();
        ids.push(id);
    }
    let (_, blocking) = daemon.post("/v1/runs", &config("WAIT_RELEASE"));
    assert_eq!(blocking["state"], "running");
    let blocking_dir = daemon.runs.join(blocking["runId"].as_str().unwrap());
    let blocking_pid = wait_for_running_manifest(&blocking_dir);
    for id in &ids {
        let (status, queued) = daemon.post(&format!("/v1/runs/{id}/resume"), "");
        assert_eq!(status, 200, "{queued}");
        assert_eq!(queued["state"], "queued", "{queued}");
        let (_, visible) = daemon.get(&format!("/v1/runs/{id}"));
        assert_eq!(visible["state"], "queued", "{visible}");
    }
    let (status, canceled) = daemon.post(&format!("/v1/runs/{}/cancel", ids[1]), "");
    assert_eq!(status, 200, "{canceled}");
    assert_eq!(canceled["state"], "canceled", "{canceled}");
    let resumed = daemon.runs.join(&ids[0]);
    let canceled_dir = daemon.runs.join(&ids[1]);
    drop(daemon);
    let restarted = Daemon::start_in(home.path(), 1);
    assert_eq!(
        restarted
            .get(&format!("/v1/runs/{}", blocking["runId"].as_str().unwrap()))
            .1["state"],
        "running"
    );
    assert_eq!(stub_invocations(&blocking_dir), [blocking_pid]);
    std::fs::write(blocking_dir.join("release"), b"").unwrap();
    assert_eq!(restarted.await_terminal(&ids[0])["state"], "completed");
    assert!(resumed.join("resumed").is_file());
    let (_, canceled) = restarted.get(&format!("/v1/runs/{}", ids[1]));
    assert_eq!(canceled["state"], "canceled", "{canceled}");
    assert!(!canceled_dir.join("resumed").exists());
    assert_eq!(stub_invocations(&blocking_dir), [blocking_pid]);
    assert_eq!(stub_invocations(&resumed).len(), 2);
    assert_eq!(stub_invocations(&canceled_dir).len(), 1);
}

#[test]
fn staged_stub_manifest_keeps_recovery_queue_visible() {
    let home = tempfile::tempdir().expect("temp home");
    let daemon = Daemon::start_in(home.path(), 1);
    let (_, blocking) = daemon.post("/v1/runs", &config("PAUSE_MANIFEST"));
    let blocking_id = blocking["runId"].as_str().unwrap().to_owned();
    let blocking_dir = daemon.runs.join(&blocking_id);
    poll_until("the stub to stage its manifest", || {
        blocking_dir.join("manifest-staged").is_file().then_some(())
    });
    let manifest: serde_json::Value =
        serde_json::from_slice(&std::fs::read(blocking_dir.join("manifest.json")).unwrap())
            .unwrap();
    assert_eq!(manifest["state"], "queued");
    let (_, waiting) = daemon.post("/v1/runs", &config("after-staged-manifest"));
    let waiting_id = waiting["runId"].as_str().unwrap().to_owned();
    assert_eq!(waiting["state"], "queued");
    drop(daemon);

    let restarted = Daemon::start_in(home.path(), 1);
    let (_, visible) = restarted.get(&format!("/v1/runs/{waiting_id}"));
    assert_eq!(visible["state"], "queued");
    std::fs::write(blocking_dir.join("publish-manifest"), b"").unwrap();
    assert_eq!(restarted.await_terminal(&waiting_id)["state"], "completed");
}

/// A queued run outlives the daemon that accepted it.
///
/// Its directory is the only record that it was accepted, so a restart has
/// to find it and start it. Otherwise "the daemon keeps no state" would
/// mean "the daemon forgets".
#[test]
fn a_restart_picks_up_a_run_that_was_still_queued() {
    let home = tempfile::tempdir().expect("temp home");
    let daemon = Daemon::start_in(home.path(), 1);
    let (_, blocking) = daemon.post("/v1/runs", &config("WAIT_ADOPT WAIT_RELEASE"));
    assert_eq!(blocking["state"], "running");
    let blocking_dir = daemon.runs.join(blocking["runId"].as_str().unwrap());
    poll_until("child to reach pre-adoption barrier", || {
        blocking_dir.join("before-adopt").is_file().then_some(())
    });
    let blocking_pid = stub_invocations(&blocking_dir)[0];
    let (_, waiting) = daemon.post("/v1/runs", &config("waits-for-a-restart"));
    assert_eq!(waiting["state"], "queued");
    let waiting_id = waiting["runId"].as_str().unwrap().to_string();

    // Restart over the same directory, then release any surviving child.
    drop(daemon);
    let restarted = Daemon::start_in(home.path(), 1);
    let (_, still_queued) = restarted.get(&format!("/v1/runs/{waiting_id}"));
    assert_eq!(still_queued["state"], "queued", "{still_queued}");
    assert_eq!(stub_invocations(&blocking_dir), [blocking_pid]);
    std::fs::write(blocking_dir.join("adopt"), b"").unwrap();
    assert_eq!(wait_for_running_manifest(&blocking_dir), blocking_pid);
    let (_, still_queued) = restarted.get(&format!("/v1/runs/{waiting_id}"));
    assert_eq!(still_queued["state"], "queued", "{still_queued}");
    std::fs::write(blocking_dir.join("release"), b"").unwrap();

    let recovered = restarted.await_terminal(&waiting_id);
    assert_eq!(recovered["state"], "completed");
    assert_eq!(stub_invocations(&blocking_dir), [blocking_pid]);
    assert_eq!(stub_invocations(&restarted.runs.join(&waiting_id)).len(), 1);
}

#[test]
fn audited_runs_recover_manifests_without_reading_progress() {
    let home = tempfile::tempdir().unwrap();
    let root = home.path().join("runs");
    let corrupt = root.join("a-corrupt-manifest");
    let queued = root.join("b-queued");
    let wrong_id = root.join("c-mismatched-id");
    std::fs::create_dir_all(&corrupt).unwrap();
    std::fs::write(corrupt.join(runfiles::RUN_MANIFEST_FILE), "malformed").unwrap();
    std::fs::create_dir_all(&wrong_id).unwrap();
    std::fs::create_dir_all(&queued).unwrap();
    std::fs::write(
        queued.join(runfiles::RUN_CONFIG_FILE),
        "schema = \"solvers.nlh/v1\"\n",
    )
    .unwrap();
    std::fs::write(queued.join(runfiles::RUN_PROGRESS_FILE), "malformed\n").unwrap();
    let mut manifest = runfiles::RunManifest::new(
        "b-queued",
        "hu-postflop",
        Some("solvers.nlh/v1".into()),
        "aa",
        vec!["solve".into()],
    );
    manifest.state = runfiles::RunState::Queued;
    manifest.write_atomic(&queued).unwrap();
    manifest.write_atomic(&wrong_id).unwrap();

    let daemon = Daemon::start_in(home.path(), 1);
    assert_eq!(daemon.await_terminal("b-queued")["state"], "completed");
    assert!(!wrong_id.join("stub-invocations").exists());
    for id in ["a-corrupt-manifest", "c-mismatched-id"] {
        let (status, error) = daemon.get(&format!("/v1/runs/{id}"));
        assert_eq!(status, 500, "{error}");
        assert_eq!(error["code"], "internal");
    }
    let (status, list) = daemon.get("/v1/runs");
    assert_eq!(status, 200, "{list}");
    assert_eq!(list["runs"][0]["runId"], "b-queued");
    assert_eq!(list["runs"].as_array().unwrap().len(), 1);
}

#[test]
fn recovered_queue_advances_in_fifo_order_without_requests() {
    let home = tempfile::tempdir().expect("temp home");
    let daemon = Daemon::start_in(home.path(), 1);
    let (_, blocking) = daemon.post("/v1/runs", &config("WAIT_RELEASE"));
    assert_eq!(blocking["state"], "running");
    let blocking_dir = daemon.runs.join(blocking["runId"].as_str().unwrap());
    let (_, first) = daemon.post("/v1/runs", &config("WAIT_RELEASE"));
    let (_, second) = daemon.post("/v1/runs", &config("after-release"));
    assert_eq!(first["state"], "queued");
    assert_eq!(second["state"], "queued");
    let first_id = first["runId"].as_str().unwrap().to_owned();
    let second_id = second["runId"].as_str().unwrap().to_owned();
    let first_dir = daemon.runs.join(&first_id);
    let second_dir = daemon.runs.join(&second_id);
    drop(daemon);
    let _restarted = Daemon::start_in(home.path(), 1);
    std::fs::write(blocking_dir.join("release"), b"").unwrap();

    let read_state = |directory: &Path| {
        let bytes = std::fs::read(directory.join("manifest.json")).ok()?;
        let manifest: serde_json::Value = serde_json::from_slice(&bytes).ok()?;
        Some(manifest["state"].as_str()?.to_owned())
    };
    poll_until("the first recovered run to start", || {
        (read_state(&first_dir).as_deref() == Some("running")).then_some(())
    });
    assert_eq!(read_state(&second_dir).as_deref(), Some("queued"));
    std::fs::write(first_dir.join("release"), b"").unwrap();
    poll_until(
        "the second recovered run to finish without requests",
        || (read_state(&second_dir).as_deref() == Some("completed")).then_some(()),
    );
    assert_eq!(read_state(&first_dir).as_deref(), Some("completed"));
    assert_eq!(stub_invocations(&blocking_dir).len(), 1);
    assert_eq!(stub_invocations(&first_dir).len(), 1);
    assert_eq!(stub_invocations(&second_dir).len(), 1);
}

#[test]
fn cancelling_a_queued_run_survives_restart() {
    let home = tempfile::tempdir().expect("temp home");
    let daemon = Daemon::start_in(home.path(), 1);
    let (_, blocking) = daemon.post("/v1/runs", &config("BLOCK"));
    assert_eq!(blocking["state"], "running");
    let config = "schema = \"solvers.nlh/v1\"\n[meta]\nname = \"Queued for cancel\"\n";
    let (_, waiting) = daemon.post(
        "/v1/runs",
        &serde_json::json!({"configToml": config}).to_string(),
    );
    assert_eq!(waiting["state"], "queued");
    let id = waiting["runId"].as_str().unwrap().to_string();
    let (_, queued) = daemon.get(&format!("/v1/runs/{id}"));
    assert_eq!(queued["gameKind"], "hu-postflop");
    assert_eq!(queued["configSchema"], "solvers.nlh/v1");
    assert_eq!(queued["display"]["name"], "Queued for cancel");
    assert_eq!(queued["configHash"], "a".repeat(64));
    let (status, canceled) = daemon.post(&format!("/v1/runs/{id}/cancel"), "");
    assert_eq!(status, 200);
    assert_eq!(canceled["state"], "canceled");
    assert_eq!(canceled["resumable"], false);
    for field in ["gameKind", "configSchema", "configHash", "display"] {
        assert_eq!(canceled[field], queued[field], "{field} changed");
    }
    let manifest_path = daemon.runs.join(&id).join("manifest.json");
    let manifest: serde_json::Value =
        serde_json::from_slice(&std::fs::read(&manifest_path).unwrap()).unwrap();
    assert_eq!(manifest["state"], "canceled");
    assert!(manifest["finishedUnixMs"].is_number());
    let (_, summary) = daemon.get(&format!("/v1/runs/{id}"));
    assert_eq!(summary["state"], "canceled");
    let (_, list) = daemon.get("/v1/runs");
    assert!(
        list["runs"]
            .as_array()
            .unwrap()
            .iter()
            .any(|run| run["runId"] == id
                && run["state"] == "canceled"
                && run["resumable"] == false)
    );
    drop(daemon);
    let restarted = Daemon::start_in(home.path(), 1);
    let (_, summary) = restarted.get(&format!("/v1/runs/{id}"));
    assert_eq!(summary["state"], "canceled");
    assert_eq!(summary["resumable"], false);
    let manifest: serde_json::Value =
        serde_json::from_slice(&std::fs::read(manifest_path).unwrap()).unwrap();
    assert_eq!(manifest["state"], "canceled");
}

#[test]
#[ignore = "requires release Preflop solver and prebuilt trunk tables"]
fn trunk_solution_views_use_real_cli() {
    let home = tempfile::tempdir().expect("temp home");
    let daemon = Daemon::start_with_solver(home.path(), 1, &real_solver());
    let config = r#"
schema = "solvers.nlh/v1"
[table]
players = 3
stack = 10
[tree]
script = 'flop, turn, river { checkdown }'
[solver.stop]
max_iterations = 2
check_every = 1
[solver.leaves]
first_pass_iterations = 1
boards = 2
eval_boards = 2
[run]
threads = 1
"#;
    let body = serde_json::json!({ "configToml": config }).to_string();
    let (status, created) = daemon.post("/v1/runs", &body);
    assert_eq!(status, 200, "{created}");
    let run_id = created["runId"].as_str().unwrap();
    let finished = daemon.await_terminal(run_id);
    assert_eq!(finished["state"], "completed", "{finished}");
    assert!(daemon.runs.join(run_id).join("solution.mwsol").is_file());
    assert!(finished["lastProgress"]["nash_conv"].is_number());
    let base = format!("/v1/runs/{run_id}/solution");
    let (status, decision) = daemon.get(&format!("{base}/decision?node=root"));
    assert_eq!(status, 200, "{decision}");
    for view in ["tree", "actions", "strategy", "ev", "range"] {
        let (status, result) = daemon.get(&format!("{base}/{view}?node=root"));
        assert_eq!(status, 200, "{view}: {result}");
        assert_eq!(decision[view], result);
    }
    for query in ["format=csv", "resolve=rivers", "restOfStreet=true"] {
        let (status, result) = daemon.get(&format!("{base}/decision?{query}"));
        assert_eq!(status, 400, "{query}: {result}");
        assert_eq!(result["code"], "invalid-request");
    }
    let (status, result) = daemon.get(&format!("{base}/summary"));
    assert_eq!(status, 200, "{result}");
    let (status, result) = daemon.get(&format!("/v1/runs/{run_id}/inspect/summary"));
    assert_eq!(status, 200, "{result}");
}

/// Exercises the real P2 child rather than the process-orchestration stub.
#[test]
#[ignore = "requires release Preflop solver and prebuilt trunk tables"]
fn trunk_run_progress_views_and_cancellation() {
    let home = tempfile::tempdir().expect("temp home");
    let daemon = Daemon::start_with_solver(home.path(), 1, &real_solver());
    let config = r#"
schema = "solvers.nlh/v1"
[table]
players = 3
stack = 10
[tree]
script = 'flop, turn, river { checkdown }'
[solver.stop]
max_iterations = 1000000000
check_every = 1
[solver.leaves]
first_pass_iterations = 1
boards = 2
eval_boards = 2
[run]
threads = 1
"#;
    let body = serde_json::json!({ "configToml": config }).to_string();
    let (status, created) = daemon.post("/v1/runs", &body);
    assert_eq!(status, 200, "{created}");
    let run_id = created["runId"].as_str().unwrap();
    poll_until("trunk progress", || {
        let (_, run) = daemon.get(&format!("/v1/runs/{run_id}"));
        assert!(
            run["state"] == "queued" || run["state"] == "running",
            "{run}"
        );
        run["lastProgress"].is_object().then_some(())
    });
    let (status, cancelled) = daemon.post(&format!("/v1/runs/{run_id}/cancel"), "");
    assert_eq!(status, 200, "{cancelled}");
    let finished = daemon.await_terminal(run_id);
    assert_eq!(finished["state"], "canceled", "{finished}");
    assert_eq!(finished["resumable"], true, "{finished}");
    assert!(finished["lastProgress"]["nash_conv"].is_number());
    assert!(daemon.runs.join(run_id).join("checkpoint.mwckpt").is_file());
}
