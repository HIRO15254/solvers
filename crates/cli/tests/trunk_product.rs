//! Product-level trunk contracts. Table-building tests require a release build.
#![cfg(feature = "p2")]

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
leaf_groups = 'none'
boards = 2
eval_boards = 2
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
    assert_eq!(value["effectiveConfig"]["solver"]["kind"], "trunk");
    assert_eq!(
        value["effectiveConfig"]["solver"]["stop"]["max_iterations"],
        2
    );
    let bad = input(
        dir.path(),
        "bad.toml",
        &L0.replace("check_every = 1", "check_every = 1\ntarget = '1%pot'"),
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
        estimate["resources"]["requiredBytes"].as_u64().unwrap()
            > estimate["resources"]["limitBytes"].as_u64().unwrap()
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
fn retired_trunk_checkpoints_explain_the_required_resolve() {
    let dir = tempfile::tempdir().unwrap();
    let checkpoint = dir.path().join("checkpoint.mwckpt");
    let mut header = [0u8; 50];
    header[..8].copy_from_slice(b"SLVRMWCP");
    let out = dir.path().join("resumed");
    for version in [8u16, 9] {
        header[8..10].copy_from_slice(&version.to_le_bytes());
        std::fs::write(&checkpoint, header).unwrap();
        let failed = cli(&["resume", text(&checkpoint), "--out", text(&out)]);
        let message = String::from_utf8_lossy(&failed.stderr);
        assert_eq!(failed.status.code(), Some(3), "{message}");
        assert!(
            message.contains(&format!(
                "trunk checkpoint version {version} is no longer supported; re-solve from the current configuration"
            )),
            "{message}"
        );
        assert!(!out.exists());
    }
}

#[test]
fn retired_trunk_solutions_explain_the_required_resolve() {
    let dir = tempfile::tempdir().unwrap();
    let solution = dir.path().join("solution.mwsol");
    let mut header = [0u8; mw_preflop::mwsol::MWSOL_HEADER_LEN];
    header[..8].copy_from_slice(b"SLVRMWSL");
    for version in [6u16, 7] {
        header[8..10].copy_from_slice(&version.to_le_bytes());
        std::fs::write(&solution, header).unwrap();
        let failed = cli(&["inspect", text(&solution)]);
        let message = String::from_utf8_lossy(&failed.stderr);
        assert_eq!(failed.status.code(), Some(3), "{message}");
        assert!(
            message.contains(&format!(
                "trunk .mwsol version {version} is no longer supported; re-solve from the current configuration"
            )),
            "{message}"
        );
    }
}

#[test]
#[ignore = "requires release trunk tables and potentially a cold table build"]
fn l0_resume_and_artifact_commands() {
    let dir = tempfile::tempdir().unwrap();
    let cache = dir.path().join("cache");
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
        ok(&[
            "--cache-dir",
            text(&cache),
            "solve",
            text(cfg),
            "--out",
            text(out),
        ]);
    }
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
        "--cache-dir",
        text(&cache),
        "resume",
        text(&partial),
        "--out",
        text(&resumed),
        "--max-iterations",
        "4",
    ]);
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
    for args in [
        vec!["inspect", text(&sol), "--samples", "4"],
        vec!["inspect", text(&sol), "--br-traversals", "4"],
        vec!["inspect", text(&sol), "--eval-boards", "2"],
        vec!["evaluate", text(&sol), "--samples", "4"],
        vec!["evaluate", text(&sol), "--br-traversals", "4"],
    ] {
        assert_eq!(cli(&args).status.code(), Some(2), "{args:?}");
    }
    ok(&["status", text(&resumed), "--format", "json"]);
    ok(&[
        "--cache-dir",
        text(&cache),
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
#[ignore = "requires release trunk and EHS² tables"]
fn tiny_l1_evaluates_from_checkpoint_and_stored_solution() {
    let dir = tempfile::tempdir().unwrap();
    let config = L0.replace("flop, turn, river { checkdown }", "flop { replace bet [50%] } turn, river { checkdown }")
        .replace("leaf_groups = 'none'", "leaf_groups = 'none'\nbuckets = 1\nlevels = 1\nlow_spr_levels = 'none'\nflop_groups = 'none'\nhand = 'none'\nopponent_levels = 'none'");
    let config = input(dir.path(), "l1.toml", &config);
    let cache = dir.path().join("cache");
    let run = dir.path().join("run");
    ok(&[
        "--cache-dir",
        text(&cache),
        "solve",
        text(&config),
        "--out",
        text(&run),
    ]);
    let checkpoint = run.join("checkpoint.mwckpt");
    let solution = run.join("solution.mwsol");
    assert!(checkpoint.is_file());
    assert!(solution.is_file());
    assert!(!run.join("postflop.mwpost").exists());
    ok(&[
        "--cache-dir",
        text(&cache),
        "evaluate",
        text(&run),
        "--eval-boards",
        "2",
        "--seed",
        "7",
    ]);
    ok(&[
        "--cache-dir",
        text(&cache),
        "evaluate",
        text(&checkpoint),
        "--eval-boards",
        "2",
        "--seed",
        "7",
    ]);
    ok(&["evaluate", text(&solution)]);
    let bare = cli(&[
        "--cache-dir",
        text(&cache),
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
