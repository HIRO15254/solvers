//! Typed P2 artifact queries and comparisons.
use crate::mwsol::{MultiwaySolutionMetadata, MultiwayStrategyBlock, MwSolReader};
use std::collections::BTreeMap;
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

/// One preflop class strategy, including whether it belongs to the starting range.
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

pub(crate) fn prepare_solution(
    metadata: &MultiwaySolutionMetadata,
) -> Result<crate::prepare::Prepared> {
    spot::require_artifact_config(&metadata.config_toml)?;
    let prepared =
        crate::prepare::prepare_saved(&metadata.config_toml, Path::new("embedded.toml"))?;
    let table = &prepared.document.spot.table;
    if metadata.bb_chips != table.setup.nominal_big_blind.raw()
        || metadata
            .public_states
            .first()
            .is_some_and(|state| state.remaining_stacks_chips.len() != table.positions.len())
    {
        return Err(crate::mwsol::MwSolError::InvalidPublicStates.into());
    }
    Ok(prepared)
}

/// Configured position names in artifact seat order.
pub fn seat_positions(metadata: &MultiwaySolutionMetadata) -> Result<Vec<String>> {
    Ok(prepare_solution(metadata)?
        .document
        .spot
        .table
        .positions
        .as_slice()
        .to_vec())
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

fn inspect_ranges(ranges: &[Vec<Option<f64>>], positions: &[String]) -> Vec<SeatRange> {
    ranges
        .iter()
        .zip(positions)
        .map(|(values, position)| {
            let total: f64 = values.iter().flatten().sum();
            let grid = grid(|bucket| {
                let reach = values[bucket];
                RangeCell {
                    hand: nlh::class_label(bucket),
                    bucket,
                    status: if reach.is_some() {
                        "known"
                    } else {
                        "unvisited"
                    }
                    .into(),
                    reach_weight: combo_weight(bucket, reach),
                    normalized_weight: reach.filter(|_| total > 0.0).map(|v| v / total),
                }
            });
            SeatRange {
                seat: position.clone(),
                grid,
            }
        })
        .collect()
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
    let mut reader =
        MwSolReader::open(path).with_context(|| format!("opening {}", path.display()))?;
    spot::require_artifact_config(&reader.metadata().config_toml)?;
    let strategies = reader.read_all_strategies()?;
    Ok((reader.into_metadata(), strategies))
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
        let Some(edge) = metadata.edge(current) else {
            return key_hex(key);
        };
        let Some(state) = metadata.state(edge.parent) else {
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
    parse_selector(metadata, requested, || {
        Ok(prepare_solution(metadata)?.lowered.game.setup.chip_rounding)
    })
}

fn parse_selector(
    metadata: &MultiwaySolutionMetadata,
    requested: &str,
    rounding: impl FnOnce() -> Result<nlh::Rounding>,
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
        if metadata.state(key).is_some() {
            return Ok(key);
        }
        return Err(input(format!(
            "NLH003: unknown node selector {requested:?}"
        )));
    }
    let scale = nlh::ChipScale::new(metadata.bb_chips).expect("validated chip scale");
    let rounding = rounding()?;
    walk_selector(
        requested,
        scale,
        rounding,
        [0; 16],
        |current| {
            let state = metadata.state(current)?;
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
                .child(current, metadata.state(current)?.actor?, index as u32)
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

fn grid<T>(mut cell: impl FnMut(usize) -> T) -> Vec<Vec<T>> {
    (0..13)
        .map(|row| (row * 13..row * 13 + 13).map(&mut cell).collect())
        .collect()
}

pub fn combo_weight(class: usize, mass: Option<f64>) -> Option<f64> {
    mass.map(|v| v / nlh::class_combos(class) as f64)
}

/// Sorted strategy rows have a single actor and opponent count per history.
pub fn class_rows(
    blocks: &[MultiwayStrategyBlock],
    history: [u8; 16],
    actor: u8,
) -> [Option<&MultiwayStrategyBlock>; nlh::NUM_CLASSES] {
    let mut rows = [None; nlh::NUM_CLASSES];
    let first = blocks.partition_point(|b| b.key.history < history);
    for block in blocks[first..]
        .iter()
        .take_while(|b| b.key.history == history)
    {
        if block.key.actor == actor {
            rows[block.key.bucket_path[0] as usize] = Some(block);
        }
    }
    rows
}

/// Strategy storage and starting support are independent of reach at a node.
pub fn class_status(in_range: bool, stored: bool) -> &'static str {
    match (in_range, stored) {
        (false, _) => "not-in-range",
        (true, true) => "visited",
        (true, false) => "unvisited",
    }
}

/// Which classes have positive starting weight for each seat.
pub fn starting_class_support(
    prepared: &crate::prepare::Prepared,
) -> Vec<[bool; nlh::NUM_CLASSES]> {
    prepared
        .document
        .spot
        .ranges
        .iter()
        .map(|seat| {
            let mut support = [false; nlh::NUM_CLASSES];
            for (combo, &weight) in seat.range.weights().iter().enumerate() {
                if weight > 0.0 {
                    support[nlh::class_of_combo(combo)] = true;
                }
            }
            support
        })
        .collect()
}

fn strategy_matrix(
    strategies: &[MultiwayStrategyBlock],
    ranges: &[SeatRange],
    in_range: &[bool; nlh::NUM_CLASSES],
    history: [u8; 16],
    actor: u8,
    labels: &[String],
) -> Vec<Vec<StrategyCell>> {
    let rows = class_rows(strategies, history, actor);
    let labeled = |values: &[f32]| labels.iter().cloned().zip(values.iter().copied()).collect();
    grid(|bucket| {
        let block = rows[bucket];
        StrategyCell {
            hand: nlh::class_label(bucket),
            bucket,
            status: class_status(in_range[bucket], block.is_some()).into(),
            weight: ranges[actor as usize].grid[bucket / 13][bucket % 13].reach_weight,
            strategy: block.map(|b| labeled(&b.probabilities)),
            ev: block.and_then(|b| b.ev()),
            action_ev: block
                .filter(|b| !b.action_ev.is_empty())
                .map(|b| labeled(&b.action_ev)),
        }
    })
}

/// Incremental own-action reach. Moving between siblings rolls back only the
/// changed actors; unvisited and known-zero classes remain distinct.
pub struct ReachCursor {
    ranges: Vec<Vec<Option<f64>>>,
    path: Vec<ReachStep>,
}

struct ReachStep {
    key: [u8; 16],
    actor: usize,
    previous: Vec<Option<f64>>,
}

pub(crate) fn prior_classes(
    prepared: &crate::prepare::Prepared,
) -> impl Iterator<Item = Vec<f64>> + '_ {
    prepared.document.spot.ranges.iter().map(|seat| {
        let mut classes = vec![0.0; nlh::NUM_CLASSES];
        for (combo, &w) in seat.range.weights().iter().enumerate() {
            classes[nlh::class_of_combo(combo)] += f64::from(w);
        }
        classes
    })
}

impl ReachCursor {
    pub fn new(prepared: &crate::prepare::Prepared) -> Self {
        let ranges = prior_classes(prepared)
            .map(|row| row.into_iter().map(Some).collect())
            .collect();
        Self {
            ranges,
            path: Vec::new(),
        }
    }

    pub fn at(
        &mut self,
        metadata: &MultiwaySolutionMetadata,
        strategies: &[MultiwayStrategyBlock],
        mut key: [u8; 16],
    ) -> Result<&[Vec<Option<f64>>]> {
        let mut edges = Vec::new();
        while key != [0; 16] {
            let edge = metadata.edge(key).context("missing public history edge")?;
            edges.push(edge);
            key = edge.parent;
        }
        edges.reverse();
        let common = self
            .path
            .iter()
            .zip(&edges)
            .take_while(|(old, edge)| old.key == edge.key)
            .count();
        while self.path.len() > common {
            let ReachStep {
                actor, previous, ..
            } = self.path.pop().unwrap();
            self.ranges[actor] = previous;
        }
        for edge in &edges[common..] {
            let actor = edge.actor as usize;
            let range = self.ranges.get_mut(actor).context("actor outside table")?;
            self.path.push(ReachStep {
                key: edge.key,
                actor,
                previous: range.clone(),
            });
            apply_class_action(
                range,
                strategies,
                edge.parent,
                edge.actor,
                edge.action_index,
            );
        }
        Ok(&self.ranges)
    }
}

pub(crate) fn apply_class_action(
    values: &mut [Option<f64>],
    strategies: &[MultiwayStrategyBlock],
    history: [u8; 16],
    actor: u8,
    action: u32,
) {
    let rows = class_rows(strategies, history, actor);
    condition_classes(values, |bucket| {
        rows[bucket]?
            .probabilities
            .get(action as usize)
            .copied()
            .map(f64::from)
    });
}

pub(crate) fn condition_classes(
    values: &mut [Option<f64>],
    probability: impl Fn(usize) -> Option<f64>,
) {
    for (bucket, reach) in values.iter_mut().enumerate() {
        if let Some(w) = *reach
            && w != 0.0
        {
            *reach = probability(bucket).map(|p| w * p);
        }
    }
}

/// Read a P2 artifact and return the requested typed node view.
pub fn inspect(path: &Path, request: InspectRequest<'_>) -> Result<InspectData> {
    inspect_reader(MwSolReader::open(path)?, request)
}

pub fn inspect_reader(mut reader: MwSolReader, request: InspectRequest<'_>) -> Result<InspectData> {
    let InspectRequest {
        history: requested_history,
        view,
        actor: actor_override,
    } = request;
    let prepared = prepare_solution(reader.metadata())?;
    let history = parse_selector(reader.metadata(), requested_history, || {
        Ok(prepared.lowered.game.setup.chip_rounding)
    })?;
    let stored_nodes = reader.stored_nodes();
    let visited_infosets = reader.strategy_count();
    let strategies = if view == InspectView::Summary {
        Vec::new()
    } else {
        reader.read_path(history)?
    };
    let metadata = reader.into_metadata();
    let state = metadata.state(history).ok_or_else(|| {
        anyhow!(
            "history {} is absent from the public tree",
            key_hex(history)
        )
    })?;
    let positions = prepared.document.spot.table.positions.as_slice();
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
            position_at(positions, index).map_err(|e| input(format!("NLH003: {e}")))?;
            Some(u8::try_from(index).map_err(|_| anyhow!("seat index {index} is too large"))?)
        }
        None => state.actor,
    };
    if let Some(seat) = actor {
        position_at(positions, seat as usize)?;
    }
    let summary_seats = match &metadata.trunk.evaluation {
        Some(evaluation) => evaluation
            .seats
            .iter()
            .map(|seat| {
                Ok(InspectSeatResult {
                    seat: position_at(positions, seat.seat)?.to_owned(),
                    profile_ev: seat.value,
                    gain: seat.gain,
                })
            })
            .collect::<Result<Vec<_>>>()?,
        None => Vec::new(),
    };
    let trunk = &metadata.trunk;
    let trunk_evaluation = trunk
        .evaluation
        .as_ref()
        .map(|evaluation| trunk_evaluation_json(evaluation, positions))
        .transpose()?;
    let unit = crate::prepare::utility_unit(&prepared).to_owned();
    let summary = InspectSummary {
        utility_unit: unit.clone(),
        format_version: crate::mwsol::MWSOL_FORMAT_VERSION,
        schema_version: metadata.schema_version,
        iterations: trunk.iterations,
        wall_secs: Some(trunk.wall_secs),
        pot: metadata
            .state([0; 16])
            .map(|s| s.pot_chips as f64 / metadata.bb_chips as f64),
        effective_stack: None,
        nodes: metadata.public_states.len(),
        stored_nodes,
        profile_type: "trunk-average".into(),
        visited_infosets,
        public_history_edges: metadata.histories.len(),
        typed_action_entries: metadata
            .public_states
            .iter()
            .map(|s| s.legal_actions.len())
            .sum(),
        seats: summary_seats,
        trunk: Some(serde_json::json!({
            "pass1_iterations": trunk.pass1_iterations,
            "evaluation": trunk_evaluation,
            "evaluation_boards": trunk.evaluation_boards,
            "evaluation_seed": trunk.evaluation_seed,
            "value_providers": trunk.value_providers,
        })),
    };
    if view == InspectView::Summary {
        return Ok(InspectData::Summary(summary));
    }
    let mut path = Vec::new();
    let mut current = history;
    while current != [0; 16] {
        let edge = metadata.edge(current).context("unknown public history")?;
        let action = metadata
            .state(edge.parent)
            .and_then(|s| s.legal_actions.get(edge.action_index as usize))
            .context("unknown parent action")?;
        path.push(InspectHistoryAction {
            actor: position_at(positions, edge.actor as usize)?.to_owned(),
            action_index: edge.action_index,
            action: display_action(action, metadata.bb_chips),
        });
        current = edge.parent;
    }
    path.reverse();
    let legal_actions: Vec<_> = state
        .legal_actions
        .iter()
        .map(|a| display_action(a, metadata.bb_chips))
        .collect();
    let children = legal_actions
        .iter()
        .enumerate()
        .filter_map(|(i, label)| {
            let edge = metadata.child(history, state.actor?, i as u32)?;
            Some(NodeChild {
                history: display_history(&metadata, edge.key),
                action_index: edge.action_index,
                action: label.clone(),
            })
        })
        .collect();
    let node = NodeView {
        history: display_history(&metadata, history),
        path: Some(path),
        street: street_name(state.street).into(),
        actor: state
            .actor
            .map(|seat| position_at(positions, seat as usize).map(str::to_owned))
            .transpose()?,
        pot: state.pot_chips as f64 / metadata.bb_chips as f64,
        remaining_stacks: state
            .remaining_stacks_chips
            .iter()
            .map(|v| *v as f64 / metadata.bb_chips as f64)
            .collect(),
        legal_actions,
        children,
    };
    let mut reach = ReachCursor::new(&prepared);
    let ranges = inspect_ranges(reach.at(&metadata, &strategies, history)?, positions);
    if view == InspectView::Range {
        return Ok(InspectData::Range { node, ranges });
    }
    let grid = actor.map(|a| {
        let support = starting_class_support(&prepared);
        strategy_matrix(
            &strategies,
            &ranges,
            &support[a as usize],
            history,
            a,
            &node.legal_actions,
        )
    });
    let actor = actor.map(|a| positions[a as usize].clone());
    Ok(match view {
        InspectView::Node => InspectData::Node {
            summary,
            node,
            strategy: grid,
            ranges,
        },
        InspectView::Strategy => InspectData::Strategy { node, actor, grid },
        InspectView::Ev if history == [0; 16] => InspectData::RootEv {
            unit,
            node,
            actor,
            grid,
            stored_evaluation: trunk
                .evaluation
                .as_ref()
                .map(|e| evaluation_json(e, positions))
                .transpose()?,
        },
        InspectView::Ev => InspectData::Ev {
            unit,
            node,
            actor,
            grid,
        },
        InspectView::Summary | InspectView::Range => unreachable!(),
    })
}

/// Visit public decisions in action order. Boundaries are included only when
/// selected explicitly; they have no strategy of their own.
fn select_nodes(
    metadata: &MultiwaySolutionMetadata,
    selectors: &[String],
    rounding: nlh::Rounding,
) -> Result<Vec<[u8; 16]>> {
    let mut selected = Vec::new();
    for selector in selectors {
        if selector != "all" {
            selected.push(parse_selector(metadata, selector, || Ok(rounding))?);
            continue;
        }
        let mut pending = vec![[0; 16]];
        while let Some(key) = pending.pop() {
            let Some(state) = metadata.state(key) else {
                continue;
            };
            let Some(actor) = state.actor else { continue };
            selected.push(key);
            pending.extend(
                (0..state.legal_actions.len())
                    .rev()
                    .filter_map(|i| metadata.child(key, actor, i as u32).map(|edge| edge.key)),
            );
        }
    }
    Ok(selected)
}

pub struct ExportData {
    pub reader: MwSolReader,
    pub selected: Vec<[u8; 16]>,
    pub strategies: Vec<MultiwayStrategyBlock>,
    pub prepared: crate::prepare::Prepared,
}

/// Summary and tree need only the validated directory. Explicit selections
/// need only their own strategies and the decisions on their paths.
pub fn export(path: &Path, selectors: &[String], with_strategy: bool) -> Result<ExportData> {
    let mut reader = MwSolReader::open(path)?;
    let prepared = prepare_solution(reader.metadata())?;
    let selected = select_nodes(
        reader.metadata(),
        selectors,
        prepared.lowered.game.setup.chip_rounding,
    )?;
    let strategies = if !with_strategy || selected.is_empty() {
        Vec::new()
    } else if selectors.iter().any(|selector| selector == "all") {
        reader.read_all_strategies()?
    } else {
        reader.read_paths(&selected)?
    };
    Ok(ExportData {
        reader,
        selected,
        strategies,
        prepared,
    })
}

#[derive(Serialize)]
/// Strategy differences between two artifacts.
pub struct Comparison {
    pub basis: &'static str,
    pub shared_infosets: usize,
    pub only_left: usize,
    pub only_right: usize,
    pub mean_strategy_l1: Option<f64>,
    pub max_strategy_l1: Option<f64>,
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
        sum,
        maximum,
    ))
}

// The config fingerprint does not include resolved menus. Rebuild only the
// preflop tree before comparison so artifacts from earlier sizing semantics
// cannot be treated as strategies for the current game.
fn validate_comparison_tree(metadata: &MultiwaySolutionMetadata) -> Result<(usize, &'static str)> {
    use crate::trunk::l0::{FlopValues, Tree};
    let prepared = prepare_solution(metadata)?;
    let config = &prepared.lowered;
    let game = crate::HoldemGame::new(&config.game, &config.utility, &config.rake)?;
    let tree = Tree::build_with(&game, FlopValues::CHECKDOWN)?;
    let stored = metadata
        .public_states
        .iter()
        .filter(|n| n.street == 0 && n.actor.is_some())
        .count();
    let decisions = tree.nodes.iter().filter(|n| n.actor.is_some());
    anyhow::ensure!(
        stored == decisions.clone().count()
            && decisions.into_iter().all(|n| {
                metadata.state(n.history.0).is_some_and(|old| {
                    old.street == 0
                        && old.actor == n.actor.map(|a| a as u8)
                        && old
                            .legal_actions
                            .iter()
                            .map(|a| a.label())
                            .eq(n.labels.iter().map(String::as_str))
                })
            }),
        crate::mwsol::MwSolError::TreeMismatch
    );
    Ok((
        config.game.setup.starting_stacks.len(),
        crate::prepare::utility_unit(&prepared),
    ))
}

/// Compare two artifact profiles by their preflop class infosets.
pub fn compare(left_path: &Path, right_path: &Path, cross_game: bool) -> Result<Comparison> {
    let (left_meta, left_blocks) = read_solution(left_path)?;
    let (right_meta, right_blocks) = read_solution(right_path)?;
    let left_mapping = validate_comparison_tree(&left_meta)?;
    let right_mapping = validate_comparison_tree(&right_meta)?;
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
    let (shared, only_left, only_right, sum, maximum) =
        compare_class_infosets(&left_blocks, &right_blocks)?;
    Ok(Comparison {
        basis: "class-infoset",
        shared_infosets: shared,
        only_left,
        only_right,
        mean_strategy_l1: (shared > 0).then_some(sum / shared as f64),
        max_strategy_l1: (shared > 0).then_some(maximum),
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
                export(&old, &[], false).map(|_| ()),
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
