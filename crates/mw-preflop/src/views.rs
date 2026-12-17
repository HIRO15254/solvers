//! Typed P2 artifact queries and comparisons.
use std::collections::{BTreeMap, BTreeSet};
use std::path::Path;

use anyhow::{Context, Result, anyhow};
use serde::Serialize;

/// A user-supplied artifact selector or incompatible comparison request.
#[derive(Debug)]
pub struct InputError(pub anyhow::Error);
impl std::fmt::Display for InputError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{:#}", self.0)
    }
}
impl std::error::Error for InputError {}
fn input(message: impl Into<String>) -> anyhow::Error {
    InputError(anyhow!(message.into())).into()
}

/// Add table positions to an evaluation without changing its stored representation.
pub fn evaluation_json(
    evaluation: &impl Serialize,
    positions: &[String],
) -> Result<serde_json::Value> {
    let mut value = serde_json::to_value(evaluation)?;
    if let Some(seats) = value["seats"].as_array_mut() {
        for entry in seats {
            let seat = entry["seat"].as_u64().context("evaluation seat index")? as usize;
            entry["position"] = serde_json::json!(position_at(positions, seat)?);
        }
    }
    Ok(value)
}

/// Public-tree summary for an inspected artifact.
#[derive(Clone, Debug, serde::Deserialize, Serialize)]
pub struct InspectSummary {
    pub utility_unit: String,
    pub format_version: u16,
    pub schema_version: u16,
    pub iterations: u64,
    pub wall_secs: Option<f64>,
    pub pot: Option<f64>,
    pub effective_stack: Option<f64>,
    pub nodes: usize,
    pub stored_nodes: usize,
    pub profile_type: String,
    pub visited_infosets: usize,
    pub public_history_edges: usize,
    pub typed_action_entries: usize,
    pub seats: Vec<InspectSeatResult>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub trunk: Option<serde_json::Value>,
}

/// Saved summary metrics labeled with the table position.
///
/// Shows the evaluated profile value and best-response gain.
#[derive(Clone, Debug, serde::Deserialize, Serialize)]
pub struct InspectSeatResult {
    pub seat: String,
    pub profile_ev: f64,
    pub gain: f64,
}

/// One action in an inspected public history.
#[derive(Clone, Debug, serde::Deserialize, Serialize)]
pub struct InspectHistoryAction {
    pub actor: String,
    pub action_index: u32,
    pub action: String,
}

/// One inspected public node, with actions and child history keys.
#[derive(Clone, Debug, serde::Deserialize, Serialize)]
pub struct NodeView {
    pub history: String,
    pub path: Option<Vec<InspectHistoryAction>>,
    pub street: String,
    pub actor: Option<String>,
    pub pot: f64,
    pub remaining_stacks: Vec<f64>,
    pub legal_actions: Vec<String>,
    pub children: Vec<NodeChild>,
}

/// One child action of an inspected node.
#[derive(Clone, Debug, serde::Deserialize, Serialize)]
pub struct NodeChild {
    pub history: String,
    pub action_index: u32,
    pub action: String,
}

/// One preflop class strategy; absent strategy means an unvisited class.
#[derive(Clone, Debug, serde::Deserialize, Serialize)]
pub struct StrategyCell {
    #[serde(rename = "class")]
    pub hand: String,
    pub bucket: usize,
    pub status: String,
    /// Average per-combo reach; null when reach is unknown.
    pub weight: Option<f64>,
    pub strategy: Option<BTreeMap<String, f32>>,
    pub ev: Option<f64>,
    pub action_ev: Option<BTreeMap<String, f32>>,
}

/// One class reach weight; unknown reach remains distinct from zero.
#[derive(Clone, Debug, serde::Deserialize, Serialize)]
pub struct RangeCell {
    #[serde(rename = "class")]
    pub hand: String,
    pub bucket: usize,
    pub status: String,
    pub reach_weight: Option<f64>,
    pub normalized_weight: Option<f64>,
}

/// Conditional range grid for one seat.
#[derive(Clone, Debug, serde::Deserialize, Serialize)]
pub struct SeatRange {
    pub seat: String,
    pub grid: Vec<Vec<RangeCell>>,
}

/// Typed result of an artifact node query, independent of CLI formatting.
#[derive(Clone, Debug, serde::Deserialize, Serialize)]
#[serde(untagged, deny_unknown_fields)]
pub enum InspectData {
    Node {
        summary: InspectSummary,
        node: NodeView,
        #[serde(rename = "strategy13x13")]
        strategy: Option<Vec<Vec<StrategyCell>>>,
        #[serde(rename = "ranges13x13")]
        ranges: Vec<SeatRange>,
    },
    Strategy {
        node: NodeView,
        actor: Option<String>,
        grid: Option<Vec<Vec<StrategyCell>>>,
    },
    Range {
        node: NodeView,
        ranges: Vec<SeatRange>,
    },
    Ev {
        unit: String,
        node: NodeView,
        actor: Option<String>,
        grid: Option<Vec<Vec<StrategyCell>>>,
    },
    RootEv {
        unit: String,
        node: NodeView,
        actor: Option<String>,
        grid: Option<Vec<Vec<StrategyCell>>>,
        stored_evaluation: Option<serde_json::Value>,
    },
    Summary(InspectSummary),
}

fn parse_solution_config(config_toml: &str) -> Result<crate::input::Lowered> {
    crate::prepare::require_artifact_config(config_toml)?;
    Ok(crate::prepare::prepare(config_toml, Path::new("embedded.toml"))?.lowered)
}

/// Configured position names in artifact seat order.
pub fn seat_positions(metadata: &crate::mwsol::MultiwaySolutionMetadata) -> Result<Vec<String>> {
    crate::prepare::require_artifact_config(&metadata.config_toml)?;
    let prepared = crate::prepare::prepare(&metadata.config_toml, Path::new("embedded.toml"))?;
    Ok(prepared
        .document
        .spot
        .table
        .positions
        .iter()
        .cloned()
        .collect())
}

fn position_at(positions: &[String], seat: usize) -> Result<&str> {
    positions
        .get(seat)
        .map(String::as_str)
        .ok_or_else(|| anyhow!("seat index {seat} is outside the table"))
}

/// Render stored trunk metrics with table position names instead of indices.
pub fn trunk_evaluation_json(
    evaluation: &crate::mwsol::TrunkEvaluation,
    positions: &[String],
) -> Result<serde_json::Value> {
    let mut value = serde_json::to_value(evaluation)?;
    for (entry, seat) in value["seats"]
        .as_array_mut()
        .expect("evaluation seats")
        .iter_mut()
        .zip(&evaluation.seats)
    {
        entry["seat"] = serde_json::json!(position_at(positions, seat.seat)?);
    }
    Ok(value)
}

fn inspect_ranges(
    metadata: &crate::mwsol::MultiwaySolutionMetadata,
    strategies: &[crate::mwsol::MultiwayStrategyBlock],
    history: [u8; 16],
    positions: &[String],
) -> Result<Vec<serde_json::Value>> {
    let mut ranges = range_matrix(metadata, strategies, history)?;
    for (seat, range) in ranges.iter_mut().enumerate() {
        range["seat"] = serde_json::json!(position_at(positions, seat)?);
        if let Some(rows) = range["grid"].as_array_mut() {
            for (row, cells) in rows.iter_mut().enumerate() {
                if let Some(cells) = cells.as_array_mut() {
                    for (col, cell) in cells.iter_mut().enumerate() {
                        let combos = if row == col {
                            6.0
                        } else if row < col {
                            4.0
                        } else {
                            12.0
                        };
                        if let Some(weight) = cell["reach_weight"].as_f64() {
                            cell["reach_weight"] = serde_json::json!(weight / combos);
                        }
                    }
                }
            }
        }
    }
    Ok(ranges)
}

fn key_hex(key: [u8; 16]) -> String {
    key.iter().map(|byte| format!("{byte:02x}")).collect()
}

pub(crate) fn read_solution(
    path: &Path,
) -> Result<(
    crate::mwsol::MultiwaySolutionMetadata,
    Vec<crate::mwsol::MultiwayStrategyBlock>,
)> {
    let mut reader = crate::mwsol::MwSolReader::open(path)
        .with_context(|| format!("opening {}", path.display()))?;
    let metadata = reader.metadata().clone();
    crate::prepare::require_artifact_config(&metadata.config_toml)?;
    let mut strategies = Vec::with_capacity(reader.strategy_count());
    let mut cursor = 0;
    while cursor < reader.strategy_count() {
        let page = reader.read_strategy_page(cursor, crate::mwsol::MWSOL_MAX_PAGE_LIMIT)?;
        cursor += page.strategies.len();
        strategies.extend(page.strategies);
    }
    Ok((metadata, strategies))
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
/// Available P2 node queries.
pub enum InspectView {
    Node,
    Summary,
    Strategy,
    Range,
    Ev,
}

/// Selects a node, view, and optionally a seat for one artifact query.
pub struct InspectRequest<'a> {
    pub history: &'a str,
    pub view: InspectView,
    pub actor: Option<&'a str>,
}

/// Lower-case street name of a stored street number, as the postflop views print streets.
pub fn street_name(street: u8) -> &'static str {
    match street {
        0 => "preflop",
        1 => "flop",
        2 => "turn",
        3 => "river",
        _ => "unknown",
    }
}

/// Render an action without changing its persisted label.
pub fn display_action(action: &crate::mwsol::MultiwayPublicAction, bb_chips: u64) -> String {
    use crate::mwsol::MultiwayPublicAction as Action;
    let scale = nlh::ChipScale::new(bb_chips).expect("validated chip scale");
    match action {
        Action::Fold => "fold".into(),
        Action::Check => "check".into(),
        Action::Call { .. } => "call".into(),
        Action::BetTo { amount_chips, .. } => {
            format!("bet {}", scale.amount_text(nlh::MwChips(*amount_chips)))
        }
        Action::RaiseTo { amount_chips, .. } => format!(
            "raise to {}",
            scale.amount_text(nlh::MwChips(*amount_chips))
        ),
    }
}

/// Render a public history in the shared action-token grammar.
pub fn display_history(metadata: &crate::mwsol::MultiwaySolutionMetadata, key: [u8; 16]) -> String {
    let mut edges = Vec::new();
    let mut current = key;
    while current != [0; 16] {
        let Some(edge) = metadata.histories.iter().find(|edge| edge.key == current) else {
            return key_hex(key);
        };
        let Some(state) = metadata
            .public_states
            .iter()
            .find(|state| state.history == edge.parent)
        else {
            return key_hex(key);
        };
        let Some(action) = state.legal_actions.get(edge.action_index as usize) else {
            return key_hex(key);
        };
        edges.push(nlh::history_token(&display_action(
            action,
            metadata.bb_chips,
        )));
        current = edge.parent;
    }
    edges.reverse();
    edges.concat()
}

/// Resolve a user-facing node selector without altering artifact labels.
pub fn parse_history(
    metadata: &crate::mwsol::MultiwaySolutionMetadata,
    requested: &str,
) -> Result<[u8; 16]> {
    if requested.len() > 4096 {
        return Err(input("NLH003: invalid node selector"));
    }
    if requested.is_empty() || requested == "root" {
        return Ok([0; 16]);
    }
    if requested.len() == 32 && requested.bytes().all(|byte| byte.is_ascii_hexdigit()) {
        let mut key = [0; 16];
        for (index, byte) in key.iter_mut().enumerate() {
            *byte = u8::from_str_radix(&requested[index * 2..index * 2 + 2], 16)
                .context("invalid history hex")?;
        }
        if metadata
            .public_states
            .iter()
            .any(|state| state.history == key)
        {
            return Ok(key);
        }
        return Err(input(format!(
            "NLH003: unknown node selector {requested:?}"
        )));
    }
    let scale = nlh::ChipScale::new(metadata.bb_chips).expect("validated chip scale");
    let rounding = parse_solution_config(&metadata.config_toml)?
        .game
        .chip_rounding;
    walk_selector(
        requested,
        scale,
        rounding,
        [0; 16],
        |current| {
            let state = metadata
                .public_states
                .iter()
                .find(|state| state.history == current)?;
            Some(
                state
                    .legal_actions
                    .iter()
                    .map(|action| display_action(action, metadata.bb_chips))
                    .collect(),
            )
        },
        |current, index| {
            metadata
                .histories
                .iter()
                .find(|edge| edge.parent == current && edge.action_index as usize == index)
                .map(|edge| edge.key)
        },
    )
    .ok_or_else(|| input(format!("NLH003: invalid node selector {requested:?}")))
}

/// Walk a node selector from `root`: P1 history tokens (`r2.5c`), or a `/` path of display
/// labels and indices, with amounts in display notation, BB, `Nbb` or `Nc` matched after the
/// table rounding. `labels(node)` lists a node's display labels and `child(node, index)` its
/// child; `None` from either ends that reading of the selector.
pub fn walk_selector<N: Copy>(
    requested: &str,
    scale: nlh::ChipScale,
    rounding: nlh::Rounding,
    root: N,
    labels: impl Fn(N) -> Option<Vec<String>>,
    child: impl Fn(N, usize) -> Option<N>,
) -> Option<N> {
    let label_path = requested.contains('/')
        || requested.contains(' ')
        || requested.parse::<usize>().is_ok()
        || matches!(requested, "fold" | "check" | "call");
    let tokenizations = if label_path {
        vec![
            requested
                .split('/')
                .filter(|part| !part.is_empty())
                .collect::<Vec<_>>(),
        ]
    } else {
        nlh::selector_history_steps(requested, scale, 512)
    };
    'tokenizations: for steps in tokenizations {
        let mut current = root;
        for step in steps {
            let Some(labels) = labels(current) else {
                continue 'tokenizations;
            };
            let refs: Vec<_> = labels.iter().map(String::as_str).collect();
            let index = if label_path {
                nlh::resolve_scaled_action(&refs, step, scale, rounding).ok()
            } else {
                labels.iter().position(|label| {
                    nlh::history_token_matches(&nlh::history_token(label), step, scale, rounding)
                })
            };
            let Some(next) = index.and_then(|index| child(current, index)) else {
                continue 'tokenizations;
            };
            current = next;
        }
        return Some(current);
    }
    None
}

fn parse_runtime_range(raw: &str) -> Result<nlh::Range> {
    if raw.trim().is_empty() {
        Ok(nlh::Range::full())
    } else {
        Ok(raw.parse()?)
    }
}

pub(crate) fn hand_label(index: usize) -> String {
    const RANKS: [char; 13] = [
        'A', 'K', 'Q', 'J', 'T', '9', '8', '7', '6', '5', '4', '3', '2',
    ];
    let row = index / 13;
    let column = index % 13;
    if row == column {
        format!("{}{}", RANKS[row], RANKS[column])
    } else if row < column {
        format!("{}{}s", RANKS[row], RANKS[column])
    } else {
        format!("{}{}o", RANKS[column], RANKS[row])
    }
}

fn matrix(mut cells: Vec<serde_json::Value>) -> Vec<Vec<serde_json::Value>> {
    (0..13).map(|_| cells.drain(..13).collect()).collect()
}

fn strategy_matrix(
    strategies: &[crate::mwsol::MultiwayStrategyBlock],
    ranges: &[serde_json::Value],
    history: [u8; 16],
    actor: u8,
    actions: &[crate::mwsol::MultiwayPublicAction],
    bb_chips: u64,
) -> Vec<Vec<serde_json::Value>> {
    let cells = (0..nlh::NUM_CLASSES)
        .map(|bucket| {
            let block = strategies.iter().find(|block| {
                block.key.history == history
                    && block.key.actor == actor
                    && block.key.street == 0
                    && block.key.bucket_path[0] == bucket as u32
            });
            let weight =
                ranges[actor as usize]["grid"][bucket / 13][bucket % 13]["reach_weight"].as_f64();
            match block {
                Some(block) => serde_json::json!({
                    "class": hand_label(bucket),
                    "bucket": bucket,
                    "status": "visited",
                    "weight": weight,
                    "strategy": actions.iter().map(|action| display_action(action, bb_chips))
                        .zip(block.probabilities.iter().copied())
                        .collect::<BTreeMap<_, _>>(),
                    "ev": block.ev(),
                    "action_ev": (!block.action_ev.is_empty()).then(|| actions.iter()
                        .map(|action| display_action(action, bb_chips))
                        .zip(block.action_ev.iter().copied())
                        .collect::<BTreeMap<_, _>>()),
                }),
                None => serde_json::json!({
                    "class": hand_label(bucket),
                    "bucket": bucket,
                    "status": "unvisited",
                    "weight": weight,
                    "strategy": null,
                    "ev": null,
                    "action_ev": null,
                }),
            }
        })
        .collect();
    matrix(cells)
}

/// Compute each seat's class reach at a public history.
pub fn range_matrix(
    metadata: &crate::mwsol::MultiwaySolutionMetadata,
    strategies: &[crate::mwsol::MultiwayStrategyBlock],
    target: [u8; 16],
) -> Result<Vec<serde_json::Value>> {
    let config = parse_solution_config(&metadata.config_toml)?;
    let game = config.game;
    let mut ranges = game
        .seats
        .iter()
        .map(|seat| {
            let parsed = parse_runtime_range(&seat.range)?;
            let mut classes = vec![Some(0.0_f64); nlh::NUM_CLASSES];
            for combo in 0..nlh::NUM_COMBOS {
                let (first, second) = nlh::combo_cards(combo);
                let (hi, lo) = if first.rank() >= second.rank() {
                    (first, second)
                } else {
                    (second, first)
                };
                let class = nlh::class_index(hi.rank(), lo.rank(), hi.suit() == lo.suit());
                *classes[class].as_mut().expect("initialized") += f64::from(parsed.weight(combo));
            }
            Ok::<_, anyhow::Error>(classes)
        })
        .collect::<Result<Vec<_>>>()?;

    let path = metadata
        .resolve_history(target)
        .ok_or_else(|| anyhow!("history {} is absent from the public tree", key_hex(target)))?;
    let mut current = [0; 16];
    for step in path {
        apply_class_action(
            &mut ranges[step.actor as usize],
            strategies,
            current,
            step.actor,
            step.action_index,
        );
        current = metadata
            .histories
            .iter()
            .find(|edge| {
                edge.parent == current
                    && edge.actor == step.actor
                    && edge.action_index == step.action_index
            })
            .map(|edge| edge.key)
            .ok_or_else(|| anyhow!("public history is internally inconsistent"))?;
    }

    Ok(ranges
        .into_iter()
        .enumerate()
        .map(|(seat, values)| {
            let total: f64 = values.iter().flatten().sum();
            let cells = values
                .into_iter()
                .enumerate()
                .map(|(bucket, reach)| serde_json::json!({
                    "class": hand_label(bucket),
                    "bucket": bucket,
                    "status": if reach.is_some() { "known" } else { "unvisited" },
                    "reach_weight": reach,
                    "normalized_weight": reach.filter(|_| total > 0.0).map(|value| value / total),
                }))
                .collect();
            serde_json::json!({ "seat": seat, "grid": matrix(cells) })
        })
        .collect())
}

/// Shared saved-average lookup: absence is unvisited, never a uniform fallback.
pub(crate) fn action_probability(
    strategies: &[crate::mwsol::MultiwayStrategyBlock],
    history: [u8; 16],
    actor: u8,
    bucket: usize,
    action: u32,
) -> Option<f32> {
    strategies
        .iter()
        .find(|block| {
            block.key.history == history
                && block.key.actor == actor
                && block.key.street == 0
                && block.key.bucket_path[0] == bucket as u32
        })
        .and_then(|block| block.probabilities.get(action as usize))
        .copied()
}

/// Condition one seat's class vector on its own action, preserving unvisited status.
pub(crate) fn apply_class_action(
    values: &mut [Option<f64>],
    strategies: &[crate::mwsol::MultiwayStrategyBlock],
    history: [u8; 16],
    actor: u8,
    action: u32,
) {
    for (bucket, reach) in values.iter_mut().enumerate() {
        let probability = action_probability(strategies, history, actor, bucket, action);
        *reach = match (*reach, probability) {
            (Some(0.0), _) => Some(0.0),
            (Some(reach), Some(probability)) => Some(reach * f64::from(probability)),
            _ => None,
        };
    }
}

/// Read a P2 artifact and return the requested typed node view.
pub fn inspect(path: &Path, request: InspectRequest<'_>) -> Result<InspectData> {
    let InspectRequest {
        history: requested_history,
        view,
        actor: actor_override,
    } = request;
    let (metadata, strategies) = read_solution(path)?;
    let history = parse_history(&metadata, requested_history)?;
    let state = metadata
        .public_states
        .binary_search_by_key(&history, |state| state.history)
        .ok()
        .map(|index| &metadata.public_states[index])
        .ok_or_else(|| {
            anyhow!(
                "history {} is absent from the public tree",
                key_hex(history)
            )
        })?;
    let positions = seat_positions(&metadata)?;
    let actor = match actor_override.filter(|_| view != InspectView::Ev) {
        Some(value) => {
            let index = value
                .parse::<usize>()
                .ok()
                .or_else(|| positions.iter().position(|position| position == value))
                .ok_or_else(|| {
                    input(format!(
                        "NLH003: unknown actor {value:?}; expected a position name or seat index"
                    ))
                })?;
            position_at(&positions, index).map_err(|e| input(format!("NLH003: {e}")))?;
            Some(u8::try_from(index).map_err(|_| anyhow!("seat index {index} is too large"))?)
        }
        None => state.actor,
    };
    if let Some(seat) = actor {
        position_at(&positions, seat as usize)?;
    }
    let summary_seats = match &metadata.trunk.evaluation {
        Some(evaluation) => evaluation
            .seats
            .iter()
            .map(|seat| {
                Ok(InspectSeatResult {
                    seat: position_at(&positions, seat.seat)?.to_owned(),
                    profile_ev: seat.value,
                    gain: seat.gain,
                })
            })
            .collect::<Result<Vec<_>>>()?,
        None => Vec::new(),
    };
    let path = metadata
        .resolve_history(history)
        .map(|path| {
            let mut current = [0; 16];
            path.into_iter()
                .map(|step| {
                    let action = metadata
                        .public_states
                        .iter()
                        .find(|state| state.history == current)
                        .and_then(|parent| parent.legal_actions.get(step.action_index as usize))
                        .map(|action| display_action(action, metadata.bb_chips))
                        .unwrap_or(step.action);
                    if let Some(edge) = metadata.histories.iter().find(|edge| {
                        edge.parent == current && edge.action_index == step.action_index
                    }) {
                        current = edge.key;
                    }
                    Ok(InspectHistoryAction {
                        actor: position_at(&positions, step.actor as usize)?.to_owned(),
                        action_index: step.action_index,
                        action,
                    })
                })
                .collect::<Result<Vec<_>>>()
        })
        .transpose()?;
    let stored_histories: BTreeSet<_> = strategies.iter().map(|block| block.key.history).collect();
    let stored_nodes = metadata
        .public_states
        .iter()
        .filter(|node| node.actor.is_some() && stored_histories.contains(&node.history))
        .count();
    let trunk = &metadata.trunk;
    let trunk_evaluation = trunk
        .evaluation
        .as_ref()
        .map(|evaluation| trunk_evaluation_json(evaluation, &positions))
        .transpose()?;
    let summary = serde_json::json!({
        "utility_unit": crate::prepare::utility_unit(&crate::prepare::prepare(&metadata.config_toml, Path::new("embedded.toml"))?),
        "format_version": crate::mwsol::MWSOL_FORMAT_VERSION,
        "schema_version": metadata.schema_version,
        "iterations": trunk.iterations,
        "wall_secs": trunk.wall_secs,
        "pot": metadata.public_states.iter().find(|node| node.history == [0; 16]).map(|node| node.pot_chips as f64 / metadata.bb_chips as f64),
        "effective_stack": null,
        "nodes": metadata.public_states.len(),
        "stored_nodes": stored_nodes,
        "profile_type": "trunk-average",
        "visited_infosets": strategies.len(),
        "public_history_edges": metadata.histories.len(),
        "typed_action_entries": metadata.public_states.iter().map(|state| state.legal_actions.len()).sum::<usize>(),
        "seats": summary_seats,
        "trunk": {
            "pass1_iterations": trunk.pass1_iterations,
            "evaluation": trunk_evaluation,
            "evaluation_boards": trunk.evaluation_boards,
            "evaluation_seed": trunk.evaluation_seed,
            "value_providers": trunk.value_providers,
        },
    });
    // Children follow `legal_actions` order, as in the postflop views.
    let mut child_edges = metadata
        .histories
        .iter()
        .filter(|edge| edge.parent == history)
        .collect::<Vec<_>>();
    child_edges.sort_by_key(|edge| edge.action_index);
    let children = child_edges
        .into_iter()
        .map(|edge| {
            serde_json::json!({
                "history": display_history(&metadata, edge.key),
                "action_index": edge.action_index,
                "action": state.legal_actions.get(edge.action_index as usize).map(|action| display_action(action, metadata.bb_chips)),
            })
        })
        .collect::<Vec<_>>();
    let node = serde_json::json!({
        "history": display_history(&metadata, history),
        "path": path,
        "street": street_name(state.street),
        "actor": state.actor.map(|seat| position_at(&positions, seat as usize)).transpose()?,
        "pot": state.pot_chips as f64 / metadata.bb_chips as f64,
        "remaining_stacks": state.remaining_stacks_chips.iter().map(|chips| *chips as f64 / metadata.bb_chips as f64).collect::<Vec<_>>(),
        "legal_actions": state.legal_actions.iter().map(|action| display_action(action, metadata.bb_chips)).collect::<Vec<_>>(),
        "children": children,
    });
    let ranges = if matches!(
        view,
        InspectView::Node | InspectView::Strategy | InspectView::Range | InspectView::Ev
    ) {
        inspect_ranges(&metadata, &strategies, history, &positions)?
    } else {
        Vec::new()
    };
    let rendered = match view {
        InspectView::Summary => summary,
        InspectView::Node => serde_json::json!({
            "summary": summary,
            "node": node,
            "strategy13x13": actor.map(|actor| strategy_matrix(
                &strategies,
                &ranges,
                history,
                actor,
                &state.legal_actions,
                metadata.bb_chips,
            )),
            "ranges13x13": ranges,
        }),
        InspectView::Strategy => serde_json::json!({
            "node": node,
            "actor": actor.map(|seat| position_at(&positions, seat as usize)).transpose()?,
            "grid": actor.map(|actor| strategy_matrix(
                &strategies,
                &ranges,
                history,
                actor,
                &state.legal_actions,
                metadata.bb_chips,
            )),
        }),
        InspectView::Range => serde_json::json!({
            "node": node,
            "ranges": ranges,
        }),
        InspectView::Ev => {
            let prepared =
                crate::prepare::prepare(&metadata.config_toml, Path::new("embedded.toml"))?;
            let mut rendered = serde_json::json!({
                "unit": crate::prepare::utility_unit(&prepared),
                "node": node,
                "actor": actor.map(|seat| position_at(&positions, seat as usize)).transpose()?,
                "grid": actor.map(|actor| strategy_matrix(
                    &strategies, &ranges, history, actor, &state.legal_actions, metadata.bb_chips,
                )),
            });
            if history == [0; 16] {
                rendered["stored_evaluation"] = trunk
                    .evaluation
                    .as_ref()
                    .map(|e| evaluation_json(e, &positions))
                    .transpose()?
                    .unwrap_or(serde_json::Value::Null);
            }
            rendered
        }
    };
    Ok(serde_json::from_value(rendered)?)
}

/// Raw typed artifact data for export; callers choose their own output encoding.
pub struct ExportData {
    pub metadata: crate::mwsol::MultiwaySolutionMetadata,
    pub strategies: Vec<crate::mwsol::MultiwayStrategyBlock>,
}

/// Read export data, validating embedded input before returning it.
pub fn export(path: &Path) -> Result<ExportData> {
    let (metadata, strategies) = read_solution(path)?;
    Ok(ExportData {
        metadata,
        strategies,
    })
}

fn comparison_mapping(config_toml: &str) -> Result<(usize, &'static str)> {
    let config = parse_solution_config(config_toml)?;
    let game = &config.game;
    let unit = match &config.utility {
        crate::UtilityConfig::ChipEv => "bb",
        crate::UtilityConfig::TournamentIcm { .. } => "prize",
    };
    Ok((game.seats.len(), unit))
}

#[derive(Serialize)]
/// Strategy differences between two artifacts.
pub struct Comparison {
    pub basis: &'static str,
    pub shared_infosets: usize,
    pub only_left: usize,
    pub only_right: usize,
    pub mean_strategy_l1: f64,
    pub max_strategy_l1: f64,
    pub iteration_delta: i128,
    pub left_stop_status: String,
    pub right_stop_status: String,
}

fn strategy_l1(
    key: crate::mwsol::MultiwayStrategyKey,
    left: &crate::mwsol::MultiwayStrategyBlock,
    right: &crate::mwsol::MultiwayStrategyBlock,
) -> Result<f64> {
    if left.actions != right.actions || left.probabilities.len() != right.probabilities.len() {
        return Err(input(format!(
            "action table differs at shared infoset {key:?}"
        )));
    }
    Ok(left
        .probabilities
        .iter()
        .zip(&right.probabilities)
        .map(|(a, b)| f64::from((a - b).abs()))
        .sum())
}

fn compare_class_infosets(
    left: &[crate::mwsol::MultiwayStrategyBlock],
    right: &[crate::mwsol::MultiwayStrategyBlock],
) -> Result<(usize, usize, usize, f64, f64)> {
    let mut sum = 0.0;
    let mut maximum = 0.0_f64;
    let mut shared = 0;
    let (mut i, mut j) = (0, 0);
    while let (Some(a), Some(b)) = (left.get(i), right.get(j)) {
        match a.key.cmp(&b.key) {
            std::cmp::Ordering::Less => i += 1,
            std::cmp::Ordering::Greater => j += 1,
            std::cmp::Ordering::Equal => {
                let l1 = strategy_l1(a.key, a, b)?;
                sum += l1;
                maximum = maximum.max(l1);
                shared += 1;
                i += 1;
                j += 1;
            }
        }
    }
    Ok((
        shared,
        left.len() - shared,
        right.len() - shared,
        if shared == 0 {
            0.0
        } else {
            sum / shared as f64
        },
        maximum,
    ))
}

// The config fingerprint does not include resolved menus. Rebuild only the
// preflop tree before comparison so artifacts from earlier sizing semantics
// cannot be treated as strategies for the current game.
fn validate_comparison_tree(metadata: &crate::mwsol::MultiwaySolutionMetadata) -> Result<()> {
    use crate::trunk::l0::{FlopValues, Tree, game_from_config};
    let game = game_from_config(&metadata.config_toml, Path::new("embedded.toml"))?;
    let tree = Tree::build_with(&game, FlopValues::CHECKDOWN)?;
    let stored: std::collections::HashMap<_, _> = metadata
        .public_states
        .iter()
        .filter(|n| n.street == 0 && n.actor.is_some())
        .map(|n| (n.history, n))
        .collect();
    let decisions: Vec<_> = tree.nodes.iter().filter(|n| n.actor.is_some()).collect();
    anyhow::ensure!(
        stored.len() == decisions.len()
            && decisions.iter().all(|n| {
                stored.get(&n.history.0).is_some_and(|old| {
                    old.actor == n.actor.map(|a| a as u8)
                        && old
                            .legal_actions
                            .iter()
                            .map(|a| a.label())
                            .collect::<Vec<_>>()
                            == n.labels
                })
            }),
        "fingerprint mismatch: the solution's preflop tree is not the tree this version builds from its config; re-solve the config"
    );
    Ok(())
}

/// Compare two artifact profiles by their preflop class infosets.
pub fn compare(left_path: &Path, right_path: &Path, cross_game: bool) -> Result<Comparison> {
    let (left_meta, left_blocks) = read_solution(left_path)?;
    let (right_meta, right_blocks) = read_solution(right_path)?;
    validate_comparison_tree(&left_meta)?;
    validate_comparison_tree(&right_meta)?;
    let left_mapping = comparison_mapping(&left_meta.config_toml)?;
    let right_mapping = comparison_mapping(&right_meta.config_toml)?;
    if !cross_game && left_meta.game_fingerprint != right_meta.game_fingerprint {
        return Err(input(
            "solutions have different game fingerprints; pass --cross-game to compare explicitly",
        ));
    }
    if cross_game && left_mapping != right_mapping {
        return Err(input(
            "cross-game comparison requires identical seat mapping and utility units",
        ));
    }
    if left_meta.trunk.value_providers != right_meta.trunk.value_providers {
        return Err(input(
            "cannot compare preflop solutions with different value providers",
        ));
    }
    let (shared, only_left, only_right, mean, maximum) =
        compare_class_infosets(&left_blocks, &right_blocks)?;
    Ok(Comparison {
        basis: "class-infoset",
        shared_infosets: shared,
        only_left,
        only_right,
        mean_strategy_l1: mean,
        max_strategy_l1: maximum,
        iteration_delta: i128::from(right_meta.trunk.iterations)
            - i128::from(left_meta.trunk.iterations),
        left_stop_status: left_meta.stop_status,
        right_stop_status: right_meta.stop_status,
    })
}

#[cfg(test)]
pub(crate) mod tests {
    use super::*;

    pub(crate) const SMOKE: &str =
        include_str!("../tests/fixtures/preflop_multiway_v1_3max_smoke.toml");

    pub(crate) fn solution_from(raw: &str) -> crate::mwsol::MultiwaySolution {
        use crate::trunk::l0::{FlopValues, Profile, Tree, game_from_config};
        use crate::trunk_solution::{TrunkSolutionIdentity, make_trunk_solution};

        let game = game_from_config(raw, Path::new("smoke.toml")).unwrap();
        let tree = Tree::build_with(&game, FlopValues::CHECKDOWN).unwrap();
        make_trunk_solution(
            raw,
            &game,
            &tree,
            &Profile::uniform(&tree),
            None,
            TrunkSolutionIdentity {
                algorithm_fingerprint: [1; 32],
                abstraction_fingerprint: [2; 32],
                configuration_fingerprint: [3; 32],
                stop_status: "max-iterations".into(),
            },
        )
        .unwrap()
    }

    #[test]
    fn compare_rejects_an_artifact_with_an_earlier_menu() {
        use crate::mwsol::{MwsolStorage, tests::test_trunk_metadata, write_trunk_mwsol_with};
        let solution = solution_from(SMOKE);
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("solution.mwsol");
        write_trunk_mwsol_with(&path, &solution, &test_trunk_metadata(1), MwsolStorage::F32)
            .unwrap();
        let (mut metadata, _) = read_solution(&path).unwrap();
        validate_comparison_tree(&metadata).unwrap();
        // Emulate the old builder dropping a wager without changing config identity.
        let node = metadata
            .public_states
            .iter_mut()
            .find(|n| n.actor.is_some() && n.legal_actions.len() > 2)
            .unwrap();
        node.legal_actions.pop();
        let error = validate_comparison_tree(&metadata).unwrap_err();
        assert!(error.to_string().contains("fingerprint mismatch"));
    }

    #[test]
    fn removed_artifact_families_are_refused_on_every_read_surface() {
        use crate::mwsol::{MwsolStorage, tests::test_trunk_metadata, write_trunk_mwsol_with};

        let mut solution = solution_from(SMOKE);
        let dir = tempfile::tempdir().unwrap();
        let current = dir.path().join("current.mwsol");
        let metadata = test_trunk_metadata(42);
        write_trunk_mwsol_with(&current, &solution, &metadata, MwsolStorage::F32).unwrap();
        for family in ["solvers.multiway-preflop/v1", "solvers.postflop/v1"] {
            solution.config_toml = format!("schema = '{family}'\n");
            solution.config_fingerprint = runfiles::config_hash(solution.config_toml.as_bytes());
            let old = dir.path().join("old.mwsol");
            write_trunk_mwsol_with(&old, &solution, &metadata, MwsolStorage::F32).unwrap();
            let outcomes = [
                crate::derive::derive(&old, "BTN c, BB x", "Ks 7h 2d")
                    .map(|_| ())
                    .map_err(anyhow::Error::new),
                inspect(
                    &old,
                    InspectRequest {
                        history: "root",
                        view: InspectView::Summary,
                        actor: None,
                    },
                )
                .map(|_| ()),
                compare(&old, &current, false).map(|_| ()),
                compare(&current, &old, false).map(|_| ()),
                export(&old).map(|_| ()),
            ];
            for result in outcomes {
                let error = result.unwrap_err();
                let message = format!("{error:#}");
                assert!(message.contains(family), "{message}");
                assert!(
                    message.contains("re-solve from a solvers.nlh/v1 config"),
                    "{message}"
                );
                assert!(message.contains("docs/nlh-input-v1.jp.md"), "{message}");
            }
        }
    }

    #[test]
    fn trunk_artifact_with_stored_evaluation_reports_node_and_summary() {
        use crate::mwsol::{MwsolStorage, TrunkEvaluation, tests::test_trunk_metadata};
        use crate::trunk::l1::SeatEvaluation;

        let solution = solution_from(SMOKE);
        let stored = [(0.25, 0.125), (-0.5, 0.25), (0.25, 0.0625)];
        let seats = stored
            .iter()
            .enumerate()
            .map(|(seat, &(value, gain))| SeatEvaluation {
                seat,
                value,
                value_a: value,
                value_b: value,
                best_response: value + gain,
                gain,
                held_a_to_b: 0.0,
                held_b_to_a: 0.0,
                held_gain: 0.0,
                auxiliary_best_response: 0.0,
                auxiliary_gain: 0.0,
                auxiliary_held_a_to_b: 0.0,
                auxiliary_held_b_to_a: 0.0,
                auxiliary_held_gain: 0.0,
                l1_reach_share: 0.0,
                telescoping_residual: 0.0,
                auxiliary_telescoping_residual: 0.0,
            })
            .collect();
        let mut metadata = test_trunk_metadata(42);
        metadata.pass1_iterations = 10;
        metadata.evaluation = Some(TrunkEvaluation {
            nash_conv: 0.4375,
            held_nash_conv: 0.0,
            auxiliary_nash_conv: 0.0,
            auxiliary_held_nash_conv: 0.0,
            seats,
            seconds: 1.0,
        });
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("solution.mwsol");
        crate::mwsol::write_trunk_mwsol_with(&path, &solution, &metadata, MwsolStorage::F32)
            .unwrap();
        let reader = crate::mwsol::MwSolReader::open(&path).unwrap();
        let positions = seat_positions(reader.metadata()).unwrap();
        let expected: Vec<_> = positions
            .iter()
            .map(String::as_str)
            .zip(stored)
            .map(|(position, (value, gain))| (position, value, gain))
            .collect();
        for view in [InspectView::Node, InspectView::Summary] {
            let data = inspect(
                &path,
                InspectRequest {
                    history: "root",
                    view,
                    actor: None,
                },
            )
            .unwrap();
            let summary = match data {
                InspectData::Node { summary, .. } | InspectData::Summary(summary) => summary,
                other => panic!("unexpected {view:?} result: {other:?}"),
            };
            assert_eq!(summary.iterations, 42);
            let reported: Vec<_> = summary
                .seats
                .iter()
                .map(|seat| (seat.seat.as_str(), seat.profile_ev, seat.gain))
                .collect();
            assert_eq!(reported, expected, "{view:?}");
        }
    }
}
