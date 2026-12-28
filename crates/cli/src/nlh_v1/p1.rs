//! P1 arguments, display and run-directory lifecycle.
use super::SCHEMA;
use crate::run_dir::RunAction;
use anyhow::{Context, Result};
use hu_postflop::input;
use hu_postflop::prepare::{bb, prepare_saved, required_bytes, utility_unit, warnings};
use hu_postflop::run::{self, RunSummary};
use hu_postflop::{Player, Street};
use serde_json::json;
use std::path::Path;
use std::time::Duration;

pub(super) fn validate(
    document: spot::Document,
    format: crate::validate::ValidationFormat,
    show: bool,
    write: Option<&Path>,
    resources: bool,
) -> Result<()> {
    let p = hu_postflop::prepare::prepare_document(document)?;
    let profile = if p.document.spot.profile.is_some() {
        run::validate_profile(&p)?
    } else {
        None
    };
    let mut summary = p.document.summary();
    summary.warnings.extend(warnings(&p));
    // The daemon queues the identity of the actual run, but writes the
    // requested storage (including auto) back into its submitted config.
    let mut value = super::validation_json(
        &summary,
        &p.document,
        "hu-postflop",
        utility_unit(&p),
        &p.effective,
    )?;
    if let Some(profile) = &profile {
        value["profile"] = serde_json::to_value(profile)?;
    }
    let normalized = p.normalized();
    if resources {
        value["resources"] = resources_json(&p);
    }
    if !super::write_validation(&mut value, format, show, write, normalized, None)? {
        println!(
            "valid: schema={SCHEMA} product=Postflop amounts={} utility={}",
            if p.config.scale.is_decimal() {
                "BB"
            } else {
                "chips"
            },
            utility_unit(&p)
        );
        print!("{}", human_summary(&p));
        if let Some(profile) = &profile {
            println!(
                "profile: matched_nodes={} matched_hands={} iso_restricted={}",
                profile.matched_nodes, profile.matched_hands, profile.iso_restricted
            );
            for selector in &profile.selectors {
                println!(
                    "  {} {}: nodes={} hands={}",
                    selector.kind, selector.node, selector.matched_nodes, selector.matched_hands
                );
            }
        }
        for warning in &summary.warnings {
            println!("warning: {warning}");
        }
        if resources {
            println!("resources:");
            println!(
                "  storage: {}",
                hu_postflop::prepare::storage_description(&p)
            );
            for (key, value) in value["resources"].as_object().expect("resources object") {
                if key != "storage" {
                    println!("  {key}: {value}");
                }
            }
        }
        if show {
            println!("\n{normalized}");
        }
    }
    Ok(())
}

fn resources_json(p: &hu_postflop::prepare::Prepared) -> serde_json::Value {
    json!({
        "storage": p.settings.solver.storage.name(),
        "nodes": p.estimate.nodes, "terminals": p.estimate.terminals,
        "f32Bytes": p.estimate.f32_bytes, "i16Bytes": p.estimate.i16_bytes,
        "i16F32avgBytes": p.estimate.i16_f32avg_bytes,
        "saveWorkspaceBytes": p.estimate.save_bytes, "compressionWorkspaceBytes": p.estimate.compression_bytes,
        "checkpointWorkspaceBytes": p.estimate.checkpoint_bytes(),
        "residentBytes": p.estimate.resident_bytes(), "gameBytes": p.estimate.game_bytes,
        "profileBytes": p.estimate.profile_bytes, "threads": p.estimate.threads,
        "threadWorkspaceBytes": p.estimate.thread_bytes,
        "memoryEstimateBytes": required_bytes(p), "memoryLimitBytes": p.limit,
        "withinLimit": required_bytes(p) <= p.limit,
    })
}

fn human_summary(p: &hu_postflop::prepare::Prepared) -> String {
    use std::fmt::Write;
    let spot = &p.document.spot;
    let start = &spot.context;
    let scale = p.config.scale;
    let monetary = |amount| bb(amount, scale);
    let mut out = String::new();
    writeln!(out, "street: {:?}", start.street).unwrap();
    writeln!(out, "board: {}", spot.board_text.as_deref().unwrap_or("")).unwrap();
    writeln!(out, "starting pot: {}", monetary(start.pot.0)).unwrap();
    for (role, player) in [("OOP", &start.oop), ("IP", &start.ip)] {
        let player = player.as_ref().expect("P1 player");
        let seat = &start.seats[player.seat.index()];
        writeln!(
            out,
            "{role}: {} remaining stack {}",
            player.position,
            monetary(seat.remaining_stack.0)
        )
        .unwrap();
    }
    writeln!(
        out,
        "effective stack: {}",
        monetary(start.effective_stack.expect("P1 stack").0)
    )
    .unwrap();
    let folded: Vec<_> = start
        .seats
        .iter()
        .filter(|s| s.folded)
        .map(|s| s.position.as_str())
        .collect();
    writeln!(
        out,
        "folded: {}",
        if folded.is_empty() {
            "none".into()
        } else {
            folded.join(", ")
        }
    )
    .unwrap();
    let mut line = String::new();
    let mut street = Street::Preflop;
    for a in &start.actions {
        if !line.is_empty() {
            line.push_str(if a.street != street { " / " } else { ", " });
        }
        street = a.street;
        let action = match a.action {
            hu_postflop::BettingAction::Fold => "f".into(),
            hu_postflop::BettingAction::Check => "x".into(),
            hu_postflop::BettingAction::Call { .. } => "c".into(),
            hu_postflop::BettingAction::BetTo { all_in: true, .. }
            | hu_postflop::BettingAction::RaiseTo { all_in: true, .. } => "a".into(),
            hu_postflop::BettingAction::BetTo { to, .. } => format!("b{}", bb(to.0, scale)),
            hu_postflop::BettingAction::RaiseTo { to, .. } => format!("r{}", bb(to.0, scale)),
        };
        write!(
            line,
            "{} {action}{}",
            a.position,
            if a.implicit { "*" } else { "" }
        )
        .unwrap();
    }
    writeln!(out, "line: {line}").unwrap();
    if start.actions.iter().any(|a| a.implicit) {
        writeln!(out, "* marks an implied fold").unwrap();
    }
    let effective: toml::Value = p.effective.parse().expect("effective config");
    writeln!(
        out,
        "{}",
        super::economics_description(spot, &effective["economics"])
    )
    .unwrap();
    let diagnostics = p.document.summary().tree;
    for param in diagnostics.params {
        writeln!(
            out,
            "tree param: {} = {} ({})",
            param.name, param.value, param.kind
        )
        .unwrap();
    }
    for rule in diagnostics.rules {
        writeln!(out, "tree rule: {rule}").unwrap();
    }
    out
}

pub(crate) fn solve(document: spot::Document, out: &Path) -> Result<()> {
    let p = hu_postflop::prepare::prepare_document(document)?;
    hu_postflop::prepare::check_memory_limit(&p)?;
    let _lock = crate::run_dir::create_or_adopt(out)?;
    execute(
        p,
        out,
        None,
        Vec::new(),
        Duration::ZERO,
        RunAction::Solve,
        None,
    )
}

pub(crate) fn resume(
    checkpoint: hu_postflop::checkpoint::CheckpointReader,
    read_run_config: bool,
    directory: &Path,
    out: Option<&Path>,
    overrides: crate::resume::Overrides<'_>,
) -> Result<()> {
    let path = directory.join(runfiles::RUN_CONFIG_FILE);
    let embedded = super::require_postflop_checkpoint_config(&checkpoint)?;
    let document = spot::Document::parse_embedded(embedded, &path).context(
        super::InvalidArtifact("invalid embedded postflop checkpoint config".into()),
    )?;
    if document
        .spot
        .profile
        .as_ref()
        .and_then(|profile| profile.freeze_upstream.as_ref())
        .is_some_and(|freeze| freeze.line)
    {
        return Err(spot::SpotError::new(
            spot::Code::NLH003,
            "profile.freeze_upstream.line",
            "a freeze_upstream.line run cannot be resumed; solve the line again",
        )
        .into());
    }
    let edited = if read_run_config {
        super::read_artifact_run_config(directory)?.filter(|text| text != embedded)
    } else {
        None
    };
    let mut historical = hu_postflop::prepare::prepare_document(document)
        .map_err(|error| super::embedded_config_error(error, "postflop"))?;
    let historical_limit = historical.settings.solver.stop.max_iterations;
    let historical_target = historical.settings.solver.stop.target.clone();
    let has_frozen_base = historical
        .document
        .spot
        .profile
        .as_ref()
        .is_some_and(|profile| profile.freeze_upstream.is_some());
    let checkpoint = hu_postflop::prepare::restore_embedded(checkpoint, &historical.effective)
        .context(super::InvalidArtifact(
            "invalid postflop checkpoint identity".into(),
        ))?;
    let merged = edited
        .as_deref()
        .map(|edited| {
            let edited_effective = prepare_saved(edited, &path)?.effective;
            crate::resume::merge_config(
                crate::resume::Product::Postflop,
                &historical.effective,
                edited,
                &historical.effective,
                &edited_effective,
            )
        })
        .transpose()?;
    let p = match overrides.apply(merged.as_deref().unwrap_or(&historical.effective))? {
        std::borrow::Cow::Borrowed(_) if merged.is_none() && !has_frozen_base => historical,
        patched => {
            let raw = match patched {
                std::borrow::Cow::Owned(raw) => raw,
                std::borrow::Cow::Borrowed(_) => {
                    merged.unwrap_or_else(|| std::mem::take(&mut historical.effective))
                }
            };
            drop(historical);
            // The historical parser skipped touching the frozen base. Check
            // it against the live file before reopening the run directory.
            prepare_saved(&raw, &path)?
        }
    };
    if p.settings.solver.stop.target != historical_target
        && p.document
            .spot
            .profile
            .as_ref()
            .is_some_and(|profile| profile.freeze_upstream.is_some())
    {
        let key = if overrides.target.is_some() {
            "--stop-target"
        } else {
            "solver.stop.target"
        };
        return Err(spot::SpotError::new(
            spot::Code::NLH003,
            key,
            "the stop target chose the solve scope of this freeze_upstream run and cannot change on resume",
        )
        .into());
    }
    let limit = p.settings.solver.stop.max_iterations;
    crate::resume::check_iteration_limit(
        limit,
        checkpoint.state.iteration,
        overrides.max_iterations,
    )?;
    if limit != historical_limit {
        let schedule = run::schedule(&p.settings.solver.algorithm);
        let reason = if schedule.requires_planned_iters() {
            Some(format!(
                "{} uses the planned iteration limit to discount learned state",
                schedule.name()
            ))
        } else if p
            .document
            .spot
            .profile
            .as_ref()
            .is_some_and(|profile| !profile.frequencies.is_empty())
        {
            Some("frequency targets update training at evaluations that the limit can move".into())
        } else {
            None
        };
        if let Some(reason) = reason {
            let key = crate::resume::iteration_limit_key(overrides.max_iterations);
            return Err(spot::SpotError::new(
                spot::Code::NLH003,
                key,
                format!("cannot change the iteration limit on resume: {reason}; start a new solve"),
            )
            .into());
        }
    }
    hu_postflop::prepare::check_memory_limit(&p)?;
    let progress = directory.join(runfiles::RUN_PROGRESS_FILE);
    let history = run::read_evaluation_history(&progress, checkpoint.state.iteration);
    let elapsed = match checkpoint.elapsed {
        Some(elapsed) => elapsed,
        None => previous_elapsed(&progress).unwrap_or(Duration::ZERO),
    };
    let _lock = out.map(crate::run_dir::create_or_adopt).transpose()?;
    let action = if out.is_some() {
        RunAction::Fork
    } else {
        RunAction::Resume
    };
    execute(
        p,
        out.unwrap_or(directory),
        Some(checkpoint.state),
        history,
        elapsed,
        action,
        out.map(|_| progress.as_path()),
    )
}

fn execute(
    p: hu_postflop::prepare::Prepared,
    directory: &Path,
    state: Option<hu_postflop::checkpoint::CheckpointReader>,
    evaluation_history: Vec<(u64, f64)>,
    elapsed: Duration,
    action: RunAction,
    fork_progress: Option<&Path>,
) -> Result<()> {
    let paths = crate::run_dir::RunPaths::heads_up(directory);
    let display = super::run_display(
        &p.document,
        "hu-postflop",
        utility_unit(&p),
        &p.effective,
        resources_json(&p),
    )?;
    let (mut recorder, hash) =
        crate::run_dir::RunRecorder::begin(&paths, "hu-postflop", &p.effective, display, action)?;
    if let Some(source) = fork_progress
        && let Err(error) = crate::run_dir::copy_if_present(source, &paths.progress)
    {
        return recorder.finish(Err(error));
    }
    let mut metrics = None;
    let outcome = run::run(
        run::RunRequest {
            prepared: &p,
            checkpoint: &paths.checkpoint,
            solution: &paths.solution,
            state,
            evaluation_history,
            elapsed_before: elapsed,
            cancel: &crate::CLI_CANCEL,
        },
        &mut |observation| {
            match observation {
                run::Observation::ProgressOpened => {
                    metrics = Some(runfiles::MetricsWriter::create_or_append(&paths.progress)?)
                }
                run::Observation::Progress(row) => {
                    println!(
                        "iter={:>8} expl_p0={:.3e} expl_p1={:.3e} nash_conv={:.3e}",
                        row.iteration, row.expl_p0, row.expl_p1, row.nash_conv
                    );
                    metrics.as_mut().expect("progress opened").append(&row)?;
                }
                run::Observation::ProfileProgress {
                    iteration,
                    frequencies,
                } => {
                    for frequency in frequencies {
                        println!(
                            "iter={iteration:>8} frequency={}",
                            serde_json::to_string(&frequency)?
                        );
                    }
                }
                run::Observation::LineProgress { iteration, lines } => {
                    for line in lines {
                        println!("iter={iteration:>8} line={}", serde_json::to_string(&line)?);
                    }
                }
                run::Observation::Checkpoint { iterations } => {
                    let _ = recorder
                        .events_mut()
                        .info(runfiles::RunEventPayload::Checkpoint { sweeps: iterations });
                }
                run::Observation::Stop { reason } => {
                    let _ = recorder.events_mut().info(runfiles::RunEventPayload::Stop {
                        reason: reason.into(),
                    });
                }
            }
            Ok(())
        },
        &mut |diagnostic| match diagnostic {
            run::Diagnostic::Memory(_) => {
                print_memory_estimate(&p);
                println!("storage: {}", hu_postflop::prepare::storage_description(&p));
            }
            run::Diagnostic::Warning(warning) => eprintln!("warning: {warning}"),
            run::Diagnostic::Done(summary) => print_done(&summary),
            run::Diagnostic::Artifact(diagnostic) => print_artifact(diagnostic),
        },
    );
    let outcome = outcome.and_then(|summary| {
        let status = summary.stop_reason.expect("run stop reason");
        let mut result = json!({
            "kind": "hu-postflop", "gameKind": "hu-postflop", "configSchema": SCHEMA,
            "status": status.as_str(),
            "configHash": runfiles::config_hash_hex(&hash), "utilityUnit": utility_unit(&p),
            "iterations": summary.iterations, "wallSecs": summary.wall.as_secs_f64(),
            "evP0": summary.ev[Player::P0], "evP1": summary.ev[Player::P1],
            "explP0": summary.expl_p0, "explP1": summary.expl_p1, "nashConv": summary.nash_conv,
        });
        if let Some(profile) = &summary.profile {
            result["profile"] = serde_json::to_value(profile)?;
        }
        if let Some(scope) = &summary.solve_scope {
            result["profile"]["solve_scope"] = json!(scope.scope);
            result["profile"]["subtree_roots"] = json!(scope.subtree_roots);
            result["profile"]["fallback_reason"] = json!(scope.fallback_reason);
        }
        if !summary.lines.is_empty() {
            // NL8: the result holds only on the condition of its lines.
            result["profile"]["conditional"] = json!(true);
            result["profile"]["lines"] = serde_json::to_value(&summary.lines)?;
        }
        crate::run_dir::write_result(&paths, &result)?;
        Ok(status)
    });
    recorder.finish(outcome)
}

pub(crate) fn print_memory_estimate(p: &hu_postflop::prepare::Prepared) {
    let estimate = &p.estimate;
    println!(
        "tree: nodes={} terminals={} rank_tables={} storage={:.1} MiB (f32) / {:.1} MiB (i16) / {:.1} MiB (i16-f32avg)",
        estimate.nodes,
        estimate.terminals,
        estimate.rank_tables,
        estimate.f32_bytes as f64 / (1024.0 * 1024.0),
        estimate.i16_bytes as f64 / (1024.0 * 1024.0),
        estimate.i16_f32avg_bytes as f64 / (1024.0 * 1024.0),
    );
    println!(
        "memory estimate: {:.1} MiB (f32) / {:.1} MiB (i16) / {:.1} MiB (i16-f32avg); resident {:.1} MiB (game {:.1} MiB, {} threads x {:.1} MiB), checkpoint encoder {:.1} MiB",
        hu_postflop::prepare::required_bytes_for(p, input::Storage::F32) as f64 / (1024.0 * 1024.0),
        hu_postflop::prepare::required_bytes_for(p, input::Storage::I16) as f64 / (1024.0 * 1024.0),
        hu_postflop::prepare::required_bytes_for(p, input::Storage::I16F32Avg) as f64
            / (1024.0 * 1024.0),
        estimate.resident_bytes() as f64 / (1024.0 * 1024.0),
        estimate.game_bytes as f64 / (1024.0 * 1024.0),
        estimate.threads,
        estimate.thread_bytes as f64 / (1024.0 * 1024.0),
        estimate.checkpoint_bytes() as f64 / (1024.0 * 1024.0),
    );
}

fn previous_elapsed(path: &Path) -> Result<Duration> {
    use std::io::BufRead;
    let file = match std::fs::File::open(path) {
        Ok(file) => file,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(Duration::ZERO),
        Err(error) => return Err(error.into()),
    };
    let mut elapsed = Duration::ZERO;
    let mut reader = std::io::BufReader::new(file);
    let mut line = Vec::new();
    while reader.read_until(b'\n', &mut line)? != 0 {
        if line.last() != Some(&b'\n') {
            break;
        }
        if let Ok(row) = serde_json::from_slice::<runfiles::MetricsRow>(&line) {
            elapsed = Duration::try_from_secs_f64(row.elapsed_secs)
                .context("invalid recorded elapsed solve time")?;
        }
        line.clear();
    }
    Ok(elapsed)
}

pub(crate) fn print_done(summary: &RunSummary) {
    print!(
        "done: iterations={} wall={:.2}s",
        summary.iterations,
        summary.wall.as_secs_f64()
    );
    if let Some(reason) = summary.stop_reason {
        print!(" status={}", reason.as_str());
    }
    println!(
        " ev_p0={:.6} ev_p1={:.6} nash_conv={:.3e}",
        summary.ev[Player::P0],
        summary.ev[Player::P1],
        summary.nash_conv
    );
    if let Some(scope) = &summary.solve_scope {
        println!(
            "freeze_upstream scope={} roots={} fallback={}",
            scope.scope,
            scope.subtree_roots,
            scope.fallback_reason.unwrap_or("none")
        );
    }
    for line in &summary.lines {
        let parent = if line.parent.is_empty() {
            "root"
        } else {
            &line.parent
        };
        println!(
            "line: parent={parent:?} action={:?} node={:?} pot={}bb reach={:.3e} exploitability={:.3e}{}",
            line.action,
            line.node,
            line.pot_bb,
            line.reach,
            line.exploitability,
            line.target
                .map_or(String::new(), |target| format!(" target={target:.3e}"))
        );
        println!(
            "note: conditional result: below {:?} this solution assumes that every hand arriving at {parent:?} takes {:?}",
            line.node, line.action
        );
    }
}
pub(crate) fn print_artifact(diagnostic: hu_postflop::artifact::Diagnostic) {
    use hu_postflop::artifact::Diagnostic;
    match diagnostic {
        Diagnostic::RiverFull => println!(
            "note: river-start config, forcing solution_streets=full (no-rivers would store nothing for a config with no streets before the river)"
        ),
        Diagnostic::Written {
            path,
            bytes,
            blocks,
            mode,
        } => {
            let size = if bytes >= 1024 * 1024 {
                format!("{:.2} MiB", bytes as f64 / (1024.0 * 1024.0))
            } else {
                format!("{:.1} KiB", bytes as f64 / 1024.0)
            };
            println!(
                "sol: wrote {} ({}, {} block{}, mode={:?})",
                path.display(),
                size,
                blocks,
                if blocks == 1 { "" } else { "s" },
                mode
            );
        }
        Diagnostic::RiverStart {
            history,
            iterations,
        } => println!("re-solving river subgame at {history:?} (up to {iterations} iterations)..."),
        Diagnostic::RiverDone {
            iterations,
            secs,
            nash_conv,
        } => println!("done: iterations={iterations} wall={secs:.2}s nash_conv={nash_conv:.3e}"),
    }
}
