//! CLI rendering of typed P1 artifact views.
use crate::artifact_args::{ExportFormat, ExportView};
use anyhow::{Context, Result};
use hu_postflop::views::{self, *};
use serde::Serialize;
use std::path::Path;
pub fn export(
    path: &Path,
    view: ExportView,
    format: ExportFormat,
    nodes: &[String],
    rest_of_street: bool,
    rivers: Option<RiverResolve>,
    output: Option<&Path>,
) -> Result<()> {
    if matches!(view, ExportView::Lock) {
        if nodes.len() != 1 || nodes[0] == "all" || rest_of_street {
            return Err(spot::SpotError::new(
                spot::Code::NLH003,
                "export",
                "export lock node must be exactly one action node",
            )
            .into());
        }
        if matches!(format, ExportFormat::Csv) {
            return Err(spot::SpotError::new(
                spot::Code::NLH003,
                "export",
                "export lock format must be TOML (omit --format csv)",
            )
            .into());
        }
        let rendered = lock_toml(path, &nodes[0], rivers)?;
        match output {
            Some(path) => {
                std::fs::write(path, rendered)
                    .with_context(|| format!("writing {}", path.display()))?;
                println!("wrote {}", path.display());
            }
            None => print!("{rendered}"),
        }
        return Ok(());
    }
    let view = match view {
        ExportView::Summary => views::ExportView::Summary,
        ExportView::Tree => views::ExportView::Tree,
        ExportView::Actions => views::ExportView::Actions,
        ExportView::Strategy => views::ExportView::Strategy,
        ExportView::Ev => views::ExportView::Ev,
        ExportView::Range => views::ExportView::Range,
        ExportView::Lock => unreachable!("handled above"),
        ExportView::Decision => {
            // Refused before loading: a river re-solve would be wasted.
            if let ExportFormat::Csv = format {
                return Err(spot::SpotError::new(
                    spot::Code::NLH003,
                    "export",
                    "export decision has no CSV form: --format must be json",
                )
                .into());
            }
            views::ExportView::Decision
        }
    };
    let data = views::export(path, view, nodes, rest_of_street, rivers)?;
    let rendered = match format {
        ExportFormat::Json => to_json(&data)?,
        ExportFormat::Csv => match &data {
            ExportData::Summary(data) => summary_csv(data),
            ExportData::Tree(data) => tree_csv(data),
            ExportData::Actions(data) => action_csv(data),
            ExportData::Strategy(data) => strategy_csv(data),
            ExportData::Ev(data) => value_csv(data),
            ExportData::Range(data) => range_csv(data),
            ExportData::Decision(_) => unreachable!("decision is refused as CSV above"),
        },
    };
    match output {
        Some(path) => {
            std::fs::write(path, rendered)
                .with_context(|| format!("writing {}", path.display()))?;
            println!("wrote {}", path.display());
        }
        None => print!("{rendered}"),
    }
    Ok(())
}
pub fn compare(left: &Path, right: &Path, cross_game: bool) -> Result<()> {
    print!("{}", to_json(&views::compare(left, right, cross_game)?)?);
    Ok(())
}
fn lock_toml(path: &Path, node: &str, rivers: Option<RiverResolve>) -> Result<String> {
    let (actions, rows) = views::export_lock(path, node, rivers)?;
    if actions.is_empty() || rows.is_empty() {
        return Err(spot::SpotError::new(
            spot::Code::NLH003,
            "export",
            "export lock node must be an action node with reachable combos",
        )
        .into());
    }
    let mut combos = toml::map::Map::new();
    for row in rows {
        let total: f64 = row.probabilities.iter().map(|&p| f64::from(p)).sum();
        if total <= 0.0 {
            anyhow::bail!(
                "export lock encountered an empty strategy for {}",
                row.combo
            );
        }
        let mut strategy = toml::map::Map::new();
        for (action, probability) in actions.iter().zip(row.probabilities) {
            strategy.insert(
                action.clone(),
                toml::Value::Float(f64::from(probability) / total),
            );
        }
        combos.insert(row.combo, toml::Value::Table(strategy));
    }
    let mut lock = toml::map::Map::new();
    lock.insert("node".into(), toml::Value::String(node.to_owned()));
    lock.insert("combos".into(), toml::Value::Table(combos));
    let mut profile = toml::map::Map::new();
    profile.insert(
        "lock".into(),
        toml::Value::Array(vec![toml::Value::Table(lock)]),
    );
    let mut document = toml::map::Map::new();
    document.insert("profile".into(), toml::Value::Table(profile));
    Ok(toml::to_string(&toml::Value::Table(document))?)
}

fn to_json<T: Serialize>(value: &T) -> Result<String> {
    Ok(serde_json::to_string_pretty(value)? + "\n")
}
/// Shared fixed-precision formatting for weights, frequencies and values.
pub(crate) fn csv_six<T: std::fmt::Display>(value: T) -> impl std::fmt::Display {
    std::fmt::from_fn(move |f| write!(f, "{value:.6}"))
}

fn summary_csv(summary: &Summary) -> String {
    let mut out = String::from(
        "board,pot,effective_stack,min_bet,iterations,ev_oop,ev_ip,expl_oop,expl_ip,\
         nash_conv,storage,wall_secs,streets_stored,nodes,stored_nodes,utility_unit\n",
    );
    out.push_str(&format!(
        "{},{},{},{},{},{:.6},{:.6},{:.3e},{:.3e},{:.3e},{},{:.3},{},{},{},{}\n",
        summary.board,
        summary.pot,
        summary.effective_stack,
        summary.min_bet,
        summary.iterations,
        summary.ev_oop,
        summary.ev_ip,
        summary.expl_oop,
        summary.expl_ip,
        summary.nash_conv,
        summary.storage,
        summary.wall_secs,
        summary.streets_stored,
        summary.nodes,
        summary.stored_nodes,
        summary.utility_unit,
    ));
    out
}

fn tree_csv(rows: &[TreeRow]) -> String {
    let mut out =
        String::from("history,kind,street,actor,pot,stored,actions,children,child_kinds\n");
    for row in rows {
        out.push_str(&format!(
            "{},{},{},{},{},{},{},{},{}\n",
            row.history,
            row.kind,
            row.street,
            row.actor.as_deref().unwrap_or_default(),
            row.pot
                .as_ref()
                .map(ToString::to_string)
                .unwrap_or_default(),
            row.stored,
            row.actions.join("|"),
            row.children.join("|"),
            row.child_kinds.join("|"),
        ));
    }
    out
}

fn action_csv(rows: &[ActionRow]) -> String {
    let mut out = String::from("history,street,actor,action,frequency\n");
    for row in rows {
        out.push_str(&format!(
            "{},{},{},{},{}\n",
            row.history,
            row.street,
            row.actor,
            row.action,
            csv_six(row.frequency)
        ));
    }
    out
}

fn strategy_csv(rows: &[StrategyRow]) -> String {
    let mut out = String::from("history,actor,combo,weight,probabilities\n");
    for row in rows {
        let probs: Vec<_> = row
            .probabilities
            .iter()
            .map(|p| csv_six(p).to_string())
            .collect();
        out.push_str(&format!(
            "{},{},{},{},{}\n",
            row.history,
            row.actor,
            row.combo,
            csv_six(row.weight),
            probs.join("|"),
        ));
    }
    out
}

fn value_csv(rows: &[ValueRow]) -> String {
    let mut out = String::from("history,seat,combo,weight,ev\n");
    for row in rows {
        out.push_str(&format!(
            "{},{},{},{},{}\n",
            row.history,
            row.seat,
            row.combo,
            csv_six(row.weight),
            csv_six(row.ev)
        ));
    }
    out
}

fn range_csv(rows: &[RangeRow]) -> String {
    let mut out = String::from("seat,combo,weight\n");
    for row in rows {
        out.push_str(&format!(
            "{},{},{}\n",
            row.seat,
            row.combo,
            csv_six(row.weight)
        ));
    }
    out
}
