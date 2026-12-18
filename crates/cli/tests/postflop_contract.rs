use std::path::Path;
use std::process::{Command, Output};

const CONFIG: &str = r#"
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
max_iterations = 20
check_every = 5
[run]
threads = 1
"#;

fn invoke(args: &[&str]) -> Output {
    Command::new(env!("CARGO_BIN_EXE_solvers"))
        .args(args)
        .output()
        .expect("execute solvers")
}

fn ok(args: &[&str]) -> Output {
    let output = invoke(args);
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    output
}

fn solve(config: &str, directory: &Path) -> std::path::PathBuf {
    let input = directory.join("config.toml");
    std::fs::write(&input, config).unwrap();
    let run = directory.join("run");
    ok(&[
        "solve",
        input.to_str().unwrap(),
        "--out",
        run.to_str().unwrap(),
    ]);
    run
}

#[test]
fn legacy_solution_versions_are_rejected_with_resolve_guidance() {
    let directory = tempfile::tempdir().unwrap();
    let run = solve(CONFIG, directory.path());
    let bytes = std::fs::read(run.join("solution.sol")).unwrap();
    for version in [4u16, 5, 6] {
        let path = directory.path().join(format!("v{version}.sol"));
        let mut legacy = bytes.clone();
        legacy[8..10].copy_from_slice(&version.to_le_bytes());
        std::fs::write(&path, legacy).unwrap();
        let output = invoke(&["export", path.to_str().unwrap(), "summary"]);
        assert!(!output.status.success());
        let error = String::from_utf8_lossy(&output.stderr);
        assert!(error.contains("re-solve"), "{error}");
    }
    let output = invoke(&["upgrade", "--help"]);
    assert!(!output.status.success());
}

#[test]
fn relock_round_trip_and_input_errors() {
    let directory = tempfile::tempdir().unwrap();
    let run = solve(
        &CONFIG.replace("force bet", "replace bet"),
        directory.path(),
    );
    let source = run.to_str().unwrap();
    let quick = ["--node", "x", "--strategy", "check=1"];
    let mut print_args = vec!["relock", source, "--print-config"];
    print_args.extend(quick);
    let printed = ok(&print_args);
    let config = String::from_utf8(printed.stdout).unwrap();
    let parsed = spot::Document::parse(&config, &run.join("run.toml")).unwrap();
    assert!(parsed.spot.profile.is_some());

    let out = directory.path().join("relocked");
    let mut args = vec![
        "relock",
        source,
        "--out",
        out.to_str().unwrap(),
        "--freeze-upstream",
    ];
    args.extend(quick);
    ok(&args);
    let report: serde_json::Value =
        serde_json::from_slice(&std::fs::read(out.join("run.json")).unwrap()).unwrap();
    assert!(report["profile"].is_object());
    let sol = out.join("solution.sol");
    let fragment = ok(&["export", sol.to_str().unwrap(), "lock", "--node", "x"]);
    let parsed: toml::Value =
        toml::from_str(std::str::from_utf8(&fragment.stdout).unwrap()).unwrap();
    assert!(
        parsed["profile"]["lock"][0]["combos"]["KsKh"]["check"]
            .as_float()
            .unwrap()
            > 0.99
    );

    let bad = invoke(&[
        "relock",
        source,
        "--print-config",
        "--node",
        "x",
        "--strategy",
        "check",
    ]);
    assert_eq!(bad.status.code(), Some(2));
    let missing = invoke(&[
        "relock",
        directory.path().join("missing.sol").to_str().unwrap(),
        "--print-config",
    ]);
    assert_eq!(missing.status.code(), Some(2));
    let bad_fragment = directory.path().join("bad.toml");
    std::fs::write(
        &bad_fragment,
        "[profile]\nfreeze_upstream = { solution = 'other.sol' }\n",
    )
    .unwrap();
    let bad = invoke(&[
        "relock",
        source,
        "--print-config",
        "--add",
        bad_fragment.to_str().unwrap(),
    ]);
    assert_eq!(bad.status.code(), Some(2));
    let invalid_node_out = directory.path().join("invalid-node");
    let bad = invoke(&[
        "relock",
        source,
        "--out",
        invalid_node_out.to_str().unwrap(),
        "--node",
        "invalid",
        "--strategy",
        "check=1",
    ]);
    assert_eq!(bad.status.code(), Some(2));
    let root = Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .unwrap()
        .parent()
        .unwrap();
    std::fs::copy(
        root.join("examples/mw-preflop/3max_smoke.toml"),
        run.join("run.toml"),
    )
    .unwrap();
    let p2 = invoke(&["relock", source, "--print-config"]);
    assert_eq!(p2.status.code(), Some(2));
}
#[test]
fn relock_line_stops_on_the_line_and_labels_the_result_as_conditional() {
    let directory = tempfile::tempdir().unwrap();
    let run = solve(
        &CONFIG.replace("force bet", "replace bet"),
        directory.path(),
    );
    let source = run.to_str().unwrap();
    let lock = ["--node", "root", "--strategy", "check=1"];

    // `--line` is an option of `--freeze-upstream`.
    let mut alone = vec!["relock", source, "--print-config", "--line"];
    alone.extend(lock);
    assert_eq!(invoke(&alone).status.code(), Some(2));
    let mut print = vec![
        "relock",
        source,
        "--print-config",
        "--freeze-upstream",
        "--line",
    ];
    print.extend(lock);
    let config = String::from_utf8(ok(&print).stdout).unwrap();
    assert!(config.contains("line = true"), "{config}");
    let mut print = vec!["relock", source, "--print-config", "--freeze-upstream"];
    print.extend(lock);
    let config = String::from_utf8(ok(&print).stdout).unwrap();
    assert!(!config.contains("line = true"), "{config}");

    let out = directory.path().join("line");
    let mut args = vec![
        "relock",
        source,
        "--out",
        out.to_str().unwrap(),
        "--freeze-upstream",
        "--line",
    ];
    args.extend(lock);
    let stdout = String::from_utf8(ok(&args).stdout).unwrap();
    assert!(stdout.contains(" line={"), "{stdout}");
    assert!(
        stdout.contains("line: parent=\"root\" action=\"check\" node=\"x\""),
        "{stdout}"
    );
    assert!(
        stdout.contains(
            "note: conditional result: below \"x\" this solution assumes that every hand arriving at \"root\" takes \"check\""
        ),
        "{stdout}"
    );
    let report: serde_json::Value =
        serde_json::from_slice(&std::fs::read(out.join("run.json")).unwrap()).unwrap();
    let profile = &report["profile"];
    // The parent is the root, yet only the subtree below the action is solved.
    assert_eq!(profile["solve_scope"], "subtree");
    assert_eq!(profile["subtree_roots"], 1);
    assert!(profile["fallback_reason"].is_null());
    assert_eq!(profile["conditional"], true);
    let line = &profile["lines"][0];
    assert_eq!(line["parent"], "");
    assert_eq!(line["action"], "check");
    assert_eq!(line["node"], "x");
    assert!(line["exploitability"].as_f64().unwrap() >= 0.0);
    assert!((line["reach"].as_f64().unwrap() - 1.0).abs() < 1e-6);

    // The saved solution carries the condition too.
    let sol = out.join("solution.sol");
    let summary: serde_json::Value =
        serde_json::from_slice(&ok(&["export", sol.to_str().unwrap(), "summary"]).stdout).unwrap();
    assert_eq!(summary["conditional_lines"][0]["parent"], "");
    assert_eq!(summary["conditional_lines"][0]["action"], "check");
    assert_eq!(summary["profile_config"]["freeze_upstream"]["line"], true);

    let read_files = |dir: &std::path::Path| {
        std::fs::read_dir(dir)
            .unwrap()
            .map(|entry| {
                let entry = entry.unwrap();
                (entry.file_name(), std::fs::read(entry.path()).unwrap())
            })
            .collect::<std::collections::BTreeMap<_, _>>()
    };
    let before = read_files(&out);
    assert!(out.join(runfiles::RUN_HU_CHECKPOINT_FILE).is_file());
    let fork = directory.path().join("line-fork");
    for args in [
        vec!["resume", out.to_str().unwrap()],
        vec![
            "resume",
            out.to_str().unwrap(),
            "--out",
            fork.to_str().unwrap(),
        ],
    ] {
        let rejected = invoke(&args);
        let reason = String::from_utf8_lossy(&rejected.stderr);
        assert_eq!(rejected.status.code(), Some(2), "{reason}");
        assert!(reason.contains("freeze_upstream.line"), "{reason}");
        assert_eq!(read_files(&out), before);
        assert!(!fork.exists());
    }

    // Without `--line` nothing of this appears.
    let plain = directory.path().join("plain");
    let mut args = vec![
        "relock",
        source,
        "--out",
        plain.to_str().unwrap(),
        "--freeze-upstream",
    ];
    args.extend(lock);
    let stdout = String::from_utf8(ok(&args).stdout).unwrap();
    assert!(
        !stdout.contains("conditional") && !stdout.contains("line:"),
        "{stdout}"
    );
    let report: serde_json::Value =
        serde_json::from_slice(&std::fs::read(plain.join("run.json")).unwrap()).unwrap();
    assert_eq!(report["profile"]["solve_scope"], "whole-tree");
    assert!(report["profile"].get("lines").is_none());
    assert!(report["profile"].get("conditional").is_none());
    let sol = plain.join("solution.sol");
    let summary: serde_json::Value =
        serde_json::from_slice(&ok(&["export", sol.to_str().unwrap(), "summary"]).stdout).unwrap();
    assert!(summary.get("conditional_lines").is_none());
}

#[test]
fn profile_validation_report_and_lock_export() {
    let directory = tempfile::tempdir().unwrap();
    let profile = r#"
[[profile.lock]]
node = "root"
combos = { AsAh = { check = 1.0 } }

[[profile.frequency]]
node = "x"
action = "check"
target = 0.5
"#;
    let config = CONFIG.replace("force bet", "replace bet");
    let run = solve(&format!("{config}{profile}"), directory.path());
    let report: serde_json::Value =
        serde_json::from_slice(&std::fs::read(run.join("run.json")).unwrap()).unwrap();
    assert_eq!(
        report["profile"]["summary"]["selectors"]
            .as_array()
            .unwrap()
            .len(),
        2
    );
    assert_eq!(report["profile"]["frequencies"][0]["target"], 0.5);
    assert!(report["profile"]["frozen_nodes"].is_array());
    assert!(report["profile"]["general_sum"].is_boolean());
    let input = directory.path().join("config.toml");
    let validated = ok(&["validate", input.to_str().unwrap(), "--format", "json"]);
    let value: serde_json::Value = serde_json::from_slice(&validated.stdout).unwrap();
    assert_eq!(value["profile"]["selectors"].as_array().unwrap().len(), 2);

    let output = ok(&[
        "export",
        run.join("solution.sol").to_str().unwrap(),
        "lock",
        "--node",
        "root",
    ]);
    let fragment = String::from_utf8(output.stdout).unwrap();
    let parsed: toml::Value = toml::from_str(&fragment).unwrap();
    assert!(
        parsed["profile"]["lock"][0]["combos"]["AsAh"]["check"]
            .as_float()
            .unwrap()
            > 0.99
    );
    std::fs::write(&input, format!("{config}\n{fragment}")).unwrap();
    ok(&["validate", input.to_str().unwrap()]);
}

#[test]
fn invalid_profile_selector_is_an_input_error() {
    let directory = tempfile::tempdir().unwrap();
    let input = directory.path().join("invalid.toml");
    std::fs::write(
        &input,
        format!(
            "{CONFIG}\n[[profile.lock]]\nnode = \"not-a-node\"\nstrategy = {{ check = 1.0 }}\n"
        ),
    )
    .unwrap();
    for command in ["validate", "solve"] {
        let output = if command == "solve" {
            invoke(&[
                command,
                input.to_str().unwrap(),
                "--out",
                directory.path().join("run").to_str().unwrap(),
            ])
        } else {
            invoke(&[command, input.to_str().unwrap()])
        };
        assert_eq!(
            output.status.code(),
            Some(2),
            "{}",
            String::from_utf8_lossy(&output.stderr)
        );
    }
}

#[test]
fn checkpoint_events_do_not_repeat_the_final_iteration() {
    let directory = tempfile::tempdir().unwrap();
    let config = CONFIG.replace(
        "threads = 1",
        "threads = 1\ncheckpoint_interval = \"0.000001s\"",
    );
    let run = solve(&config, directory.path());
    let events = std::fs::read_to_string(run.join("events.jsonl")).unwrap();
    let iterations: Vec<_> = events
        .lines()
        .map(|line| serde_json::from_str::<serde_json::Value>(line).unwrap())
        .filter(|event| event["kind"] == "checkpoint")
        .map(|event| event["sweeps"].as_u64().unwrap())
        .collect();
    assert_eq!(iterations.last(), Some(&20));
    assert!(iterations.windows(2).all(|pair| pair[0] < pair[1]));
    let saved = hu_postflop::checkpoint::read_checkpoint(&run.join("checkpoint.ckpt")).unwrap();
    let summary: serde_json::Value =
        serde_json::from_slice(&std::fs::read(run.join("run.json")).unwrap()).unwrap();
    assert_eq!(saved.iteration, summary["iterations"].as_u64().unwrap());
}

fn export(run: &Path, view: &str, node: &str) -> serde_json::Value {
    let output = ok(&[
        "export",
        run.join("solution.sol").to_str().unwrap(),
        view,
        "--node",
        node,
    ]);
    serde_json::from_slice(&output.stdout).unwrap()
}

#[test]
fn node_and_relock_histories_accept_bb_and_chip_spellings() {
    for (scale, bb, chips) in [(1000, "r2", "r2000c"), (6, "r2", "r12c")] {
        let directory = tempfile::tempdir().unwrap();
        let config = CONFIG
            .replace("players = 2", &format!("players = 2\nbb_chips = {scale}"))
            .replace("force bet [50%]", "replace bet [2bb]");
        let run = solve(&config, directory.path());
        assert_eq!(export(&run, "ev", bb), export(&run, "ev", chips));
        let source = run.to_str().unwrap();
        let mut locks = Vec::new();
        for (i, selector) in [bb, chips].into_iter().enumerate() {
            let out = directory.path().join(format!("relock{i}"));
            ok(&[
                "relock",
                source,
                "--out",
                out.to_str().unwrap(),
                "--node",
                selector,
                "--strategy",
                "call=1",
            ]);
            let fragment = ok(&[
                "export",
                out.join("solution.sol").to_str().unwrap(),
                "lock",
                "--node",
                bb,
            ]);
            locks.push(String::from_utf8(fragment.stdout).unwrap());
        }
        assert_eq!(locks[0], locks[1]);
    }
}

#[test]
fn saved_ev_keeps_original_baseline_and_utility_units() {
    for utility in [
        "",
        "\n[economics]\nkind = \"tournament\"\npayouts = [100.0, 60.0, 0.0]\noutside_field = [200.0]\n",
    ] {
        let directory = tempfile::tempdir().unwrap();
        let run = solve(&format!("{CONFIG}{utility}"), directory.path());
        let summary = export(&run, "summary", "root");
        assert_eq!(
            summary["utility_unit"],
            if utility.is_empty() { "BB" } else { "prizes" }
        );
        let root = export(&run, "ev", "root");
        for row in root.as_array().unwrap() {
            let key = format!("ev_{}", row["seat"].as_str().unwrap());
            assert!((row["ev"].as_f64().unwrap() - summary[&key].as_f64().unwrap()).abs() < 0.002);
        }
        let values = export(&run, "ev", "r10");
        if !utility.is_empty() {
            assert!(
                values
                    .as_array()
                    .unwrap()
                    .iter()
                    .all(|row| row["ev"].as_f64().unwrap().is_finite())
            );
        } else {
            let actions = export(&run, "actions", "r10");
            let call = actions
                .as_array()
                .unwrap()
                .iter()
                .find(|row| row["action"] == "call")
                .unwrap()["frequency"]
                .as_f64()
                .unwrap();
            let oop = values
                .as_array()
                .unwrap()
                .iter()
                .find(|row| row["seat"] == "oop")
                .unwrap()["ev"]
                .as_f64()
                .unwrap();
            // AA wins: fold returns the initial 20, call adds the opponent's
            // 10. OOP's own earlier bet remains a cost, not another +10.
            assert!(
                (oop - (20.0 + 10.0 * call)).abs() < 0.002,
                "{oop}, call={call}"
            );
        }
    }
}

#[test]
fn validate_and_solve_reject_the_same_invalid_inputs() {
    let directory = tempfile::tempdir().unwrap();
    for invalid in [
        CONFIG.replace("check_every = 5", "check_every = 0"),
        CONFIG.replace("iterations = 20", "iterations = 0"),
        CONFIG.replace("threads = 1", "threads = 0"),
        CONFIG.replace("[run]", "[run]\nmax_time = \"0s\""),
        CONFIG.replace("[run]", "[run]\nmax_time = \"oops\""),
        CONFIG.replace("check_every = 5", "check_every = 5\ntarget = nan"),
        CONFIG.replace("AsAh", ""),
        CONFIG.replace("AsAh", "2cAc"),
        CONFIG.replace("AsAh", "KsKh"),
    ] {
        let input = directory.path().join("invalid.toml");
        std::fs::write(&input, invalid).unwrap();
        let output = invoke(&["validate", input.to_str().unwrap(), "--show-effective"]);
        assert!(!output.status.success());
        assert!(String::from_utf8_lossy(&output.stderr).contains("NLH00"));
        let run = tempfile::tempdir().unwrap();
        let output = invoke(&[
            "solve",
            input.to_str().unwrap(),
            "--out",
            run.path().to_str().unwrap(),
        ]);
        assert!(!output.status.success());
        assert!(String::from_utf8_lossy(&output.stderr).contains("NLH00"));
    }
}

#[test]
fn resume_republishes_solution_and_summary_in_place_and_on_fork() {
    let directory = tempfile::tempdir().unwrap();
    let run = solve(
        &CONFIG.replace("check_every = 5", "check_every = 5\ntarget = \"999bb\""),
        directory.path(),
    );
    assert_eq!(
        hu_postflop::sol::read_sol(&run.join("solution.sol"))
            .unwrap()
            .meta
            .iterations,
        5
    );
    let sol = run.join("solution.sol");
    let mut stale = hu_postflop::sol::read_sol(&sol).unwrap();
    stale.meta.iterations = 1;
    hu_postflop::sol::write_sol(&sol, &stale).unwrap();
    std::fs::write(run.join("run.json"), "{}").unwrap();
    let fork = directory.path().join("fork");
    ok(&[
        "resume",
        run.to_str().unwrap(),
        "--out",
        fork.to_str().unwrap(),
    ]);
    assert_eq!(
        hu_postflop::sol::read_sol(&sol).unwrap().meta.iterations,
        1,
        "fork must preserve source"
    );
    ok(&["resume", run.to_str().unwrap()]);
    for path in [&run, &fork] {
        let artifact = hu_postflop::sol::read_sol(&path.join("solution.sol")).unwrap();
        let result: serde_json::Value =
            serde_json::from_str(&std::fs::read_to_string(path.join("run.json")).unwrap()).unwrap();
        assert_eq!(artifact.meta.iterations, 10);
        assert_eq!(result["iterations"], 10);
        assert!((result["nashConv"].as_f64().unwrap() - artifact.meta.nash_conv).abs() < 1e-10);
    }
}

#[test]
fn convergence_claim_depends_on_economics() {
    let directory = tempfile::tempdir().unwrap();
    for (economics, general_sum) in [
        ("", false),
        ("\n[economics.rake]\nrate = 0.05\ncap = 5.0\n", true),
        (
            "\n[economics]\nkind = \"tournament\"\npayouts = [100.0, 60.0, 0.0]\noutside_field = [200.0]\n",
            true,
        ),
    ] {
        let input = directory.path().join("config.toml");
        std::fs::write(&input, format!("{CONFIG}{economics}")).unwrap();
        let output = ok(&[
            "validate",
            input.to_str().unwrap(),
            "--format",
            "json",
            "--resources",
        ]);
        let report: serde_json::Value = serde_json::from_slice(&output.stdout).unwrap();
        assert_eq!(report["schema"], "solvers.nlh/v1");
        let doc = spot::Document::parse(&format!("{CONFIG}{economics}"), &input).unwrap();
        let payoff = hu_postflop::input::NlhPayoff::new(&doc.spot).unwrap();
        assert_eq!(!payoff.pipeline().is_zero_sum(), general_sum);
    }
}

#[test]
fn report_honors_time_budget() {
    let directory = tempfile::tempdir().unwrap();
    let input = directory.path().join("config.toml");
    std::fs::write(
        &input,
        // Far beyond what this one-combo river reaches in 1s, even in release builds.
        CONFIG.replace("iterations = 20", "iterations = 1000000000"),
    )
    .unwrap();
    let input_raw = std::fs::read_to_string(&input)
        .unwrap()
        .replace("storage = \"f32\"", "storage = \"i16\"")
        .replace("[run]", "[run]\nmax_time = \"1s\"");
    std::fs::write(&input, input_raw).unwrap();
    let output = ok(&["report", input.to_str().unwrap(), "--boards", "2c7d9hJsQs"]);
    let csv = String::from_utf8(output.stdout).unwrap();
    let iterations: u64 = csv
        .lines()
        .nth(1)
        .unwrap()
        .split(',')
        .nth(1)
        .unwrap()
        .parse()
        .unwrap();
    assert!(iterations < 1_000_000_000);
}

#[test]
fn resume_preserves_storage_streets_and_cumulative_time() {
    let directory = tempfile::tempdir().unwrap();
    let input = directory.path().join("config.toml");
    let config = CONFIG
        .replace("2c 7d 9h Js Qs", "2c 7d 9h Js")
        .replace(" / BB x, BTN x / BB x, BTN x", " / BB x, BTN x")
        .replace("[run]", "[run]\nmax_time = \"1s\"");
    let config = config
        .replace("storage = \"f32\"", "storage = \"i16\"")
        .replace("check_every = 5", "check_every = 5\ntarget = \"999bb\"");
    let config = config + "\n[output]\nsolution_streets = \"no-rivers\"\n";
    std::fs::write(&input, config).unwrap();
    let run = directory.path().join("run");
    ok(&[
        "solve",
        input.to_str().unwrap(),
        "--out",
        run.to_str().unwrap(),
    ]);
    let before = hu_postflop::sol::read_sol(&run.join("solution.sol")).unwrap();
    assert_eq!(before.mode, hu_postflop::sol::StreetsStored::NoRivers);
    // Simulate a durable progress mark at the cumulative limit, without
    // relying on machine-dependent solve speed or sleeping in this test.
    let progress = run.join("progress.jsonl");
    let mut rows: Vec<serde_json::Value> = std::fs::read_to_string(&progress)
        .unwrap()
        .lines()
        .map(|line| serde_json::from_str(line).unwrap())
        .collect();
    rows.last_mut().unwrap()["elapsed_secs"] = 1.0.into();
    let text = rows
        .iter()
        .map(|row| format!("{row}\n"))
        .collect::<String>();
    std::fs::write(&progress, text).unwrap();
    let checkpoint = run.join("checkpoint.ckpt");
    let saved = hu_postflop::checkpoint::read_checkpoint(&checkpoint).unwrap();
    hu_postflop::checkpoint::write_checkpoint_with_config(
        &checkpoint,
        saved.config_hash,
        &saved.state,
        saved.config_toml.as_deref().unwrap(),
        1.0,
    )
    .unwrap();
    let fork = directory.path().join("fork");
    ok(&[
        "resume",
        run.to_str().unwrap(),
        "--out",
        fork.to_str().unwrap(),
    ]);
    let after = hu_postflop::sol::read_sol(&fork.join("solution.sol")).unwrap();
    assert_eq!(after.mode, before.mode);
    assert_eq!(after.meta.storage, "i16");
    assert_eq!(after.meta.iterations, before.meta.iterations);
    assert_eq!(
        std::fs::read(fork.join("progress.jsonl")).unwrap(),
        std::fs::read(progress).unwrap()
    );
}

#[test]
fn mixed_resume_preserves_storage_streets_and_cumulative_time() {
    let directory = tempfile::tempdir().unwrap();
    let input = directory.path().join("config.toml");
    let config = CONFIG
        .replace("2c 7d 9h Js Qs", "2c 7d 9h Js")
        .replace(" / BB x, BTN x / BB x, BTN x", " / BB x, BTN x")
        .replace("[run]", "[run]\nmax_time = \"1s\"");
    let config = config
        .replace("storage = \"f32\"", "storage = \"i16-f32avg\"")
        .replace("check_every = 5", "check_every = 5\ntarget = \"999bb\"");
    let config = config + "\n[output]\nsolution_streets = \"no-rivers\"\n";
    std::fs::write(&input, config).unwrap();
    let run = directory.path().join("run");
    ok(&[
        "solve",
        input.to_str().unwrap(),
        "--out",
        run.to_str().unwrap(),
    ]);
    let before = hu_postflop::sol::read_sol(&run.join("solution.sol")).unwrap();
    assert_eq!(before.mode, hu_postflop::sol::StreetsStored::NoRivers);
    // Simulate a durable progress mark at the cumulative limit, without
    // relying on machine-dependent solve speed or sleeping in this test.
    let progress = run.join("progress.jsonl");
    let mut rows: Vec<serde_json::Value> = std::fs::read_to_string(&progress)
        .unwrap()
        .lines()
        .map(|line| serde_json::from_str(line).unwrap())
        .collect();
    rows.last_mut().unwrap()["elapsed_secs"] = 1.0.into();
    let text = rows
        .iter()
        .map(|row| format!("{row}\n"))
        .collect::<String>();
    std::fs::write(&progress, text).unwrap();
    let checkpoint = run.join("checkpoint.ckpt");
    let saved = hu_postflop::checkpoint::read_checkpoint(&checkpoint).unwrap();
    hu_postflop::checkpoint::write_checkpoint_with_config(
        &checkpoint,
        saved.config_hash,
        &saved.state,
        saved.config_toml.as_deref().unwrap(),
        1.0,
    )
    .unwrap();
    let fork = directory.path().join("fork");
    ok(&[
        "resume",
        run.to_str().unwrap(),
        "--out",
        fork.to_str().unwrap(),
    ]);
    let after = hu_postflop::sol::read_sol(&fork.join("solution.sol")).unwrap();
    assert_eq!(after.mode, before.mode);
    assert_eq!(after.meta.storage, "i16-f32avg");
    assert_eq!(after.meta.iterations, before.meta.iterations);
    assert_eq!(
        std::fs::read(fork.join("progress.jsonl")).unwrap(),
        std::fs::read(progress).unwrap()
    );
}

#[test]
fn solution_uses_indexed_format_version_7() {
    let directory = tempfile::tempdir().unwrap();
    let run = solve(CONFIG, directory.path());
    let path = run.join("solution.sol");
    let bytes = std::fs::read(&path).unwrap();
    assert_eq!(u16::from_le_bytes(bytes[8..10].try_into().unwrap()), 7);
    assert_eq!(
        hu_postflop::sol::read_sol(&path).unwrap().meta.iterations,
        20
    );
}

#[test]
fn inspect_equity_tracks_the_current_board_and_invalidates_cached_values() {
    use std::io::Write;
    use std::process::Stdio;
    let directory = tempfile::tempdir().unwrap();
    let input = directory.path().join("config.toml");
    let config = CONFIG
        .replace("2c 7d 9h Js Qs", "2c 7d 9h Js")
        .replace(" / BB x, BTN x / BB x, BTN x", " / BB x, BTN x")
        .replace(
            "script = '''river when unopened { force bet [50%] }'''",
            "script = '''turn, river { replace bet [] replace raise [] }'''",
        )
        .replace("storage = \"f32\"", "storage = \"i16\"");
    std::fs::write(&input, config).unwrap();
    let mut child = Command::new(env!("CARGO_BIN_EXE_solvers"))
        .args(["inspect", input.to_str().unwrap()])
        .env("NO_COLOR", "1")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    child
        .stdin
        .take()
        .unwrap()
        .write_all(b"eq\ngo check\ngo check\ngo Kc\neq\nroot\neq\nquit\n")
        .unwrap();
    let output = child.wait_with_output().unwrap();
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let stdout = String::from_utf8(output.stdout).unwrap();
    assert!(!stdout.contains("error:"), "{stdout}");
    let grids: Vec<_> = stdout
        .split("oop equity vs ip at current node (class-averaged, %)")
        .skip(1)
        .map(|part| part.lines().skip(1).take(14).collect::<Vec<_>>())
        .collect();
    assert_eq!(grids.len(), 3, "{stdout}");
    assert_ne!(
        grids[0], grids[1],
        "dealing a king must change AA's equity against KK"
    );
    assert_eq!(
        grids[0], grids[2],
        "returning to root must restore turn equity"
    );
}

#[test]
fn inspect_refuses_equity_for_cardless_isomorphic_runouts() {
    use std::io::Write;
    use std::process::Stdio;
    let directory = tempfile::tempdir().unwrap();
    let input = directory.path().join("config.toml");
    let config = CONFIG
        .replace("2c 7d 9h Js Qs", "2s 7s Ks")
        .replace(" / BB x, BTN x / BB x, BTN x", "")
        .replace("AsAh", "AA")
        .replace("KsKh", "QQ")
        .replace(
            "river when unopened { force bet [50%] }",
            "flop when unopened { replace bet [a] } turn, river { checkdown }",
        )
        .replace("max_iterations = 20", "max_iterations = 2");
    std::fs::write(&input, config).unwrap();
    let mut child = Command::new(env!("CARGO_BIN_EXE_solvers"))
        .args(["inspect", input.to_str().unwrap()])
        .env("NO_COLOR", "1")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    let mut commands = String::from("eq\n");
    for pos in 0..49 {
        commands.push_str(&format!("root\ngo 1\ngo 1\ngo {pos}\neq\n"));
    }
    commands.push_str("quit\n");
    child
        .stdin
        .take()
        .unwrap()
        .write_all(commands.as_bytes())
        .unwrap();
    let output = child.wait_with_output().unwrap();
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let stdout = String::from_utf8(output.stdout).unwrap();
    assert!(
        stdout.contains("oop equity vs ip at current node"),
        "{stdout}"
    );
    assert!(
        stdout.contains("represents several suit-isomorphic cards"),
        "{stdout}"
    );
    assert!(
        stdout.contains("parent street node or on a branch with a concrete card"),
        "{stdout}"
    );
}

#[test]
fn compare_refuses_different_utility_units_even_cross_game() {
    let cash_dir = tempfile::tempdir().unwrap();
    let icm_dir = tempfile::tempdir().unwrap();
    let cash = solve(CONFIG, cash_dir.path());
    let icm = solve(
        &format!(
            "{CONFIG}\n[economics]\nkind = \"tournament\"\npayouts = [100.0, 60.0, 0.0]\noutside_field = [200.0]\n"
        ),
        icm_dir.path(),
    );
    let cash_sol = cash.join("solution.sol");
    let icm_sol = icm.join("solution.sol");
    for cross in [false, true] {
        let mut args = vec![
            "compare",
            cash_sol.to_str().unwrap(),
            icm_sol.to_str().unwrap(),
        ];
        if cross {
            args.push("--cross-game");
        }
        let output = invoke(&args);
        assert!(!output.status.success());
        assert!(String::from_utf8_lossy(&output.stderr).contains("different utility units"));
    }
}

#[test]
fn compare_and_ev_omit_unreachable_locked_hands() {
    let directory = tempfile::tempdir().unwrap();
    let original = solve(
        &CONFIG.replace("force bet", "replace bet"),
        directory.path(),
    );
    let locked = directory.path().join("locked");
    ok(&[
        "relock",
        original.to_str().unwrap(),
        "--out",
        locked.to_str().unwrap(),
        "--node",
        "root",
        "--strategy",
        "check=1",
    ]);
    let original_sol = original.join("solution.sol");
    let locked_sol = locked.join("solution.sol");
    let comparison = ok(&[
        "compare",
        original_sol.to_str().unwrap(),
        locked_sol.to_str().unwrap(),
    ]);
    let report: serde_json::Value = serde_json::from_slice(&comparison.stdout).unwrap();
    assert!(report["excluded_strategy_hands"].as_u64().unwrap() > 0);
    assert!(report["excluded_ev_hands"].as_u64().unwrap() > 0);
    let ev = export(&locked, "ev", "r10");
    assert!(ev.as_array().unwrap().is_empty(), "{ev}");
}

#[test]
fn compare_refuses_different_trees_even_cross_game() {
    let left_dir = tempfile::tempdir().unwrap();
    let right_dir = tempfile::tempdir().unwrap();
    let left = solve(&CONFIG.replace("force bet", "replace bet"), left_dir.path());
    let right = solve(
        &CONFIG.replace("force bet [50%]", "replace bet [50%, 100%]"),
        right_dir.path(),
    );
    let left_sol = left.join("solution.sol");
    let right_sol = right.join("solution.sol");
    for cross in [false, true] {
        let mut args = vec![
            "compare",
            left_sol.to_str().unwrap(),
            right_sol.to_str().unwrap(),
        ];
        if cross {
            args.push("--cross-game");
        }
        let output = invoke(&args);
        assert!(!output.status.success());
        assert!(String::from_utf8_lossy(&output.stderr).contains("different trees"));
    }
}

#[test]
fn summary_export_includes_utility_unit_in_json_and_last_csv_column() {
    let dir = tempfile::tempdir().unwrap();
    let run = solve(CONFIG, dir.path());
    let sol = run.join("solution.sol");
    let path = sol.to_str().unwrap();
    let output = ok(&["export", path, "summary"]);
    let summary: serde_json::Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(summary["utility_unit"], "BB");
    let csv =
        String::from_utf8(ok(&["export", path, "summary", "--format", "csv"]).stdout).unwrap();
    assert!(csv.lines().next().unwrap().ends_with(",utility_unit"));
    assert!(csv.lines().nth(1).unwrap().ends_with(",BB"));
}
