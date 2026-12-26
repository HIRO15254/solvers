//! Product-level trunk contracts. Table-building tests require a release build.

mod common;

use std::io::Write;
use std::path::Path;
use std::process::{Command, Output, Stdio};

const L0: &str = r#"schema = 'solvers.nlh/v1'
[table]
players = 3
stack = 10
[tree]
script = 'flop, turn, river { checkdown }'
[solver.stop]
max_iterations = 2
check_every = 1
[solver.leaves]
boards = 2
eval_boards = 2
first_pass_iterations = 1
[run]
threads = 1
"#;

fn text(path: &Path) -> &str {
    path.to_str().unwrap()
}
fn cli(args: &[&str]) -> Output {
    Command::new(env!("CARGO_BIN_EXE_solvers"))
        .args(args)
        .output()
        .unwrap()
}
fn ok(args: &[&str]) -> Output {
    let out = cli(args);
    assert!(
        out.status.success(),
        "{args:?}: {}",
        String::from_utf8_lossy(&out.stderr)
    );
    out
}
fn input(dir: &Path, name: &str, config: &str) -> std::path::PathBuf {
    let path = dir.join(name);
    std::fs::write(&path, config).unwrap();
    path
}

#[test]
fn trunk_default_validation_and_preflight() {
    let dir = tempfile::tempdir().unwrap();
    let config = input(dir.path(), "input.toml", L0);
    let out = ok(&[
        "validate",
        text(&config),
        "--format",
        "json",
        "--show-effective",
    ]);
    let value: serde_json::Value = serde_json::from_slice(&out.stdout).unwrap();
    assert!(value["effectiveConfig"]["solver"].get("kind").is_none());
    assert_eq!(value["effectiveConfig"]["output"]["action_ev"], true);
    assert_eq!(
        value["effectiveConfig"]["solver"]["stop"]["max_iterations"],
        2
    );
    let bad = input(
        dir.path(),
        "bad.toml",
        &L0.replace("check_every = 1", "check_every = 1\ntarget = '1%prizes'"),
    );
    let rejected = cli(&["validate", text(&bad)]);
    assert_eq!(rejected.status.code(), Some(2));
    let limited = input(
        dir.path(),
        "limited.toml",
        &L0.replace("threads = 1", "threads = 1\nmemory = '1MiB'"),
    );
    let estimate = ok(&[
        "validate",
        text(&limited),
        "--resources",
        "--format",
        "json",
    ]);
    let estimate: serde_json::Value = serde_json::from_slice(&estimate.stdout).unwrap();
    assert_eq!(estimate["resources"]["withinLimit"], false);
    assert!(
        estimate["resources"]["memoryEstimateBytes"]
            .as_u64()
            .unwrap()
            > estimate["resources"]["memoryLimitBytes"].as_u64().unwrap()
    );
    let out_dir = dir.path().join("refused");
    let refused = cli(&[
        "solve",
        text(&config),
        "--out",
        text(&out_dir),
        "--memory",
        "1MiB",
    ]);
    assert_eq!(
        refused.status.code(),
        Some(75),
        "{}",
        String::from_utf8_lossy(&refused.stderr)
    );
    assert!(!out_dir.exists());
}

#[test]
fn oversized_three_way_tree_is_rejected_before_solving() {
    let dir = tempfile::tempdir().unwrap();
    let config = L0.replace(
        "flop, turn, river { checkdown }",
        "preflop { remove raise }\nflop when flop_players == 3 { replace bet [1, 2, 3, 4, 5, 6, 7, 8] remove raise }\nflop when flop_players == 2 { checkdown }\nturn, river { checkdown }",
    ).replace("script = '", "script = '''").replace("checkdown }'\n[solver.stop]", "checkdown }'''\n[solver.stop]");
    let path = input(dir.path(), "oversized.toml", &config);
    let out = dir.path().join("run");
    for args in [
        vec!["validate", text(&path)],
        vec!["solve", text(&path), "--out", text(&out)],
    ] {
        let failed = cli(&args);
        let message = String::from_utf8_lossy(&failed.stderr);
        assert_eq!(failed.status.code(), Some(2), "{message}");
        assert!(
            message.contains("tree.script") && message.contains("action cap is 8"),
            "{message}"
        );
        assert!(
            message.contains("when flop_players == 3 { replace bet [50%] remove raise }"),
            "{message}"
        );
    }
    assert!(!out.exists());
    let path = input(
        dir.path(),
        "checkdown.toml",
        &(config + "\n[solver.values]\nthree_way = 'checkdown'\n"),
    );
    ok(&["validate", text(&path)]);
}

#[test]
fn retired_checkpoints_explain_the_required_resolve() {
    let dir = tempfile::tempdir().unwrap();
    let checkpoint = dir.path().join("checkpoint.mwckpt");
    let mut header = [0u8; 50];
    header[..8].copy_from_slice(b"SLVRMWCP");
    let out = dir.path().join("resumed");
    for version in [5u16, 7, 8, 9, 10] {
        header[8..10].copy_from_slice(&version.to_le_bytes());
        std::fs::write(&checkpoint, header).unwrap();
        let failed = cli(&["resume", text(&checkpoint), "--out", text(&out)]);
        let message = String::from_utf8_lossy(&failed.stderr);
        assert_eq!(failed.status.code(), Some(3), "{message}");
        assert!(
            message.contains(&format!(
                "checkpoint version {version} is no longer supported; re-solve from the current configuration"
            )),
            "{message}"
        );
        assert!(!out.exists());
    }
}

#[test]
fn retired_solutions_explain_the_required_resolve() {
    let dir = tempfile::tempdir().unwrap();
    let solution = dir.path().join("solution.mwsol");
    let mut header = [0u8; mw_preflop::mwsol::MWSOL_HEADER_LEN];
    header[..8].copy_from_slice(b"SLVRMWSL");
    for version in [2u16, 5, 6, 7, 8, 9] {
        header[8..10].copy_from_slice(&version.to_le_bytes());
        std::fs::write(&solution, header).unwrap();
        let failed = cli(&["inspect", text(&solution)]);
        let message = String::from_utf8_lossy(&failed.stderr);
        assert_eq!(failed.status.code(), Some(3), "{message}");
        assert!(
            message.contains(&format!(
                ".mwsol version {version} is no longer supported; re-solve from the current configuration"
            )),
            "{message}"
        );
    }
}

#[test]
fn export_repeated_nodes_keeps_the_requested_reach_and_order() {
    let dir = tempfile::tempdir().unwrap();
    let solution = dir.path().join("solution.mwsol");
    common::write_uniform_trunk_solution(&solution, common::PREFLOP);
    let path = text(&solution);
    let range = |selectors: &[&str]| {
        let mut args = vec!["export", path, "range", "--format", "csv"];
        for selector in selectors {
            args.extend(["--node", selector]);
        }
        String::from_utf8(ok(&args).stdout).unwrap()
    };

    let child = range(&["f"]);
    let root = range(&["root"]);
    let child_rows = child.split_once('\n').unwrap().1;
    let root_rows = root.split_once('\n').unwrap().1;
    assert_eq!(
        range(&["f", "root", "f"]),
        format!("{child}{root_rows}{child_rows}")
    );
}

#[test]
fn preflop_decision_matches_single_views_and_omits_inapplicable_rows() {
    let dir = tempfile::tempdir().unwrap();
    let solution = dir.path().join("solution.mwsol");
    let path = text(&solution);
    let export = |view: &str, nodes: &[&str]| {
        let mut args = vec!["export", path, view];
        for node in nodes {
            args.extend(["--node", node]);
        }
        serde_json::from_slice::<serde_json::Value>(&ok(&args).stdout).unwrap()
    };

    common::write_uniform_trunk_solution_without_root_fold(&solution, common::PREFLOP);
    let mixed = ["root", "f", "ff", "f"];
    let decisions = ["root", "f", "f"];
    let bundle = export("decision", &mixed);
    assert_eq!(bundle["tree"][1]["stored"], false);
    assert_eq!(bundle["tree"][2]["kind"], "terminal");
    assert!(
        bundle["strategy"]
            .as_array()
            .unwrap()
            .iter()
            .all(|row| row["history"] == "")
    );
    for view in ["tree", "actions", "strategy", "ev", "range"] {
        let nodes = if matches!(view, "tree" | "range") {
            &mixed[..]
        } else {
            &decisions[..]
        };
        assert_eq!(bundle[view], export(view, nodes), "{view}");
    }

    common::write_uniform_trunk_solution_without_evaluation(&solution, common::PREFLOP);
    let bundle = export("decision", &["root"]);
    assert_eq!(bundle["ev"], serde_json::json!([]));
    for view in ["tree", "actions", "strategy", "range"] {
        assert_eq!(bundle[view], export(view, &["root"]), "{view}");
    }
}

#[test]
fn export_and_inspect_action_values_follow_the_acting_seat() {
    let dir = tempfile::tempdir().unwrap();
    let solution = dir.path().join("solution.mwsol");
    common::write_uniform_trunk_solution(&solution, common::PREFLOP);
    let path = text(&solution);
    let json =
        |args: &[&str]| serde_json::from_slice::<serde_json::Value>(&ok(args).stdout).unwrap();
    for (node, actor) in [("root", "BTN"), ("f", "SB")] {
        let rows = json(&["export", path, "ev", "--node", node]);
        let rows = rows.as_array().unwrap();
        assert_eq!(rows.len(), 3 * 169);
        let inspected = json(&["inspect", path, "--view", "ev", "--node", node]);
        assert_eq!(inspected["unit"], "BB");
        assert_eq!(inspected["actor"], actor);
        if node == "root" {
            assert_eq!(inspected["stored_evaluation"]["nash_conv"], 0.0);
        } else {
            assert!(inspected.get("stored_evaluation").is_none());
        }
        let legal = inspected["node"]["legal_actions"].as_array().unwrap();
        for (class, grid_index, offset) in [("AA", 0, -1.0), ("KK", 1, 2.0)] {
            let row = rows
                .iter()
                .find(|row| row["seat"] == actor && row["class"] == class)
                .unwrap();
            let expected = (0..legal.len())
                .map(|a| a as f64 + offset)
                .collect::<Vec<_>>();
            assert_eq!(row["action_ev"], serde_json::json!(expected));
            let mean = expected.iter().sum::<f64>() / expected.len() as f64;
            assert!((row["ev"].as_f64().unwrap() - mean).abs() < 2e-7);
            let cell = &inspected["grid"][grid_index][grid_index];
            assert_eq!(cell["class"], class);
            assert!(cell.get("hand").is_none());
            assert!(row.get("combo").is_none());
            assert_eq!(cell["ev"], row["ev"]);
            for (action, value) in legal.iter().zip(&expected) {
                assert_eq!(cell["action_ev"][action.as_str().unwrap()], *value);
            }
        }
        for row in rows
            .iter()
            .filter(|row| row["seat"] != actor || (row["class"] != "AA" && row["class"] != "KK"))
        {
            assert!(row["ev"].is_null());
            assert_eq!(row["action_ev"], serde_json::json!([]));
        }
        let strategy = json(&["inspect", path, "--view", "strategy", "--node", node]);
        assert_eq!(strategy["grid"], inspected["grid"]);
        let inspected_node = json(&["inspect", path, "--view", "node", "--node", node]);
        assert_eq!(inspected_node["strategy13x13"], inspected["grid"]);
    }
    let csv =
        String::from_utf8(ok(&["export", path, "ev", "--node", "f", "--format", "csv"]).stdout)
            .unwrap();
    assert_eq!(
        csv.lines().next(),
        Some("history,seat,class,weight,ev,action_ev,status")
    );
    let aa = csv.lines().find(|row| row.starts_with("f,SB,AA,")).unwrap();
    assert!(
        aa.split(',')
            .nth(5)
            .unwrap()
            .starts_with("-1.000000|0.000000")
    );
    let non_actor = csv.lines().find(|row| row.starts_with("f,BB,AA,")).unwrap();
    assert_eq!(non_actor.split(',').nth(5), Some(""));
    assert_eq!(json(&["export", path, "summary"])["action_ev"], true);

    common::write_uniform_trunk_solution_without_evaluation(&solution, common::PREFLOP);
    assert_eq!(json(&["export", path, "summary"])["action_ev"], false);
    let rows = json(&["export", path, "ev", "--node", "f"]);
    assert!(
        rows.as_array()
            .unwrap()
            .iter()
            .all(|row| { row["ev"].is_null() && row["action_ev"] == serde_json::json!([]) })
    );
    let inspected = json(&["inspect", path, "--view", "ev", "--node", "f"]);
    let aa = &inspected["grid"][0][0];
    assert!(aa["ev"].is_null() && aa["action_ev"].is_null());
}

#[test]
fn prize_queries_distinguish_absent_classes_and_show_acting_seat_values() {
    let dir = tempfile::tempdir().unwrap();
    let solution = dir.path().join("solution.mwsol");
    let path = text(&solution);
    let tournament = format!(
        "{}\n[economics]\nkind = 'tournament'\npayouts = [100, 60, 0]\n",
        common::PREFLOP.replace("BB = 'AA,KK,QQ'", "BB = 'AA,KK,QQ,AKs'")
    );
    common::write_uniform_trunk_solution(&solution, &tournament);
    let json =
        |args: &[&str]| serde_json::from_slice::<serde_json::Value>(&ok(args).stdout).unwrap();
    assert_eq!(json(&["export", path, "summary"])["utility_unit"], "prizes");
    let inspection = json(&["inspect", path, "--view", "ev", "--node", "f"]);
    assert_eq!(inspection["unit"], "prizes");
    assert_eq!(inspection["actor"], "SB");
    let export = json(&["export", path, "ev", "--node", "all"]);
    let rows = export.as_array().unwrap();
    let row = |seat: &str, class: &str| {
        rows.iter()
            .find(|row| row["history"] == "f" && row["seat"] == seat && row["class"] == class)
            .unwrap()
    };
    for (idx, class, expected) in [(0, "AA", -1.0), (1, "KK", 2.0)] {
        let cell = &inspection["grid"][idx][idx];
        let exported = row("SB", class);
        assert_eq!(cell["status"], "visited");
        assert_eq!(exported["status"], "visited");
        assert_eq!(cell["action_ev"]["fold"], expected);
        assert_eq!(exported["action_ev"][0], expected);
        assert_eq!(cell["ev"], exported["ev"]);
    }
    let non_actor = row("BB", "AA");
    assert!(non_actor["status"].is_null() && non_actor["ev"].is_null());
    assert_eq!(non_actor["action_ev"], serde_json::json!([]));
    assert_eq!(row("BB", "AKs")["weight"], 1.0);
    let absent = row("SB", "AKs");
    let cell = &inspection["grid"][0][1];
    assert_eq!(absent["status"], "not-in-range");
    assert_eq!(cell["status"], absent["status"]);
    assert_eq!(cell["weight"], 0.0);
    assert!(cell["strategy"].is_object());
    assert!(cell["action_ev"].is_null() && absent["ev"].is_null());
    let strategy = json(&["export", path, "strategy", "--node", "f"]);
    let stored = strategy
        .as_array()
        .unwrap()
        .iter()
        .find(|row| row["class"] == "AKs")
        .unwrap();
    assert_eq!(stored["status"], "not-in-range");
    assert_eq!(stored["weight"], 0.0);
    assert!(
        stored["probabilities"]
            .as_array()
            .unwrap()
            .windows(2)
            .all(|p| p[0] == p[1])
    );

    let mut browse = Command::new(env!("CARGO_BIN_EXE_solvers"))
        .args(["browse", path, "--node", "f", "--color", "never"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    browse
        .stdin
        .take()
        .unwrap()
        .write_all(b"strat\ncombos AKs\ncombos AA\ncombos KK\nev fold\nquit\n")
        .unwrap();
    let output = browse.wait_with_output().unwrap();
    assert!(output.status.success());
    let output = String::from_utf8(output.stdout).unwrap();
    for report in [
        "NIR: not-in-range",
        "strategy: not available (not-in-range)",
        "EV -1.000 prizes",
        "EV 2.000 prizes",
        "per-node EV (prizes): fold",
    ] {
        assert!(output.contains(report), "{report}: {output}");
    }

    common::write_uniform_trunk_solution_without_root_fold(&solution, &tournament);
    let missing = json(&["inspect", path, "--view", "strategy", "--node", "f"]);
    assert_eq!(missing["grid"][0][0]["status"], "unvisited");
    assert_eq!(missing["grid"][0][1]["status"], "not-in-range");
}

#[test]
#[ignore = "requires prebuilt trunk tables; run explicitly with --release --ignored"]
fn l0_resume_and_artifact_commands() {
    let dir = tempfile::tempdir().unwrap();
    let config = input(dir.path(), "partial.toml", L0);
    let direct_config = input(
        dir.path(),
        "direct.toml",
        &L0.replace("max_iterations = 2", "max_iterations = 4"),
    );
    let partial = dir.path().join("partial");
    let resumed = dir.path().join("resumed");
    let direct = dir.path().join("direct");
    for (cfg, out) in [(&config, &partial), (&direct_config, &direct)] {
        ok(&["solve", text(cfg), "--out", text(out)]);
    }
    let with_ev = partial.join("solution.mwsol");
    let same = dir.path().join("same");
    ok(&[
        "resume",
        text(&partial),
        "--out",
        text(&same),
        "--max-iterations",
        "2",
    ]);
    let without_config = input(
        dir.path(),
        "without.toml",
        &format!("{L0}final_checkpoint = false\n\n[output]\naction_ev = false\n"),
    );
    let without = dir.path().join("without");
    ok(&["solve", text(&without_config), "--out", text(&without)]);
    assert!(!without.join(runfiles::RUN_CHECKPOINT_FILE).exists());
    let status: serde_json::Value =
        serde_json::from_slice(&ok(&["status", text(&without), "--format", "json"]).stdout)
            .unwrap();
    assert_eq!(status["state"], "completed");
    assert_eq!(status["resumable"], false);
    let missing_checkpoint = cli(&["resume", text(&without)]);
    assert_eq!(missing_checkpoint.status.code(), Some(1));
    let message = String::from_utf8_lossy(&missing_checkpoint.stderr);
    assert!(message.contains("final_checkpoint = false"), "{message}");
    let load = |path: &Path| {
        let mut reader = mw_preflop::mwsol::MwSolReader::open(path).unwrap();
        let metadata = reader.metadata().trunk.clone();
        let page = reader.read_strategy_page(0, 4096).unwrap();
        (metadata, page.strategies)
    };
    let (with_metadata, with_rows) = load(&with_ev);
    let (same_metadata, same_rows) = load(&same.join("solution.mwsol"));
    assert!(with_metadata.action_ev && same_metadata.action_ev);
    assert!(with_rows.iter().any(|block| !block.action_ev.is_empty()));
    assert_eq!(with_rows, same_rows);
    let (without_metadata, without_rows) = load(&without.join("solution.mwsol"));
    assert!(
        !without_metadata.action_ev && without_rows.iter().all(|block| block.action_ev.is_empty())
    );
    let mut with_metrics = with_metadata.evaluation.unwrap();
    let mut without_metrics = without_metadata.evaluation.unwrap();
    with_metrics.seconds = 0.0;
    without_metrics.seconds = 0.0;
    assert_eq!(
        serde_json::to_string(&with_metrics).unwrap(),
        serde_json::to_string(&without_metrics).unwrap()
    );
    let rejected_fork = dir.path().join("rejected");
    let rejected = cli(&[
        "resume",
        text(&partial),
        "--out",
        text(&rejected_fork),
        "--max-iterations",
        "1",
    ]);
    assert_eq!(rejected.status.code(), Some(2));
    assert!(!rejected_fork.exists());
    let manifest_before = std::fs::read(partial.join("manifest.json")).unwrap();
    let rejected = cli(&["resume", text(&partial), "--max-iterations", "1"]);
    assert_eq!(rejected.status.code(), Some(2));
    assert_eq!(
        std::fs::read(partial.join("manifest.json")).unwrap(),
        manifest_before
    );
    ok(&[
        "resume",
        text(&partial),
        "--out",
        text(&resumed),
        "--max-iterations",
        "4",
    ]);
    let history = std::fs::read(partial.join("progress.jsonl")).unwrap();
    assert!(
        std::fs::read(resumed.join("progress.jsonl"))
            .unwrap()
            .starts_with(&history)
    );
    let run_config = partial.join("run.toml");
    let original = std::fs::read_to_string(&run_config).unwrap();
    let changed = original.replace(
        "flop, turn, river { checkdown }",
        "preflop { remove raise } flop, turn, river { checkdown }",
    );
    std::fs::write(&run_config, &changed).unwrap();
    let refused = cli(&["resume", text(&partial)]);
    assert_eq!(refused.status.code(), Some(3));
    assert!(String::from_utf8_lossy(&refused.stderr).contains("tree.script"));
    assert_eq!(std::fs::read_to_string(&run_config).unwrap(), changed);
    let too_low = original.replace("max_iterations = 2", "max_iterations = 1");
    std::fs::write(&run_config, &too_low).unwrap();
    let refused = cli(&["resume", text(&partial)]);
    assert_eq!(refused.status.code(), Some(2));
    assert!(
        String::from_utf8_lossy(&refused.stderr)
            .contains("solver.stop.max_iterations is below the checkpoint iteration (2)")
    );
    assert_eq!(std::fs::read_to_string(&run_config).unwrap(), too_low);
    let changed = original.replace("max_iterations = 2", "max_iterations = 3");
    std::fs::write(&run_config, &changed).unwrap();
    let edited = dir.path().join("edited");
    let completed = ok(&["resume", text(&partial), "--out", text(&edited)]);
    assert!(String::from_utf8_lossy(&completed.stdout).contains("ev_BTN="));
    let summary: serde_json::Value =
        serde_json::from_slice(&std::fs::read(edited.join("run.json")).unwrap()).unwrap();
    assert_eq!(summary["iterations"], 3);
    assert_eq!(summary["kind"], "mw-preflop");
    assert_eq!(summary["gameKind"], "mw-preflop");
    assert_eq!(summary["configSchema"], "solvers.nlh/v1");
    std::fs::write(&run_config, original).unwrap();
    let sol = resumed.join("solution.mwsol");
    let direct_sol = direct.join("solution.mwsol");
    assert!(resumed.join("checkpoint.mwckpt").is_file());
    let mut reader = mw_preflop::mwsol::MwSolReader::open(&sol).unwrap();
    let page = reader.read_strategy_page(0, 4096).unwrap();
    assert!(!page.strategies.is_empty());
    assert!(page.strategies.iter().all(|block| block.key.street == 0));
    for view in ["strategy", "range", "tree", "actions"] {
        assert_eq!(
            ok(&["export", text(&sol), view]).stdout,
            ok(&["export", text(&direct_sol), view]).stdout,
            "{view}"
        );
    }
    ok(&["inspect", text(&sol)]);
    ok(&["compare", text(&sol), text(&sol)]);
    assert_eq!(
        cli(&["inspect", text(&sol), "--eval-boards", "2"])
            .status
            .code(),
        Some(2)
    );
    ok(&["status", text(&resumed), "--format", "json"]);
    ok(&[
        "evaluate",
        text(&resumed),
        "--eval-boards",
        "2",
        "--seed",
        "7",
    ]);
    ok(&[
        "derive",
        text(&resumed),
        "--line",
        "BTN c, BB x",
        "--board",
        "Ks 7h 2d",
    ]);
    let mut browse = Command::new(env!("CARGO_BIN_EXE_solvers"))
        .args(["browse", text(&sol), "--color", "never", "--node", "root"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    browse.stdin.take().unwrap().write_all(b"quit\n").unwrap();
    let result = browse.wait_with_output().unwrap();
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
}

#[test]
#[ignore = "requires prebuilt trunk and EHS² tables; run explicitly with --release --ignored"]
fn tiny_l1_evaluates_from_checkpoint_and_stored_solution() {
    let dir = tempfile::tempdir().unwrap();
    let config = L0
        .replace(
            "flop, turn, river { checkdown }",
            "flop { replace bet [50%] } turn, river { checkdown }",
        )
        .replace("[solver.leaves]", "[solver.leaves]\nlevels = 2")
        + "\n[solver.values]\nthree_way = 'checkdown'\n";
    let config = input(dir.path(), "l1.toml", &config);
    let run = dir.path().join("run");
    ok(&["solve", text(&config), "--out", text(&run)]);
    let checkpoint = run.join("checkpoint.mwckpt");
    let solution = run.join("solution.mwsol");
    assert!(checkpoint.is_file());
    assert!(solution.is_file());
    assert!(!run.join("postflop.mwpost").exists());
    ok(&["evaluate", text(&run), "--eval-boards", "2", "--seed", "7"]);
    ok(&[
        "evaluate",
        text(&checkpoint),
        "--eval-boards",
        "2",
        "--seed",
        "7",
    ]);
    ok(&["evaluate", text(&solution)]);
    let ev: serde_json::Value =
        serde_json::from_slice(&ok(&["inspect", text(&run), "--view", "ev"]).stdout).unwrap();
    assert_eq!(ev["unit"], "BB");
    assert_eq!(ev["seats"][0]["seat"], 0);
    assert_eq!(ev["seats"][0]["position"], "BTN");
    let report: serde_json::Value =
        serde_json::from_str(&std::fs::read_to_string(run.join("run.json")).unwrap()).unwrap();
    assert_eq!(report["evaluation"]["seats"][0]["seat"], 0);
    assert_eq!(report["evaluation"]["seats"][0]["position"], "BTN");
    let bare = cli(&[
        "evaluate",
        text(&solution),
        "--eval-boards",
        "2",
        "--seed",
        "7",
    ]);
    assert!(!bare.status.success());
    assert!(bare.stdout.is_empty());
    let stderr = String::from_utf8_lossy(&bare.stderr);
    assert!(
        stderr.contains("checkpoint") || stderr.contains("run directory"),
        "{stderr}"
    );
}

#[test]
fn artifact_output_contracts() {
    let dir = tempfile::tempdir().unwrap();
    let sol = dir.path().join("solution.mwsol");
    common::write_uniform_trunk_solution(&sol, common::PREFLOP);
    let path = text(&sol);
    let json =
        |args: &[&str]| serde_json::from_slice::<serde_json::Value>(&ok(args).stdout).unwrap();
    for actor in ["ZZ", "999", "resource limit"] {
        let out = cli(&["inspect", path, "--actor", actor]);
        assert_eq!(out.status.code(), Some(2));
        assert!(String::from_utf8_lossy(&out.stderr).contains("NLH003:"));
    }
    let out = cli(&["export", path, "lock"]);
    assert_eq!(out.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&out.stderr).contains("postflop .sol"));
    let tree = json(&["export", path, "tree", "--node", "all"]);
    let tree = tree.as_array().unwrap();
    assert!(tree.iter().all(|n| n["kind"] == "action"));
    assert_eq!(tree[0]["history"], "");
    let reader = mw_preflop::mwsol::MwSolReader::open(&sol).unwrap();
    fn walk(m: &mw_preflop::mwsol::MultiwaySolutionMetadata, key: [u8; 16], out: &mut Vec<String>) {
        let state = m.public_states.iter().find(|n| n.history == key).unwrap();
        if state.actor.is_some() {
            out.push(mw_preflop::views::display_history(m, key));
        }
        for i in 0..state.legal_actions.len() {
            if let Some(e) = m
                .histories
                .iter()
                .find(|e| e.parent == key && e.action_index as usize == i)
            {
                walk(m, e.key, out);
            }
        }
    }
    let mut expected = Vec::new();
    walk(reader.metadata(), [0; 16], &mut expected);
    assert_eq!(
        tree.iter()
            .map(|r| r["history"].as_str().unwrap())
            .collect::<Vec<_>>(),
        expected
    );
    let terminal = reader
        .metadata()
        .public_states
        .iter()
        .find(|n| n.actor.is_none())
        .unwrap();
    let node = mw_preflop::views::display_history(reader.metadata(), terminal.history);
    assert_eq!(
        json(&["export", path, "tree", "--node", &node])[0]["kind"],
        "terminal"
    );
    let ranges = json(&["export", path, "range", "--node", "root", "--node", "f"]);
    let rows = ranges.as_array().unwrap();
    assert!(
        rows.iter()
            .all(|r| r["history"] == "" || r["history"] == "f")
    );
    let aa = rows
        .iter()
        .find(|row| row["history"] == "f" && row["seat"] == "SB" && row["class"] == "AA")
        .unwrap();
    assert!(aa.get("combo").is_none());
    let inspected_range = json(&["inspect", path, "--view", "range", "--node", "f"]);
    let cell = &inspected_range["ranges"][1]["grid"][0][0];
    assert_eq!(cell["class"], "AA");
    assert!(cell.get("hand").is_none());
    let csv = String::from_utf8(ok(&["export", path, "range", "--format", "csv"]).stdout).unwrap();
    assert!(csv.starts_with("history,seat,class,weight\n"));
    let comparison = json(&["compare", path, path]);
    let mut keys: Vec<_> = comparison
        .as_object()
        .unwrap()
        .keys()
        .map(String::as_str)
        .collect();
    keys.sort();
    assert_eq!(
        keys,
        [
            "basis",
            "iteration_delta",
            "left_stop_status",
            "max_strategy_l1",
            "mean_strategy_l1",
            "only_left",
            "only_right",
            "right_stop_status",
            "shared_infosets"
        ]
    );
    assert_eq!(comparison["iteration_delta"], 0);
    for command in [
        vec!["evaluate", path],
        vec!["inspect", path, "--view", "ev"],
    ] {
        let ev = json(&command);
        assert_eq!(ev["stored_evaluation"]["seats"][0]["seat"], 0);
        assert_eq!(ev["stored_evaluation"]["seats"][0]["position"], "BTN");
    }
    for command in [
        vec!["export", path, "summary"],
        vec!["inspect", path, "--view", "summary"],
    ] {
        assert_eq!(json(&command)["utility_unit"], "BB");
    }
    let csv =
        String::from_utf8(ok(&["export", path, "summary", "--format", "csv"]).stdout).unwrap();
    assert!(csv.lines().next().unwrap().ends_with(",utility_unit"));
    assert!(csv.lines().nth(1).unwrap().ends_with(",BB"));
    let icm = dir.path().join("icm.mwsol");
    common::write_uniform_trunk_solution(
        &icm,
        &format!(
            "{}\n[economics]\nkind = 'tournament'\npayouts = [100.0, 60.0, 0.0]\n",
            common::PREFLOP
        ),
    );
    assert_eq!(
        json(&["export", text(&icm), "summary"])["utility_unit"],
        "prizes"
    );
    assert_eq!(
        json(&["inspect", text(&icm), "--view", "summary"])["utility_unit"],
        "prizes"
    );
    assert_eq!(cli(&["compare", path, text(&icm)]).status.code(), Some(2));
    let missing = dir.path().join("missing.mwsol");
    common::write_uniform_trunk_solution_without_evaluation(&missing, common::PREFLOP);
    assert_eq!(cli(&["evaluate", text(&missing)]).status.code(), Some(2));
}
