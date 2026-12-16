//! P2 common-input adapter. Game/session construction stays typed.
use super::SCHEMA;
use anyhow::{Result, bail};
use serde_json::json;
use std::path::Path;

use mw_preflop::prepare::{
    Prepared, check_resources, prepare, resources, utility_unit, warnings_for_hits,
};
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
    let trunk_resources = if with_resources && p.lowered.trunk.is_some() {
        Some(mw_preflop::trunk_run::preflight(&p.lowered)?)
    } else {
        None
    };
    if trunk_resources.is_none() {
        mw_preflop::trunk_run::validate_providers(&p.lowered)?;
    }
    let measured = if with_resources && p.lowered.trunk.is_none() {
        Some(resources(&p)?)
    } else {
        None
    };
    let rule_hit_status = match &measured {
        None => {
            summary.warnings.push(if p.lowered.trunk.is_some() {
                "unused tree rules not checked by trunk preflight".into()
            } else {
                "unused tree rules not checked; use validate --resources to check them".into()
            });
            "not-checked"
        }
        Some((r, hits)) if r.complete => {
            summary
                .warnings
                .extend(warnings_for_hits(&p.lowered.game, hits));
            "complete"
        }
        Some(_) => "incomplete",
    };
    let mut value = serde_json::to_value(&summary)?;
    crate::validate::diagnostic_bb(&mut value, p.document.spot.table.setup.scale());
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

    if let Some((r, _)) = measured {
        value["resources"] = json!({
            "complete": r.complete, "recall": "current-street", "decisionNodes": r.decision_nodes,
            "terminalEdges": r.terminal_edges, "policyColumns": r.policy_columns,
            "policySlots": r.policy_slots, "solverStateBytes": r.solver_state_bytes,
            "memoryLimitBytes": p.lowered.run.memory_bytes, "withinLimit": r.complete,
            "icm": r.icm.map(|i| json!({"fieldPlayers": i.field_players, "paidPlaces": i.paid_places,
                "mode": if i.quadrature_nodes.is_some() { "quadrature" } else { "exact" },
                "quadratureNodes": i.quadrature_nodes})),
        });
    }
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
            let mut economics = value["economics"].clone();
            let display = |amount: &mut serde_json::Value| {
                let chips = amount
                    .as_str()
                    .expect("normalized chip amount")
                    .trim_end_matches('c')
                    .parse()
                    .expect("normalized chip amount");
                *amount = json!(hu_postflop::prepare::bb(chips, scale));
            };
            if let Some(rake) = economics.get_mut("rake") {
                for key in ["cap", "rounding_unit"] {
                    if let Some(amount) = rake.get_mut(key) {
                        display(amount);
                    }
                }
            }
            if let Some(field) = economics
                .get_mut("outside_field")
                .and_then(|v| v.as_array_mut())
            {
                for amount in field {
                    display(amount);
                }
            }
            println!("economics: {economics}");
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
                println!("resources: {}", value["resources"]);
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
    if p.lowered.trunk.is_some() {
        let resources = mw_preflop::trunk_run::preflight(&p.lowered)?;
        println!("tree: nodes={}", resources.tree_nodes);
        println!(
            "memory estimate: required={} limit={}",
            resources.required_bytes, resources.limit_bytes
        );
        mw_preflop::trunk_run::check_memory_limit(&resources)?;
    } else {
        check_resources(&p)?;
    }
    crate::run_dir::create_or_adopt(out)?;
    execute(p, out, None, false)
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
    max_sweeps: Option<u64>,
    target: Option<&str>,
    samples: Option<u64>,
    cadence: Option<u64>,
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
    let trunk = doc["solver"]
        .get("kind")
        .and_then(toml_edit::Item::as_str)
        .unwrap_or("trunk")
        == "trunk";
    if trunk && (max_sweeps.is_some() || samples.is_some() || cadence.is_some()) {
        bail!("NLH003: legacy solver overrides cannot be used with trunk");
    }
    if !trunk && max_iterations.is_some() {
        bail!("NLH003: --max-iterations requires solver.kind = \"trunk\"");
    }
    for (key, value) in [
        ("max_iterations", max_iterations),
        ("max_sweeps", max_sweeps),
        ("evaluation_samples", samples),
        ("check_every_sweeps", cadence),
    ] {
        if let Some(value) = value {
            doc["solver"]["stop"][key] = toml_edit::value(i64::try_from(value)?);
        }
    }
    if let Some(value) = target {
        doc["solver"]["stop"]["target"] = if trunk {
            toml_edit::value(value)
        } else {
            toml_edit::value(
                value
                    .parse::<f64>()
                    .map_err(|_| anyhow::anyhow!("NLH003: legacy stop target must be a number"))?,
            )
        };
    }
    let p = prepare(&doc.to_string(), Path::new("run.toml"))?;
    if p.lowered.trunk.is_some() {
        let resources = mw_preflop::trunk_run::preflight(&p.lowered)?;
        mw_preflop::trunk_run::check_memory_limit(&resources)?;
        if let Some(limit) = max_iterations {
            let (phase, iteration) = mw_preflop::trunk_run::checkpoint_iteration(checkpoint)?;
            if phase == mw_preflop::checkpoint::TrunkCheckpointPhase::FinalPass && limit < iteration
            {
                bail!("NLH003: --max-iterations is below the checkpoint iteration ({iteration})");
            }
        }
    } else {
        check_resources(&p)?;
        // Check legacy compatibility before creating/writing a fork directory.
        let session = mw_preflop::prepare::build_typed_session(
            p.lowered.clone(),
            p.effective.clone(),
            Some(checkpoint),
            crate::cache::root().as_deref(),
            &mut crate::multiway_solve::print_abstraction,
        )?;
        drop(session);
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
        if p.lowered.trunk.is_some() {
            let source = checkpoint
                .parent()
                .unwrap_or(Path::new("."))
                .join(runfiles::RUN_PASS1_PROFILE_FILE);
            if source.is_file() {
                std::fs::copy(source, directory.join(runfiles::RUN_PASS1_PROFILE_FILE))?;
            }
        }
    }
    execute(p, directory, Some(&active_checkpoint), target.is_some())
}

fn execute(p: Prepared, directory: &Path, checkpoint: Option<&Path>, reset: bool) -> Result<()> {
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
    let mut recorder = if checkpoint.is_some() {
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
    if p.lowered.trunk.is_some() {
        return execute_trunk(p, &paths, checkpoint, hash, recorder);
    }
    let config = p.lowered;
    let outcome = if let Some(checkpoint) = checkpoint {
        crate::multiway_solve::resume_observed(
            &p.effective,
            config,
            Some(&paths.result),
            Some(&paths.progress),
            checkpoint,
            hash,
            Some(&paths.solution),
            Some(&crate::CLI_CANCEL),
            reset,
            true,
            &mut |o| recorder.observe(&o),
        )
    } else {
        crate::multiway_solve::run_observed(
            &p.effective,
            config,
            Some(&paths.result),
            Some(&paths.progress),
            Some(&paths.checkpoint),
            hash,
            Some(&paths.solution),
            Some(&crate::CLI_CANCEL),
            true,
            &mut |o| recorder.observe(&o),
        )
    };
    let completion = crate::run_dir::completion_status(directory);
    recorder.finish(outcome, completion)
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
    use std::sync::atomic::Ordering;

    let cache = crate::cache::root();
    let request = mw_preflop::run::RunRequest {
        raw_config: &p.effective,
        config: p.lowered,
        output: Some(&paths.directory),
        metrics_path: Some(&paths.progress),
        checkpoint_path: Some(&paths.checkpoint),
        config_hash: hash,
        mwsol_path: Some(&paths.solution),
        cancel: Some(&crate::CLI_CANCEL),
        cache_root: cache.as_deref(),
        emit_progress: true,
    };
    let mut progress = match runfiles::open_jsonl_append(&paths.progress) {
        Ok(progress) => progress,
        Err(error) => return recorder.finish(Err(error.into()), None),
    };
    let mut observer = |observation: TrunkRunObservation| -> Result<()> {
        match observation {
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
        Ok(result) => {
            let persisted = serde_json::to_vec_pretty(&result)
                .map_err(anyhow::Error::from)
                .and_then(|json| crate::multiway_solve::write_atomic(&paths.result, &json));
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
                        " ev_p{}={} gain_p{}={}",
                        seat.seat, seat.value, seat.seat, seat.gain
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
            recorder.finish(Ok(()), Some(result.status))
        }
        Err(error) => recorder.finish(Err(error), None),
    }
}

#[cfg(test)]
mod tests {
    #[test]
    fn product_diagnostics_keep_cli_exit_mapping() {
        use mw_preflop::session::{MultiwayResourcePreflight, ResourceLimit};
        for limit in [ResourceLimit::Node, ResourceLimit::Memory] {
            let measurement = MultiwayResourcePreflight {
                complete: false,
                limit: Some(limit),
                recall: mw_preflop::RecallMode::Street,
                decision_nodes: 1,
                terminal_edges: None,
                icm: None,
                policy_columns: None,
                policy_slots: None,
                solver_state_bytes: None,
            };
            let error = mw_preflop::prepare::ensure_resources(&measurement).unwrap_err();
            assert_eq!(crate::error_exit_code(&error), 75);
        }
        for family in ["solvers.multiway-preflop/v1", "solvers.postflop/v1"] {
            let error = crate::nlh_v1::require_artifact_config(&format!("schema = '{family}'\n"))
                .unwrap_err();
            assert_eq!(crate::error_exit_code(&error), 3);
        }
    }
}
