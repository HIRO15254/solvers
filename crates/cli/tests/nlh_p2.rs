//! Preflop CLI validation and the saved run lifecycle.

mod common;

use std::path::{Path, PathBuf};
use std::process::{Command, Output};

fn root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../..")
}
fn text(p: &Path) -> &str {
    p.to_str().unwrap()
}
fn cli(args: &[&str]) -> Output {
    Command::new(env!("CARGO_BIN_EXE_solvers"))
        .args(args)
        .output()
        .unwrap()
}
fn ok(args: &[&str]) -> Output {
    let output = cli(args);
    assert!(
        output.status.success(),
        "{args:?}: {}",
        String::from_utf8_lossy(&output.stderr)
    );
    output
}
fn json(args: &[&str]) -> serde_json::Value {
    serde_json::from_slice(&ok(args).stdout).unwrap()
}

#[test]
fn wrapped_spot_error_is_an_input_exit() {
    let error = anyhow::Error::new(spot::SpotError::new(
        spot::Code::NLH003,
        "solver",
        "invalid setting",
    ))
    .context("validating input");
    assert_eq!(cli::error_exit_code(&error), 2);
}

fn rejects_flag(args: &[&str], flag: &str) {
    let output = cli(args);
    let stderr = String::from_utf8_lossy(&output.stderr);
    assert_eq!(output.status.code(), Some(2), "{args:?}: {stderr}");
    assert!(stderr.contains(flag), "{args:?}: {stderr}");
}

#[test]
fn inspect_rejects_postflop_flags_on_either_preflop_artifact_input() {
    let dir = tempfile::tempdir().unwrap();
    let solution = dir.path().join(runfiles::RUN_SOLUTION_FILE);
    common::write_uniform_trunk_solution(&solution, common::PREFLOP);
    for input in [text(dir.path()), text(&solution)] {
        rejects_flag(
            &[
                "inspect",
                input,
                "--iterations",
                "5",
                "--target-nash-conv",
                "0.1",
            ],
            "--iterations",
        );
        for (flag, value) in [
            ("--target-nash-conv", "0.1"),
            ("--river-iterations", "500"),
            ("--river-target", "0.1"),
        ] {
            rejects_flag(&["inspect", input, flag, value], flag);
        }
        assert_eq!(json(&["inspect", input])["node"]["actor"], "BTN");
    }
}

#[test]
fn inspect_evaluation_overrides_require_the_root_ev_view_of_a_run_directory() {
    let dir = tempfile::tempdir().unwrap();
    let solution = dir.path().join(runfiles::RUN_SOLUTION_FILE);
    common::write_uniform_trunk_solution(&solution, common::PREFLOP);
    for (input, view, node, flag, value) in [
        (dir.path(), "strategy", "root", "--seed", "7"),
        (dir.path(), "strategy", "root", "--eval-boards", "2"),
        (dir.path(), "ev", "f", "--seed", "7"),
        (&solution, "ev", "root", "--eval-boards", "2"),
        (&solution, "ev", "root", "--actor", "BTN"),
        (&solution, "range", "root", "--actor", "BTN"),
        (&solution, "summary", "root", "--node", "root"),
    ] {
        let mut args = vec!["inspect", text(input), "--view", view];
        if flag != "--node" {
            args.extend(["--node", node]);
        }
        args.extend([flag, value]);
        rejects_flag(&args, flag);
    }
    assert!(json(&["inspect", text(&solution), "--view", "summary"])["nodes"].is_number());
}

#[test]
fn preflop_export_and_evaluate_reject_inapplicable_flags_before_opening_the_file() {
    let dir = tempfile::tempdir().unwrap();
    let missing = dir.path().join("missing.mwsol");
    let path = text(&missing);
    for (flag, args) in [
        ("--resolve-rivers", &["--resolve-rivers"][..]),
        ("--rest-of-street", &["--rest-of-street"][..]),
        (
            "--river-iterations",
            &["--resolve-rivers", "--river-iterations", "500"][..],
        ),
        (
            "--river-target",
            &["--resolve-rivers", "--river-target", "0.1"][..],
        ),
    ] {
        let mut command = vec!["export", path, "strategy"];
        command.extend_from_slice(args);
        rejects_flag(&command, flag);
    }
    rejects_flag(&["export", path, "lock"], "lock");
    rejects_flag(
        &["export", path, "decision", "--format", "csv"],
        "--format must be json",
    );
    for (flag, value) in [("--seed", "0"), ("--eval-boards", "2")] {
        rejects_flag(&["evaluate", path, flag, value], flag);
    }
    common::write_uniform_trunk_solution(&missing, common::PREFLOP);
    assert!(json(&["evaluate", path])["stored_evaluation"].is_object());
}

#[test]
fn evaluate_directory_uses_the_checkpoint_even_with_an_unreadable_solution() {
    let dir = tempfile::tempdir().unwrap();
    std::fs::write(dir.path().join(runfiles::RUN_SOLUTION_FILE), b"unreadable").unwrap();

    let output = cli(&["evaluate", text(dir.path())]);
    let stderr = String::from_utf8_lossy(&output.stderr);
    let missing_checkpoint = std::fs::File::open(dir.path().join(runfiles::RUN_CHECKPOINT_FILE))
        .unwrap_err()
        .to_string();
    assert_eq!(output.status.code(), Some(1), "{stderr}");
    assert!(stderr.contains(&missing_checkpoint), "{stderr}");
}

#[test]
fn p2_validation_effective_resources_types_and_preflight_before_directory() {
    let dir = tempfile::tempdir().unwrap();
    let config =
        root().join("crates/mw-preflop/tests/fixtures/preflop_multiway_v1_production_smoke.toml");
    let effective = dir.path().join("effective.toml");
    let value = json(&[
        "validate",
        text(&config),
        "--format",
        "json",
        "--resources",
        "--show-effective",
        "--write-effective",
        text(&effective),
    ]);
    assert_eq!(value["product"], "MultiwayPreflop");
    assert_eq!(value["gameKind"], "mw-preflop");
    assert_eq!(value["table"]["firstActor"], "BTN");
    assert_eq!(value["ranges"][0]["combos"], 1326);
    assert_eq!(value["schema"], "solvers.nlh/v1");
    let effective_hash = runfiles::config_hash(&std::fs::read(&effective).unwrap());
    assert_eq!(
        value["configHash"],
        runfiles::config_hash_hex(&effective_hash)
    );
    assert_eq!(value["resources"]["withinLimit"], true);
    assert_eq!(value["ruleHitStatus"], "not-checked");
    assert!(value["resources"]["memoryEstimateBytes"].as_u64().unwrap() > 0);
    assert_eq!(
        value["effectiveConfig"]["solver"]["stop"]["max_iterations"],
        1
    );
    let effective2 = dir.path().join("effective2.toml");
    let human = ok(&[
        "validate",
        text(&effective),
        "--show-effective",
        "--write-effective",
        text(&effective2),
    ]);
    assert!(String::from_utf8_lossy(&human.stdout).contains("product=Preflop"));
    assert!(String::from_utf8_lossy(&human.stdout).contains("rule hits: not-checked"));
    assert!(
        String::from_utf8_lossy(&human.stdout)
            .contains("unused tree rules are not checked for preflop configs")
    );
    assert_eq!(
        std::fs::read(&effective).unwrap(),
        std::fs::read(effective2).unwrap()
    );
    let out = dir.path().join("refused");
    let failed = cli(&["solve", text(&config), "--out", text(&out), "--memory", "1"]);
    assert_eq!(
        failed.status.code(),
        Some(75),
        "{}",
        String::from_utf8_lossy(&failed.stderr)
    );
    assert!(!out.exists());
    let input = dir.path().join("input.toml");
    for (extra, code, key) in [
        ("solver = 2", "NLH002", "solver"),
        ("output = 2", "NLH002", "output"),
        (
            "[solver.stop]\ntarget = '0.05'",
            "NLH003",
            "solver.stop.target",
        ),
        (
            "[solver.leaves]\nboards = '2'",
            "NLH002",
            "solver.leaves.boards",
        ),
        (
            "[solver.leaves]\nlevels = 3",
            "NLH003",
            "solver.leaves.levels",
        ),
        #[cfg(feature = "research")]
        (
            "[output]\nprobability_encoding = []",
            "NLH002",
            "output.probability_encoding",
        ),
        (
            "[output]\naction_ev = 'false'",
            "NLH002",
            "output.action_ev",
        ),
        (
            "[solver.stop]\nmax_iterations = 0",
            "NLH003",
            "solver.stop.max_iterations",
        ),
        (
            "[solver]\nstorage = 'f32'",
            "NLH002",
            "this spot is solved by the Preflop solver",
        ),
    ] {
        let (root_keys, sections) = if extra.starts_with('[') {
            ("", extra)
        } else {
            (extra, "")
        };
        std::fs::write(&input, format!("schema = 'solvers.nlh/v1'\n{root_keys}\n[table]\nplayers = 3\nstack = 2\n{sections}\n")).unwrap();
        let error = cli(&["validate", text(&input)]);
        let stderr = String::from_utf8_lossy(&error.stderr);
        assert!(!error.status.success());
        assert!(stderr.contains(code) && stderr.contains(key), "{stderr}");
    }
}

#[test]
fn p2_suit_asymmetry_warns_before_showdown_tables_are_needed() {
    let dir = tempfile::tempdir().unwrap();
    let config = dir.path().join("input.toml");
    let run = dir.path().join("run");
    let raw = common::PREFLOP.replace("BTN = 'AA,KK,QQ'", "BTN = 'AhKh'");
    std::fs::write(&config, raw).unwrap();

    let warning = "range BTN: suit-asymmetric AKs (0..1), using class mean";
    let check_stderr = |result: &Output| {
        let stderr = String::from_utf8_lossy(&result.stderr);
        assert_eq!(
            stderr
                .lines()
                .filter(|line| line.contains("suit-asymmetric"))
                .collect::<Vec<_>>(),
            [format!("warning: {warning}")],
        );
    };
    check_stderr(&ok(&["validate", text(&config)]));
    let result = ok(&["validate", text(&config), "--format", "json"]);
    check_stderr(&result);
    let value: serde_json::Value = serde_json::from_slice(&result.stdout).unwrap();
    assert!(
        value["warnings"]
            .as_array()
            .unwrap()
            .iter()
            .any(|value| value == warning)
    );

    let result = cli(&["solve", text(&config), "--out", text(&run), "--memory", "1"]);
    assert_eq!(
        result.status.code(),
        Some(75),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    check_stderr(&result);
    assert!(!run.exists());
}

#[test]
fn p2_rounding_warning_reaches_both_validation_formats_once() {
    let dir = tempfile::tempdir().unwrap();
    let input = dir.path().join("input.toml");
    let effective = dir.path().join("effective.toml");
    std::fs::write(&input, "schema = 'solvers.nlh/v1'\n[table]\nplayers = 3\nstack = 2.0004\n[tree]\nscript = 'preflop when players == 9 { add raise [a] }'\n").unwrap();
    for resources in [false, true] {
        let mut args = vec![
            "validate",
            text(&input),
            "--format",
            "json",
            "--write-effective",
            text(&effective),
        ];
        if resources {
            args.push("--resources");
        }
        let value = json(&args);
        let warnings = value["warnings"].as_array().unwrap();
        let rounded: Vec<_> = warnings
            .iter()
            .filter_map(|w| w.as_str())
            .filter(|w| w.contains("table.stack"))
            .collect();
        assert_eq!(rounded.len(), 1, "{warnings:?}");
        assert!(rounded[0].contains("2.0004"), "{}", rounded[0]);
        assert!(
            rounded[0].contains("2000") && rounded[0].contains("nearest"),
            "{}",
            rounded[0]
        );
        let expected = "unused tree rules are not checked for preflop configs";
        assert!(
            warnings
                .iter()
                .any(|w| w.as_str().unwrap().contains(expected))
        );
        let mut human_args = vec!["validate", text(&input)];
        if resources {
            human_args.push("--resources");
        }
        let human = ok(&human_args);
        let human = String::from_utf8_lossy(&human.stdout);
        assert_eq!(
            human.matches(&format!("warning: {}", rounded[0])).count(),
            1
        );
    }
    let effective_value: toml::Value =
        toml::from_str(&std::fs::read_to_string(&effective).unwrap()).unwrap();
    assert_eq!(effective_value["table"]["stack"].as_str(), Some("2000c"));
    assert_eq!(effective_value["table"]["sb"].as_str(), Some("500c"));
    let normalized = json(&["validate", text(&effective), "--format", "json"]);
    assert!(
        !normalized["warnings"]
            .as_array()
            .unwrap()
            .iter()
            .any(|w| w.as_str().unwrap().contains("table.stack"))
    );
}

#[cfg(unix)]
#[test]
#[ignore = "spawns and signals a solve; requires prebuilt trunk tables and release acceptance"]
fn a_cancelled_preflop_solve_publishes_the_final_evaluation() {
    use std::io::BufRead;
    use std::process::Stdio;
    use std::sync::mpsc;
    use std::time::{Duration, Instant};

    let dir = tempfile::tempdir().unwrap();
    let config = dir.path().join("config.toml");
    let raw = std::fs::read_to_string(
        root().join("crates/mw-preflop/tests/fixtures/preflop_multiway_v1_production_smoke.toml"),
    )
    .unwrap()
    .replace("max_iterations = 1", "max_iterations = 1000000");
    std::fs::write(&config, raw).unwrap();
    let run = dir.path().join("run");
    let mut child = Command::new(env!("CARGO_BIN_EXE_solvers"))
        .args(["solve", text(&config), "--out", text(&run)])
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    let stdout = child.stdout.take().unwrap();
    let (send, recv) = mpsc::channel();
    let progress = std::thread::spawn(move || {
        for line in std::io::BufReader::new(stdout)
            .lines()
            .map_while(Result::ok)
        {
            if line.starts_with("iter=1 ") {
                let _ = send.send(());
            }
        }
    });
    if let Err(error) = recv.recv_timeout(Duration::from_secs(120)) {
        let _ = child.kill();
        let status = child.wait().unwrap();
        panic!("solve did not report iteration 1: {error}; {status}");
    }
    assert_eq!(
        unsafe { libc::kill(child.id() as libc::pid_t, libc::SIGINT) },
        0
    );
    let deadline = Instant::now() + Duration::from_secs(120);
    let status = loop {
        if let Some(status) = child.try_wait().unwrap() {
            break status;
        }
        if Instant::now() >= deadline {
            let _ = child.kill();
            let _ = child.wait();
            panic!("solve did not exit after SIGINT");
        }
        std::thread::sleep(Duration::from_millis(50));
    };
    assert_eq!(status.code(), Some(130));
    progress.join().unwrap();

    let result: serde_json::Value =
        serde_json::from_slice(&std::fs::read(run.join(runfiles::RUN_RESULT_FILE)).unwrap())
            .unwrap();
    assert_eq!(result["status"], "cancelled");
    assert!(result["evaluation"]["nash_conv"].is_number());
    let last_progress: serde_json::Value = serde_json::from_str(
        std::fs::read_to_string(run.join(runfiles::RUN_PROGRESS_FILE))
            .unwrap()
            .lines()
            .last()
            .unwrap(),
    )
    .unwrap();
    assert_eq!(last_progress["iteration"], result["iterations"]);
    let solution = run.join(runfiles::RUN_SOLUTION_FILE);
    let summary = json(&["export", text(&solution), "summary"]);
    assert_eq!(summary["action_ev"], true);
    assert!(run.join(runfiles::RUN_CHECKPOINT_FILE).is_file());
}

#[test]
#[ignore = "requires prebuilt trunk tables; run explicitly with --release --ignored"]
fn fixed_seed_smoke_resume_and_inspect_lifecycle() {
    let dir = tempfile::tempdir().unwrap();
    let config =
        root().join("crates/mw-preflop/tests/fixtures/preflop_multiway_v1_production_smoke.toml");
    let run = dir.path().join("partial");
    ok(&[
        "solve",
        text(&config),
        "--out",
        text(&run),
        "--threads",
        "1",
    ]);
    let resumed = dir.path().join("resumed");
    let rejected = cli(&[
        "resume",
        text(&run),
        "--out",
        text(&resumed),
        "--stop-target",
        "0.05",
    ]);
    let reason = String::from_utf8_lossy(&rejected.stderr);
    assert_eq!(rejected.status.code(), Some(2), "{reason}");
    assert!(
        reason.contains("solver.stop.target: expected a positive plain-decimal target: cash N%pot or Nbb, tournament N%prizes or Nprizes"),
        "{reason}"
    );
    assert!(!resumed.exists());

    ok(&[
        "resume",
        text(&run),
        "--out",
        text(&resumed),
        "--max-iterations",
        "3",
        "--threads",
        "1",
    ]);
    // `solve` takes the iteration ceiling from the config; only `resume` overrides it.
    let direct_config = dir.path().join("direct.toml");
    let fixture = std::fs::read_to_string(&config).unwrap();
    assert!(fixture.contains("max_iterations = 1"));
    std::fs::write(
        &direct_config,
        fixture.replace("max_iterations = 1", "max_iterations = 3"),
    )
    .unwrap();
    let direct = dir.path().join("direct");
    ok(&[
        "solve",
        text(&direct_config),
        "--out",
        text(&direct),
        "--threads",
        "1",
    ]);
    let sol = resumed.join("solution.mwsol");
    let direct_sol = direct.join("solution.mwsol");
    for view in ["strategy", "range", "ev", "tree", "actions"] {
        assert_eq!(
            ok(&["export", text(&sol), view]).stdout,
            ok(&["export", text(&direct_sol), view]).stdout,
            "{view}"
        );
    }
    let compare = json(&["compare", text(&sol), text(&sol)]);
    assert!(compare.is_object());
    let summary = |path: &Path| {
        let mut value = json(&["export", text(path), "summary"]);
        assert!(value.as_object_mut().unwrap().remove("wall_secs").is_some());
        assert!(
            value["trunk"]["evaluation"]
                .as_object_mut()
                .unwrap()
                .remove("seconds")
                .is_some()
        );
        value
    };
    assert_eq!(summary(&sol), summary(&direct_sol));
    let evaluated = json(&[
        "evaluate",
        text(&resumed),
        "--eval-boards",
        "2",
        "--seed",
        "7",
    ]);
    assert!(evaluated["nash_conv"].is_number());
    let inspected = json(&["inspect", text(&sol), "--node", "root", "--view", "ev"]);
    assert!(inspected["stored_evaluation"].is_object());
    let manifest = json(&["status", text(&resumed), "--format", "json"]);
    assert!(manifest.to_string().contains("mw-preflop"));
    ok(&["runs", "ls", text(dir.path()), "--format", "json"]);
    let watched = ok(&[
        "watch",
        text(&resumed),
        "--format",
        "json",
        "--poll-secs",
        "0.05",
    ]);
    assert!(String::from_utf8_lossy(&watched.stdout).contains("completed"));
    let effective = std::fs::read_to_string(resumed.join("run.toml")).unwrap();
    let artifact = mw_preflop::mwsol::MwSolReader::open(&sol).unwrap();
    assert_eq!(artifact.metadata().config_toml, effective);
    let (checkpoint, _) =
        mw_preflop::checkpoint::TrunkCheckpoint::open(&resumed.join("checkpoint.mwckpt")).unwrap();
    assert_eq!(checkpoint.config_toml, effective);
}

#[test]
fn resume_rejects_an_edited_bb_chip_scale_before_forking() {
    use mw_preflop::checkpoint::{TrunkCheckpoint, TrunkCheckpointMetadata, TrunkCheckpointPhase};

    let temp = tempfile::tempdir().unwrap();
    let run = temp.path().join("source");
    std::fs::create_dir(&run).unwrap();
    let raw =
        "schema = 'solvers.nlh/v1'\n[table]\nplayers = 3\nbb_chips = 3\nsb = '1c'\nstack = '60c'\n";
    let config = run.join(runfiles::RUN_CONFIG_FILE);
    let edited = raw.replace("bb_chips = 3", "bb_chips = 6");
    std::fs::write(&config, &edited).unwrap();
    let checkpoint = run.join(runfiles::RUN_CHECKPOINT_FILE);
    TrunkCheckpoint::write_atomic(
        &checkpoint,
        &TrunkCheckpointMetadata {
            method: "trunk-dcfr".into(),
            config_toml: raw.into(),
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

    let fork = temp.path().join("fork");
    let rejected = cli(&["resume", text(&run), "--out", text(&fork)]);
    let diagnostic = String::from_utf8_lossy(&rejected.stderr);
    assert_eq!(rejected.status.code(), Some(3), "{diagnostic}");
    assert!(diagnostic.contains("table.bb_chips"), "{diagnostic}");
    assert!(!fork.exists());
    assert_eq!(std::fs::read_to_string(config).unwrap(), edited);
}

#[test]
fn validate_rejects_deleted_preflop_keys() {
    let dir = tempfile::tempdir().unwrap();
    let input = dir.path().join("input.toml");
    std::fs::write(
        &input,
        "schema = 'solvers.nlh/v1'\n[table]\nplayers = 3\nstack = 2\n\
         [solver]\nkind = 'trunk'\n[solver.values]\ntwo_way = 'joint'\nfour_plus = 'checkdown'\n",
    )
    .unwrap();
    let failed = cli(&["validate", text(&input)]);
    let stderr = String::from_utf8_lossy(&failed.stderr);
    assert_eq!(failed.status.code(), Some(2), "{stderr}");
    assert!(stderr.contains("NLH002: solver.kind:"), "{stderr}");
    assert!(stderr.contains("removed in 1.0.0"), "{stderr}");
    for extra in [
        "also delete",
        "solver.values.two_way",
        "solver.values.four_plus",
    ] {
        assert!(stderr.contains(extra), "{stderr}");
    }
}

#[test]
fn removed_method_flags_are_unknown_arguments() {
    for (command, flag) in [
        ("resume", "--max-sweeps"),
        ("resume", "--evaluation-samples"),
        ("resume", "--evaluation-cadence"),
        ("inspect", "--samples"),
        ("inspect", "--br-traversals"),
        ("evaluate", "--samples"),
        ("evaluate", "--br-traversals"),
    ] {
        let failed = cli(&[command, "nonexistent", flag, "2"]);
        let stderr = String::from_utf8_lossy(&failed.stderr);
        assert_eq!(failed.status.code(), Some(2), "{stderr}");
        assert!(
            stderr.contains(&format!("unexpected argument '{flag}'")),
            "{command}: {stderr}"
        );
    }
}

#[test]
fn public_tree_input_errors_are_typed_for_every_command() {
    let dir = tempfile::tempdir().unwrap();
    let input = dir.path().join("input.toml");
    let out = dir.path().join("run");
    for (players, stack, script, expected) in [
        (
            2,
            100,
            "preflop { force raise [] }",
            "tree rules leave an empty action menu on Preflop for BTN",
        ),
        (
            3,
            100,
            "preflop { force raise [] }",
            "tree rules leave an empty action menu on Preflop for BTN",
        ),
        (
            2,
            3000,
            "preflop { replace raise [min] }",
            "exceeds the maximum tree depth of 512",
        ),
        (
            2,
            3000,
            "preflop { replace raise [a] } flop { replace bet [min] replace raise [min] }",
            "on Flop exceeds the maximum tree depth of 512",
        ),
        (
            2,
            100,
            "preflop { replace raise [min] } flop { force bet [] }",
            "tree rules leave an empty action menu on Flop for BB",
        ),
    ] {
        std::fs::write(&input, format!("schema = 'solvers.nlh/v1'\n[table]\nplayers = {players}\nstack = {stack}\n[tree]\nscript = '{script} turn, river {{ checkdown }}'\n[solver.values]\nthree_way = 'checkdown'\n")).unwrap();
        for args in [
            vec!["validate", text(&input)],
            vec!["validate", text(&input), "--resources"],
            vec!["solve", text(&input), "--out", text(&out)],
        ] {
            let result = cli(&args);
            let err = String::from_utf8_lossy(&result.stderr);
            assert_eq!(result.status.code(), Some(2), "{script}: {args:?}: {err}");
            assert!(err.contains("NLH003: tree:"), "{err}");
            assert!(err.contains(expected), "{err}");
            assert!(!out.exists());
        }
    }
}

#[test]
fn shared_stop_diagnostics_and_common_icm_metadata() {
    let dir = tempfile::tempdir().unwrap();
    let input = dir.path().join("input.toml");
    let base = "schema = 'solvers.nlh/v1'\n[table]\nplayers = 2\nstack = 3\n[tree]\nscript = 'preflop { replace raise [a] } flop, turn, river { checkdown }'\n";
    for (setting, expected) in [
        (
            "check_every = 'foo'",
            "NLH002: solver.stop.check_every: expected a positive integer or the string \"auto\"",
        ),
        (
            "check_every = -5",
            "NLH003: solver.stop.check_every: must be positive",
        ),
        (
            "target = 0.05",
            "NLH002: solver.stop.target: wrong TOML type",
        ),
        (
            "target = '1e-2bb'",
            "NLH003: solver.stop.target: expected a positive plain-decimal target: cash N%pot or Nbb, tournament N%prizes or Nprizes",
        ),
        (
            "target = '+0.05bb'",
            "NLH003: solver.stop.target: expected a positive plain-decimal target: cash N%pot or Nbb, tournament N%prizes or Nprizes",
        ),
        (
            "max_iterations = 'foo'",
            "NLH002: solver.stop.max_iterations: wrong TOML type",
        ),
    ] {
        std::fs::write(&input, format!("{base}[solver.stop]\n{setting}\n")).unwrap();
        let result = cli(&["validate", text(&input)]);
        assert_eq!(result.status.code(), Some(2));
        assert!(String::from_utf8_lossy(&result.stderr).contains(expected));
    }
    std::fs::write(&input, base).unwrap();
    let value = json(&["validate", text(&input), "--format", "json"]);
    assert_eq!(value["icm"], serde_json::Value::Null);
    assert!(
        value["warnings"]
            .as_array()
            .unwrap()
            .iter()
            .any(|v| v == "no stop target: runs until max_iterations or max_time")
    );
}

#[test]
fn icm_metadata_matches_calculator_for_both_products() {
    let dir = tempfile::tempdir().unwrap();
    let input = dir.path().join("icm.toml");
    for product in ["hu-postflop", "mw-preflop"] {
        let raw =
            std::fs::read_to_string(root().join(format!("examples/{product}/tournament_icm.toml")))
                .unwrap();
        for field in [3, 16] {
            let mut doc: toml::Value = raw.parse().unwrap();
            let players = doc["table"]["players"].as_integer().unwrap() as usize;
            doc["economics"].as_table_mut().unwrap().insert(
                "outside_field".into(),
                toml::Value::Array(vec![toml::Value::Integer(10); field - players]),
            );
            let mut payouts = vec![toml::Value::Integer(0); field];
            payouts[0] = toml::Value::Integer(100);
            payouts[1] = toml::Value::Integer(60);
            doc["economics"]["payouts"] = toml::Value::Array(payouts);
            std::fs::write(&input, toml::to_string(&doc).unwrap()).unwrap();
            let value = json(&["validate", text(&input), "--format", "json"]);
            assert_eq!(value["icm"]["fieldPlayers"], field);
            assert_eq!(value["icm"]["paidPlaces"], 2);
            assert_eq!(
                value["icm"]["mode"],
                if field == 3 { "exact" } else { "quadrature" }
            );
            if field == 3 {
                assert!(value["icm"]["quadratureNodes"].is_null());
            } else {
                assert!(value["icm"]["quadratureNodes"].as_u64().unwrap() > 0);
            }
            let human = ok(&["validate", text(&input)]);
            assert!(String::from_utf8_lossy(&human.stdout).contains(&format!(
                "economics: tournament ICM table players={players} field players={field}"
            )));
        }
    }
}
