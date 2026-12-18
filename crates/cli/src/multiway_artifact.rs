//! CLI arguments and byte-stable rendering of product-owned artifact views.
use crate::artifact_args::{ExportFormat, ExportView};
use anyhow::{Context, Result};
use mw_preflop::views::InspectView;
use mw_preflop::views::{self, InputError};
use std::path::Path;

pub fn inspect(
    path: &Path,
    requested_history: Option<&str>,
    view: InspectView,
    actor_override: Option<&str>,
    seed: Option<u64>,
    eval_boards: Option<usize>,
) -> Result<()> {
    let evaluation_flags = [
        ("--eval-boards", eval_boards.is_some()),
        ("--seed", seed.is_some()),
    ];
    if view == InspectView::Summary {
        crate::reject_flags(
            &[("--node", requested_history.is_some())],
            "a node-specific view",
            "summary",
        )?;
    }
    if !matches!(view, InspectView::Node | InspectView::Strategy) {
        crate::reject_flags(
            &[("--actor", actor_override.is_some())],
            "the preflop node or strategy view",
            "this view",
        )?;
    }
    let run = path.is_dir();
    let evaluation_input = "--view ev at the root of a preflop run directory";
    if view != InspectView::Ev {
        crate::reject_flags(&evaluation_flags, evaluation_input, "this view")?;
    } else if !run {
        crate::reject_flags(&evaluation_flags, evaluation_input, "a standalone .mwsol")?;
    }
    let requested_history = requested_history.unwrap_or("root");
    let solution = if run {
        path.join(runfiles::RUN_SOLUTION_FILE)
    } else {
        path.to_owned()
    };
    let reader = mw_preflop::mwsol::MwSolReader::open(&solution)?;
    if run {
        crate::nlh_v1::read_artifact_run_config(path)?;
    }
    if view == InspectView::Ev && run {
        spot::require_artifact_config(&reader.metadata().config_toml)?;
        if views::parse_history(reader.metadata(), requested_history)? == [0; 16] {
            return evaluate_checkpoint(path, eval_boards, seed);
        }
        crate::reject_flags(&evaluation_flags, evaluation_input, "a non-root node")?;
    }
    let data = views::inspect_reader(
        reader,
        views::InspectRequest {
            history: requested_history,
            view,
            actor: actor_override,
        },
    )?;
    println!("{}", serde_json::to_string_pretty(&data)?);
    Ok(())
}

pub fn compare(left: &Path, right: &Path, cross_game: bool) -> Result<()> {
    let data = views::compare(left, right, cross_game)?;
    println!("{}", serde_json::to_string_pretty(&data)?);
    Ok(())
}

pub fn evaluate(path: &Path, seed: Option<u64>, eval_boards: Option<usize>) -> Result<()> {
    use crate::nlh_v1::ArtifactKind;
    let kind = ArtifactKind::of(path);
    let checkpoint = path.is_dir() || kind == Some(ArtifactKind::PreflopCheckpoint);
    if !checkpoint {
        crate::reject_flags(
            &[
                ("--eval-boards", eval_boards.is_some()),
                ("--seed", seed.is_some()),
            ],
            "a preflop run directory or .mwckpt",
            "a solution artifact",
        )?;
    }
    if checkpoint {
        if path.is_dir() {
            crate::nlh_v1::read_artifact_run_config(path)?;
        }
        return evaluate_checkpoint(path, eval_boards, seed);
    }
    if matches!(
        kind,
        Some(ArtifactKind::PostflopSolution | ArtifactKind::PostflopCheckpoint)
    ) {
        crate::nlh_v1::require_current_artifact(path)?;
        return Err(InputError(anyhow::anyhow!("evaluate requires a preflop artifact")).into());
    }
    let reader = mw_preflop::mwsol::MwSolReader::open(path)?;
    let metadata = reader.metadata();
    let evaluation = metadata.trunk.evaluation.as_ref().ok_or_else(|| {
        InputError(anyhow::anyhow!(
            "solution contains no stored preflop evaluation"
        ))
    })?;
    println!(
        "{}",
        serde_json::to_string_pretty(&serde_json::json!({
            "stored_evaluation": views::evaluation_json(evaluation, &views::seat_positions(metadata)?)?,
        }))?
    );
    Ok(())
}

fn evaluate_checkpoint(path: &Path, eval_boards: Option<usize>, seed: Option<u64>) -> Result<()> {
    if eval_boards.is_some_and(|n| n < 2 || n % 2 != 0 || n > u32::MAX as usize) {
        return Err(InputError(anyhow::anyhow!(
            "NLH003: evaluation boards must be even, at least two, and fit u32"
        ))
        .into());
    }
    let evaluation = mw_preflop::trunk_run::evaluate_artifact(
        path,
        crate::cache::root().as_deref(),
        eval_boards,
        seed,
    )?;
    let mut rendered = views::evaluation_json(&evaluation.evaluation, &evaluation.positions)?;
    rendered["unit"] = serde_json::json!(evaluation.unit);
    println!("{}", serde_json::to_string_pretty(&rendered)?);
    Ok(())
}

/// Render P2 class-level data using the same row-oriented surface as P1.
pub fn export(
    path: &Path,
    view: ExportView,
    format: ExportFormat,
    nodes: &[String],
    output: Option<&Path>,
) -> Result<()> {
    let with_strategy = !matches!(view, ExportView::Tree | ExportView::Summary);
    let selectors = if matches!(view, ExportView::Summary) {
        &[][..]
    } else {
        nodes
    };
    let data = views::export(path, selectors, with_strategy)?;
    let metadata = data.reader.metadata();
    let positions = data.prepared.document.spot.table.positions.as_slice();
    let selected = data
        .selected
        .iter()
        .map(|key| {
            metadata
                .state(*key)
                .ok_or_else(|| InputError(anyhow::anyhow!("node is absent from the public tree")))
        })
        .collect::<Result<Vec<_>, _>>()?;
    let mut rows = Vec::new();
    let columns: &[&str] = match view {
        ExportView::Tree => {
            for state in selected {
                let children: Vec<_> = (0..state.legal_actions.len())
                    .filter_map(|i| metadata.child(state.history, state.actor?, i as u32))
                    .collect();
                let kind = if state.actor.is_some() {
                    "action"
                } else {
                    "terminal"
                };
                rows.push(serde_json::json!({
                    "history": views::display_history(metadata, state.history),
                    "kind": kind, "street": views::street_name(state.street),
                    "actor": state.actor.map(|actor| &positions[actor as usize]),
                    "pot": state.pot_chips as f64 / metadata.bb_chips as f64,
                    "stored": data.reader.is_stored(state.history),
                    "actions": state.legal_actions.iter().map(|action| views::display_action(action, metadata.bb_chips)).collect::<Vec<_>>(),
                    "children": children.iter().map(|edge| views::display_history(metadata, edge.key)).collect::<Vec<_>>(),
                    "child_kinds": children.iter().map(|edge| if metadata.state(edge.key).is_some_and(|child| child.actor.is_some()) { "action" } else { "terminal" }).collect::<Vec<_>>(),
                }));
            }
            &[
                "history",
                "kind",
                "street",
                "actor",
                "pot",
                "stored",
                "actions",
                "children",
                "child_kinds",
            ]
        }
        ExportView::Actions | ExportView::Strategy => {
            let mut reach = views::ReachCursor::new(&data.prepared);
            for state in selected {
                let history = views::display_history(metadata, state.history);
                let actor = state.actor.ok_or_else(|| {
                    InputError(anyhow::anyhow!("node {history:?} is not an action node"))
                })?;
                let ranges = reach.at(metadata, &data.strategies, state.history)?;
                let blocks = views::class_rows(&data.strategies, state.history, actor);
                let weights = &ranges[actor as usize];
                if matches!(view, ExportView::Strategy) {
                    for (bucket, block) in blocks.iter().enumerate() {
                        if let Some(block) = block {
                            rows.push(serde_json::json!({
                                "history": history, "actor": positions[actor as usize],
                                "class": mw_preflop::browse::class_label(bucket),
                                "weight": views::combo_weight(bucket, weights[bucket]),
                                "probabilities": block.probabilities,
                            }));
                        }
                    }
                    continue;
                }
                let mut mass = 0.0;
                let mut complete = true;
                let mut totals = vec![0.0; state.legal_actions.len()];
                for (&weight, block) in weights.iter().zip(blocks) {
                    if weight == Some(0.0) {
                        continue;
                    }
                    let (Some(weight), Some(block)) = (weight, block) else {
                        complete = false;
                        break;
                    };
                    mass += weight;
                    for (total, probability) in totals.iter_mut().zip(&block.probabilities) {
                        *total += weight * f64::from(*probability);
                    }
                }
                for (action, total) in state.legal_actions.iter().zip(totals) {
                    rows.push(serde_json::json!({
                        "history": history, "street": views::street_name(state.street),
                        "actor": positions[actor as usize], "action": views::display_action(action, metadata.bb_chips),
                        "frequency": (complete && mass > 0.0).then(|| total / mass),
                    }));
                }
            }
            if matches!(view, ExportView::Actions) {
                &["history", "street", "actor", "action", "frequency"]
            } else {
                &["history", "actor", "class", "weight", "probabilities"]
            }
        }
        ExportView::Range | ExportView::Ev => {
            let mut reach = views::ReachCursor::new(&data.prepared);
            let ev = matches!(view, ExportView::Ev);
            for state in selected {
                let history = views::display_history(metadata, state.history);
                let ranges = reach.at(metadata, &data.strategies, state.history)?;
                for (seat, range) in ranges.iter().enumerate() {
                    let values = (ev && state.actor.map(usize::from) == Some(seat))
                        .then(|| views::class_rows(&data.strategies, state.history, seat as u8));
                    for (bucket, &weight) in range.iter().enumerate() {
                        let mut row = serde_json::json!({
                            "history": history, "seat": positions[seat], "class": mw_preflop::browse::class_label(bucket),
                            "weight": views::combo_weight(bucket, weight),
                        });
                        if ev {
                            let block = values.as_ref().and_then(|rows| rows[bucket]);
                            row["ev"] = serde_json::json!(block.and_then(|b| b.ev()));
                            row["action_ev"] = serde_json::json!(
                                block.map_or(&[][..], |b| b.action_ev.as_slice())
                            );
                        }
                        rows.push(row);
                    }
                }
            }
            if ev {
                &["history", "seat", "class", "weight", "ev", "action_ev"]
            } else {
                &["history", "seat", "class", "weight"]
            }
        }
        ExportView::Summary => {
            let trunk = &metadata.trunk;
            let seats: Vec<_> = trunk
                .evaluation
                .iter()
                .flat_map(|e| &e.seats)
                .map(|seat| {
                    serde_json::json!({
                        "seat": positions.get(seat.seat),
                        "profile_ev": seat.value,
                        "gain": seat.gain,
                    })
                })
                .collect();
            let root = metadata.state([0; 16]);
            let stored_nodes = data.reader.stored_nodes();
            let evaluation = trunk
                .evaluation
                .as_ref()
                .map(|evaluation| views::trunk_evaluation_json(evaluation, positions))
                .transpose()?;
            rows.push(serde_json::json!({
                "utility_unit": mw_preflop::prepare::utility_unit(&data.prepared),
                "schema_version": metadata.schema_version,
                "iterations": trunk.iterations,
                "wall_secs": trunk.wall_secs,
                "pot": root.map(|state| state.pot_chips as f64 / metadata.bb_chips as f64),
                "effective_stack": null,
                "nodes": metadata.public_states.len(),
                "stored_nodes": stored_nodes,
                "approximate_profile": true,
                "action_ev": trunk.action_ev,
                "visited_infosets": data.reader.strategy_count(), "seats": seats,
                "trunk": {
                    "pass1_iterations": trunk.pass1_iterations,
                    "evaluation": evaluation,
                    "evaluation_boards": trunk.evaluation_boards,
                    "evaluation_seed": trunk.evaluation_seed,
                },
            }));
            &[
                "pot",
                "effective_stack",
                "iterations",
                "wall_secs",
                "nodes",
                "stored_nodes",
                "schema_version",
                "approximate_profile",
                "visited_infosets",
                "utility_unit",
            ]
        }
        ExportView::Lock | ExportView::Decision => unreachable!(),
    };
    let rendered = match format {
        ExportFormat::Json => {
            if matches!(view, ExportView::Summary) {
                serde_json::to_string_pretty(&rows[0])? + "\n"
            } else {
                serde_json::to_string_pretty(&rows)? + "\n"
            }
        }
        ExportFormat::Csv => {
            let mut result = columns.join(",") + "\n";
            for row in &rows {
                let fields: Vec<_> = columns
                    .iter()
                    .map(|column| csv_column(&row[*column], column))
                    .collect();
                result.push_str(&fields.join(","));
                result.push('\n');
            }
            result
        }
    };
    if let Some(output) = output {
        std::fs::write(output, rendered)
            .with_context(|| format!("writing {}", output.display()))?;
        println!("wrote {}", output.display());
    } else {
        print!("{rendered}");
    }
    Ok(())
}

fn csv_column(value: &serde_json::Value, column: &str) -> String {
    if matches!(
        column,
        "weight" | "frequency" | "probabilities" | "ev" | "action_ev"
    ) {
        if let Some(values) = value.as_array() {
            return values
                .iter()
                .map(|v| csv_column(v, column))
                .collect::<Vec<_>>()
                .join("|");
        }
        if let Some(number) = value.as_f64() {
            return crate::postflop_artifact::csv_six(number);
        }
    }
    if column == "wall_secs"
        && let Some(number) = value.as_f64()
    {
        return format!("{number:.3}");
    }
    csv_value(value)
}

fn csv_value(value: &serde_json::Value) -> String {
    let text = match value {
        serde_json::Value::Null => String::new(),
        serde_json::Value::String(text) => text.clone(),
        serde_json::Value::Array(values) => {
            values.iter().map(csv_value).collect::<Vec<_>>().join("|")
        }
        _ => value.to_string(),
    };
    if text.contains([',', '"', '\n', '\r']) {
        format!("\"{}\"", text.replace('"', "\"\""))
    } else {
        text
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn retired_solution_in_a_run_directory_reports_its_version() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path();
        std::fs::write(
            path.join(runfiles::RUN_CONFIG_FILE),
            "schema = 'solvers.multiway-preflop/v1'",
        )
        .unwrap();
        std::fs::write(path.join(runfiles::RUN_SOLUTION_FILE), b"SLVRMWSL\x05\x00").unwrap();
        // The solution version must be reported before the run config error.
        for result in [
            crate::nlh_v1::require_current_artifact(path),
            inspect(path, None, InspectView::Summary, None, None, None),
        ] {
            let error = result.unwrap_err();
            assert_eq!(crate::error_exit_code(&error), 3);
            assert_eq!(
                error.root_cause().to_string(),
                ".mwsol version 5 is no longer supported; re-solve from the current configuration"
            );
        }
    }
}
