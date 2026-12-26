//! Phase 3 acceptance: common-input P1 CLI and self-contained run lifecycle.
use std::path::Path;
use std::process::{Command, Output};

const RIVER: &str = r#"schema = "solvers.nlh/v1"
[table]
players = 6
stack = 5
[spot]
line = "BTN r2.5, BB c / BB x, BTN x / BB x, BTN x"
board = "Ks 7h 2d 3c 9s"
[ranges]
BTN = "AhAd,QhQd"
BB = "JhJd,ThTd"
[tree]
script = '''
preflop { replace raise [2.5bb] }
river { replace bet [1bb] }
river when !unopened { replace raise [a] }
'''
[solver.stop]
max_iterations = 16
check_every = 4
[run]
threads = 1
memory = "1GiB"
checkpoint_interval = "15m"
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
fn text(path: &Path) -> &str {
    path.to_str().unwrap()
}

#[test]
fn validate_lock_sum_uses_solver_tolerance_and_identifies_hands() {
    let temp = tempfile::tempdir().unwrap();
    let config = temp.path().join("lock.toml");
    std::fs::write(
        &config,
        format!("{RIVER}\n[[profile.lock]]\nnode = 'root'\nhands = 'JhJd'\nstrategy = {{ check = 0.9999995 }}\n"),
    )
    .unwrap();
    ok(&["validate", text(&config)]);
    std::fs::write(
        &config,
        format!("{RIVER}\n[[profile.lock]]\nnode = 'root'\nhands = 'JhJd'\nconfidence = 0.5\nstrategy = {{ check = 0.5 }}\n"),
    )
    .unwrap();
    let output = cli(&["validate", text(&config)]);
    assert_eq!(output.status.code(), Some(2));
    let error = String::from_utf8_lossy(&output.stderr);
    assert!(error.contains("NLH003"), "{error}");
    assert!(error.contains("JhJd"), "{error}");
}

fn normalized_solution(path: &Path) -> Vec<u8> {
    let mut payload = hu_postflop::sol::read_sol(&path.join("solution.sol")).unwrap();
    payload.meta.wall_secs = 0.0;
    let mut config: toml_edit::DocumentMut = payload.config_toml.parse().unwrap();
    config.remove("run");
    payload.config_toml = config.to_string();
    postcard::to_allocvec(&payload).unwrap()
}

fn assert_run_stop(run: &Path, output: &Output, status: &str, iteration: u64) {
    let result: serde_json::Value =
        serde_json::from_slice(&std::fs::read(run.join("run.json")).unwrap()).unwrap();
    assert_eq!(result["status"], status);
    assert_eq!(result["iterations"], iteration);
    assert_eq!(
        runfiles::RunManifest::read(run)
            .unwrap()
            .completion
            .as_deref(),
        Some(status)
    );
    let stdout = String::from_utf8_lossy(&output.stdout);
    let done = stdout
        .lines()
        .find(|line| line.starts_with("done: "))
        .unwrap();
    assert!(
        done.split_whitespace()
            .any(|field| field.strip_prefix("status=") == Some(status)),
        "{done}"
    );
}

#[test]
fn postflop_resume_stop_overrides_keep_the_default_strategy() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("spot.toml");
    // Neither A nor B is on the default evaluation cadence. An extra
    // evaluation at A must not affect learning with the default algorithm.
    let raw = RIVER.replace("check_every = 4\n", "");
    std::fs::write(&path, &raw).unwrap();
    let source = temp.path().join("source");
    let output = ok(&["solve", text(&path), "--out", text(&source)]);
    assert_run_stop(&source, &output, "max-iterations", 16);
    let checkpoint = source.join("checkpoint.ckpt");
    let before = hu_postflop::checkpoint::read_checkpoint(&checkpoint).unwrap();
    // The production writer still stores the pre-change hash including both
    // stop keys. Exercise that identity both with and without overrides.
    let embedded = before.config_toml.as_deref().unwrap();
    assert_eq!(
        before.config_hash,
        hu_postflop::prepare::compatibility_hash(embedded).unwrap()
    );
    assert_ne!(
        before.config_hash,
        hu_postflop::prepare::compatibility_hash(
            &embedded.replace("max_iterations = 16", "max_iterations = 23")
        )
        .unwrap()
    );
    let unchanged = temp.path().join("unchanged");
    let output = ok(&["resume", text(&checkpoint), "--out", text(&unchanged)]);
    assert_run_stop(&unchanged, &output, "max-iterations", 16);

    let run_config = source.join("run.toml");
    std::fs::write(
        &run_config,
        embedded.replace("max_iterations = 16", "max_iterations = 22"),
    )
    .unwrap();
    let edited = temp.path().join("edited");
    let output = ok(&["resume", text(&source), "--out", text(&edited)]);
    assert_run_stop(&edited, &output, "max-iterations", 22);
    let edited_config: toml::Value = std::fs::read_to_string(edited.join("run.toml"))
        .unwrap()
        .parse()
        .unwrap();
    assert_eq!(
        edited_config["solver"]["stop"]["max_iterations"].as_integer(),
        Some(22)
    );

    let resumed = temp.path().join("resumed");
    let output = ok(&[
        "resume",
        text(&source),
        "--out",
        text(&resumed),
        "--max-iterations",
        "23",
    ]);
    assert_run_stop(&resumed, &output, "max-iterations", 23);
    let fresh = temp.path().join("fresh");
    std::fs::write(
        &path,
        raw.replace("max_iterations = 16", "max_iterations = 23"),
    )
    .unwrap();
    ok(&["solve", text(&path), "--out", text(&fresh)]);
    assert_eq!(normalized_solution(&resumed), normalized_solution(&fresh));
    let after = hu_postflop::checkpoint::read_checkpoint(&resumed.join("checkpoint.ckpt")).unwrap();
    let straight =
        hu_postflop::checkpoint::read_checkpoint(&fresh.join("checkpoint.ckpt")).unwrap();
    assert_eq!(after.state, straight.state);

    std::fs::write(
        &run_config,
        embedded.replace(
            "max_iterations = 16",
            "max_iterations = 16\ntarget = '0.000001bb'",
        ),
    )
    .unwrap();
    let target = temp.path().join("target");
    let output = ok(&[
        "resume",
        text(&source),
        "--out",
        text(&target),
        "--stop-target",
        "100bb",
    ]);
    assert_run_stop(&target, &output, "target-reached", 16);
    let target_config: toml::Value = std::fs::read_to_string(target.join("run.toml"))
        .unwrap()
        .parse()
        .unwrap();
    assert_eq!(
        target_config["solver"]["stop"]["target"].as_str(),
        Some("100bb")
    );

    let output = ok(&[
        "resume",
        text(&resumed),
        "--max-iterations",
        "24",
        "--max-time",
        "0.000001s",
    ]);
    assert_run_stop(&resumed, &output, "time-limit", 23);

    let output = cli(&["resume", text(&source), "--max-iterations", "15"]);
    assert_eq!(output.status.code(), Some(2));
    let message = String::from_utf8_lossy(&output.stderr);
    assert!(
        message.contains("NLH003: --max-iterations is below the checkpoint iteration (16)"),
        "{message}"
    );
    std::fs::write(
        &run_config,
        embedded.replace("max_iterations = 16", "max_iterations = 15"),
    )
    .unwrap();
    let output = cli(&["resume", text(&source)]);
    assert_eq!(output.status.code(), Some(2));
    let message = String::from_utf8_lossy(&output.stderr);
    assert!(
        message
            .contains("NLH003: solver.stop.max_iterations is below the checkpoint iteration (16)"),
        "{message}"
    );
}

#[test]
fn postflop_resume_rejects_limits_that_can_change_learning() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("spot.toml");
    let check = |raw: String, reason: &str| {
        let run = tempfile::tempdir_in(temp.path()).unwrap();
        std::fs::write(&path, raw).unwrap();
        ok(&["solve", text(&path), "--out", text(run.path())]);
        let output = cli(&["resume", text(run.path()), "--max-iterations", "19"]);
        assert_eq!(output.status.code(), Some(2));
        let message = String::from_utf8_lossy(&output.stderr);
        assert!(
            message.contains("NLH003: --max-iterations") && message.contains(reason),
            "{message}"
        );
        let output = ok(&["resume", text(run.path()), "--stop-target", "100bb"]);
        assert_run_stop(run.path(), &output, "target-reached", 16);
    };
    check(
        format!("{RIVER}\n[[profile.frequency]]\nnode = 'root'\naction = 'check'\ntarget = 0.5\n"),
        "frequency targets update training",
    );
    #[cfg(feature = "research")]
    check(
        RIVER.replace(
            "[solver.stop]",
            "[solver.algorithm]\nschedule = 'hs-dcfr'\n[solver.stop]",
        ),
        "hs-dcfr uses the planned iteration limit",
    );
}

#[test]
fn postflop_resume_keeps_the_target_that_chose_the_frozen_scope() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("spot.toml");
    let base_run = temp.path().join("base");
    std::fs::write(&path, RIVER).unwrap();
    ok(&["solve", text(&path), "--out", text(&base_run)]);
    let base = base_run.join("solution.sol");
    let raw = format!(
        "{RIVER}\n[profile]\nfreeze_upstream = {{ solution = '{}' }}\n[[profile.lock]]\nnode = 'x'\nstrategy = {{ check = 1.0 }}\n",
        text(&base).replace('\\', "/"),
    );
    std::fs::write(&path, &raw).unwrap();
    let run = temp.path().join("run");
    ok(&["solve", text(&path), "--out", text(&run)]);
    let config = run.join("run.toml");
    let original = std::fs::read_to_string(&config).unwrap();

    let fork = temp.path().join("rejected");
    let output = cli(&[
        "resume",
        text(&run),
        "--out",
        text(&fork),
        "--stop-target",
        "100bb",
    ]);
    let reason = "the stop target chose the solve scope of this freeze_upstream run and cannot change on resume";
    assert_eq!(output.status.code(), Some(2));
    let message = String::from_utf8_lossy(&output.stderr);
    assert!(
        message.contains(&format!("NLH003: --stop-target: {reason}")),
        "{message}"
    );
    assert!(!fork.exists());

    std::fs::write(
        &config,
        original.replace("[solver.stop]", "[solver.stop]\ntarget = '100bb'"),
    )
    .unwrap();
    let output = cli(&["resume", text(&run), "--out", text(&fork)]);
    assert_eq!(output.status.code(), Some(2));
    let message = String::from_utf8_lossy(&output.stderr);
    assert!(
        message.contains(&format!("NLH003: solver.stop.target: {reason}")),
        "{message}"
    );
    assert!(!fork.exists());

    std::fs::write(&config, original).unwrap();
    let output = ok(&["resume", text(&run), "--max-iterations", "19"]);
    assert_run_stop(&run, &output, "max-iterations", 19);
}

fn progress_rows(directory: &Path) -> Vec<runfiles::MetricsRow> {
    std::fs::read_to_string(directory.join(runfiles::RUN_PROGRESS_FILE))
        .unwrap()
        .lines()
        .map(|line| serde_json::from_str(line).unwrap())
        .collect()
}

#[test]
fn busy_resume_preserves_run_files_and_active_source_can_be_forked() {
    let temp = tempfile::tempdir().unwrap();
    let config = temp.path().join("river.toml");
    std::fs::write(&config, RIVER).unwrap();
    let source = temp.path().join("source");
    ok(&["solve", text(&config), "--out", text(&source)]);
    let mut manifest = runfiles::RunManifest::read(&source).unwrap();
    manifest.state = runfiles::RunState::Running;
    manifest.pid = std::process::id();
    manifest.write_atomic(&source).unwrap();
    let _lock = runfiles::RunLock::acquire(&source).unwrap();
    let names = [
        runfiles::RUN_CONFIG_FILE,
        runfiles::RUN_MANIFEST_FILE,
        runfiles::RUN_EVENTS_FILE,
        runfiles::RUN_PROGRESS_FILE,
        runfiles::RUN_HU_CHECKPOINT_FILE,
    ];
    let before: Vec<_> = names
        .iter()
        .map(|name| std::fs::read(source.join(name)).unwrap())
        .collect();
    // A busy run must be refused before attempting to parse even a bad run.toml.
    std::fs::write(source.join(runfiles::RUN_CONFIG_FILE), "schema = 'retired'").unwrap();
    let rejected = cli(&["resume", text(&source)]);
    assert_eq!(rejected.status.code(), Some(1));
    assert_eq!(
        std::fs::read_to_string(source.join(runfiles::RUN_CONFIG_FILE)).unwrap(),
        "schema = 'retired'"
    );
    std::fs::write(source.join(runfiles::RUN_CONFIG_FILE), &before[0]).unwrap();
    let diagnostic = String::from_utf8_lossy(&rejected.stderr);
    assert!(diagnostic.contains(text(&source)), "{diagnostic}");
    assert!(
        diagnostic.contains(&format!("manifest pid {}", manifest.pid)),
        "{diagnostic}"
    );
    let fork = temp.path().join("fork");
    ok(&["resume", text(&source), "--out", text(&fork)]);
    assert!(fork.join(runfiles::RUN_HU_SOLUTION_FILE).is_file());
    for (name, expected) in names.iter().zip(before) {
        assert_eq!(
            std::fs::read(source.join(name)).unwrap(),
            expected,
            "{name}"
        );
    }
}

#[test]
fn queued_auto_storage_adopts_the_validated_effective_identity() {
    let temp = tempfile::tempdir().unwrap();
    let input = temp.path().join("river.toml");
    let raw = RIVER.replace("[solver.stop]", "[solver]\nstorage = 'auto'\n[solver.stop]");
    std::fs::write(&input, raw).unwrap();
    let run = temp.path().join("queued");
    std::fs::create_dir(&run).unwrap();
    let config = run.join(runfiles::RUN_CONFIG_FILE);
    let validated = ok(&[
        "validate",
        text(&input),
        "--format",
        "json",
        "--write-effective",
        text(&config),
    ]);
    let summary: serde_json::Value = serde_json::from_slice(&validated.stdout).unwrap();
    let accepted = std::fs::read_to_string(&config).unwrap();
    let requested: toml::Value = accepted.parse().unwrap();
    assert_eq!(requested["solver"]["storage"].as_str(), Some("auto"));
    let hash = summary["configHash"].as_str().unwrap();
    let mut queued = runfiles::RunManifest::new(
        "queued",
        "hu-postflop",
        Some("solvers.nlh/v1".into()),
        hash,
        vec!["solve".into()],
    );
    queued.state = runfiles::RunState::Queued;
    queued.relocked_from = Some("base".into());
    queued.display = Some(runfiles::RunDisplay {
        name: Some("submitted job".into()),
        ..Default::default()
    });
    queued.write_atomic(&run).unwrap();

    let config_changed = accepted.replace("max_iterations = 16", "max_iterations = 17");
    std::fs::write(&config, &config_changed).unwrap();
    let rejected = cli(&["solve", text(&config), "--out", text(&run)]);
    let diagnostic = String::from_utf8_lossy(&rejected.stderr);
    assert_eq!(rejected.status.code(), Some(3), "{diagnostic}");
    assert!(diagnostic.contains("configHash"), "{diagnostic}");
    assert_eq!(std::fs::read_to_string(&config).unwrap(), config_changed);
    assert_eq!(
        runfiles::RunManifest::read(&run).unwrap().state,
        runfiles::RunState::Queued
    );
    assert!(!run.join(runfiles::RUN_EVENTS_FILE).exists());

    std::fs::write(&config, accepted).unwrap();
    ok(&["solve", text(&config), "--out", text(&run)]);
    let recorded = runfiles::RunManifest::read(&run).unwrap();
    let actual = std::fs::read(&config).unwrap();
    assert_eq!(recorded.config_hash, hash);
    assert_eq!(
        recorded.config_hash,
        runfiles::config_hash_hex(&runfiles::config_hash(&actual))
    );
    assert_eq!(recorded.display, queued.display);
    assert_eq!(recorded.relocked_from, queued.relocked_from);
    assert_eq!(recorded.created_unix_ms, queued.created_unix_ms);
}

#[test]
fn resume_result_write_failure_closes_manifest_as_failed() {
    let temp = tempfile::tempdir().unwrap();
    let config = temp.path().join("river.toml");
    std::fs::write(&config, RIVER).unwrap();
    let run = temp.path().join("run");
    ok(&["solve", text(&config), "--out", text(&run)]);
    std::fs::remove_file(run.join(runfiles::RUN_RESULT_FILE)).unwrap();
    std::fs::create_dir(run.join(runfiles::RUN_RESULT_FILE)).unwrap();
    let failed = cli(&["resume", text(&run)]);
    assert_eq!(failed.status.code(), Some(1));
    let manifest = runfiles::RunManifest::read(&run).unwrap();
    assert_eq!(manifest.state, runfiles::RunState::Failed);
    assert!(!manifest.failure.unwrap().is_empty());
}

#[test]
fn user_controlled_resource_diagnostic_text_keeps_input_exit_code() {
    let temp = tempfile::tempdir().unwrap();
    let config = temp.path().join("invalid.toml");
    for text_in_error in ["resource limit", "memory limit", "node limit"] {
        let raw = RIVER.replace(
            "[solver.stop]",
            &format!("[solver]\nstorage = '{text_in_error}'\n[solver.stop]"),
        );
        std::fs::write(&config, raw).unwrap();
        let invalid = cli(&["validate", text(&config)]);
        assert_eq!(
            invalid.status.code(),
            Some(2),
            "{}",
            String::from_utf8_lossy(&invalid.stderr)
        );
    }
}

#[test]
fn auto_target_resume_preserves_evaluation_schedule_and_state() {
    use hu_postflop::{checkpoint, prepare, run};
    use std::sync::atomic::{AtomicBool, Ordering};
    use std::time::Duration;
    let temp = tempfile::tempdir().unwrap();
    let raw = RIVER
        .replace(
            "max_iterations = 16",
            "max_iterations = 500\ntarget = '0.0000001bb'",
        )
        .replace("check_every = 4\n", "")
        .replace(
            "checkpoint_interval = \"15m\"",
            "checkpoint_interval = '0.000000001s'",
        );
    let config = temp.path().join("auto.toml");
    std::fs::write(&config, &raw).unwrap();
    let p = prepare::prepare(&raw, &config).unwrap();
    let straight = temp.path().join("straight");
    ok(&["solve", text(&config), "--out", text(&straight)]);
    let once = checkpoint::read_checkpoint(&straight.join("checkpoint.ckpt")).unwrap();
    let expected = progress_rows(&straight);
    assert_eq!(
        expected
            .iter()
            .take(3)
            .map(|r| r.iteration)
            .collect::<Vec<_>>(),
        [25, 50, 100]
    );
    assert!(expected.last().unwrap().nash_conv / 2.0 <= p.target.unwrap());
    for target_override in [None, Some(2.0 * p.target.unwrap())] {
        hu_postflop::queries::with_live(
            &p,
            None,
            target_override,
            &AtomicBool::new(false),
            |live| {
                assert_eq!(live.summary.iterations, once.iteration);
                assert_eq!(live.summary.nash_conv, expected.last().unwrap().nash_conv);
                Ok(())
            },
        )
        .unwrap();
    }
    let report = hu_postflop::report::compute(
        &raw,
        &config,
        &["Ks 7h 2d 3c 9s".into()],
        &AtomicBool::new(false),
        &mut |_| {},
    )
    .unwrap();
    assert_eq!(report[0].iterations, once.iteration);
    assert_eq!(report[0].nash_conv, expected.last().unwrap().nash_conv);

    // Cancel at an evaluation and at the sub-batch checkpoint inside the
    // 50 -> 100 evaluation interval, where no Progress row is emitted.
    for interrupted_at in [50, 75] {
        let directory = temp.path().join(format!("resume-{interrupted_at}"));
        std::fs::create_dir(&directory).unwrap();
        std::fs::write(directory.join("run.toml"), &p.effective).unwrap();
        let checkpoint_path = directory.join("checkpoint.ckpt");
        let solution = directory.join("solution.sol");
        let progress = directory.join(runfiles::RUN_PROGRESS_FILE);
        let mut writer = runfiles::MetricsWriter::create_or_append(&progress).unwrap();
        let cancel = AtomicBool::new(false);
        let mut saved = Vec::new();
        let summary = run::run(
            run::RunRequest {
                prepared: &p,
                checkpoint: &checkpoint_path,
                solution: &solution,
                state: None,
                evaluation_history: Vec::new(),
                elapsed_before: Duration::ZERO,
                cancel: &cancel,
            },
            &mut |observation| {
                match observation {
                    run::Observation::Progress(row) => {
                        writer.append(&row)?;
                        if row.iteration == interrupted_at {
                            cancel.store(true, Ordering::SeqCst);
                        }
                    }
                    run::Observation::Checkpoint { iterations } => {
                        saved.push(iterations);
                        if iterations == interrupted_at {
                            cancel.store(true, Ordering::SeqCst);
                        }
                    }
                    _ => {}
                }
                Ok(())
            },
            &mut |_| {},
        )
        .unwrap();
        assert_eq!(summary.iterations, interrupted_at);
        assert_eq!(summary.stop_reason, Some(spot::stop::StopReason::Cancelled));
        assert_eq!(saved.last(), Some(&interrupted_at));
        if interrupted_at == 75 {
            assert_eq!(saved, [25, 50, 75]);
            assert_eq!(
                progress_rows(&directory)
                    .iter()
                    .map(|r| r.iteration)
                    .collect::<Vec<_>>(),
                [25, 50]
            );
            let game =
                hu_postflop::try_build_postflop_game(&p.config, p.payoff.pipeline()).unwrap();
            let mut solver = hu_engine::Solver::<_, hu_engine::F32Storage>::new(
                game.game,
                run::schedule(&p.settings.solver.algorithm),
                Some(p.settings.solver.stop.max_iterations),
            );
            solver.set_cfr_precision(p.settings.solver.cfr_precision);
            solver.set_par(hu_engine::ParConfig {
                chance_depth: p.settings.solver.parallel.chance_depth,
                min_children: p.settings.solver.parallel.min_children,
            });
            for _ in 0..3 {
                solver.run(25);
            }
            assert_eq!(
                checkpoint::read_checkpoint(&checkpoint_path).unwrap().state,
                solver.state()
            );
            let (ev, expl) = solver.evaluate();
            let offset = p.payoff.ev_offset();
            for player in [nlh::Player::P0, nlh::Player::P1] {
                assert_eq!(summary.ev[player], ev[player] + offset[player]);
            }
            assert_eq!(
                summary.nash_conv,
                expl[nlh::Player::P0] + expl[nlh::Player::P1]
            );
        }
        // Crash-style progress may contain duplicate rows and evaluations
        // newer than the retained checkpoint; only the retained prefix counts.
        for row in &expected {
            writer.append(row).unwrap();
        }
        drop(writer);
        let history = run::read_evaluation_history(&progress, interrupted_at);
        let expected_history: Vec<_> = expected
            .iter()
            .filter(|r| r.iteration <= interrupted_at)
            .map(|r| (r.iteration, r.nash_conv / 2.0))
            .collect();
        assert_eq!(history, expected_history);
        assert_eq!(
            run::next_evaluation(
                &history,
                p.target,
                interrupted_at,
                p.settings.solver.stop.max_iterations,
                p.settings.solver.stop.check_every,
            ),
            100
        );
        let old_rows = progress_rows(&directory).len();
        if interrupted_at == 50 {
            run::run(
                run::RunRequest {
                    prepared: &p,
                    checkpoint: &checkpoint_path,
                    solution: &solution,
                    state: Some(checkpoint::CheckpointReader::open(&checkpoint_path).unwrap()),
                    evaluation_history: history,
                    elapsed_before: Duration::ZERO,
                    cancel: &AtomicBool::new(false),
                },
                &mut |observation| {
                    if let run::Observation::Progress(row) = observation {
                        runfiles::MetricsWriter::create_or_append(&progress)?.append(&row)?;
                    }
                    Ok(())
                },
                &mut |_| {},
            )
            .unwrap();
        } else {
            ok(&["resume", text(&directory)]);
        }
        let resumed = checkpoint::read_checkpoint(&checkpoint_path).unwrap();
        assert_eq!(resumed.iteration, once.iteration);
        assert_eq!(resumed.state, once.state);
        assert_eq!(
            normalized_solution(&directory),
            normalized_solution(&straight)
        );
        let actual = progress_rows(&directory);
        let continuation = &actual[old_rows..];
        let remaining: Vec<_> = expected
            .iter()
            .filter(|r| r.iteration > interrupted_at)
            .collect();
        assert_eq!(continuation.len(), remaining.len());
        for (actual, expected) in continuation.iter().zip(remaining) {
            let mut actual = *actual;
            let mut expected = *expected;
            actual.elapsed_secs = 0.0;
            expected.elapsed_secs = 0.0;
            assert_eq!(actual, expected);
        }
    }
}

#[test]
fn progress_history_uses_last_row_and_falls_back_when_unavailable() {
    use hu_postflop::run;
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join(runfiles::RUN_PROGRESS_FILE);
    assert!(run::read_evaluation_history(&path, 50).is_empty());
    assert!(run::read_evaluation_history(temp.path(), 50).is_empty());
    let mut writer = runfiles::MetricsWriter::create_or_append(&path).unwrap();
    for (iteration, nash_conv) in [(50, 2.0), (25, 4.0), (50, 1.0), (75, 0.5)] {
        writer
            .append(&runfiles::MetricsRow {
                iteration,
                elapsed_secs: 0.0,
                expl_p0: nash_conv / 2.0,
                expl_p1: nash_conv / 2.0,
                nash_conv,
            })
            .unwrap();
    }
    drop(writer);
    assert_eq!(
        run::read_evaluation_history(&path, 50),
        [(25, 2.0), (50, 0.5)]
    );
    use std::io::Write;
    std::fs::OpenOptions::new()
        .append(true)
        .open(&path)
        .unwrap()
        .write_all(b"{\"iteration\":100,\xff")
        .unwrap();
    assert_eq!(
        run::read_evaluation_history(&path, 50),
        [(25, 2.0), (50, 0.5)]
    );
    assert_eq!(
        runfiles::last_progress_row(temp.path()).unwrap().unwrap()["iteration"],
        75
    );
    let mut writer = runfiles::MetricsWriter::create_or_append(&path).unwrap();
    writer
        .append(&runfiles::MetricsRow {
            iteration: 100,
            elapsed_secs: 1.0,
            expl_p0: 0.125,
            expl_p1: 0.125,
            nash_conv: 0.25,
        })
        .unwrap();
    drop(writer);
    assert_eq!(
        run::read_evaluation_history(&path, 100),
        [(25, 2.0), (50, 0.5), (75, 0.25), (100, 0.125)]
    );
    std::fs::write(&path, "invalid progress\n").unwrap();
    let history = run::read_evaluation_history(&path, 75);
    assert!(history.is_empty());
    assert_eq!(
        run::next_evaluation(&history, Some(0.1), 75, 500, spot::stop::CheckEvery::Auto),
        100
    );
}

#[test]
fn explicit_legacy_check_every_25_resumes_with_fixed_evaluations() {
    use hu_postflop::{checkpoint, prepare, run};
    use std::sync::atomic::{AtomicBool, Ordering};
    use std::time::Duration;
    let temp = tempfile::tempdir().unwrap();
    let raw = RIVER
        .replace(
            "max_iterations = 16",
            "max_iterations = 500\ntarget = '0.0000001bb'",
        )
        .replace("check_every = 4", "check_every = 25");
    let config = temp.path().join("legacy.toml");
    std::fs::write(&config, &raw).unwrap();
    let p = prepare::prepare(&raw, &config).unwrap();
    let straight = temp.path().join("straight");
    ok(&["solve", text(&config), "--out", text(&straight)]);
    let directory = temp.path().join("resume");
    std::fs::create_dir(&directory).unwrap();
    // Preserve the historical explicit integer, rather than converting it to auto.
    std::fs::write(directory.join("run.toml"), &raw).unwrap();
    let checkpoint_path = directory.join("checkpoint.ckpt");
    let solution = directory.join("solution.sol");
    let mut writer =
        runfiles::MetricsWriter::create_or_append(&directory.join(runfiles::RUN_PROGRESS_FILE))
            .unwrap();
    let cancel = AtomicBool::new(false);
    run::run(
        run::RunRequest {
            prepared: &p,
            checkpoint: &checkpoint_path,
            solution: &solution,
            state: None,
            evaluation_history: Vec::new(),
            elapsed_before: Duration::ZERO,
            cancel: &cancel,
        },
        &mut |observation| {
            if let run::Observation::Progress(row) = observation {
                writer.append(&row)?;
                cancel.store(true, Ordering::SeqCst);
            }
            Ok(())
        },
        &mut |_| {},
    )
    .unwrap();
    drop(writer);
    assert_eq!(
        checkpoint::read_checkpoint(&checkpoint_path)
            .unwrap()
            .iteration,
        25
    );
    ok(&["resume", text(&directory)]);
    let resumed = checkpoint::read_checkpoint(&checkpoint_path).unwrap();
    let once = checkpoint::read_checkpoint(&straight.join("checkpoint.ckpt")).unwrap();
    assert_eq!(resumed.state, once.state);
    assert_eq!(resumed.iteration, once.iteration);
    assert_eq!(
        normalized_solution(&directory),
        normalized_solution(&straight)
    );
    assert_eq!(
        progress_rows(&directory)
            .iter()
            .map(|r| r.iteration)
            .collect::<Vec<_>>(),
        progress_rows(&straight)
            .iter()
            .map(|r| r.iteration)
            .collect::<Vec<_>>()
    );
    assert!(
        progress_rows(&directory)
            .iter()
            .all(|r| r.iteration % 25 == 0)
    );
}

#[test]
fn omitted_final_checkpoint_resumes_periodic_state_with_crash_style_progress() {
    use hu_postflop::{prepare, run};
    use std::sync::atomic::AtomicBool;
    use std::time::Duration;
    let temp = tempfile::tempdir().unwrap();
    for storage in ["f32", "i16", "i16-f32avg"] {
        let raw = RIVER
            .replace(
                "[solver.stop]",
                &format!("[solver]\nstorage = '{storage}'\n[solver.stop]"),
            )
            .replace(
                "checkpoint_interval = \"15m\"",
                "checkpoint_interval = '1s'\nfinal_checkpoint = false",
            );
        let p = prepare::prepare(&raw, Path::new("periodic.toml")).unwrap();
        let directory = temp.path().join(storage);
        std::fs::create_dir(&directory).unwrap();
        std::fs::write(directory.join("run.toml"), &p.effective).unwrap();
        let checkpoint = directory.join("checkpoint.ckpt");
        let solution = directory.join("solution.sol");
        let mut metrics =
            runfiles::MetricsWriter::create_or_append(&directory.join("progress.jsonl")).unwrap();
        let mut saved = Vec::new();
        let summary = run::run(
            run::RunRequest {
                prepared: &p,
                checkpoint: &checkpoint,
                solution: &solution,
                state: None,
                evaluation_history: Vec::new(),
                elapsed_before: Duration::ZERO,
                cancel: &AtomicBool::new(false),
            },
            &mut |observation| {
                match observation {
                    run::Observation::Progress(row) => {
                        let first = row.iteration == 4;
                        metrics.append(&row)?;
                        // Force exactly one periodic checkpoint in a tiny river
                        // solve, with ample room for the remaining iterations.
                        if first {
                            std::thread::sleep(Duration::from_millis(1100));
                        }
                    }
                    run::Observation::Checkpoint { iterations } => saved.push(iterations),
                    _ => {}
                }
                Ok(())
            },
            &mut |_| {},
        )
        .unwrap();
        assert_eq!(summary.iterations, 16);
        assert_eq!(saved, [4]);
        assert_eq!(
            hu_postflop::checkpoint::read_checkpoint(&checkpoint)
                .unwrap()
                .iteration,
            4
        );
        let omitted_solution = normalized_solution(&directory);
        let before = std::fs::read(directory.join("progress.jsonl")).unwrap();
        // Editing this operational key must be accepted by compatibility_hash.
        std::fs::write(
            directory.join("run.toml"),
            p.effective
                .replace("final_checkpoint = false", "final_checkpoint = true"),
        )
        .unwrap();
        ok(&["resume", text(&directory), "--checkpoint-interval", "1h"]);
        let after = std::fs::read(directory.join("progress.jsonl")).unwrap();
        assert!(after.starts_with(&before));
        let iterations: Vec<_> = std::str::from_utf8(&after)
            .unwrap()
            .lines()
            .map(|line| {
                serde_json::from_str::<runfiles::MetricsRow>(line)
                    .unwrap()
                    .iteration
            })
            .collect();
        assert_eq!(iterations, [4, 8, 12, 16, 8, 12, 16]);
        let config = temp.path().join(format!("straight-{storage}.toml"));
        std::fs::write(
            &config,
            raw.replace("final_checkpoint = false", "final_checkpoint = true")
                .replace("'1s'", "'1h'"),
        )
        .unwrap();
        let straight = temp.path().join(format!("straight-{storage}"));
        ok(&["solve", text(&config), "--out", text(&straight)]);
        let resumed = hu_postflop::checkpoint::read_checkpoint(&checkpoint).unwrap();
        let once =
            hu_postflop::checkpoint::read_checkpoint(&straight.join("checkpoint.ckpt")).unwrap();
        assert_eq!(resumed.iteration, 16);
        assert_eq!(resumed.state, once.state);
        assert_eq!(
            normalized_solution(&directory),
            normalized_solution(&straight)
        );
        assert_eq!(omitted_solution, normalized_solution(&straight));
    }
}

#[test]
fn false_without_periodic_checkpoint_still_exports_but_cannot_resume() {
    let temp = tempfile::tempdir().unwrap();
    let config = temp.path().join("omit.toml");
    std::fs::write(&config, format!("{RIVER}\nfinal_checkpoint = false\n")).unwrap();
    let directory = temp.path().join("run");
    ok(&["solve", text(&config), "--out", text(&directory)]);
    assert!(!directory.join("checkpoint.ckpt").exists());
    assert!(directory.join("solution.sol").exists());
    let events = std::fs::read_to_string(directory.join("events.jsonl")).unwrap();
    assert!(!events.contains("\"kind\":\"checkpoint\""));
    let error = cli(&["resume", text(&directory)]);
    assert_eq!(error.status.code(), Some(1));
    let message = String::from_utf8_lossy(&error.stderr);
    assert!(message.contains("final_checkpoint = false"));
    assert!(message.contains("re-solve from run.toml"));
}

#[test]
fn finalization_paths_keep_run_pool_and_write_the_solution_before_checkpoint_errors() {
    use hu_postflop::{prepare, run};
    use std::sync::atomic::{AtomicBool, Ordering};
    use std::time::Duration;
    let temp = tempfile::tempdir().unwrap();
    for parallel in [false, true] {
        let mut p = prepare::prepare(
            &RIVER.replace("threads = 1", "threads = 3"),
            Path::new("river.toml"),
        )
        .unwrap();
        let peak = p
            .estimate
            .parallel_save_bytes(p.settings.solver.storage)
            .unwrap();
        p.limit = if parallel { peak } else { peak - 1 };
        assert!(p.estimate.required_bytes(p.settings.solver.storage) <= p.limit);
        for (checkpoint_error, solution_error) in
            [(false, false), (true, false), (false, true), (true, true)]
        {
            let directory = tempfile::tempdir_in(temp.path()).unwrap();
            let checkpoint = directory.path().join(if checkpoint_error {
                "missing/checkpoint.ckpt"
            } else {
                "checkpoint.ckpt"
            });
            let solution = directory.path().join(if solution_error {
                "missing/solution.sol"
            } else {
                "solution.sol"
            });
            let mut checkpoints = 0;
            let result = run::run(
                run::RunRequest {
                    prepared: &p,
                    checkpoint: &checkpoint,
                    solution: &solution,
                    state: None,
                    evaluation_history: Vec::new(),
                    elapsed_before: Duration::ZERO,
                    cancel: &AtomicBool::new(false),
                },
                &mut |o| {
                    assert_eq!(rayon::current_num_threads(), 3);
                    if matches!(o, run::Observation::Checkpoint { .. }) {
                        assert!(checkpoint.is_file());
                        checkpoints += 1;
                    }
                    Ok(())
                },
                &mut |_| assert_eq!(rayon::current_num_threads(), 3),
            );
            assert_eq!(checkpoints, usize::from(!checkpoint_error));
            if solution_error {
                assert!(result.is_err());
                assert!(!solution.is_file());
            } else if checkpoint_error {
                assert!(
                    result
                        .err()
                        .unwrap()
                        .downcast_ref::<hu_postflop::checkpoint::CheckpointError>()
                        .is_some()
                );
                // Both finalization paths write the solution before reporting
                // the checkpoint failure.
                assert!(solution.is_file());
            } else {
                assert!(result.is_ok());
            }
        }
    }
    // Omission applies to every stop reason, and never emits a final checkpoint.
    for reason in [
        "max-iterations",
        "target-reached",
        "time-limit",
        "cancelled",
    ] {
        let raw = format!("{}\nfinal_checkpoint = false\n", RIVER);
        let raw = match reason {
            "target-reached" => raw.replace(
                "max_iterations = 16",
                "max_iterations = 16\ntarget = '100bb'",
            ),
            "time-limit" => format!("{raw}max_time = '0.000001s'\n"),
            _ => raw,
        };
        let p = prepare::prepare(&raw, Path::new("omit.toml")).unwrap();
        let directory = tempfile::tempdir_in(temp.path()).unwrap();
        let checkpoint = directory.path().join("checkpoint.ckpt");
        let solution = directory.path().join("solution.sol");
        let cancel = AtomicBool::new(false);
        let mut stop = None;
        run::run(
            run::RunRequest {
                prepared: &p,
                checkpoint: &checkpoint,
                solution: &solution,
                state: None,
                evaluation_history: Vec::new(),
                elapsed_before: Duration::ZERO,
                cancel: &cancel,
            },
            &mut |o| {
                match o {
                    run::Observation::Progress(_) if reason == "cancelled" => {
                        cancel.store(true, Ordering::SeqCst)
                    }
                    run::Observation::Stop { reason } => stop = Some(reason),
                    run::Observation::Checkpoint { .. } => panic!("unexpected checkpoint"),
                    _ => {}
                }
                Ok(())
            },
            &mut |_| {},
        )
        .unwrap();
        assert_eq!(stop, Some(reason));
        assert!(!checkpoint.exists());
        assert!(solution.is_file());
    }
}

#[test]
fn spec_p1_example_validate_text_json_effective_and_resources() {
    let temp = tempfile::tempdir().unwrap();
    let config = temp.path().join("flop.toml");
    // The exact §14 P1 example is the maintained source, not a hand-copied approximation.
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
    let effective = temp.path().join("effective.toml");
    let result = ok(&[
        "validate",
        text(&config),
        "--format",
        "json",
        "--show-effective",
        "--write-effective",
        text(&effective),
        "--resources",
    ]);
    let json: serde_json::Value = serde_json::from_slice(&result.stdout).unwrap();
    assert_eq!(json["product"], "HuPostflop");
    assert!(json["effectiveConfig"]["solver"].get("algorithm").is_none());
    assert_eq!(json["start"]["pot"], 5.5);
    assert_eq!(json["start"]["effective_stack"], 97.5);
    assert_eq!(json["start"]["oop"]["position"], "BB");
    assert_eq!(json["start"]["ip"]["position"], "BTN");
    assert_eq!(json["actions"].as_array().unwrap().len(), 6);
    assert_eq!(
        json["actions"]
            .as_array()
            .unwrap()
            .iter()
            .filter(|a| a["implicit"] == true)
            .count(),
        4
    );
    assert!(json["effectiveConfig"]["solver"].get("parallel").is_none());
    assert!(json["resources"]["memoryLimitBytes"].as_u64().unwrap() > 0);
    let effective2 = temp.path().join("effective2.toml");
    let result = ok(&[
        "validate",
        text(&effective),
        "--show-effective",
        "--write-effective",
        text(&effective2),
    ]);
    let stdout = String::from_utf8(result.stdout).unwrap();
    assert!(stdout.contains("product=Postflop"));
    assert!(stdout.contains("5.5"));
    assert_eq!(
        std::fs::read(effective).unwrap(),
        std::fs::read(effective2).unwrap()
    );
}

#[test]
fn solve_resume_fork_effective_hashes_units_and_monitoring() {
    let temp = tempfile::tempdir().unwrap();
    let config = temp.path().join("river.toml");
    std::fs::write(&config, RIVER).unwrap();
    let run = temp.path().join("run");
    ok(&[
        "solve",
        text(&config),
        "--out",
        text(&run),
        "--threads",
        "1",
        "--memory",
        "1GiB",
        "--max-time",
        "1h",
    ]);
    let effective = std::fs::read_to_string(run.join("run.toml")).unwrap();
    let solution = hu_postflop::sol::read_sol(&run.join("solution.sol")).unwrap();
    let checkpoint =
        hu_postflop::checkpoint::read_checkpoint(&run.join("checkpoint.ckpt")).unwrap();
    assert_eq!(solution.config_toml, effective);
    assert_eq!(checkpoint.config_toml.as_deref(), Some(effective.as_str()));
    assert_eq!(
        checkpoint.config_hash,
        hu_postflop::prepare::compatibility_hash(&effective).unwrap()
    );
    assert!((solution.meta.ev.iter().sum::<f64>() - 5.5).abs() < 1e-6);
    let result: serde_json::Value =
        serde_json::from_slice(&std::fs::read(run.join("run.json")).unwrap()).unwrap();
    assert_eq!(result["utilityUnit"], "BB");
    assert_eq!(result["gameKind"], "hu-postflop");
    assert_eq!(result["configSchema"], "solvers.nlh/v1");
    assert_eq!(
        result["configHash"],
        runfiles::config_hash_hex(&runfiles::config_hash(effective.as_bytes()))
    );
    let original = std::fs::read(run.join("checkpoint.ckpt")).unwrap();
    let fork = temp.path().join("fork");
    ok(&[
        "resume",
        text(&run),
        "--out",
        text(&fork),
        "--threads",
        "2",
        "--memory",
        "2GiB",
        "--max-time",
        "2h",
        "--checkpoint-interval",
        "1s",
    ]);
    assert_eq!(
        std::fs::read(run.join("checkpoint.ckpt")).unwrap(),
        original
    );
    let fork_raw = std::fs::read_to_string(fork.join("run.toml")).unwrap();
    assert_eq!(
        hu_postflop::prepare::compatibility_hash(&fork_raw).unwrap(),
        checkpoint.config_hash
    );
    let fork_config: toml::Value = toml::from_str(&fork_raw).unwrap();
    assert_eq!(fork_config["run"]["threads"].as_integer(), Some(2));
    let fork_checkpoint =
        hu_postflop::checkpoint::read_checkpoint(&fork.join("checkpoint.ckpt")).unwrap();
    assert_eq!(checkpoint.state, fork_checkpoint.state);
    ok(&["resume", text(&fork), "--threads", "1"]);
    let status = ok(&["status", text(&fork), "--format", "json"]);
    let status: serde_json::Value = serde_json::from_slice(&status.stdout).unwrap();
    assert_eq!(status["gameKind"], "hu-postflop");
    assert!(status["elapsedSecs"].as_f64().unwrap() > 0.0);
    ok(&["runs", "ls", text(temp.path()), "--format", "json"]);
    ok(&["watch", text(&fork), "--format", "json"]);
    // A learning-setting edit must fail before a fork directory is created.
    std::fs::write(
        fork.join("run.toml"),
        fork_raw.replace("check_every = 4", "check_every = 5"),
    )
    .unwrap();
    let rejected = temp.path().join("rejected");
    assert_eq!(
        cli(&["resume", text(&fork), "--out", text(&rejected)])
            .status
            .code(),
        Some(3)
    );
    assert!(!rejected.exists());
}

#[cfg(not(feature = "research"))]
#[test]
fn validate_names_postflop_settings_removed_in_v1() {
    let temp = tempfile::tempdir().unwrap();
    let config = temp.path().join("spot.toml");
    let raw = RIVER.replace(
        "[solver.stop]",
        "[solver]\niso_merging = true\ncfr_precision = 'f32'\n[solver.stop]",
    );
    std::fs::write(&config, raw).unwrap();
    let result = cli(&["validate", text(&config)]);
    let message = String::from_utf8_lossy(&result.stderr);
    assert_eq!(result.status.code(), Some(2), "{message}");
    for expected in [
        "NLH002: solver.iso_merging:",
        "removed in 1.0.0",
        "also delete solver.cfr_precision",
    ] {
        assert!(message.contains(expected), "{message}");
    }
}

#[cfg(not(feature = "research"))]
#[test]
fn old_postflop_defaults_in_run_config_and_embedded_artifacts_resume_and_relock() {
    use hu_postflop::{checkpoint, prepare::compatibility_hash, sol};

    let temp = tempfile::tempdir().unwrap();
    let config = temp.path().join("spot.toml");
    std::fs::write(&config, RIVER).unwrap();
    let run = temp.path().join("base");
    ok(&["solve", text(&config), "--out", text(&run)]);

    let run_config = run.join(runfiles::RUN_CONFIG_FILE);
    let effective = std::fs::read_to_string(&run_config).unwrap();
    let legacy = effective
        .replace("[solver]\n", "[solver]\niso_merging = true\ncfr_precision = 'f32'\n")
        .replace(
            "[solver.stop]",
            "[solver.algorithm]\nschedule = 'dcfr'\nalpha = 1.25\nbeta = 0.5\ngamma = 4.0\npow4_reset = false\n\
             [solver.parallel]\nchance_depth = 2\nmin_children = 12\n[solver.stop]",
        );
    assert_eq!(
        compatibility_hash(&legacy).unwrap(),
        compatibility_hash(&effective).unwrap()
    );
    std::fs::write(&run_config, &legacy).unwrap();

    let relocked = temp.path().join("relocked");
    ok(&["relock", text(&run), "--out", text(&relocked)]);
    assert_eq!(normalized_solution(&run), normalized_solution(&relocked),);

    let solution = run.join(runfiles::RUN_HU_SOLUTION_FILE);
    let mut payload = sol::read_sol(&solution).unwrap();
    payload.config_toml = legacy.clone();
    sol::write_sol(&solution, &payload).unwrap();
    let printed = ok(&["relock", text(&solution), "--print-config"]);
    assert_eq!(printed.stdout, effective.as_bytes());

    let checkpoint_path = run.join(runfiles::RUN_HU_CHECKPOINT_FILE);
    let current = checkpoint::read_checkpoint(&checkpoint_path).unwrap();
    let resumed_from_old_run = temp.path().join("resumed-from-run");
    ok(&[
        "resume",
        text(&run),
        "--out",
        text(&resumed_from_old_run),
        "--max-iterations",
        "20",
    ]);
    checkpoint::write_checkpoint_with_config(
        &checkpoint_path,
        current.config_hash,
        &current.state,
        &legacy,
        current.elapsed_secs.unwrap(),
    )
    .unwrap();
    let resumed_from_old_checkpoint = temp.path().join("resumed-from-checkpoint");
    ok(&[
        "resume",
        text(&checkpoint_path),
        "--out",
        text(&resumed_from_old_checkpoint),
        "--max-iterations",
        "20",
    ]);
    let resumed = |path: &Path| {
        let checkpoint =
            checkpoint::read_checkpoint(&path.join(runfiles::RUN_HU_CHECKPOINT_FILE)).unwrap();
        assert_eq!(checkpoint.iteration, 20);
        checkpoint.state
    };
    assert_eq!(
        resumed(&resumed_from_old_run),
        resumed(&resumed_from_old_checkpoint)
    );
}

#[test]
fn precision_can_change_on_postflop_resume_only_in_a_research_build() {
    let temp = tempfile::tempdir().unwrap();
    let config = temp.path().join("spot.toml");
    std::fs::write(&config, RIVER).unwrap();
    let run = temp.path().join("base");
    ok(&["solve", text(&config), "--out", text(&run)]);
    let run_config = run.join(runfiles::RUN_CONFIG_FILE);
    let effective = std::fs::read_to_string(&run_config).unwrap();
    std::fs::write(
        &run_config,
        effective.replace("[solver]\n", "[solver]\ncfr_precision = 'f64'\n"),
    )
    .unwrap();

    let resumed = temp.path().join("resumed");
    let result = cli(&[
        "resume",
        text(&run),
        "--out",
        text(&resumed),
        "--max-iterations",
        "17",
    ]);
    let message = String::from_utf8_lossy(&result.stderr);
    if cfg!(feature = "research") {
        assert!(result.status.success(), "{message}");
        assert!(
            std::fs::read_to_string(resumed.join(runfiles::RUN_CONFIG_FILE))
                .unwrap()
                .contains("cfr_precision = \"f64\"")
        );
    } else {
        assert_eq!(result.status.code(), Some(3), "{message}");
        assert!(
            message.contains("does not match run.toml at solver.cfr_precision"),
            "{message}"
        );
        assert!(
            message.contains(
                "Only [run], [meta], solver.stop.max_iterations and solver.stop.target may change"
            ),
            "{message}"
        );
        assert!(!resumed.exists());
    }
}

#[cfg(feature = "research")]
#[test]
fn explicit_legacy_dcfr_saved_config_resumes_and_omitted_original_is_rejected() {
    for reset in [false, true] {
        let temp = tempfile::tempdir().unwrap();
        let config = temp.path().join("reset.toml");
        let algorithm = format!(
            "[solver.algorithm]\nalpha = 1.5\nbeta = 0.0\ngamma = 3.0\npow4_reset = {reset}\n[solver.stop]"
        );
        let raw = RIVER.replace("[solver.stop]", &algorithm);
        std::fs::write(&config, &raw).unwrap();
        let run = temp.path().join("reset");
        ok(&[
            "solve",
            text(&config),
            "--out",
            text(&run),
            "--max-time",
            "0.000001s",
        ]);
        let checkpoint_path = run.join("checkpoint.ckpt");
        let checkpoint = hu_postflop::checkpoint::read_checkpoint(&checkpoint_path).unwrap();
        assert!(checkpoint.iteration < 16);
        let effective = std::fs::read_to_string(run.join("run.toml")).unwrap();
        for value in ["alpha = 1.5", "beta = 0.0", "gamma = 3.0"] {
            assert!(effective.contains(value));
        }
        assert!(effective.contains(&format!("pow4_reset = {reset}")));
        assert_eq!(checkpoint.config_toml.as_deref(), Some(effective.as_str()));
        let solution = hu_postflop::sol::read_sol(&run.join("solution.sol")).unwrap();
        assert_eq!(solution.config_toml, effective);
        let resumed = temp.path().join("resumed");
        ok(&[
            "resume",
            text(&checkpoint_path),
            "--out",
            text(&resumed),
            "--max-time",
            "1h",
        ]);
        let straight = temp.path().join("straight");
        ok(&["solve", text(&config), "--out", text(&straight)]);
        let resumed_state =
            hu_postflop::checkpoint::read_checkpoint(&resumed.join("checkpoint.ckpt")).unwrap();
        let straight_state =
            hu_postflop::checkpoint::read_checkpoint(&straight.join("checkpoint.ckpt")).unwrap();
        assert_eq!(resumed_state.iteration, 16);
        assert_eq!(resumed_state.state, straight_state.state);
        // Simulate replacing an old run's expanded config with its omitted original.
        std::fs::write(run.join("run.toml"), RIVER).unwrap();
        let rejected = temp.path().join("rejected-reset");
        let result = cli(&["resume", text(&run), "--out", text(&rejected)]);
        assert_eq!(result.status.code(), Some(3));
        assert!(
            String::from_utf8_lossy(&result.stderr)
                .contains("checkpoint config does not match run.toml")
        );
        assert!(!rejected.exists());
    }
}

#[cfg(feature = "research")]
#[test]
fn i16_saved_false_from_pf7_resumes_without_adopting_new_default() {
    let temp = tempfile::tempdir().unwrap();
    let config = temp.path().join("pf7-i16.toml");
    let raw = RIVER.replace(
        "[solver.stop]",
        "[solver]\nstorage = 'i16'\n[solver.algorithm]\npow4_reset = false\n[solver.stop]",
    );
    std::fs::write(&config, &raw).unwrap();
    let partial = temp.path().join("partial");
    ok(&[
        "solve",
        text(&config),
        "--out",
        text(&partial),
        "--max-time",
        "0.000001s",
    ]);
    let effective = std::fs::read_to_string(partial.join("run.toml")).unwrap();
    assert!(effective.contains("pow4_reset = false"));
    let checkpoint =
        hu_postflop::checkpoint::read_checkpoint(&partial.join("checkpoint.ckpt")).unwrap();
    assert!(checkpoint.iteration < 16);
    assert_eq!(checkpoint.config_toml.as_deref(), Some(effective.as_str()));
    assert_eq!(
        hu_postflop::sol::read_sol(&partial.join("solution.sol"))
            .unwrap()
            .config_toml,
        effective
    );
    let resumed = temp.path().join("resumed");
    ok(&[
        "resume",
        text(&partial),
        "--out",
        text(&resumed),
        "--max-time",
        "1h",
    ]);
    let straight = temp.path().join("straight");
    ok(&["solve", text(&config), "--out", text(&straight)]);
    let resumed_state =
        hu_postflop::checkpoint::read_checkpoint(&resumed.join("checkpoint.ckpt")).unwrap();
    let straight_state =
        hu_postflop::checkpoint::read_checkpoint(&straight.join("checkpoint.ckpt")).unwrap();
    assert_eq!(resumed_state.iteration, 16);
    assert_eq!(resumed_state.state, straight_state.state);
    assert!(
        std::fs::read_to_string(resumed.join("run.toml"))
            .unwrap()
            .contains("pow4_reset = false")
    );
}

#[test]
fn periodic_checkpoint_and_cumulative_time_limit() {
    let temp = tempfile::tempdir().unwrap();
    let config = temp.path().join("river.toml");
    std::fs::write(&config, RIVER.replace("15m", "0.000001s")).unwrap();
    let run = temp.path().join("periodic");
    ok(&["solve", text(&config), "--out", text(&run)]);
    let events = std::fs::read_to_string(run.join("events.jsonl")).unwrap();
    assert_eq!(
        events
            .lines()
            .filter(|line| line.contains("\"kind\":\"checkpoint\""))
            .count(),
        4
    );
    let limited = temp.path().join("limited");
    ok(&[
        "solve",
        text(&config),
        "--out",
        text(&limited),
        "--max-time",
        "0.000001s",
    ]);
    let before =
        hu_postflop::checkpoint::read_checkpoint(&limited.join("checkpoint.ckpt")).unwrap();
    assert!(before.iteration < 16);
    ok(&["resume", text(&limited)]);
    let after = hu_postflop::checkpoint::read_checkpoint(&limited.join("checkpoint.ckpt")).unwrap();
    assert_eq!(before.iteration, after.iteration);
    assert!(after.elapsed_secs.unwrap() >= before.elapsed_secs.unwrap());
    ok(&["resume", text(&limited), "--max-time", "1h"]);
    let resumed =
        hu_postflop::checkpoint::read_checkpoint(&limited.join("checkpoint.ckpt")).unwrap();
    let straight = hu_postflop::checkpoint::read_checkpoint(&run.join("checkpoint.ckpt")).unwrap();
    assert_eq!(resumed.state, straight.state);
}

#[test]
fn rejects_memory_p2_sol_streets_and_empty_menus_before_creating_a_run() {
    let temp = tempfile::tempdir().unwrap();
    let config = temp.path().join("river.toml");
    std::fs::write(&config, RIVER).unwrap();
    let out = temp.path().join("out");
    let result = cli(&["solve", text(&config), "--out", text(&out), "--memory", "1"]);
    assert_eq!(result.status.code(), Some(75));
    assert!(!out.exists());
    std::fs::write(
        &config,
        RIVER.replace("[table]", "run = 1\n[table]").replace(
            "[run]\nthreads = 1\nmemory = \"1GiB\"\ncheckpoint_interval = \"15m\"",
            "",
        ),
    )
    .unwrap();
    let result = cli(&[
        "solve",
        text(&config),
        "--out",
        text(&out),
        "--threads",
        "1",
    ]);
    assert_eq!(result.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&result.stderr).contains("NLH002"));
    assert!(!out.exists());
    std::fs::write(&config, RIVER).unwrap();
    // The removed command-line flag is a usage error; `[output] solution_streets` replaces it.
    let result = cli(&[
        "solve",
        text(&config),
        "--out",
        text(&out),
        "--sol-streets",
        "full",
    ]);
    assert_eq!(result.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&result.stderr).contains("--sol-streets"));
    assert!(!out.exists());
    std::fs::write(
        &config,
        "schema = \"solvers.nlh/v1\"\n[table]\nplayers = 2\nstack = 5\n",
    )
    .unwrap();
    let result = ok(&["validate", text(&config)]);
    assert!(String::from_utf8_lossy(&result.stdout).contains("product=Preflop"));
    std::fs::write(&config, RIVER.replace("replace bet [1bb]", "remove check")).unwrap();
    for args in [
        vec!["validate", text(&config)],
        vec!["solve", text(&config), "--out", text(&out)],
    ] {
        let result = cli(&args);
        assert_eq!(result.status.code(), Some(2));
        let error = String::from_utf8_lossy(&result.stderr);
        assert!(
            error.contains("NLH003") && error.contains("River"),
            "{error}"
        );
        assert!(!out.exists());
    }
}

#[test]
fn compatibility_hash_ignores_meta_and_run_only() {
    let base = format!("{RIVER}\n[meta]\nname = \"a\"\n");
    let hash = |text: &str| hu_postflop::prepare::compatibility_hash(text).unwrap();
    assert_eq!(
        hash(&base),
        hash(&base.replace("name = \"a\"", "name = \"b\""))
    );
    assert_eq!(
        hash(&base),
        hash(&base.replace("threads = 1", "threads = 2"))
    );
    assert_ne!(hash(&base), hash(&base.replace("stack = 5", "stack = 6")));
}

#[test]
fn validate_writes_profile_in_document_order() {
    let temp = tempfile::tempdir().unwrap();
    let config = temp.path().join("input.toml");
    let effective = temp.path().join("effective.toml");
    std::fs::write(
        &config,
        format!("{RIVER}\n[[profile.lock]]\nnode = 'root'\nstrategy = {{ check = 1.0 }}\n"),
    )
    .unwrap();
    ok(&[
        "validate",
        text(&config),
        "--write-effective",
        text(&effective),
    ]);
    let result = std::fs::read_to_string(effective).unwrap();
    let lock = result.split("[[profile.lock]]").nth(1).unwrap();
    assert!(lock.find("node =").unwrap() < lock.find("strategy =").unwrap());
    assert!(lock.find("strategy =").unwrap() < lock.find("confidence =").unwrap());
}

#[test]
fn p1_rounding_warning_reaches_both_validation_formats_once() {
    let temp = tempfile::tempdir().unwrap();
    let config = temp.path().join("input.toml");
    let effective = temp.path().join("effective.toml");
    std::fs::write(&config, RIVER.replace("stack = 5", "stack = 5.0004")).unwrap();
    let result = ok(&[
        "validate",
        text(&config),
        "--format",
        "json",
        "--write-effective",
        text(&effective),
    ]);
    let json: serde_json::Value = serde_json::from_slice(&result.stdout).unwrap();
    let warnings = json["warnings"].as_array().unwrap();
    let rounded: Vec<_> = warnings
        .iter()
        .filter_map(|w| w.as_str())
        .filter(|w| w.contains("table.stack"))
        .collect();
    assert_eq!(rounded.len(), 1, "{warnings:?}");
    assert!(rounded[0].contains("5.0004"), "{}", rounded[0]);
    assert!(
        rounded[0].contains("5000") && rounded[0].contains("nearest"),
        "{}",
        rounded[0]
    );
    assert!(warnings.iter().any(|w| {
        w.as_str()
            .unwrap()
            .contains("have no effect in the heads-up Postflop solver")
    }));
    let human = ok(&["validate", text(&config)]);
    let human = String::from_utf8_lossy(&human.stdout);
    assert_eq!(
        human.matches(&format!("warning: {}", rounded[0])).count(),
        1
    );
    let effective_value: toml::Value =
        toml::from_str(&std::fs::read_to_string(&effective).unwrap()).unwrap();
    assert_eq!(effective_value["table"]["stack"].as_str(), Some("5000c"));
    assert!(
        effective_value["spot"]["line"]
            .as_str()
            .unwrap()
            .contains("r2500c")
    );
    let normalized = ok(&["validate", text(&effective), "--format", "json"]);
    let normalized: serde_json::Value = serde_json::from_slice(&normalized.stdout).unwrap();
    assert!(
        !normalized["warnings"]
            .as_array()
            .unwrap()
            .iter()
            .any(|w| w.as_str().unwrap().contains("table.stack"))
    );
}

fn p1_ignored_warning(text: &str) -> usize {
    text.lines()
        .filter(|line| line.contains("have no effect in the heads-up Postflop solver"))
        .count()
}

#[test]
fn preflop_rules_warn_once_and_normalized_defaults_do_not_warn() {
    let temp = tempfile::tempdir().unwrap();
    let config = temp.path().join("input.toml");
    let base = RIVER.replace("preflop { replace raise [2.5bb] }\n", "");
    {
        let raw = RIVER.to_owned();
        std::fs::write(&config, raw).unwrap();
        let result = ok(&["validate", text(&config), "--format", "json"]);
        let json: serde_json::Value = serde_json::from_slice(&result.stdout).unwrap();
        let warnings: Vec<_> = json["warnings"]
            .as_array()
            .unwrap()
            .iter()
            .filter_map(|w| w.as_str())
            .filter(|w| w.contains("have no effect in the heads-up Postflop solver"))
            .collect();
        assert_eq!(warnings.len(), 1);
        assert!(warnings[0].contains("Preflop tree rules"));
        let result = ok(&["validate", text(&config)]);
        assert_eq!(
            p1_ignored_warning(&String::from_utf8_lossy(&result.stdout)),
            1
        );
    }
    for template in ["minimal", "full"] {
        let result = ok(&[
            "config",
            "new",
            "--product",
            "postflop",
            "--template",
            template,
        ]);
        std::fs::write(&config, result.stdout).unwrap();
        let result = ok(&["validate", text(&config), "--format", "json"]);
        assert_eq!(
            p1_ignored_warning(&String::from_utf8_lossy(&result.stdout)),
            0
        );
    }
    std::fs::write(&config, &base).unwrap();
    let effective = temp.path().join("effective.toml");
    ok(&[
        "validate",
        text(&config),
        "--write-effective",
        text(&effective),
    ]);
    let result = ok(&["validate", text(&effective), "--format", "json"]);
    assert_eq!(
        p1_ignored_warning(&String::from_utf8_lossy(&result.stdout)),
        0
    );

    // The warning stays single through solve, resume and report.
    std::fs::write(&config, RIVER).unwrap();
    let run = temp.path().join("run");
    for args in [
        vec!["solve", text(&config), "--out", text(&run)],
        vec!["resume", text(&run)],
    ] {
        let result = ok(&args);
        let stderr = String::from_utf8_lossy(&result.stderr);
        assert_eq!(p1_ignored_warning(&stderr), 1, "{stderr}");
        assert!(stderr.contains("Preflop tree rules"));
    }
    let report = temp.path().join("report.csv");
    let result = ok(&[
        "report",
        text(&config),
        "--boards",
        "Ks7h2d3c9s,Ks7h2d3c8s",
        "--output",
        text(&report),
    ]);
    assert_eq!(
        p1_ignored_warning(&String::from_utf8_lossy(&result.stderr)),
        1
    );
}

#[test]
fn full_p1_template_profile_example_resolves_against_its_tree() {
    let temp = tempfile::tempdir().unwrap();
    let config = temp.path().join("full.toml");
    let full = ok(&[
        "config",
        "new",
        "--product",
        "postflop",
        "--template",
        "full",
    ])
    .stdout;
    let full = String::from_utf8(full).unwrap();
    let (spot, example) = full.split_once("# Optional opponent profile").unwrap();
    // The upstream solution path is a placeholder; every other example line is live.
    let profile: String = example
        .lines()
        .skip(1)
        .filter(|line| !line.contains("freeze_upstream"))
        .map(|line| format!("{}\n", line.strip_prefix("# ").unwrap()))
        .collect();
    std::fs::write(&config, format!("{spot}{profile}")).unwrap();
    let result = ok(&["validate", text(&config), "--format", "json"]);
    let json: serde_json::Value = serde_json::from_slice(&result.stdout).unwrap();
    let selectors = json["profile"]["selectors"].as_array().unwrap();
    assert_eq!(selectors.len(), 4, "{json}");
    for selector in selectors {
        assert!(selector["matched_nodes"].as_u64().unwrap() > 0, "{json}");
        assert!(selector["matched_hands"].as_u64().unwrap() > 0, "{json}");
    }
}

#[test]
fn fold_only_checkdown_nodes_solve_save_export_inspect_and_report() {
    let temp = tempfile::tempdir().unwrap();
    let config = temp.path().join("input.toml");
    let raw = RIVER
        .replace("preflop { replace raise [2.5bb] }\n", "")
        .replace(
            "river { replace bet [1bb] }",
            "river when unopened { force bet [1bb] }",
        )
        .replace(
            "river when !unopened { replace raise [a] }",
            "river when !unopened { checkdown }",
        );
    std::fs::write(&config, raw).unwrap();
    let run = temp.path().join("run");
    ok(&["solve", text(&config), "--out", text(&run)]);
    let solution = run.join("solution.sol");
    let sol = hu_postflop::sol::read_sol(&solution).unwrap();
    assert!((sol.meta.ev[0] - 5.5).abs() < 1e-6);
    assert!(sol.meta.ev[1].abs() < 1e-6);
    for view in ["tree", "strategy", "ev", "summary"] {
        ok(&["export", text(&solution), view, "--format", "json"]);
    }
    let mut child = Command::new(env!("CARGO_BIN_EXE_solvers"))
        .args(["inspect", "--sol", text(&solution)])
        .stdin(std::process::Stdio::piped())
        .stdout(std::process::Stdio::piped())
        .stderr(std::process::Stdio::piped())
        .spawn()
        .unwrap();
    use std::io::Write;
    child
        .stdin
        .take()
        .unwrap()
        .write_all(b"go 0\nshow\nev\nquit\n")
        .unwrap();
    let result = child.wait_with_output().unwrap();
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    assert!(String::from_utf8_lossy(&result.stdout).contains("fold"));
    let report = temp.path().join("report.csv");
    ok(&[
        "report",
        text(&config),
        "--boards",
        "Ks7h2d3c9s,Ks7h2d3c8s",
        "--output",
        text(&report),
    ]);
}

/// Repeated `--node` exports every named node from one load, in the given
/// order, exactly as separate single-node exports would.
#[test]
fn repeated_node_exports_concatenate_single_node_rows_in_order() {
    let temp = tempfile::tempdir().unwrap();
    let config = temp.path().join("river.toml");
    std::fs::write(&config, RIVER).unwrap();
    let run = temp.path().join("run");
    ok(&["solve", text(&config), "--out", text(&run)]);
    let solution = run.join("solution.sol");
    let tree: Vec<serde_json::Value> =
        serde_json::from_slice(&ok(&["export", text(&solution), "tree", "--node", "all"]).stdout)
            .unwrap();
    let histories: Vec<&str> = tree
        .iter()
        .map(|row| row["history"].as_str().unwrap())
        .take(3)
        .collect();
    assert_eq!(histories.len(), 3, "fixture needs three stored nodes");
    // Out of tree order, with a repeat, so neither order nor dedup is implied.
    let nodes = [histories[2], histories[0], histories[2]];
    for view in ["strategy", "ev", "actions", "tree"] {
        let mut args = vec!["export", text(&solution), view, "--format", "csv"];
        for node in nodes {
            args.extend(["--node", node]);
        }
        let combined = String::from_utf8(ok(&args).stdout).unwrap();
        let mut expected = String::new();
        for (i, node) in nodes.iter().enumerate() {
            let single = String::from_utf8(
                ok(&[
                    "export",
                    text(&solution),
                    view,
                    "--format",
                    "csv",
                    "--node",
                    node,
                ])
                .stdout,
            )
            .unwrap();
            let (header, rows) = single.split_once('\n').unwrap();
            if i == 0 {
                expected.push_str(header);
                expected.push('\n');
            }
            expected.push_str(rows);
        }
        assert_eq!(combined, expected, "{view}");
    }
}

#[test]
fn auto_storage_river_fallback_artifacts_resume_and_f32_preference() {
    let temp = tempfile::tempdir().unwrap();
    let config = temp.path().join("auto.toml");
    // Below the bounded export batch size, save workspace dominates and the
    // f32 and mixed requirements coincide. A wide single-street tree gives a
    // real storage gap, and the checkpoint encoder of 16 threads makes the
    // all-storage phase, not the save after regret release, the peak.
    let bets = (1..=20)
        .map(|n| format!("{n}bb"))
        .collect::<Vec<_>>()
        .join(",");
    let raw = RIVER
        .replace("stack = 5", "stack = 10000")
        .replace("AhAd,QhQd", "random")
        .replace("JhJd,ThTd", "random")
        .replace("replace bet [1bb]", &format!("replace bet [{bets}]"))
        .replace("replace raise [a]", "replace raise [2x,3x,4x,5x,6x,7x]")
        .replace(
            "replace raise [2x,3x,4x,5x,6x,7x] }",
            "replace raise [2x,3x,4x,5x,6x,7x] }\nriver when aggressions >= 4 { remove raise }",
        )
        .replace("max_iterations = 16", "max_iterations = 1")
        .replace("threads = 1\n", "threads = 16\n");
    std::fs::write(&config, &raw).unwrap();
    let resources = |path: &Path| -> serde_json::Value {
        serde_json::from_slice(
            &ok(&[
                "validate",
                text(path),
                "--resources",
                "--format",
                "json",
                "--show-effective",
            ])
            .stdout,
        )
        .unwrap()
    };
    let high = resources(&config);
    assert_eq!(high["effectiveConfig"]["solver"]["storage"], "auto");
    assert_eq!(high["resources"]["storage"], "f32");
    let f32 = high["resources"]["memoryEstimateBytes"].as_u64().unwrap();
    std::fs::write(&config, raw.replace("memory = \"1GiB\"", "memory = 1")).unwrap();
    let low = resources(&config);
    let mixed = low["resources"]["memoryEstimateBytes"].as_u64().unwrap();
    assert_eq!(low["resources"]["storage"], "i16-f32avg");
    assert_eq!(low["resources"]["withinLimit"], false);
    assert!(
        mixed < f32,
        "river must have a real mixed-storage memory advantage"
    );
    let limit = mixed + (f32 - mixed) / 2;
    std::fs::write(
        &config,
        raw.replace("memory = \"1GiB\"", &format!("memory = {limit}")),
    )
    .unwrap();
    let mid = resources(&config);
    assert_eq!(mid["resources"]["storage"], "i16-f32avg");
    assert_eq!(mid["resources"]["withinLimit"], true);
    let effective = temp.path().join("normalized.toml");
    ok(&[
        "validate",
        text(&config),
        "--write-effective",
        text(&effective),
    ]);
    let normalized: toml::Value =
        toml::from_str(&std::fs::read_to_string(effective).unwrap()).unwrap();
    assert_eq!(normalized["solver"]["storage"].as_str(), Some("auto"));
    for (name, extra) in [("mixed", vec![]), ("f32", vec!["--memory", "1GiB"])] {
        let directory = temp.path().join(name);
        let mut args = vec!["solve", text(&config), "--out", text(&directory)];
        args.extend(extra);
        ok(&args);
        let backend = if name == "mixed" { "i16-f32avg" } else { "f32" };
        let check = || {
            let saved = std::fs::read_to_string(directory.join("run.toml")).unwrap();
            let value: toml::Value = toml::from_str(&saved).unwrap();
            assert_eq!(value["solver"]["storage"].as_str(), Some(backend));
            let payload = hu_postflop::sol::read_sol(&directory.join("solution.sol")).unwrap();
            assert_eq!(payload.meta.storage, backend);
            let embedded: toml::Value = toml::from_str(&payload.config_toml).unwrap();
            assert_eq!(embedded["solver"]["storage"].as_str(), Some(backend));
            let checkpoint =
                hu_postflop::checkpoint::CheckpointReader::open(&directory.join("checkpoint.ckpt"))
                    .unwrap();
            let embedded: toml::Value =
                toml::from_str(checkpoint.config_toml.as_deref().unwrap()).unwrap();
            assert_eq!(embedded["solver"]["storage"].as_str(), Some(backend));
        };
        check();
        if name == "mixed" {
            // More memory on resume must not reinterpret the saved backend.
            ok(&["resume", text(&directory), "--memory", "1GiB"]);
            check();
        }
    }
}

#[test]
fn auto_storage_resource_failure_preserves_normalized_choice() {
    let temp = tempfile::tempdir().unwrap();
    let config = temp.path().join("auto.toml");
    std::fs::write(&config, RIVER.replace("memory = \"1GiB\"", "memory = 1")).unwrap();
    let result = ok(&[
        "validate",
        text(&config),
        "--resources",
        "--format",
        "json",
        "--show-effective",
    ]);
    let value: serde_json::Value = serde_json::from_slice(&result.stdout).unwrap();
    assert_eq!(value["effectiveConfig"]["solver"]["storage"], "auto");
    assert!(
        value["effectiveConfig"]["solver"]
            .get("algorithm")
            .is_none()
    );
    assert_eq!(value["resources"]["storage"], "i16-f32avg");
    assert_eq!(value["resources"]["withinLimit"], false);
    let out = temp.path().join("rejected");
    let result = cli(&["solve", text(&config), "--out", text(&out)]);
    assert_eq!(result.status.code(), Some(75));
    assert!(!out.exists());
}
