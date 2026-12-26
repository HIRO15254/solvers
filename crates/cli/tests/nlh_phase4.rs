//! Phase 4 query acceptance, with exact BB amounts and self-contained artifacts.
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};

const RIVER: &str = r#"schema = "solvers.nlh/v1"
[table]
players = 6
stack = 12.75
[spot]
line = "BTN r2.5, BB c / BB x, BTN x / BB x, BTN x"
board = "Ks 7h 2d 3c 9s"
[ranges]
BTN = "AhAd,QhQd"
BB = "JhJd,ThTd"
[tree]
script = '''river { replace bet [3.3bb] replace raise [a] }'''
[solver.stop]
max_iterations = 8
check_every = 4
[run]
threads = 1
memory = "1GiB"
"#;

fn cli(args: &[&str], input: &str) -> Output {
    let mut child = Command::new(env!("CARGO_BIN_EXE_solvers"))
        .args(args)
        .env("NO_COLOR", "1")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    // A child that rejects its arguments can exit before it reads stdin.
    match child.stdin.take().unwrap().write_all(input.as_bytes()) {
        Err(e) if e.kind() == std::io::ErrorKind::BrokenPipe => {}
        result => result.unwrap(),
    }
    child.wait_with_output().unwrap()
}
fn ok(args: &[&str], input: &str) -> String {
    let result = cli(args, input);
    assert!(
        result.status.success(),
        "{args:?}: {}",
        String::from_utf8_lossy(&result.stderr)
    );
    String::from_utf8(result.stdout).unwrap()
}
fn path(path: &Path) -> &str {
    path.to_str().unwrap()
}

#[test]
fn inspect_resolves_scaled_action_labels() {
    let temp = tempfile::tempdir().unwrap();
    let config = temp.path().join("river.toml");
    std::fs::write(&config, RIVER).unwrap();
    let run = temp.path().join("run");
    ok(&["solve", path(&config), "--out", path(&run)], "");
    let sol = run.join("solution.sol");
    let rejected = |args: &[&str], flag: &str| {
        let result = cli(args, "");
        let stderr = String::from_utf8_lossy(&result.stderr);
        assert_eq!(result.status.code(), Some(2), "{args:?}: {stderr}");
        assert!(stderr.contains(flag), "{args:?}: {stderr}");
    };
    for (flag, value) in [("--river-iterations", "5"), ("--river-target", "0.1")] {
        rejected(&["inspect", path(&config), flag, value], flag);
    }
    for (flag, value) in [("--iterations", "5"), ("--target-nash-conv", "0.1")] {
        rejected(&["inspect", "--sol", path(&sol), flag, value], flag);
    }
    {
        rejected(
            &[
                "inspect",
                "--sol",
                path(&sol),
                "--view",
                "ev",
                "--node",
                "r1",
                "--actor",
                "oop",
            ],
            "--node",
        );
        for (flag, value) in [
            ("--view", "node"),
            ("--node", "root"),
            ("--actor", "oop"),
            ("--seed", "0"),
            ("--eval-boards", "2"),
        ] {
            rejected(&["inspect", "--sol", path(&sol), flag, value], flag);
            rejected(&["inspect", path(&config), flag, value], flag);
        }
    }
    let commands =
        "grid bet 3300c\ngrid bet 3.3bb\ngo bet 3300c\nshow\nroot\ngo bet 3.3bb\nshow\nquit\n";
    for args in [
        vec!["inspect", path(&config)],
        vec!["inspect", "--sol", path(&sol)],
    ] {
        let output = ok(&args, commands);
        assert!(!output.contains("error:"), "{output}");
        assert_eq!(
            output.matches("bet 3.3 (overall freq").count(),
            2,
            "{output}"
        );
        assert_eq!(output.matches("history: r3.3").count(), 2, "{output}");
    }
}

fn solve_for_comparison(dir: &Path, name: &str, config: &str) -> PathBuf {
    let input = dir.join(format!("{name}.toml"));
    let run = dir.join(name);
    std::fs::write(&input, config).unwrap();
    ok(&["solve", path(&input), "--out", path(&run)], "");
    run.join("solution.sol")
}

#[test]
fn comparison_checks_chip_scale_unless_cross_game() {
    let temp = tempfile::tempdir().unwrap();
    let raw = RIVER
        .replace(
            "players = 6\nstack = 12.75",
            "players = 2\nbb_chips = 3\nsb = '1c'\nstack = '75c'",
        )
        .replace("BTN r2.5", "BTN r15c")
        .replace(
            "river { replace bet [3.3bb] replace raise [a] }",
            "river { checkdown }",
        );
    let left = solve_for_comparison(temp.path(), "scale3", &raw);
    let right = solve_for_comparison(
        temp.path(),
        "scale6",
        &raw.replace("bb_chips = 3", "bb_chips = 6"),
    );

    let result = cli(&["compare", path(left.parent().unwrap()), path(&right)], "");
    let stderr = String::from_utf8_lossy(&result.stderr);
    assert_eq!(result.status.code(), Some(2), "{stderr}");
    assert!(stderr.contains("bb_chips"), "{stderr}");

    let report: serde_json::Value = serde_json::from_str(&ok(
        &[
            "compare",
            path(&left),
            path(right.parent().unwrap()),
            "--cross-game",
        ],
        "",
    ))
    .unwrap();
    assert_eq!(report["max_strategy_l1"], 0.0);
}

#[test]
fn comparison_checks_economics_unless_cross_game() {
    let temp = tempfile::tempdir().unwrap();
    let solve = |name: &str, economics: &str| {
        solve_for_comparison(temp.path(), name, &format!("{RIVER}{economics}"))
    };
    let cash = solve("cash", "");
    let raked = solve("raked", "[economics.rake]\nrate = 0.05\n");
    let more_rake = solve("more-rake", "[economics.rake]\nrate = 0.1\ncap = 3\n");

    let tournament_config = |payouts: &str, outside: u32| {
        format!(
            "[economics]\nkind = 'tournament'\npayouts = {payouts}\noutside_field = [{outside}]\n"
        )
    };
    let tournament = solve("tournament", &tournament_config("[100, 50]", 20));
    let equivalent = solve(
        "equivalent",
        &tournament_config("[100, 50, 0, 0, 0, 0, 0]", 20),
    );
    let payouts = solve("payouts", &tournament_config("[100, 40]", 20));
    let outside = solve("outside", &tournament_config("[100, 50]", 21));

    assert_eq!(
        ok(&["compare", path(&tournament), path(&equivalent)], ""),
        ok(&["compare", path(&tournament), path(&tournament)], "")
    );
    for (left, right, key) in [
        (&cash, &raked, "economics.rake"),
        (&raked, &more_rake, "economics.rake.rate"),
        (&tournament, &payouts, "economics.payouts"),
        (&tournament, &outside, "economics.outside_field"),
    ] {
        let result = cli(&["compare", path(left), path(right)], "");
        let stderr = String::from_utf8_lossy(&result.stderr);
        assert_eq!(result.status.code(), Some(2), "{stderr}");
        assert!(
            stderr.contains(&format!("different {key}; pass --cross-game")),
            "{stderr}"
        );
        assert!(result.stdout.is_empty());
        let crossed = ok(&["compare", path(left), path(right), "--cross-game"], "");
        let report: serde_json::Value = serde_json::from_str(&crossed).unwrap();
        assert!(report["max_ev_delta"].as_f64().unwrap() > 0.0, "{crossed}");
    }

    let result = cli(
        &["compare", path(&cash), path(&tournament), "--cross-game"],
        "",
    );
    let stderr = String::from_utf8_lossy(&result.stderr);
    assert_eq!(result.status.code(), Some(2), "{stderr}");
    assert!(stderr.contains("different utility units"), "{stderr}");
}

#[test]
fn comparison_requires_hand_identity_even_cross_game() {
    let temp = tempfile::tempdir().unwrap();
    let solve = |name: &str, config: &str| solve_for_comparison(temp.path(), name, config);
    let original = solve("original", RIVER);
    let sizes = solve("sizes", &RIVER.replace("3.3bb", "3.4bb"));
    let support = solve("support", &RIVER.replace("JhJd", "JcJs"));
    let weights = solve("weights", &RIVER.replace("JhJd,ThTd", "JhJd:0.5,ThTd"));
    let result = cli(&["compare", path(&original), path(&sizes)], "");
    assert!(!result.status.success());
    let error = String::from_utf8_lossy(&result.stderr);
    assert!(error.contains("action labels"), "{error}");
    assert!(error.contains("--cross-game"), "{error}");
    ok(
        &["compare", path(&original), path(&sizes), "--cross-game"],
        "",
    );
    for cross in [false, true] {
        let mut args = vec!["compare", path(&original), path(&support)];
        if cross {
            args.push("--cross-game");
        }
        let result = cli(&args, "");
        assert!(!result.status.success());
        let error = String::from_utf8_lossy(&result.stderr);
        assert!(error.contains("hand lists"), "{error}");
    }
    ok(&["compare", path(&original), path(&weights)], "");
    let left = hu_postflop::artifact::load_sol(&original, 0, None).unwrap();
    for other in [&support, &weights] {
        let bytes = std::fs::read(other).unwrap();
        let original_bytes = std::fs::read(&original).unwrap();
        assert_eq!(
            &bytes[114..146],
            &original_bytes[114..146],
            "same stored index checksum"
        );
        let shared = hu_postflop::artifact::load_sol_sharing(other, &left).unwrap();
        let independent = hu_postflop::artifact::load_sol(other, 0, None).unwrap();
        assert!(!std::sync::Arc::ptr_eq(&shared.game, &left.game));
        for seat in [nlh::Player::P0, nlh::Player::P1] {
            assert_eq!(
                shared.game.index.hands.combos(seat),
                independent.game.index.hands.combos(seat)
            );
            assert_eq!(
                shared.game.index.root_ranges[seat],
                independent.game.index.root_ranges[seat]
            );
        }
        assert_eq!(
            shared.stored_values(0).unwrap(),
            independent.stored_values(0).unwrap()
        );
    }
    let range: serde_json::Value =
        serde_json::from_str(&ok(&["export", path(&weights), "range"], "")).unwrap();
    assert!(
        range
            .as_array()
            .unwrap()
            .iter()
            .any(|row| row["seat"] == "oop" && row["weight"] == 0.5)
    );

    // Same config with another stored index must decode that index, not silently
    // substitute the left tree. A matching checksum also cannot hide corruption.
    let malformed = temp.path().join("malformed.sol");
    let mut payload = hu_postflop::sol::read_sol(&original).unwrap();
    payload.index.push(0);
    hu_postflop::sol::write_sol(&malformed, &payload).unwrap();
    assert!(hu_postflop::artifact::load_sol_sharing(&malformed, &left).is_err());
    let corrupted = temp.path().join("corrupted.sol");
    let mut bytes = std::fs::read(&original).unwrap();
    let index_start = hu_postflop::sol::HEADER_LEN
        + u64::from_le_bytes(bytes[50..58].try_into().unwrap()) as usize;
    bytes[index_start] ^= 1;
    std::fs::write(&corrupted, bytes).unwrap();
    let error = hu_postflop::artifact::load_sol_sharing(&corrupted, &left)
        .err()
        .unwrap();
    assert!(format!("{error:#}").contains("index BLAKE3 checksum mismatch"));
    let turn = solve(
        "turn",
        include_str!("../../../examples/hu-postflop/turn_small.toml"),
    );
    let compared: serde_json::Value =
        serde_json::from_str(&ok(&["compare", path(&turn), path(&turn)], "")).unwrap();
    assert_eq!(compared["max_strategy_l1"], 0.0);
    assert_eq!(compared["max_ev_delta"], 0.0);
}

#[test]
fn spec_p1_example_human_output_is_readable_and_pinned() {
    let temp = tempfile::tempdir().unwrap();
    let config = temp.path().join("spec.toml");
    let spec = include_str!("../../../docs/nlh-input-v1.jp.md").replace("\r\n", "\n");
    let example = spec
        .split("### P1: 6max")
        .nth(1)
        .unwrap()
        .split("```toml\n")
        .nth(1)
        .unwrap()
        .split("```")
        .next()
        .unwrap();
    std::fs::write(&config, example).unwrap();
    assert_eq!(
        ok(&["validate", path(&config)], ""),
        concat!(
            "valid: schema=solvers.nlh/v1 product=Postflop amounts=BB utility=BB\n",
            "street: Flop\nboard: Ks 7h 2d\nstarting pot: 5.5\n",
            "OOP: BB remaining stack 97.5\nIP: BTN remaining stack 97.5\n",
            "effective stack: 97.5\nfolded: SB, UTG, HJ, CO\n",
            "line: UTG f*, HJ f*, CO f*, BTN r2.5, SB f*, BB c\n* marks an implied fold\n",
            "economics: cash with rake rate=0.05 cap=4 when=flop_dealt\n",
            "tree rule: flop when donk { remove bet }\n",
            "tree rule: flop { replace bet [33%] }\n",
            "tree rule: flop { replace raise [50%] }\n",
            "tree rule: flop when aggressions >= 2 { replace raise [a] }\n",
            "tree rule: turn when donk { remove bet }\n",
            "tree rule: turn { replace bet [50%] }\n",
            "tree rule: turn when cbet { replace bet [75%] }\n",
            "tree rule: turn { replace raise [a] }\n",
            "tree rule: turn when spr > 3 { replace raise [50%] }\n",
            "tree rule: river { replace bet [50%, a] }\n",
            "tree rule: river when in_position { replace bet [75%, a] }\n",
            "tree rule: river { replace raise [a] }\n",
            "tree rule: flop when aggressions >= 3 { remove raise }\n",
            "tree rule: turn when aggressions >= 3 { remove raise }\n",
        )
    );
}

#[test]
fn human_validation_handles_chip_denominated_economics() {
    let temp = tempfile::tempdir().unwrap();
    let config = temp.path().join("chip-economics.toml");
    let tournament = include_str!("../../../examples/hu-postflop/tournament_icm.toml")
        .replace("players = 2", "players = 2\nbb_chips = 3\nsb = '1c'")
        .replace("BTN r2.5", "BTN r2")
        .replace("outside_field = [10]", "outside_field = ['31c']");
    std::fs::write(&config, &tournament).unwrap();
    let human = ok(&["validate", path(&config)], "");
    assert!(human.contains("amounts=chips utility="), "{human}");
    assert!(
        human.contains("table players=2 field players=3 exact"),
        "{human}"
    );
    let json: serde_json::Value =
        serde_json::from_str(&ok(&["validate", path(&config), "--format", "json"], "")).unwrap();
    assert_eq!(json["amountUnit"], "BB");

    let cash = tournament.replace(
        "[economics]\nkind = \"tournament\"\npayouts = [100, 60, 0]\noutside_field = ['31c']",
        "[economics]\nkind = \"cash\"\n[economics.rake]\nrate = 0.05\ncap = '7c'",
    );
    std::fs::write(&config, cash).unwrap();
    let human = ok(&["validate", path(&config)], "");
    assert!(human.contains("amounts=chips utility=BB"), "{human}");
    assert!(human.contains("cap=7c"), "{human}");
}

#[test]
fn exports_inspection_report_and_comparison_use_bb() {
    let temp = tempfile::tempdir().unwrap();
    let config = temp.path().join("river.toml");
    std::fs::write(&config, RIVER).unwrap();
    let run = temp.path().join("run");
    ok(&["solve", path(&config), "--out", path(&run)], "");
    let sol = run.join("solution.sol");
    let summary: serde_json::Value = serde_json::from_str(&ok(
        &["export", path(&sol), "summary", "--format", "json"],
        "",
    ))
    .unwrap();
    assert_eq!(summary["pot"], 5.5);
    assert_eq!(summary["effective_stack"], 10.25);
    assert_eq!(summary["min_bet"], 1);
    let csv = ok(
        &[
            "export",
            path(&sol),
            "tree",
            "--node",
            "r3.3",
            "--format",
            "csv",
        ],
        "",
    );
    assert!(
        csv.contains("r3.3,action,river,ip,8.8,true,fold|call|raise to 10.25"),
        "{csv}"
    );
    let by_label = ok(
        &[
            "export",
            path(&sol),
            "tree",
            "--node",
            "bet 3.3",
            "--format",
            "csv",
        ],
        "",
    );
    assert_eq!(csv, by_label);
    for view in ["actions", "strategy", "ev", "range"] {
        for format in ["json", "csv"] {
            let text = ok(
                &[
                    "export",
                    path(&sol),
                    view,
                    "--node",
                    "all",
                    "--format",
                    format,
                ],
                "",
            );
            assert!(!text.is_empty());
            if format == "json" {
                serde_json::from_str::<serde_json::Value>(&text).unwrap();
            }
        }
    }
    let inspection = ok(
        &["inspect", "--sol", path(&sol)],
        "show\ngo bet 3.3\nshow\nev\nquit\n",
    );
    assert!(inspection.contains("history: r3.3"));
    assert!(inspection.contains("raise to 10.25"));
    let live = ok(
        &["inspect", path(&config), "--iterations", "2"],
        "show\ngo bet 3.3\nshow\nev\nquit\n",
    );
    assert!(live.contains("history: r3.3"));
    assert!(live.contains("iterations=2"));
    let compare: serde_json::Value =
        serde_json::from_str(&ok(&["compare", path(&sol), path(&sol)], "")).unwrap();
    assert_eq!(compare["max_strategy_l1"], 0.0);
    assert_eq!(compare["max_ev_delta"], 0.0);
    let report = ok(
        &["report", path(&config), "--boards", "Ks7h2d3c9s,Ks7h2d3c8s"],
        "",
    );
    assert_eq!(report.lines().count(), 3);
    assert!(report.lines().next().unwrap().contains("freq_bet_3.3"));
    for row in report.lines().skip(1) {
        let columns: Vec<_> = row.split(',').collect();
        let ev = columns[4].parse::<f64>().unwrap() + columns[5].parse::<f64>().unwrap();
        assert!((ev - 5.5).abs() < 0.0001);
    }
    let bad = cli(&["report", path(&config), "--boards", "Ks7h2d"], "");
    assert_eq!(bad.status.code(), Some(2));
    assert!(bad.stdout.is_empty());
    // An artifact with a retired embedded input is refused without reparsing it.
    let old_sol = temp.path().join("old.sol");
    let mut artifact = hu_postflop::sol::read_sol(&sol).unwrap();
    artifact.config_toml = "schema = 'solvers.postflop/v1'\n".into();
    hu_postflop::sol::write_sol(&old_sol, &artifact).unwrap();
    let old_run = temp.path().join("old");
    std::fs::create_dir(&old_run).unwrap();
    std::fs::copy(&old_sol, old_run.join(runfiles::RUN_HU_SOLUTION_FILE)).unwrap();
    for args in [
        vec!["export", path(&old_run), "summary"],
        vec!["inspect", path(&old_run)],
        vec!["compare", path(&sol), path(&old_sol), "--cross-game"],
        vec!["export", path(&old_sol), "summary"],
        vec!["inspect", path(&old_sol)],
        vec!["inspect", "--sol", path(&old_sol)],
        vec!["evaluate", path(&old_sol)],
    ] {
        let refused = cli(&args, "");
        let stderr = String::from_utf8_lossy(&refused.stderr);
        assert_eq!(refused.status.code(), Some(3), "{args:?}: {stderr}");
        assert!(
            stderr.contains("solvers.postflop/v1")
                && stderr.contains("solvers.nlh/v1")
                && stderr.contains("docs/nlh-input-v1.jp.md"),
            "{stderr}"
        );
    }
}

#[test]
fn no_rivers_artifact_can_resolve_decimal_history_with_icm_and_asymmetric_stacks() {
    let temp = tempfile::tempdir().unwrap();
    let config = temp.path().join("turn.toml");
    let raw = RIVER.replace(" / BB x, BTN x / BB x, BTN x", " / BB x, BTN x")
        .replace("Ks 7h 2d 3c 9s", "Ks 7h 2d 3c")
        .replace("[spot]", "[table.stacks]\nBB=20\n[economics]\nkind='tournament'\npayouts=[1000,600,400,0,0,0,0]\noutside_field=[30]\n[spot]")
        .replace("script = '''river", "script = '''turn { replace bet [3.3bb] } river")
        .replace("[solver.stop]", "[solver]\nstorage='i16'\n[output]\nsolution_streets='no-rivers'\n[solver.stop]");
    // Leave nonzero reach on the decimal-sized branch independently of which
    // action the solver prefers after the short training run.
    let profile = r#"
[[profile.lock]]
node = "root"
strategy = { "bet 3.3" = 1.0 }
[[profile.lock]]
node = "r3.3"
strategy = { call = 1.0 }
"#;
    std::fs::write(&config, raw + profile).unwrap();
    let run = temp.path().join("run");
    ok(&["solve", path(&config), "--out", path(&run)], "");
    let inspection = ok(
        &[
            "inspect",
            "--sol",
            path(&run.join("solution.sol")),
            "--river-iterations",
            "4",
        ],
        "go bet 3.3\ngo call\ngo 9s\nshow\nquit\n",
    );
    assert!(
        inspection.contains("re-solving river subgame at \"r3.3c[9s]\""),
        "{inspection}"
    );
    assert!(!inspection.contains("error:"), "{inspection}");
}
