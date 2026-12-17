//! P2 common-input adapter. Game/session construction stays typed.
use super::SCHEMA;
use anyhow::{Result, bail};
use serde_json::json;
use std::path::Path;

use mw_preflop::prepare::{Prepared, prepare, utility_unit};
pub(crate) fn validate(
    raw: &str,
    path: &Path,
    format: crate::validate::ValidationFormat,
    show: bool,
    write: Option<&Path>,
    with_resources: bool,
) -> Result<()> {
    let p = prepare(raw, path)?;
    let mut summary = p.document.summary();
    let trunk_resources = if with_resources {
        Some(mw_preflop::trunk_run::preflight(&p.lowered)?)
    } else {
        mw_preflop::trunk_run::validate_providers(&p.lowered)?;
        None
    };
    let rule_hit_status = "not-checked";
    summary
        .warnings
        .push("unused tree rules are not checked for preflop configs".into());
    let mut value = serde_json::to_value(&summary)?;
    crate::validate::diagnostic_bb(&mut value, p.document.spot.table.setup.scale());
    value["icm"] = serde_json::to_value(spot::icm_summary(&p.document.spot))?;
    value["status"] = json!("valid");
    value["ruleHitStatus"] = json!(rule_hit_status);
    value["schema"] = json!(SCHEMA);
    value["gameKind"] = json!("mw-preflop");
    value["amountUnit"] = json!("BB");
    value["utilityUnit"] = json!(utility_unit(&p));
    let effective_value: toml::Value = p.effective.parse()?;
    value["table"] = serde_json::to_value(&effective_value["table"])?;
    value["table"]["firstActor"] =
        json!(p.document.spot.table.positions[p.document.spot.table.setup.preflop_first_to_act]);
    value["economics"] = serde_json::to_value(&effective_value["economics"])?;
    value["ranges"] = json!(
        p.document
            .spot
            .table
            .positions
            .seats()
            .map(|seat| {
                let range = &p.document.spot.ranges[seat];
                json!({"position": p.document.spot.table.positions[seat], "range": range.text,
            "combos": range.range.weights().iter().filter(|w| **w > 0.0).count(),
            "totalWeight": range.range.weights().iter().map(|w| f64::from(*w)).sum::<f64>()})
            })
            .collect::<Vec<_>>()
    );

    if let Some(resources) = trunk_resources {
        value["resources"] = serde_json::to_value(resources)?;
    }
    if show {
        value["effectiveConfig"] = serde_json::to_value(&effective_value)?;
    }
    if let Some(path) = write {
        std::fs::write(path, &p.effective)?;
    }
    match format {
        crate::validate::ValidationFormat::Json => {
            println!("{}", serde_json::to_string_pretty(&value)?)
        }
        crate::validate::ValidationFormat::Human => {
            let scale = p.document.spot.table.setup.scale();
            println!(
                "valid: schema={SCHEMA} product=P2 (Multiway Preflop) amounts={} utility={}",
                if scale.is_decimal() { "BB" } else { "chips" },
                utility_unit(&p)
            );
            println!(
                "table: {} players; first actor {}",
                p.lowered.game.seats.len(),
                p.document.spot.table.positions[p.document.spot.table.setup.preflop_first_to_act]
            );
            for seat in p.document.spot.table.positions.seats() {
                println!(
                    "{}: stack {} range {}",
                    p.document.spot.table.positions[seat],
                    hu_postflop::prepare::bb(p.document.spot.table.stacks[seat].raw(), scale),
                    p.document.spot.ranges[seat].text
                );
            }
            println!(
                "{}",
                super::economics_description(&p.document.spot, &effective_value["economics"])
            );
            println!("rule hits: {rule_hit_status}");
            for rule in &summary.tree.rules {
                println!("tree rule: {rule}");
            }
            for param in &summary.tree.params {
                println!(
                    "tree param: {} = {} ({})",
                    param.name, param.value, param.kind
                );
            }
            for warning in &summary.warnings {
                println!("warning: {warning}");
            }
            if with_resources {
                println!("resources:");
                for (key, value) in value["resources"].as_object().expect("resources object") {
                    println!("  {key}: {value}");
                }
            }
            if show {
                println!("\n{}", p.effective);
            }
        }
    }
    Ok(())
}

pub(crate) fn solve(
    raw: &str,
    path: &Path,
    out: &Path,
    threads: Option<usize>,
    memory: Option<&str>,
    max_time: Option<&str>,
) -> Result<()> {
    let raw = super::p1::overrides(raw, threads, memory, max_time, None)?;
    let p = prepare(&raw, path)?;
    let resources = mw_preflop::trunk_run::preflight(&p.lowered)?;
    println!("tree: nodes={}", resources.tree_nodes);
    println!(
        "memory estimate: required={} limit={}",
        resources.required_bytes, resources.limit_bytes
    );
    mw_preflop::trunk_run::check_memory_limit(&resources)?;
    crate::run_dir::create_or_adopt(out)?;
    execute(p, out, None)
}

#[allow(clippy::too_many_arguments)]
pub(crate) fn resume(
    raw: &str,
    checkpoint: &Path,
    out: Option<&Path>,
    threads: Option<usize>,
    memory: Option<&str>,
    max_time: Option<&str>,
    max_iterations: Option<u64>,
    target: Option<&str>,
    interval: Option<&str>,
) -> Result<()> {
    let raw = super::p1::overrides(raw, threads, memory, max_time, interval)?;
    let mut doc: toml_edit::DocumentMut = raw.parse()?;
    if !doc.contains_key("solver") {
        doc["solver"] = toml_edit::Item::Table(toml_edit::Table::new());
    }
    if doc["solver"].as_table_like().is_none() {
        bail!("NLH002: solver: expected a table");
    }
    if doc["solver"].get("stop").is_none() {
        doc["solver"]["stop"] = toml_edit::Item::Table(toml_edit::Table::new());
    }
    if doc["solver"]["stop"].as_table_like().is_none() {
        bail!("NLH002: solver.stop: expected a table");
    }
    if let Some(value) = max_iterations {
        doc["solver"]["stop"]["max_iterations"] = toml_edit::value(i64::try_from(value)?);
    }
    if let Some(value) = target {
        doc["solver"]["stop"]["target"] = toml_edit::value(value);
    }
    let p = prepare(&doc.to_string(), Path::new("run.toml"))?;
    let resources = mw_preflop::trunk_run::preflight(&p.lowered)?;
    mw_preflop::trunk_run::check_memory_limit(&resources)?;
    {
        let limit = p.lowered.trunk.stop.max_iterations;
        let (phase, iteration) = mw_preflop::trunk_run::checkpoint_iteration(checkpoint)?;
        if phase == mw_preflop::checkpoint::TrunkCheckpointPhase::FinalPass && limit < iteration {
            let key = if max_iterations.is_some() {
                "--max-iterations"
            } else {
                "solver.stop.max_iterations"
            };
            bail!("NLH003: {key} is below the checkpoint iteration ({iteration})");
        }
    }
    let directory = out.unwrap_or_else(|| checkpoint.parent().unwrap_or(Path::new(".")));
    if out.is_some() {
        crate::run_dir::create_or_adopt(directory)?;
    } else {
        crate::run_dir::lock_directory(directory)?;
    }
    let active_checkpoint = if out.is_some() {
        directory.join(runfiles::RUN_CHECKPOINT_FILE)
    } else {
        checkpoint.to_path_buf()
    };
    if out.is_some() {
        std::fs::copy(checkpoint, &active_checkpoint)?;
        let history = checkpoint
            .parent()
            .unwrap_or(Path::new("."))
            .join(runfiles::RUN_PROGRESS_FILE);
        if history.is_file() {
            std::fs::copy(history, directory.join(runfiles::RUN_PROGRESS_FILE))?;
        }
        let source = checkpoint
            .parent()
            .unwrap_or(Path::new("."))
            .join(runfiles::RUN_PASS1_PROFILE_FILE);
        if source.is_file() {
            std::fs::copy(source, directory.join(runfiles::RUN_PASS1_PROFILE_FILE))?;
        }
    }
    execute(p, directory, Some(&active_checkpoint))
}

fn execute(p: Prepared, directory: &Path, checkpoint: Option<&Path>) -> Result<()> {
    for warning in &p.document.warnings {
        eprintln!("warning: {warning}");
    }

    let paths = crate::run_dir::RunPaths::multiway(directory);
    let hash = runfiles::config_hash(p.effective.as_bytes());
    let command = vec![
        if checkpoint.is_some() {
            "resume".into()
        } else {
            "solve".into()
        },
        directory.display().to_string(),
    ];
    let recorder = if checkpoint.is_some() {
        crate::run_dir::RunRecorder::reopen(
            directory,
            "mw-preflop",
            Some(SCHEMA.into()),
            hash,
            &p.effective,
            command,
        )?
    } else {
        crate::run_dir::RunRecorder::start(
            directory,
            "mw-preflop",
            Some(SCHEMA.into()),
            hash,
            &p.effective,
            command,
        )?
    };
    execute_trunk(p, &paths, checkpoint, hash, recorder)
}

fn execute_trunk(
    p: Prepared,
    paths: &crate::run_dir::RunPaths,
    checkpoint: Option<&Path>,
    hash: [u8; 32],
    mut recorder: crate::run_dir::RunRecorder,
) -> Result<()> {
    use mw_preflop::trunk_run::TrunkRunObservation;
    use std::io::Write;

    let positions: Vec<_> = p
        .document
        .spot
        .table
        .positions
        .seats()
        .map(|seat| p.document.spot.table.positions[seat].to_string())
        .collect();
    let cache = crate::cache::root();
    let request = mw_preflop::trunk_run::ProductRunRequest {
        raw_config: &p.effective,
        config: p.lowered,
        directory: &paths.directory,
        config_hash: hash,
        cancel: Some(&crate::CLI_CANCEL),
        cache_root: cache.as_deref(),
    };
    let mut progress = match runfiles::open_jsonl_append(&paths.progress) {
        Ok(progress) => progress,
        Err(error) => return recorder.finish(Err(error.into()), None),
    };
    let mut observer = |observation: TrunkRunObservation| -> Result<()> {
        match observation {
            TrunkRunObservation::Warning { message } => eprintln!("warning: {message}"),
            TrunkRunObservation::ValueRefresh(refresh) => {
                let message = format!(
                    "leaf3 refresh iteration={} solved={} fallbacks={} seconds={:.3}{}",
                    refresh.iteration,
                    refresh.solved_leaves,
                    refresh.fallback_leaves,
                    refresh.seconds,
                    if refresh.interrupted {
                        " (interrupted)"
                    } else {
                        ""
                    }
                );
                println!("{message}");
                let _ = recorder
                    .events_mut()
                    .info(runfiles::RunEventPayload::Notice { message });
            }
            TrunkRunObservation::Progress { metrics } => {
                serde_json::to_writer(&mut progress, &metrics)?;
                writeln!(progress)?;
                progress.flush()?;
                println!(
                    "iter={} nash_conv={} auxiliary_nash_conv={}",
                    metrics.iteration, metrics.nash_conv, metrics.auxiliary_nash_conv
                );
            }
            TrunkRunObservation::Checkpoint {
                phase: _,
                iteration,
            } => {
                let _ = recorder
                    .events_mut()
                    .info(runfiles::RunEventPayload::Checkpoint { sweeps: iteration });
            }
            TrunkRunObservation::Phase {
                phase,
                slots,
                storage_bytes,
            } => {
                println!("storage: phase={phase:?} slots={slots} bytes={storage_bytes}");
            }
            TrunkRunObservation::Tables {
                table,
                cached,
                elapsed_secs,
            } => {
                println!(
                    "tables: {table} {} in {elapsed_secs:.2}s",
                    if cached { "loaded" } else { "built" }
                );
            }
        }
        Ok(())
    };
    let result = mw_preflop::trunk_run::product_run(request, checkpoint, &mut observer);
    match result {
        Ok(result) => finish_trunk(result, paths, recorder, &positions),
        Err(error) => recorder.finish(Err(error), None),
    }
}

fn finish_trunk(
    result: mw_preflop::trunk_run::ProductRunResult,
    paths: &crate::run_dir::RunPaths,
    mut recorder: crate::run_dir::RunRecorder,
    positions: &[String],
) -> Result<()> {
    use std::io::Write;
    use std::sync::atomic::Ordering;
    let persisted = (|| -> Result<()> {
        let mut temporary = tempfile::NamedTempFile::new_in(&paths.directory)?;
        let mut rendered = serde_json::to_value(&result)?;
        if let Some(evaluation) = &result.evaluation {
            rendered["evaluation"] = mw_preflop::views::evaluation_json(evaluation, positions)?;
        }
        serde_json::to_writer_pretty(&mut temporary, &rendered)?;
        temporary.flush()?;
        temporary.as_file().sync_all()?;
        temporary
            .persist(&paths.result)
            .map_err(|error| error.error)?;
        Ok(())
    })();
    if let Err(error) = persisted {
        return recorder.finish(Err(error), None);
    }
    print!(
        "done: iterations={} wall={:.2}s status={}",
        result.iterations, result.wall_secs, result.status
    );
    if let Some(evaluation) = &result.evaluation {
        for seat in &evaluation.seats {
            print!(
                " ev_{}={} gain_{}={}",
                positions[seat.seat], seat.value, positions[seat.seat], seat.gain
            );
        }
        print!(
            " nash_conv={} auxiliary_nash_conv={}",
            evaluation.nash_conv, evaluation.auxiliary_nash_conv
        );
    }
    println!();
    if paths.solution.is_file() {
        println!("sol: wrote {}", paths.solution.display());
    }
    if result.status == "cancelled" {
        crate::CLI_EXIT_CODE.store(130, Ordering::SeqCst);
    }
    let _ = recorder.events_mut().info(runfiles::RunEventPayload::Stop {
        reason: result.status.clone(),
    });
    if let Some(error) = result.checkpoint_error {
        return recorder.finish(Err(error.into()), None);
    }
    recorder.finish(Ok(()), Some(result.status))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn final_checkpoint_error_publishes_summary_and_failed_manifest() {
        let dir = tempfile::tempdir().unwrap();
        let paths = crate::run_dir::RunPaths::multiway(dir.path());
        let recorder = crate::run_dir::RunRecorder::start(
            dir.path(),
            "mw-preflop",
            Some(SCHEMA.into()),
            [0; 32],
            "",
            vec![],
        )
        .unwrap();
        let result = mw_preflop::trunk_run::ProductRunResult {
            kind: "mw-preflop",
            game_kind: "mw-preflop",
            config_schema: SCHEMA,
            checkpoint_error: Some(mw_preflop::checkpoint::CheckpointError::WriteIo {
                path: paths.checkpoint.clone(),
                source: std::io::Error::other("injected failure"),
            }),
            phase: mw_preflop::checkpoint::TrunkCheckpointPhase::FinalPass,
            status: "max-iterations".into(),
            iterations: 2,
            pass1_iterations: 0,
            wall_secs: 1.0,
            evaluation: None,
            utility_unit: "BB",
            config_hash: "hash".into(),
            value_providers: mw_preflop::mwsol::ValueProviders::default(),
        };
        let error = finish_trunk(result, &paths, recorder, &[]).unwrap_err();
        assert_eq!(crate::error_exit_code(&error), 1);
        assert!(paths.result.is_file());
        let manifest: serde_json::Value =
            serde_json::from_slice(&std::fs::read(dir.path().join("manifest.json")).unwrap())
                .unwrap();
        assert_eq!(manifest["state"], "failed");
        assert!(manifest.to_string().contains("checkpoint.mwckpt"));
    }
    #[test]
    fn run_summary_evaluation_keeps_index_and_adds_position() {
        let dir = tempfile::tempdir().unwrap();
        let paths = crate::run_dir::RunPaths::multiway(dir.path());
        let recorder = crate::run_dir::RunRecorder::start(
            dir.path(),
            "mw-preflop",
            Some(SCHEMA.into()),
            [0; 32],
            "",
            vec![],
        )
        .unwrap();
        let mut seat = serde_json::json!({"seat": 0});
        for field in [
            "value",
            "value_a",
            "value_b",
            "best_response",
            "gain",
            "held_a_to_b",
            "held_b_to_a",
            "held_gain",
            "auxiliary_best_response",
            "auxiliary_gain",
            "auxiliary_held_a_to_b",
            "auxiliary_held_b_to_a",
            "auxiliary_held_gain",
            "l1_reach_share",
            "telescoping_residual",
            "auxiliary_telescoping_residual",
        ] {
            seat[field] = serde_json::json!(0.0);
        }
        let evaluation = serde_json::from_value(serde_json::json!({"nash_conv": 0.0, "held_nash_conv": 0.0, "auxiliary_nash_conv": 0.0, "auxiliary_held_nash_conv": 0.0, "evaluation_seconds": 0.0, "seats": [seat]})).unwrap();
        let result = mw_preflop::trunk_run::ProductRunResult {
            kind: "mw-preflop",
            game_kind: "mw-preflop",
            config_schema: SCHEMA,
            checkpoint_error: None,
            phase: mw_preflop::checkpoint::TrunkCheckpointPhase::FinalPass,
            status: "max-iterations".into(),
            iterations: 2,
            pass1_iterations: 0,
            wall_secs: 1.0,
            evaluation: Some(evaluation),
            utility_unit: "BB",
            config_hash: "hash".into(),
            value_providers: mw_preflop::mwsol::ValueProviders::default(),
        };
        finish_trunk(result, &paths, recorder, &["BTN".into()]).unwrap();
        let report: serde_json::Value =
            serde_json::from_slice(&std::fs::read(&paths.result).unwrap()).unwrap();
        assert_eq!(report["evaluation"]["seats"][0]["seat"], 0);
        assert_eq!(report["evaluation"]["seats"][0]["position"], "BTN");
    }
}
