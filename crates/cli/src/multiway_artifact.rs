//! CLI arguments and byte-stable rendering of product-owned artifact views.
use crate::artifact_args::{ExportFormat, ExportView, InspectView};
use anyhow::{Context, Result};
use mw_preflop::views;
use std::path::Path;

pub fn inspect(
    path: &Path,
    requested_history: &str,
    view: InspectView,
    actor_override: Option<&str>,
    seed: Option<u64>,
    eval_boards: Option<usize>,
) -> Result<()> {
    let solution = if path.is_dir() {
        path.join(runfiles::RUN_SOLUTION_FILE)
    } else {
        path.to_owned()
    };
    if !matches!(view, InspectView::Ev)
        && let Some(flag) = eval_boards
            .map(|_| "--eval-boards")
            .or_else(|| seed.map(|_| "--seed"))
    {
        mw_preflop::mwsol::MwSolReader::open(&solution)?;
        return Err(crate::derive::InputError(anyhow::anyhow!(
            "NLH003: {flag} requires --view ev"
        ))
        .into());
    }
    let view = match view {
        InspectView::Node => views::InspectView::Node,
        InspectView::Summary => views::InspectView::Summary,
        InspectView::Strategy => views::InspectView::Strategy,
        InspectView::Range => views::InspectView::Range,
        InspectView::Ev => {
            if path.is_dir() || eval_boards.is_some() || seed.is_some() {
                let reader = mw_preflop::mwsol::MwSolReader::open(&solution)?;
                let root = views::parse_history(reader.metadata(), requested_history)? == [0; 16];
                if root {
                    return evaluate_trunk(path, reader.metadata(), eval_boards, seed);
                }
                if eval_boards.is_some() || seed.is_some() {
                    return Err(crate::derive::InputError(anyhow::anyhow!(
                        "NLH003: preflop EV evaluation is available only at the root"
                    ))
                    .into());
                }
            }
            views::InspectView::Ev
        }
    };
    let data = views::inspect(
        &solution,
        views::InspectRequest {
            history: requested_history,
            view,
            actor: actor_override,
        },
    )?;
    println!(
        "{}",
        serde_json::to_string_pretty(&serde_json::to_value(data)?)?
    );
    Ok(())
}

pub fn compare(left: &Path, right: &Path, cross_game: bool) -> Result<()> {
    let data = views::compare(left, right, cross_game)?;
    println!("{}", serde_json::to_string_pretty(&data)?);
    Ok(())
}

pub fn evaluate(path: &Path, seed: Option<u64>, eval_boards: Option<usize>) -> Result<()> {
    if path.is_dir()
        || path
            .extension()
            .is_some_and(|extension| extension == "mwckpt")
    {
        return evaluate_checkpoint(path, eval_boards, seed);
    }
    let reader = mw_preflop::mwsol::MwSolReader::open(path)?;
    evaluate_trunk(path, reader.metadata(), eval_boards, seed)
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
    let evaluation = metadata.trunk.evaluation.as_ref().ok_or_else(|| {
        crate::derive::InputError(anyhow::anyhow!(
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
        return Err(crate::derive::InputError(anyhow::anyhow!(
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
    let checkpoint = if path.is_dir() {
        path.join("checkpoint.mwckpt")
    } else {
        path.to_owned()
    };
    let (metadata, _) = mw_preflop::checkpoint::TrunkCheckpoint::open(&checkpoint)?;
    let prepared = mw_preflop::prepare::prepare(&metadata.config_toml, &checkpoint)?;
    let mut rendered = views::evaluation_json(
        &evaluation,
        &prepared
            .document
            .spot
            .table
            .positions
            .iter()
            .cloned()
            .collect::<Vec<_>>(),
    )?;
    rendered["unit"] = serde_json::json!(mw_preflop::prepare::utility_unit(&prepared));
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
    if matches!(view, ExportView::Lock | ExportView::Decision) {
        return Err(crate::derive::InputError(anyhow::anyhow!(
            "this view requires a postflop .sol artifact"
        ))
        .into());
    }
    let data = views::export(path)?;
    let metadata = &data.metadata;
    let positions = views::seat_positions(metadata)?;
    let stored_histories: std::collections::BTreeSet<_> = data
        .strategies
        .iter()
        .map(|block| block.key.history)
        .collect();
    // Action nodes in tree order (parent first, children by action index), as in the postflop views.
    let action_nodes = || {
        let states: std::collections::HashMap<_, _> = metadata
            .public_states
            .iter()
            .map(|state| (state.history, state))
            .collect();
        let mut children: std::collections::HashMap<_, Vec<_>> = std::collections::HashMap::new();
        for edge in &metadata.histories {
            children.entry(edge.parent).or_default().push(edge);
        }
        let mut ordered = Vec::new();
        let mut pending = vec![[0; 16]];
        while let Some(key) = pending.pop() {
            if let Some(state) = states.get(&key).filter(|state| state.actor.is_some()) {
                ordered.push(*state);
            }
            if let Some(edges) = children.get_mut(&key) {
                edges.sort_by_key(|edge| std::cmp::Reverse(edge.action_index));
                pending.extend(edges.iter().map(|edge| edge.key));
            }
        }
        ordered
    };
    let mut selected = Vec::new();
    if !matches!(view, ExportView::Summary) {
        for node in nodes {
            if node == "all" {
                selected.extend(action_nodes());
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
                            rows.push(serde_json::json!({ "history": views::display_history(metadata, state.history), "seat": positions[seat_index], "combo": cell["hand"], "weight": class_weight(cell) }));
                        }
                    }
                }
            }
            &["history", "seat", "combo", "weight"]
        }
        ExportView::Ev => {
            for state in selected {
                let mut values = [None; 169];
                for block in data.strategies.iter().filter(|block| {
                    block.key.history == state.history
                        && Some(block.key.actor) == state.actor
                        && block.key.street == 0
                        && !block.action_ev.is_empty()
                }) {
                    values[block.key.bucket_path[0] as usize] = Some(block);
                }
                let history = views::display_history(metadata, state.history);
                for (seat, range) in views::range_matrix(metadata, &data.strategies, state.history)?
                    .into_iter()
                    .enumerate()
                {
                    for row in range["grid"].as_array().into_iter().flatten() {
                        for cell in row.as_array().into_iter().flatten() {
                            let block = if state.actor.map(usize::from) == Some(seat) {
                                values[cell["bucket"].as_u64().expect("range bucket") as usize]
                            } else {
                                None
                            };
                            rows.push(serde_json::json!({
                                "history": history,
                                "seat": positions[seat],
                                "combo": cell["hand"],
                                "weight": class_weight(cell),
                                "ev": block.and_then(|block| block.ev()),
                                "action_ev": block.map_or(&[][..], |block| block.action_ev.as_slice()),
                            }));
                        }
                    }
                }
            }
            &["history", "seat", "combo", "weight", "ev", "action_ev"]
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
            let root = metadata
                .public_states
                .iter()
                .find(|state| state.history == [0; 16]);
            let stored_nodes = metadata
                .public_states
                .iter()
                .filter(|state| state.actor.is_some() && stored_histories.contains(&state.history))
                .count();
            let evaluation = trunk
                .evaluation
                .as_ref()
                .map(|evaluation| views::trunk_evaluation_json(evaluation, &positions))
                .transpose()?;
            rows.push(serde_json::json!({
                "utility_unit": mw_preflop::prepare::utility_unit(&mw_preflop::prepare::prepare(&metadata.config_toml, Path::new("embedded.toml"))?),
                "schema_version": metadata.schema_version,
                "iterations": trunk.iterations,
                "wall_secs": trunk.wall_secs,
                "pot": root.map(|state| state.pot_chips as f64 / metadata.bb_chips as f64),
                "effective_stack": null,
                "nodes": metadata.public_states.len(),
                "stored_nodes": stored_nodes,
                "approximate_profile": true,
                "action_ev": trunk.action_ev,
                "visited_infosets": data.strategies.len(), "seats": seats,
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
        // `evaluate` reads only the checkpoint of a run directory; the artifact check
        // that runs before it reports the retired solution.
        for result in [
            crate::nlh_v1::require_current_artifact(path),
            inspect(path, "root", InspectView::Summary, None, None, None),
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
