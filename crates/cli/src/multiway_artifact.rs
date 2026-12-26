//! CLI arguments and byte-stable rendering of product-owned artifact views.
use crate::artifact_args::{ExportFormat, ExportView};
use crate::postflop_artifact::csv_six;
use anyhow::{Context, Result};
use mw_preflop::views::InspectView;
use mw_preflop::views::{self, InputError};
use serde::{Serialize, Serializer, ser::SerializeSeq};
use serde_json::{Number, Value};
use std::borrow::Cow;
use std::io::{BufWriter, Write};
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

#[derive(Default, Serialize)]
struct DecisionRows<'a> {
    tree: Vec<TreeRow<'a>>,
    actions: Vec<ActionRow<'a>>,
    strategy: Vec<StrategyRow<'a>>,
    ev: Vec<EvRow<'a>>,
    range: Vec<RangeRow<'a>>,
}

// Field order matches the original JSON objects (alphabetical).
#[derive(Serialize)]
struct TreeRow<'a> {
    actions: Vec<String>,
    actor: Option<&'a str>,
    child_kinds: Vec<&'static str>,
    children: Vec<String>,
    history: &'a str,
    kind: &'static str,
    pot: Option<f64>,
    stored: bool,
    street: &'static str,
}

#[derive(Serialize)]
struct ActionRow<'a> {
    action: String,
    actor: &'a str,
    frequency: Option<f64>,
    history: &'a str,
    street: &'static str,
}

#[derive(Serialize)]
struct StrategyRow<'a> {
    actor: &'a str,
    class: &'a str,
    history: &'a str,
    #[serde(serialize_with = "widen_f32")]
    probabilities: &'a [f32],
    status: &'static str,
    weight: Option<f64>,
}

#[derive(Clone, Copy, Serialize)]
struct RangeRow<'a> {
    class: &'a str,
    history: &'a str,
    seat: &'a str,
    weight: Option<f64>,
}

#[derive(Serialize)]
struct EvRow<'a> {
    #[serde(serialize_with = "widen_f32")]
    action_ev: &'a [f32],
    class: &'a str,
    ev: Option<f64>,
    history: &'a str,
    seat: &'a str,
    status: Option<&'static str>,
    weight: Option<f64>,
}

#[derive(Serialize)]
struct SummaryRow<'a> {
    action_ev: bool,
    approximate_profile: bool,
    effective_stack: Option<f64>,
    iterations: u64,
    nodes: usize,
    pot: Option<f64>,
    schema_version: u16,
    seats: Vec<SummarySeat<'a>>,
    stored_nodes: usize,
    trunk: SummaryTrunk,
    utility_unit: &'static str,
    visited_infosets: usize,
    wall_secs: f64,
}

#[derive(Serialize)]
struct SummarySeat<'a> {
    gain: f64,
    profile_ev: f64,
    seat: Option<&'a str>,
}

#[derive(Serialize)]
struct SummaryTrunk {
    evaluation: Option<Value>,
    evaluation_boards: usize,
    evaluation_seed: u64,
    pass1_iterations: u64,
}

// The old JSON value builder promoted saved f32 values to f64 before printing.
fn widen_f32<S: serde::Serializer>(values: &[f32], serializer: S) -> Result<S::Ok, S::Error> {
    serializer.collect_seq(values.iter().copied().map(f64::from))
}

/// Render P2 class-level data using the same row-oriented surface as P1.
pub fn export(
    path: &Path,
    view: ExportView,
    format: ExportFormat,
    nodes: &[String],
    output: Option<&Path>,
) -> Result<()> {
    if matches!(view, ExportView::Decision) && matches!(format, ExportFormat::Csv) {
        return Err(spot::SpotError::new(
            spot::Code::NLH003,
            "export",
            "export decision has no CSV form: --format must be json",
        )
        .into());
    }
    let summary = matches!(view, ExportView::Summary);
    let with_strategy = !matches!(view, ExportView::Tree | ExportView::Summary);
    let selectors = if summary { &[][..] } else { nodes };
    let data = views::export(path, selectors, with_strategy)?;
    if summary {
        let row = summary_row(&data)?;
        return write_output(output, |out| match format {
            ExportFormat::Json => write_json(out, &row),
            ExportFormat::Csv => write_csv(out, &[row]),
        });
    }

    let histories: Vec<_> = data
        .selected
        .iter()
        .map(|&key| views::display_history(data.reader.metadata(), key))
        .collect();
    let classes = if matches!(view, ExportView::Tree | ExportView::Actions) {
        Vec::new()
    } else {
        (0..13 * 13).map(mw_preflop::browse::class_label).collect()
    };
    if matches!(view, ExportView::Ev) {
        return write_output(output, |out| {
            write_ev(out, format, &data, &histories, &classes)
        });
    }
    let rows = node_rows(&data, &histories, &classes, view)?;
    write_output(output, |out| match view {
        ExportView::Decision => write_json(out, &rows),
        ExportView::Tree => write_rows(out, format, &rows.tree),
        ExportView::Actions => write_rows(out, format, &rows.actions),
        ExportView::Strategy => write_rows(out, format, &rows.strategy),
        ExportView::Range => write_rows(out, format, &rows.range),
        ExportView::Ev | ExportView::Summary | ExportView::Lock => unreachable!(),
    })
}

fn node_rows<'a>(
    data: &'a views::ExportData,
    histories: &'a [String],
    classes: &'a [String],
    view: ExportView,
) -> Result<DecisionRows<'a>> {
    let metadata = data.reader.metadata();
    let positions = data.prepared.document.spot.table.positions.as_slice();
    let decision = matches!(view, ExportView::Decision);
    let tree = decision || matches!(view, ExportView::Tree);
    let actions = decision || matches!(view, ExportView::Actions);
    let strategy = decision || matches!(view, ExportView::Strategy);
    let range = decision || matches!(view, ExportView::Range);
    let support = strategy.then(|| views::starting_class_support(&data.prepared));
    let mut reach =
        (!matches!(view, ExportView::Tree)).then(|| views::ReachCursor::new(&data.prepared));
    let mut rows = DecisionRows::default();
    for (&key, history) in data.selected.iter().zip(histories) {
        let state = metadata
            .state(key)
            .ok_or_else(|| InputError(anyhow::anyhow!("node is absent from the public tree")))?;
        let actor = state.actor.map(usize::from);
        if tree {
            let children: Vec<_> = (0..state.legal_actions.len())
                .filter_map(|i| metadata.child(key, state.actor?, i as u32))
                .collect();
            rows.tree.push(TreeRow {
                history,
                kind: if actor.is_some() {
                    "action"
                } else {
                    "terminal"
                },
                street: views::street_name(state.street),
                actor: actor.map(|actor| positions[actor].as_str()),
                pot: Some(state.pot_chips as f64 / metadata.bb_chips as f64),
                stored: data.reader.is_stored(key),
                actions: state
                    .legal_actions
                    .iter()
                    .map(|action| views::display_action(action, metadata.bb_chips))
                    .collect(),
                children: children
                    .iter()
                    .map(|edge| views::display_history(metadata, edge.key))
                    .collect(),
                child_kinds: children
                    .iter()
                    .map(|edge| {
                        if metadata
                            .state(edge.key)
                            .is_some_and(|child| child.actor.is_some())
                        {
                            "action"
                        } else {
                            "terminal"
                        }
                    })
                    .collect(),
            });
        }
        let Some(reach) = &mut reach else { continue };
        if !decision && (actions || strategy) && actor.is_none() {
            return Err(
                InputError(anyhow::anyhow!("node {history:?} is not an action node")).into(),
            );
        }
        let ranges = reach.at(metadata, &data.strategies, key)?;
        let ev = decision && actor.is_some() && metadata.trunk.action_ev;
        let blocks = state
            .actor
            .filter(|_| actions || strategy || ev)
            .map(|actor| views::class_rows(&data.strategies, key, actor));
        if let Some((actor, blocks)) = actor.zip(blocks.as_ref()) {
            let weights = &ranges[actor];
            if strategy {
                for (bucket, block) in blocks.iter().enumerate() {
                    if let Some(block) = block {
                        rows.strategy.push(StrategyRow {
                            history,
                            actor: &positions[actor],
                            class: &classes[bucket],
                            weight: views::combo_weight(bucket, weights[bucket]),
                            probabilities: &block.probabilities,
                            status: views::class_status(
                                support.as_ref().unwrap()[actor][bucket],
                                true,
                            ),
                        });
                    }
                }
            }
            if actions {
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
                    rows.actions.push(ActionRow {
                        history,
                        street: views::street_name(state.street),
                        actor: &positions[actor],
                        action: views::display_action(action, metadata.bb_chips),
                        frequency: (complete && mass > 0.0).then_some(total / mass),
                    });
                }
            }
        }
        if range {
            for (seat, weights) in ranges.iter().enumerate() {
                for (bucket, &weight) in weights.iter().enumerate() {
                    rows.range.push(RangeRow {
                        history,
                        seat: &positions[seat],
                        class: &classes[bucket],
                        weight: views::combo_weight(bucket, weight),
                    });
                }
            }
        }
        if ev {
            rows.ev.extend(ev_rows(
                history,
                classes,
                positions,
                ranges,
                support.as_deref().unwrap(),
                actor.zip(blocks.as_ref()),
            ));
        }
    }
    Ok(rows)
}

type ClassRows<'a> = [Option<&'a mw_preflop::mwsol::MultiwayStrategyBlock>; 169];

fn ev_rows<'a, 'r>(
    history: &'a str,
    classes: &'a [String],
    positions: &'a [String],
    ranges: &'r [Vec<Option<f64>>],
    support: &'r [[bool; 169]],
    acting: Option<(usize, &'r ClassRows<'a>)>,
) -> impl Iterator<Item = EvRow<'a>> + use<'a, 'r> {
    ranges.iter().enumerate().flat_map(move |(seat, weights)| {
        let acting = acting
            .filter(|(actor, _)| seat == *actor)
            .map(|(_, rows)| rows);
        weights.iter().enumerate().map(move |(bucket, &weight)| {
            let block = acting.and_then(|rows| rows[bucket]);
            EvRow {
                action_ev: block.map_or(&[], |b| b.action_ev.as_slice()),
                ev: block.and_then(|b| b.ev()),
                class: &classes[bucket],
                history,
                seat: &positions[seat],
                status: acting.map(|_| views::class_status(support[seat][bucket], block.is_some())),
                weight: views::combo_weight(bucket, weight),
            }
        })
    })
}

fn write_ev(
    out: &mut dyn Write,
    format: ExportFormat,
    data: &views::ExportData,
    histories: &[String],
    classes: &[String],
) -> Result<()> {
    let metadata = data.reader.metadata();
    let positions = data.prepared.document.spot.table.positions.as_slice();
    let support = views::starting_class_support(&data.prepared);
    let write = |emit: &mut dyn FnMut(EvRow<'_>) -> Result<()>| {
        let mut reach = views::ReachCursor::new(&data.prepared);
        for (&key, history) in data.selected.iter().zip(histories) {
            let state = metadata
                .state(key)
                .context("node is absent from the public tree")?;
            let acting = state.actor.map(|actor| {
                (
                    usize::from(actor),
                    views::class_rows(&data.strategies, key, actor),
                )
            });
            let ranges = reach.at(metadata, &data.strategies, key)?;
            let acting = acting.as_ref().map(|(seat, rows)| (*seat, rows));
            for row in ev_rows(history, classes, positions, ranges, &support, acting) {
                emit(row)?;
            }
        }
        Ok(())
    };
    match format {
        ExportFormat::Csv => {
            writeln!(out, "{}", EvRow::HEADER)?;
            write(&mut |row| Ok(row.write_csv(out)?))
        }
        ExportFormat::Json => {
            let mut serializer = serde_json::Serializer::pretty(&mut *out);
            let mut sequence = serializer.serialize_seq(None)?;
            write(&mut |row| Ok(sequence.serialize_element(&row)?))?;
            sequence.end()?;
            Ok(writeln!(out)?)
        }
    }
}

fn summary_row(data: &views::ExportData) -> Result<SummaryRow<'_>> {
    let metadata = data.reader.metadata();
    let positions = data.prepared.document.spot.table.positions.as_slice();
    let trunk = &metadata.trunk;
    let seats: Vec<_> = trunk
        .evaluation
        .iter()
        .flat_map(|e| &e.seats)
        .map(|seat| SummarySeat {
            seat: positions.get(seat.seat).map(String::as_str),
            profile_ev: seat.value,
            gain: seat.gain,
        })
        .collect();
    let root = metadata.state([0; 16]);
    let stored_nodes = data.reader.stored_nodes();
    let evaluation = trunk
        .evaluation
        .as_ref()
        .map(|evaluation| views::trunk_evaluation_json(evaluation, positions))
        .transpose()?;
    Ok(SummaryRow {
        utility_unit: mw_preflop::prepare::utility_unit(&data.prepared),
        schema_version: metadata.schema_version,
        iterations: trunk.iterations,
        wall_secs: trunk.wall_secs,
        pot: root.map(|state| state.pot_chips as f64 / metadata.bb_chips as f64),
        effective_stack: None,
        nodes: metadata.public_states.len(),
        stored_nodes,
        approximate_profile: true,
        action_ev: trunk.action_ev,
        visited_infosets: data.reader.strategy_count(),
        seats,
        trunk: SummaryTrunk {
            pass1_iterations: trunk.pass1_iterations,
            evaluation,
            evaluation_boards: trunk.evaluation_boards,
            evaluation_seed: trunk.evaluation_seed,
        },
    })
}

fn write_output(
    output: Option<&Path>,
    write: impl FnOnce(&mut dyn Write) -> Result<()>,
) -> Result<()> {
    if let Some(path) = output {
        let write_file = || -> Result<()> {
            let mut out = BufWriter::new(std::fs::File::create(path)?);
            write(&mut out)?;
            Ok(out.flush()?)
        };
        write_file().with_context(|| format!("writing {}", path.display()))?;
        println!("wrote {}", path.display());
    } else {
        let mut out = BufWriter::new(std::io::stdout().lock());
        write(&mut out)?;
        out.flush()?;
    }
    Ok(())
}

fn write_json(out: &mut dyn Write, data: &(impl Serialize + ?Sized)) -> Result<()> {
    serde_json::to_writer_pretty(&mut *out, data)?;
    Ok(writeln!(out)?)
}

fn write_rows(
    out: &mut dyn Write,
    format: ExportFormat,
    rows: &[impl CsvRow + Serialize],
) -> Result<()> {
    match format {
        ExportFormat::Json => write_json(out, rows),
        ExportFormat::Csv => write_csv(out, rows),
    }
}

trait CsvRow {
    const HEADER: &'static str;
    fn write_csv(&self, out: &mut dyn Write) -> std::io::Result<()>;
}

fn write_csv<T: CsvRow>(out: &mut dyn Write, rows: &[T]) -> Result<()> {
    writeln!(out, "{}", T::HEADER)?;
    for row in rows {
        row.write_csv(out)?;
    }
    Ok(())
}

// One list of named fields determines both the CSV header and its writer.
macro_rules! csv_row {
    ($row:ident, $first:ident $(=> $first_fmt:expr)? $(, $field:ident $(=> $fmt:expr)?)* $(,)?) => {
        impl CsvRow for $row<'_> {
            const HEADER: &'static str = concat!(stringify!($first) $(, ",", stringify!($field))*);

            fn write_csv(&self, out: &mut dyn Write) -> std::io::Result<()> {
                let Self { $first, $($field,)* .. } = self;
                writeln!(
                    out,
                    concat!("{}" $(, csv_row!(@next $field))*),
                    csv_row!(@format $first $(=> $first_fmt)?)
                    $(, csv_row!(@format $field $(=> $fmt)?))*
                )
            }
        }
    };
    (@next $field:ident) => { ",{}" };
    (@format $field:ident) => { $field };
    (@format $field:ident => $fmt:expr) => { ($fmt)($field) };
}

csv_row!(SummaryRow,
    pot => csv_number, effective_stack => csv_number, iterations, wall_secs => csv_seconds,
    nodes, stored_nodes, schema_version, approximate_profile, visited_infosets, utility_unit,
);
csv_row!(TreeRow,
    history => csv_text, kind, street, actor => csv_optional_text,
    pot => csv_number, stored, actions => csv_words, children => csv_words, child_kinds => csv_words,
);
csv_row!(ActionRow,
    history => csv_text, street, actor => csv_text, action => csv_text, frequency => csv_value,
);
csv_row!(StrategyRow,
    history => csv_text, actor => csv_text, class, weight => csv_value, probabilities => csv_f32_list, status,
);
csv_row!(RangeRow, history => csv_text, seat => csv_text, class, weight => csv_value);
csv_row!(EvRow,
    history => csv_text, seat => csv_text, class, weight => csv_value, ev => csv_value, action_ev => csv_f32_list, status => csv_optional_text,
);

fn csv_text(text: &str) -> Cow<'_, str> {
    if text.contains([',', '"', '\n', '\r']) {
        format!("\"{}\"", text.replace('"', "\"\"")).into()
    } else {
        text.into()
    }
}

fn csv_optional_text<'a>(text: &Option<&'a str>) -> Cow<'a, str> {
    csv_text(text.unwrap_or_default())
}

fn csv_words(words: &[impl AsRef<str>]) -> String {
    let joined = words
        .iter()
        .map(|word| csv_text(word.as_ref()))
        .collect::<Vec<_>>()
        .join("|");
    csv_text(&joined).into_owned()
}

fn csv_number(value: &Option<f64>) -> impl std::fmt::Display + use<> {
    let value = *value;
    std::fmt::from_fn(move |f| match value.and_then(Number::from_f64) {
        Some(n) => write!(f, "{n}"),
        None => Ok(()),
    })
}

fn csv_seconds(seconds: &f64) -> impl std::fmt::Display + '_ {
    std::fmt::from_fn(move |f| {
        if seconds.is_finite() {
            write!(f, "{seconds:.3}")?;
        }
        Ok(())
    })
}

fn csv_value(value: &Option<f64>) -> impl std::fmt::Display + '_ {
    std::fmt::from_fn(move |f| match value {
        Some(n) => write!(f, "{}", csv_six(n)),
        None => Ok(()),
    })
}

fn csv_f32_list(values: &[f32]) -> impl std::fmt::Display + '_ {
    std::fmt::from_fn(move |f| {
        for (index, &value) in values.iter().enumerate() {
            if index != 0 {
                f.write_str("|")?;
            }
            write!(f, "{}", csv_six(f64::from(value)))?;
        }
        Ok(())
    })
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
