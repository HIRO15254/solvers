//! CLI arguments and byte-stable rendering of product-owned artifact views.
use crate::artifact_args::{ExportFormat, ExportView, InspectView};
use anyhow::{Context, Result};
use mw_preflop::views;
use std::path::Path;
impl From<InspectView> for views::InspectView {
    fn from(value: InspectView) -> Self {
        match value {
            InspectView::Node => Self::Node,
            InspectView::Summary => Self::Summary,
            InspectView::Strategy => Self::Strategy,
            InspectView::Range => Self::Range,
            InspectView::Ev => Self::Ev,
        }
    }
}

#[allow(clippy::too_many_arguments)]
pub fn inspect(
    path: &Path,
    requested_history: &str,
    view: InspectView,
    actor_override: Option<&str>,
    samples: Option<u64>,
    seed: Option<u64>,
    br_traversals: Option<u64>,
    eval_boards: Option<usize>,
) -> Result<()> {
    let solution = if path.is_dir() {
        path.join("solution.mwsol")
    } else {
        path.to_owned()
    };
    let reader = mw_preflop::mwsol::MwSolReader::open(&solution)?;
    let trunk = reader.metadata().trunk.is_some();
    if trunk && (samples.is_some() || br_traversals.is_some()) {
        anyhow::bail!("NLH003: --samples and --br-traversals are not supported for trunk");
    }
    if !matches!(view, InspectView::Ev) && (samples.is_some() || br_traversals.is_some()) {
        anyhow::bail!("NLH003: --samples and --br-traversals require --view ev");
    }
    if eval_boards.is_some() && (!trunk || !matches!(view, InspectView::Ev)) {
        anyhow::bail!("NLH003: --eval-boards requires trunk --view ev");
    }
    if trunk && matches!(view, InspectView::Ev) {
        if views::parse_history(reader.metadata(), requested_history)? != [0; 16] {
            anyhow::bail!("trunk EV evaluation is available only at the root");
        }
        return evaluate_trunk(path, reader.metadata(), eval_boards, seed);
    }
    let data = views::inspect(
        &solution,
        views::InspectRequest {
            history: requested_history,
            view: view.into(),
            actor: actor_override,
            samples: samples.unwrap_or(4096),
            seed: seed.unwrap_or(1),
            br_traversals: br_traversals.unwrap_or(20_000),
        },
        crate::cache::root().as_deref(),
        &mut crate::multiway_solve::print_abstraction,
    )
    .map_err(|error| {
        if error
            .chain()
            .any(|cause| cause.to_string().contains("NLH003:"))
        {
            anyhow::Error::new(crate::derive::InputError(error))
        } else {
            error
        }
    })?;
    println!(
        "{}",
        serde_json::to_string_pretty(&serde_json::to_value(data)?)?
    );
    Ok(())
}

pub fn compare(left: &Path, right: &Path, cross_game: bool) -> Result<()> {
    let data = views::compare(
        left,
        right,
        cross_game,
        crate::cache::root().as_deref(),
        &mut crate::multiway_solve::print_abstraction,
    )?;
    println!("{}", serde_json::to_string_pretty(&data)?);
    Ok(())
}

pub fn evaluate(
    path: &Path,
    samples: Option<u64>,
    seed: Option<u64>,
    br_traversals: Option<u64>,
    eval_boards: Option<usize>,
) -> Result<()> {
    if path
        .extension()
        .is_some_and(|extension| extension == "mwckpt")
    {
        if samples.is_some() || br_traversals.is_some() {
            anyhow::bail!("NLH003: --samples and --br-traversals are not supported for trunk");
        }
        return evaluate_checkpoint(path, eval_boards, seed);
    }
    let solution = if path.is_dir() {
        path.join("solution.mwsol")
    } else {
        path.to_owned()
    };
    if path.is_dir() && !solution.exists() {
        if samples.is_some() || br_traversals.is_some() {
            anyhow::bail!("NLH003: --samples and --br-traversals are not supported for trunk");
        }
        return evaluate_checkpoint(path, eval_boards, seed);
    }
    let reader = mw_preflop::mwsol::MwSolReader::open(&solution)?;
    if reader.metadata().trunk.is_some() {
        if samples.is_some() || br_traversals.is_some() {
            anyhow::bail!("NLH003: --samples and --br-traversals are not supported for trunk");
        }
        return evaluate_trunk(path, reader.metadata(), eval_boards, seed);
    }
    if eval_boards.is_some() {
        anyhow::bail!("NLH003: --eval-boards requires trunk");
    }
    let data = views::evaluate(
        &solution,
        samples.unwrap_or(4096),
        seed.unwrap_or(1),
        br_traversals.unwrap_or(20_000),
        crate::cache::root().as_deref(),
        &mut crate::multiway_solve::print_abstraction,
    )?;
    println!(
        "{}",
        serde_json::to_string_pretty(&serde_json::to_value(data)?)?
    );
    Ok(())
}

fn evaluate_trunk(
    path: &Path,
    metadata: &mw_preflop::mwsol::MultiwaySolutionMetadata,
    eval_boards: Option<usize>,
    seed: Option<u64>,
) -> Result<()> {
    if path.is_dir() {
        return evaluate_checkpoint(path, eval_boards, seed);
    }
    if eval_boards.is_some() || seed.is_some() {
        anyhow::bail!(
            "re-evaluation requires the run directory or sibling {}",
            path.with_file_name("checkpoint.mwckpt").display()
        );
    }
    let evaluation = metadata
        .trunk
        .as_ref()
        .and_then(|trunk| trunk.evaluation.as_ref())
        .context("solution contains no stored trunk evaluation")?;
    println!(
        "{}",
        serde_json::to_string_pretty(&serde_json::json!({
            "stored_evaluation": evaluation,
        }))?
    );
    Ok(())
}

fn evaluate_checkpoint(path: &Path, eval_boards: Option<usize>, seed: Option<u64>) -> Result<()> {
    let evaluation = mw_preflop::trunk_run::evaluate_artifact(
        path,
        crate::cache::root().as_deref(),
        eval_boards,
        seed,
    )?;
    println!("{}", serde_json::to_string_pretty(&evaluation)?);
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
    let requested = match view {
        ExportView::Strategy => views::ExportView::Strategy,
        ExportView::Actions => views::ExportView::Actions,
        ExportView::Range => views::ExportView::Range,
        ExportView::Ev => views::ExportView::Ev,
        ExportView::Tree => views::ExportView::Tree,
        ExportView::Summary => views::ExportView::Summary,
        ExportView::Lock | ExportView::Decision => {
            anyhow::bail!("this view requires a postflop .sol artifact")
        }
    };
    let data = views::export(path, requested)?;
    let metadata = &data.metadata;
    let positions = views::seat_positions(metadata)?;
    let stored_histories: std::collections::BTreeSet<_> = data
        .strategies
        .iter()
        .map(|block| block.key.history)
        .collect();
    let mut selected = Vec::new();
    if !matches!(view, ExportView::Summary) {
        for node in nodes {
            if node == "all" {
                selected.extend(
                    metadata
                        .public_states
                        .iter()
                        .filter(|state| matches!(view, ExportView::Tree) || state.actor.is_some()),
                );
                continue;
            }
            let key = views::parse_history(metadata, node).map_err(crate::derive::InputError)?;
            let state = metadata
                .public_states
                .iter()
                .find(|state| state.history == key)
                .ok_or_else(|| {
                    crate::derive::InputError(anyhow::anyhow!(
                        "node {node:?} is absent from the public tree"
                    ))
                })?;
            if matches!(view, ExportView::Actions | ExportView::Strategy) && state.actor.is_none() {
                return Err(crate::derive::InputError(anyhow::anyhow!(
                    "node {node:?} is not an action node"
                ))
                .into());
            }
            selected.push(state);
        }
    }
    let mut rows = Vec::new();
    let columns: &[&str] = match view {
        ExportView::Tree => {
            for state in selected {
                let mut children: Vec<_> = metadata
                    .histories
                    .iter()
                    .filter(|edge| edge.parent == state.history)
                    .collect();
                // `actions`, `children` and `child_kinds` are parallel lists, as in the postflop tree view.
                children.sort_by_key(|edge| edge.action_index);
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
                    "stored": stored_histories.contains(&state.history),
                    "actions": state.legal_actions.iter().map(|action| views::display_action(action, metadata.bb_chips)).collect::<Vec<_>>(),
                    "children": children.iter().map(|edge| views::display_history(metadata, edge.key)).collect::<Vec<_>>(),
                    "child_kinds": children.iter().map(|edge| if metadata.public_states.iter().find(|child| child.history == edge.key).is_some_and(|child| child.actor.is_some()) { "action" } else { "terminal" }).collect::<Vec<_>>(),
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
            for state in selected {
                let actor = state.actor.expect("selected action node");
                let ranges = views::range_matrix(metadata, &data.strategies, state.history)?;
                let cells = ranges[actor as usize]["grid"]
                    .as_array()
                    .into_iter()
                    .flatten()
                    .flat_map(|row| row.as_array().into_iter().flatten());
                let mut mass = 0.0;
                let mut complete = true;
                let mut totals = vec![0.0; state.legal_actions.len()];
                for cell in cells {
                    let Some(weight) = cell["reach_weight"].as_f64() else {
                        complete = false;
                        continue;
                    };
                    let Some(bucket) = cell["bucket"].as_u64() else {
                        complete = false;
                        continue;
                    };
                    let Some(block) = data.strategies.iter().find(|block| {
                        block.key.history == state.history
                            && block.key.actor == actor
                            && block.key.street == 0
                            && block.key.bucket_path[0] == bucket as u32
                    }) else {
                        if weight > 0.0 {
                            complete = false;
                        }
                        continue;
                    };
                    mass += weight;
                    for (total, probability) in totals.iter_mut().zip(&block.probabilities) {
                        *total += weight * f64::from(*probability);
                    }
                    if matches!(view, ExportView::Strategy) {
                        rows.push(serde_json::json!({
                            "history": views::display_history(metadata, state.history),
                            "actor": positions[actor as usize], "combo": cell["hand"],
                            "weight": class_weight(cell), "probabilities": block.probabilities,
                        }));
                    }
                }
                if matches!(view, ExportView::Actions) {
                    for (action, total) in state.legal_actions.iter().zip(totals) {
                        rows.push(serde_json::json!({
                            "history": views::display_history(metadata, state.history),
                            "street": views::street_name(state.street), "actor": positions[actor as usize],
                            "action": views::display_action(action, metadata.bb_chips),
                            "frequency": if complete && mass > 0.0 { Some(total / mass) } else { None },
                        }));
                    }
                }
            }
            if matches!(view, ExportView::Actions) {
                &["history", "street", "actor", "action", "frequency"]
            } else {
                &["history", "actor", "combo", "weight", "probabilities"]
            }
        }
        ExportView::Range => {
            for state in selected {
                for seat in views::range_matrix(metadata, &data.strategies, state.history)? {
                    for row in seat["grid"].as_array().into_iter().flatten() {
                        for cell in row.as_array().into_iter().flatten() {
                            let seat_index = seat["seat"].as_u64().expect("range seat") as usize;
                            rows.push(serde_json::json!({ "seat": positions[seat_index], "combo": cell["hand"], "weight": class_weight(cell) }));
                        }
                    }
                }
            }
            &["seat", "combo", "weight"]
        }
        ExportView::Ev => {
            for state in selected {
                for seat in views::range_matrix(metadata, &data.strategies, state.history)? {
                    for row in seat["grid"].as_array().into_iter().flatten() {
                        for cell in row.as_array().into_iter().flatten() {
                            rows.push(serde_json::json!({
                                "history": views::display_history(metadata, state.history),
                                "seat": positions[seat["seat"].as_u64().expect("range seat") as usize],
                                "combo": cell["hand"],
                                "weight": class_weight(cell),
                                "ev": null,
                            }));
                        }
                    }
                }
            }
            &["history", "seat", "combo", "weight", "ev"]
        }
        ExportView::Summary => {
            let seats = if let Some(evaluation) =
                metadata.trunk.as_ref().and_then(|t| t.evaluation.as_ref())
            {
                serde_json::json!(
                    evaluation
                        .seats
                        .iter()
                        .map(|seat| serde_json::json!({
                            "seat": positions.get(seat.seat),
                            "profile_ev": seat.value,
                            "gain": seat.gain,
                        }))
                        .collect::<Vec<_>>()
                )
            } else {
                let mut seats = serde_json::to_value(&metadata.seats)?;
                for seat in seats.as_array_mut().expect("seat array") {
                    let index = seat["seat"].as_u64().expect("seat index") as usize;
                    seat["seat"] = serde_json::json!(positions[index]);
                }
                seats
            };
            let root = metadata
                .public_states
                .iter()
                .find(|state| state.history == [0; 16]);
            let stored_nodes = metadata
                .public_states
                .iter()
                .filter(|state| state.actor.is_some() && stored_histories.contains(&state.history))
                .count();
            let mut summary = serde_json::json!({
                "schema_version": metadata.schema_version,
                "iterations": metadata.trunk.as_ref().map_or(metadata.sweeps, |trunk| trunk.iterations),
                "wall_secs": metadata.trunk.as_ref().map(|trunk| trunk.wall_secs),
                "pot": root.map(|state| state.pot_chips as f64 / metadata.bb_chips as f64),
                "effective_stack": null,
                "nodes": metadata.public_states.len(),
                "stored_nodes": stored_nodes,
                "approximate_profile": metadata.approximate_profile,
                "visited_infosets": data.strategies.len(), "seats": seats,
            });
            if let Some(trunk) = &metadata.trunk {
                let evaluation = trunk
                    .evaluation
                    .as_ref()
                    .map(|evaluation| views::trunk_evaluation_json(evaluation, &positions))
                    .transpose()?;
                summary["trunk"] = serde_json::json!({
                    "pass1_iterations": trunk.pass1_iterations,
                    "evaluation": evaluation,
                    "evaluation_boards": trunk.evaluation_boards,
                    "evaluation_seed": trunk.evaluation_seed,
                });
            }
            rows.push(summary);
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

fn class_weight(cell: &serde_json::Value) -> Option<f64> {
    let hand = cell["hand"].as_str()?;
    let combos = if hand.ends_with('s') {
        4.0
    } else if hand.ends_with('o') {
        12.0
    } else {
        6.0
    };
    cell["reach_weight"].as_f64().map(|weight| weight / combos)
}

fn csv_column(value: &serde_json::Value, column: &str) -> String {
    if matches!(column, "weight" | "frequency" | "probabilities" | "ev") {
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
