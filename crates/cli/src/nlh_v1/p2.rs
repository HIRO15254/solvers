//! P2 common-input adapter. Game/session construction stays typed.
use super::SCHEMA;
use crate::run_dir::RunAction;
use anyhow::{Context, Result};
use mw_preflop::checkpoint::{TrunkCheckpointMetadata, TrunkCheckpointPhase};
use serde_json::json;
use std::fs::File;
use std::io::Seek;
use std::path::Path;

use mw_preflop::prepare::{Prepared, prepare_saved, utility_unit};
pub(super) fn validate(
    document: spot::Document,
    format: crate::validate::ValidationFormat,
    show: bool,
    write: Option<&Path>,
    with_resources: bool,
) -> Result<()> {
    let p = mw_preflop::prepare::prepare_document(document)?;
    print_range_warnings(&p);
    let mut summary = p.document.summary();
    if matches!(format, crate::validate::ValidationFormat::Json) {
        summary.warnings.extend(p.range_warnings.iter().cloned());
    }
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
    let mut value = super::validation_json(
        &summary,
        &p.document,
        "mw-preflop",
        utility_unit(&p),
        &p.effective,
    )?;
    value["ruleHitStatus"] = json!(rule_hit_status);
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
    if !super::write_validation(
        &mut value,
        format,
        show,
        write,
        &p.effective,
        Some(&effective_value),
    )? {
        let scale = p.document.spot.table.setup.scale();
        println!(
            "valid: schema={SCHEMA} product=Preflop amounts={} utility={}",
            if scale.is_decimal() { "BB" } else { "chips" },
            utility_unit(&p)
        );
        println!(
            "table: {} players; first actor {}",
            p.document.spot.table.setup.starting_stacks.len(),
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
    Ok(())
}

fn print_range_warnings(p: &Prepared) {
    for warning in &p.range_warnings {
        eprintln!("warning: {warning}");
    }
}

pub(super) fn solve(document: spot::Document, out: &Path) -> Result<()> {
    let p = mw_preflop::prepare::prepare_document(document)?;
    print_range_warnings(&p);
    let plan = mw_preflop::trunk_run::plan_run(&p.lowered)?;
    let resources = plan.resources();
    println!("tree: nodes={}", resources.tree_nodes);
    println!(
        "memory estimate: required={} limit={}",
        resources.required_bytes, resources.limit_bytes
    );
    mw_preflop::trunk_run::check_memory_limit(resources)?;
    let _lock = crate::run_dir::create_or_adopt(out)?;
    execute(&p, plan, out, None)
}

pub(crate) fn resume(
    checkpoint: &Path,
    directory: &Path,
    out: Option<&Path>,
    metadata: TrunkCheckpointMetadata,
    mut file: File,
    edited: Option<&str>,
    overrides: crate::resume::Overrides<'_>,
) -> Result<()> {
    let path = directory.join(runfiles::RUN_CONFIG_FILE);
    let embedded = metadata.config_toml.as_str();
    let historical = prepare_saved(embedded, &path)
        .map_err(|error| super::embedded_config_error(error, "preflop"))?;
    let p = if let Some(edited) = edited.filter(|text| *text != embedded) {
        let merged = crate::resume::merge_config(
            crate::resume::Product::Preflop,
            embedded,
            edited,
            &historical.effective,
            &prepare_saved(edited, &path)?.effective,
        )?;
        prepare_saved(&overrides.apply(&merged)?, &path)?
    } else {
        match overrides.apply(embedded)? {
            std::borrow::Cow::Borrowed(_) => historical,
            std::borrow::Cow::Owned(raw) => prepare_saved(&raw, &path)?,
        }
    };
    print_range_warnings(&p);
    let iteration = mw_preflop::trunk::l1::peek_iteration(&mut file)?;
    if metadata.phase == TrunkCheckpointPhase::FinalPass {
        crate::resume::check_iteration_limit(
            p.lowered.trunk.stop.max_iterations,
            iteration,
            overrides.max_iterations,
        )?;
    }
    let plan = mw_preflop::trunk_run::plan_run(&p.lowered)?;
    mw_preflop::trunk_run::check_memory_limit(plan.resources())?;
    if let Some(out) = out {
        let _lock = crate::run_dir::create_or_adopt(out)?;
        execute(
            &p,
            plan,
            out,
            Some(Continuation::Fork {
                file,
                source: directory,
            }),
        )
    } else {
        drop(file);
        execute(&p, plan, directory, Some(Continuation::InPlace(checkpoint)))
    }
}

enum Continuation<'a> {
    InPlace(&'a Path),
    Fork { file: File, source: &'a Path },
}

/// Checkpoint writers replace the path atomically. Copy the opened file, not
/// the path, so a concurrent solve cannot substitute a newer generation.
fn copy_checkpoint(mut source: File, destination: &Path) -> Result<()> {
    source.rewind()?;
    let mut temporary =
        tempfile::NamedTempFile::new_in(destination.parent().expect("run directory"))?;
    std::io::copy(&mut source, temporary.as_file_mut())
        .with_context(|| format!("copying checkpoint to {}", destination.display()))?;
    temporary
        .persist(destination)
        .map_err(|error| error.error)?;
    Ok(())
}

fn execute(
    p: &Prepared,
    plan: mw_preflop::trunk_run::RunPlan<'_>,
    directory: &Path,
    continuation: Option<Continuation<'_>>,
) -> Result<()> {
    for warning in &p.document.warnings {
        eprintln!("warning: {warning}");
    }

    let paths = crate::run_dir::RunPaths::multiway(directory);
    let action = match continuation {
        None => RunAction::Solve,
        Some(Continuation::InPlace(_)) => RunAction::Resume,
        Some(Continuation::Fork { .. }) => RunAction::Fork,
    };
    let display = super::run_display(
        &p.document,
        "mw-preflop",
        utility_unit(p),
        &p.effective,
        serde_json::to_value(plan.resources())?,
    )?;
    let (recorder, hash) =
        crate::run_dir::RunRecorder::begin(&paths, "mw-preflop", &p.effective, display, action)?;
    let checkpoint = match continuation {
        None => None,
        Some(Continuation::InPlace(path)) => Some(path),
        Some(Continuation::Fork { file, source }) => {
            // The product reconstructs the first-pass profile from the
            // copied checkpoint; the live sidecar could be newer.
            let copied = copy_checkpoint(file, &paths.checkpoint).and_then(|()| {
                crate::run_dir::copy_if_present(
                    &source.join(runfiles::RUN_PROGRESS_FILE),
                    &paths.progress,
                )
            });
            if let Err(error) = copied {
                return recorder.finish(Err(error));
            }
            Some(paths.checkpoint.as_path())
        }
    };
    execute_trunk(p, plan, &paths, checkpoint, hash, recorder)
}

fn execute_trunk(
    p: &Prepared,
    plan: mw_preflop::trunk_run::RunPlan<'_>,
    paths: &crate::run_dir::RunPaths,
    checkpoint: Option<&Path>,
    hash: [u8; 32],
    mut recorder: crate::run_dir::RunRecorder,
) -> Result<()> {
    use mw_preflop::trunk_run::TrunkRunObservation;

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
        plan,
        directory: &paths.directory,
        config_hash: hash,
        cancel: Some(&crate::CLI_CANCEL),
        cache_root: cache.as_deref(),
    };
    let mut progress = match runfiles::JsonlWriter::create_or_append(&paths.progress) {
        Ok(progress) => progress,
        Err(error) => return recorder.finish(Err(error.into())),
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
                progress.append(&metrics)?;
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
            TrunkRunObservation::BuildingTable { table } => {
                eprintln!("tables: building {table} (first use on this machine)");
                let message = format!(
                    "Building the {}. This happens once per machine and can take several minutes.",
                    table_label(table)
                );
                let _ = recorder
                    .events_mut()
                    .info(runfiles::RunEventPayload::Notice { message });
            }
            TrunkRunObservation::Tables {
                table,
                cached,
                elapsed_secs,
            } => {
                eprintln!(
                    "tables: {table} {} in {elapsed_secs:.2}s",
                    if cached { "loaded" } else { "built" }
                );
                if !cached {
                    let message =
                        format!("Built the {} in {elapsed_secs:.0} s", table_label(table));
                    let _ = recorder
                        .events_mut()
                        .info(runfiles::RunEventPayload::Notice { message });
                }
            }
        }
        Ok(())
    };
    let result = mw_preflop::trunk_run::product_run(request, checkpoint, &mut observer);
    match result {
        Ok(result) => finish_trunk(result, paths, recorder, &positions),
        Err(error) => recorder.finish(Err(error)),
    }
}

/// The name of a machine-cache table in the run's events.
fn table_label(table: &str) -> &str {
    match table {
        "T2" => "two-player showdown table",
        "T3" => "three-player showdown table",
        "T2 board ranks" => "board rank table",
        "EHS2" => "Postflop hand strength table",
        other => other,
    }
}

fn finish_trunk(
    result: mw_preflop::trunk_run::ProductRunResult,
    paths: &crate::run_dir::RunPaths,
    mut recorder: crate::run_dir::RunRecorder,
    positions: &[String],
) -> Result<()> {
    let persisted = (|| -> Result<()> {
        let mut rendered = serde_json::to_value(&result)?;
        if let Some(evaluation) = &result.evaluation {
            rendered["evaluation"] = mw_preflop::views::evaluation_json(evaluation, positions)?;
        }
        crate::run_dir::write_result(paths, &rendered)
    })();
    if let Err(error) = persisted {
        return recorder.finish(Err(error));
    }
    print!(
        "done: iterations={} wall={:.2}s status={}",
        result.iterations,
        result.wall_secs,
        result.status.as_str()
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
    // A first-pass stop publishes nothing; an earlier solution may still be here.
    if result.phase == TrunkCheckpointPhase::FinalPass && paths.solution.is_file() {
        println!("sol: wrote {}", paths.solution.display());
    }
    let _ = recorder.events_mut().info(runfiles::RunEventPayload::Stop {
        reason: result.status.as_str().into(),
    });
    recorder.finish(match result.checkpoint_error {
        Some(error) => Err(error.into()),
        None => Ok(result.status),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn checkpoint_fork_copies_the_open_generation_after_path_replacement() {
        let dir = tempfile::tempdir().unwrap();
        let source = dir.path().join("source.mwckpt");
        let destination = dir.path().join("fork.mwckpt");
        std::fs::write(&source, b"checked generation").unwrap();
        let mut checked = File::open(&source).unwrap();
        checked.seek(std::io::SeekFrom::End(0)).unwrap();
        std::fs::rename(&source, dir.path().join("original.mwckpt")).unwrap();
        std::fs::write(&source, b"newer generation").unwrap();
        copy_checkpoint(checked, &destination).unwrap();
        assert_eq!(std::fs::read(&source).unwrap(), b"newer generation");
        assert_eq!(std::fs::read(&destination).unwrap(), b"checked generation");
    }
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
            status: spot::stop::StopReason::MaxIterations,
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
            status: spot::stop::StopReason::MaxIterations,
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
