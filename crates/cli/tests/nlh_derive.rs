//! M8 CLI contract, including a real tiny P2 solve and a derived P1 solve.

mod common;

use std::path::Path;
use std::process::{Command, Output};

const LINE: &str = "BTN c, BB x"; // SB implicitly folds.
const BOARD: &str = "Ks 7h 2d";
const BASE: &str = r#"schema = 'solvers.nlh/v1'
[meta]
name = 'derived test'
description = 'Postflop base'
[tree]
script = 'flop when unopened { force bet [a] } turn, river { checkdown }'
[solver.stop]
max_iterations = 2
[run]
threads = 1
memory = '64MiB'
"#;

fn cli(args: &[&str]) -> Output {
    Command::new(env!("CARGO_BIN_EXE_solvers"))
        .args(args)
        .output()
        .unwrap()
}
fn ok(args: &[&str]) -> Output {
    let result = cli(args);
    assert!(
        result.status.success(),
        "{args:?}: {}",
        String::from_utf8_lossy(&result.stderr)
    );
    result
}
fn text(p: &Path) -> &str {
    p.to_str().unwrap()
}

#[test]
#[ignore = "requires prebuilt trunk showdown tables; run explicitly with --release --ignored"]
fn saved_preflop_profile_derives_reproducible_solvable_p1_and_rejects_invalid_inputs() {
    let dir = tempfile::tempdir().unwrap();
    let p2 = dir.path().join("p2.toml");
    let run = dir.path().join("p2-run");
    std::fs::write(&p2, common::PREFLOP).unwrap();
    ok(&["solve", text(&p2), "--out", text(&run)]);
    let summary: serde_json::Value =
        serde_json::from_slice(&std::fs::read(run.join("run.json")).unwrap()).unwrap();
    assert_eq!(summary["utilityUnit"], "BB");
    assert_eq!(summary["iterations"], 2);
    assert!(summary["wallSecs"].is_number());
    assert!(summary.get("sweeps").is_none());
    let rows: Vec<serde_json::Value> = std::fs::read_to_string(run.join("progress.jsonl"))
        .unwrap()
        .lines()
        .map(|line| serde_json::from_str(line).unwrap())
        .collect();
    let last = rows.last().unwrap();
    assert_eq!(last["iteration"], 2);
    assert!(last["elapsed_secs"].is_number());
    assert!(last.get("sweeps").is_none());
    assert!(last.get("elapsedSecs").is_none());
    assert!(last["nash_conv"].is_number());
    assert!(last.get("nashConv").is_none());
    let status: serde_json::Value =
        serde_json::from_slice(&ok(&["status", text(&run), "--format", "json"]).stdout).unwrap();
    assert_eq!(status["state"], "completed");
    assert_eq!(status["progress"], last["iteration"]);
    let nondecimal = dir.path().join("nondecimal.toml");
    let nondecimal_run = dir.path().join("nondecimal-run");
    std::fs::write(&nondecimal, nondecimal_config()).unwrap();
    ok(&["solve", text(&nondecimal), "--out", text(&nondecimal_run)]);
    assert_derive_artifact_contract(
        &run.join(runfiles::RUN_SOLUTION_FILE),
        &nondecimal_run.join(runfiles::RUN_SOLUTION_FILE),
        true,
    );
}

#[test]
fn trunk_mwsol_derives_reproducible_p1_without_evaluation() {
    let dir = tempfile::tempdir().unwrap();
    let run = dir.path().join("p2-run");
    std::fs::create_dir(&run).unwrap();
    let solution = run.join(runfiles::RUN_SOLUTION_FILE);
    let hash = common::write_uniform_trunk_solution_without_evaluation(&solution, common::PREFLOP);
    let mut manifest = runfiles::RunManifest::new(
        "uniform-preflop-fixture",
        "mw-preflop",
        Some("solvers.nlh/v1".into()),
        runfiles::config_hash_hex(&hash),
        Vec::new(),
    );
    manifest.finish(runfiles::RunState::Completed, Some("max-iterations".into()));
    manifest.write_atomic(&run).unwrap();

    let nondecimal_sol = dir.path().join("nondecimal.mwsol");
    common::write_uniform_trunk_solution_without_evaluation(&nondecimal_sol, &nondecimal_config());
    assert_derive_artifact_contract(&solution, &nondecimal_sol, false);
}

fn nondecimal_config() -> String {
    common::PREFLOP.replace("stack = 3", "stack = 3\nbb_chips = 3\nsb = '1c'")
}

fn assert_derive_artifact_contract(solution: &Path, nondecimal_sol: &Path, evaluated: bool) {
    let run = solution.parent().unwrap();
    let directory = run.parent().unwrap();
    let base = directory.join("base.toml");
    let out = directory.join("derived.toml");
    std::fs::write(&base, BASE).unwrap();
    let export = |view: &str, node: &str| -> serde_json::Value {
        serde_json::from_slice(&ok(&["export", text(solution), view, "--node", node]).stdout)
            .unwrap()
    };
    let root = export("tree", "root");
    let root_row = &root[0];
    assert_eq!(root_row["history"], "");
    assert_eq!(root_row["actor"], "BTN");
    // `actions`, `children` and `child_kinds` are parallel lists: child i is reached by action i.
    let actions = root_row["actions"].as_array().unwrap();
    assert!(actions.len() >= 3);
    assert_eq!(
        actions.len(),
        root_row["children"].as_array().unwrap().len()
    );
    for (index, action) in actions.iter().enumerate() {
        let child = export("tree", action.as_str().unwrap());
        assert_eq!(child[0]["history"], root_row["children"][index]);
        assert_eq!(child[0]["kind"], root_row["child_kinds"][index]);
    }
    let after_call = export("tree", "c");
    assert_eq!(after_call[0]["actor"], "SB");
    let after_fold = export("tree", "cf");
    assert_eq!(after_fold[0]["actor"], "BB");
    for (name, number) in [("BTN", "0"), ("SB", "1"), ("BB", "2")] {
        let query = |actor| -> serde_json::Value {
            serde_json::from_slice(
                &ok(&[
                    "inspect",
                    text(solution),
                    "--view",
                    "strategy",
                    "--actor",
                    actor,
                ])
                .stdout,
            )
            .unwrap()
        };
        assert_eq!(query(name), query(number));
    }
    let invalid_actor = cli(&[
        "inspect",
        text(solution),
        "--view",
        "strategy",
        "--actor",
        "UTG",
    ]);
    assert!(!invalid_actor.status.success());
    let strategies = export("strategy", "root");
    let aa = strategies
        .as_array()
        .unwrap()
        .iter()
        .find(|row| row["class"] == "AA")
        .expect("saved AA class");
    assert_eq!(aa["actor"], "BTN");
    // A class row represents its per-combo weight, not six times that weight.
    assert_eq!(aa["weight"], 1.0);
    let summary = export("summary", "root");
    assert_eq!(summary["iterations"], 2);
    assert!(summary["nodes"].as_u64().unwrap() > 0);
    assert!(summary["stored_nodes"].as_u64().unwrap() > 0);
    assert_eq!(summary["pot"], root_row["pot"]);
    assert!(summary["wall_secs"].is_number());
    assert!(summary["effective_stack"].is_null());
    assert!(summary.get("sweeps").is_none());
    let mut saved = mw_preflop::mwsol::MwSolReader::open(solution).unwrap();
    let metadata = saved.metadata().clone();
    let mut blocks = Vec::with_capacity(saved.strategy_count());
    let mut cursor = 0;
    loop {
        let page = saved
            .read_strategy_page(cursor, mw_preflop::mwsol::MWSOL_MAX_PAGE_LIMIT)
            .unwrap();
        blocks.extend(page.strategies);
        let Some(next) = page.next_cursor else { break };
        cursor = next;
    }
    let tree = export("tree", "all");
    // `--node all` selects the action nodes; the summary also counts terminals.
    assert!(
        tree.as_array()
            .unwrap()
            .iter()
            .all(|row| row["kind"] == "action")
    );
    assert_eq!(
        tree.as_array().unwrap().len(),
        metadata
            .public_states
            .iter()
            .filter(|state| state.actor.is_some())
            .count()
    );
    assert!(summary["nodes"].as_u64().unwrap() > tree.as_array().unwrap().len() as u64);
    for row in tree.as_array().unwrap() {
        let history =
            mw_preflop::views::parse_history(&metadata, row["history"].as_str().unwrap()).unwrap();
        assert_eq!(
            row["stored"],
            blocks.iter().any(|block| block.key.history == history),
            "{row}"
        );
    }
    let stored_count = metadata
        .public_states
        .iter()
        .filter(|state| {
            blocks
                .iter()
                .any(|block| block.key.history == state.history)
        })
        .count();
    assert_eq!(summary["stored_nodes"], stored_count);
    assert!(
        root_row["actions"]
            .as_array()
            .unwrap()
            .iter()
            .any(|v| v == "raise to 2")
    );
    assert_eq!(export("tree", "r2"), export("tree", "r2000c"));
    let inspect = |node: &str| -> serde_json::Value {
        serde_json::from_slice(&ok(&["inspect", text(solution), "--node", node]).stdout).unwrap()
    };
    let inspected = inspect("root");
    for key in [
        "iterations",
        "wall_secs",
        "pot",
        "effective_stack",
        "nodes",
        "stored_nodes",
    ] {
        assert_eq!(inspected["summary"][key], summary[key], "{key}");
    }
    assert_eq!(inspected["node"]["actor"], "BTN");
    if evaluated {
        assert_eq!(inspected["summary"]["seats"][0]["seat"], "BTN");
    } else {
        assert_eq!(inspected["summary"]["seats"], serde_json::json!([]));
    }
    assert_eq!(inspected["strategy13x13"][0][0]["weight"], 1.0);
    assert_eq!(inspect("r2"), inspect("r2000c"));
    let bad_inspect = cli(&["inspect", text(solution), "--node", "r999"]);
    assert_eq!(bad_inspect.status.code(), Some(2));
    let repeated: serde_json::Value = serde_json::from_slice(
        &ok(&[
            "export",
            text(solution),
            "tree",
            "--node",
            "root",
            "--node",
            "r2",
        ])
        .stdout,
    )
    .unwrap();
    assert_eq!(repeated.as_array().unwrap().len(), 2);
    assert_eq!(repeated[0], root[0]);
    let invalid = cli(&["export", text(solution), "tree", "--node", "r999"]);
    assert_eq!(invalid.status.code(), Some(2));
    for (view, columns) in [
        (
            "tree",
            "history,kind,street,actor,pot,stored,actions,children,child_kinds",
        ),
        ("actions", "history,street,actor,action,frequency"),
        (
            "strategy",
            "history,actor,class,weight,probabilities,status",
        ),
    ] {
        let output = ok(&[
            "export",
            text(solution),
            view,
            "--node",
            "root",
            "--format",
            "csv",
        ]);
        let csv = String::from_utf8(output.stdout).unwrap();
        assert_eq!(csv.lines().next().unwrap(), columns);
        assert!(csv.ends_with('\n'));
        if view == "actions" || view == "strategy" {
            let mut checked = 0;
            for line in csv.lines().skip(1) {
                let fields: Vec<_> = line.split(',').collect();
                let numbers: Vec<_> = if view == "actions" {
                    vec![fields[4]]
                } else {
                    std::iter::once(fields[3])
                        .chain(fields[4].split('|'))
                        .collect()
                };
                for number in numbers.into_iter().filter(|number| !number.is_empty()) {
                    let (_, decimals) = number.split_once('.').expect("decimal CSV value");
                    assert_eq!(decimals.len(), 6, "{line}");
                    assert!(decimals.bytes().all(|byte| byte.is_ascii_digit()), "{line}");
                    checked += 1;
                }
            }
            assert!(checked > 0, "{view} CSV has no numeric values");
        }
    }
    let output_path = directory.join("tree.json");
    ok(&[
        "export",
        text(solution),
        "tree",
        "--node",
        "root",
        "--output",
        text(&output_path),
    ]);
    let written: serde_json::Value =
        serde_json::from_slice(&std::fs::read(&output_path).unwrap()).unwrap();
    assert_eq!(written, root);

    let tree = |node: &str| -> serde_json::Value {
        serde_json::from_slice(
            &ok(&["export", text(nondecimal_sol), "tree", "--node", node]).stdout,
        )
        .unwrap()
    };
    assert!(
        tree("root")[0]["actions"]
            .as_array()
            .unwrap()
            .iter()
            .any(|v| v.as_str().is_some_and(|s| s.contains("6c")))
    );
    assert_eq!(tree("r2"), tree("r6c"));
    let args = [
        "derive",
        text(run),
        "--line",
        LINE,
        "--board",
        BOARD,
        "--base",
        text(&base),
        "--out",
        text(&out),
    ];
    let first = ok(&args);
    assert!(String::from_utf8_lossy(&first.stderr).contains("unvisited classes"));
    let bytes = std::fs::read(&out).unwrap();
    ok(&args);
    assert_eq!(bytes, std::fs::read(&out).unwrap());
    let stdout = ok(&args[..args.len() - 2]);
    assert_eq!(bytes, stdout.stdout);
    let effective = directory.join("effective.toml");
    ok(&[
        "validate",
        text(&out),
        "--write-effective",
        text(&effective),
    ]);
    assert_eq!(bytes, std::fs::read(&effective).unwrap());
    let doc = spot::Document::parse(std::str::from_utf8(&bytes).unwrap(), &out).unwrap();
    assert_eq!(doc.spot.product, spot::Product::HuPostflop);
    assert_eq!(doc.spot.meta.name.as_deref(), Some("derived test"));
    let provenance = doc.spot.meta.derived_from.as_ref().unwrap();
    let manifest = runfiles::RunManifest::read(run).unwrap();
    assert_eq!(provenance.run_id.as_deref(), Some(manifest.run_id.as_str()));
    assert_eq!(provenance.line.as_deref(), Some(LINE));
    assert_eq!(provenance.board.as_deref(), Some(BOARD));
    assert_eq!(
        provenance.solution_hash.as_deref(),
        Some(
            blake3::hash(&std::fs::read(solution).unwrap())
                .to_hex()
                .as_str()
        )
    );
    // Independently walk the stored edges and multiply actual saved class
    // probabilities, including BB's check after BTN call and SB fold.
    for seat in [0, 2] {
        for class in [0, 14, 28] {
            // AA, KK, QQ
            let mut probability = 1.0_f64;
            let mut history = [0; 16];
            for (actor, label) in [(0, "call:1000"), (1, "fold"), (2, "check")] {
                let edge = metadata
                    .histories
                    .iter()
                    .find(|e| e.parent == history && e.actor == actor && e.action == label)
                    .unwrap();
                if actor as usize == seat {
                    let block = blocks
                        .iter()
                        .find(|b| {
                            b.key.history == history
                                && b.key.actor == actor
                                && b.key.bucket_path[0] == class
                        })
                        .unwrap();
                    probability *= f64::from(block.probabilities[edge.action_index as usize]);
                }
                history = edge.key;
            }
            assert!(probability > 0.0);
            let label = ["AA", "KK", "QQ"][class as usize / 14];
            let starting: nlh::Range = label.parse().unwrap();
            let derived: nlh::Range = doc.spot.ranges[nlh::SeatId(seat as u8)]
                .text
                .parse()
                .unwrap();
            for combo in 0..nlh::NUM_COMBOS {
                if starting.weight(combo) > 0.0 {
                    assert_eq!(derived.weight(combo), probability as f32);
                }
            }
        }
    }
    ok(&[
        "solve",
        text(&out),
        "--out",
        text(&directory.join("p1-run")),
    ]);
    let inherited = ok(&["derive", text(run), "--line", LINE, "--board", BOARD]);
    assert!(String::from_utf8_lossy(&inherited.stderr).contains("inherited postflop checkdown"));
    std::fs::write(&base, format!("{BASE}\n[spot]\nline = 'invalid replaced line'\n[ranges]\nBTN = 'invalid replaced range'\n")).unwrap();
    let replaced = ok(&args);
    let warnings = String::from_utf8_lossy(&replaced.stderr);
    assert!(
        warnings.contains("base [spot] replaced") && warnings.contains("base [ranges] replaced")
    );
    let mut manifest = manifest;
    manifest.state = runfiles::RunState::Canceled;
    manifest.write_atomic(run).unwrap();
    assert!(String::from_utf8_lossy(&ok(&args).stderr).contains("state is canceled"));
    std::fs::write(&base, BASE).unwrap();
    let failed = directory.join("must-not-exist.toml");
    for (line, board, extra, message) in [
        (
            "BTN r2.2, BB c",
            BOARD,
            "",
            "BTN: requested raise-to:2200; available actions:",
        ),
        ("BTN c, SB c, BB x", BOARD, "", "3+ players remain"),
        ("BTN c, BB x / BB x, BTN x", BOARD, "", "preflop-only"),
        (LINE, "Ks Ks 2d", "", "distinct cards"),
        (
            LINE,
            BOARD,
            "[table]\nplayers = 3\nstack = 4\n",
            "base [table] does not match",
        ),
        (
            LINE,
            BOARD,
            "[economics.rake]\nrate = 0.05\n",
            "base [economics] does not match",
        ),
        ("", BOARD, "", "closed preflop"),
        ("BTN c", BOARD, "", "not facing a bet"),
        (LINE, "Ks 7h 2d 3c", "", "three-card flop"),
        (
            LINE,
            BOARD,
            "[solver]\nbunching = true\n",
            "belongs to the other product",
        ),
        (
            LINE,
            BOARD,
            "[output]\nsolution_streets = 'invalid'\n",
            "output.solution_streets",
        ),
    ] {
        std::fs::write(&base, format!("{BASE}\n{extra}")).unwrap();
        let result = cli(&[
            "derive",
            text(run),
            "--line",
            line,
            "--board",
            board,
            "--base",
            text(&base),
            "--out",
            text(&failed),
        ]);
        assert_eq!(
            result.status.code(),
            Some(2),
            "{}",
            String::from_utf8_lossy(&result.stderr)
        );
        assert!(
            String::from_utf8_lossy(&result.stderr).contains(message),
            "{}",
            String::from_utf8_lossy(&result.stderr)
        );
        assert!(!failed.exists());
    }
    let missing = directory.join("missing");
    std::fs::create_dir(&missing).unwrap();
    let result = cli(&[
        "derive",
        text(&missing),
        "--line",
        LINE,
        "--board",
        BOARD,
        "--out",
        text(&failed),
    ]);
    assert_eq!(result.status.code(), Some(3));
    assert!(String::from_utf8_lossy(&result.stderr).contains("solution.mwsol"));
    assert!(!failed.exists());
    std::fs::write(solution, "corrupt solution").unwrap();
    let result = cli(&[
        "derive",
        text(run),
        "--line",
        LINE,
        "--board",
        BOARD,
        "--out",
        text(&failed),
    ]);
    assert_eq!(result.status.code(), Some(3));
    assert!(String::from_utf8_lossy(&result.stderr).contains("invalid Preflop solution"));
    assert!(!failed.exists());
}
