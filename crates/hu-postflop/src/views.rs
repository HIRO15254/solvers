//! Typed P1 artifact views and node-by-node comparisons.
//! Stored strategy and value blocks are read without solving. A missing river
//! block is an explicit error unless the caller opts into [`RiverResolve`],
//! which re-solves the river subgame through the artifact's provider.

use std::collections::HashMap;
use std::path::Path;

use crate::index::TreeView;
use crate::sol::{SolError, StreetsStored};
use anyhow::{Context, Result, anyhow, bail};
use hu_engine::{NodeId, NodeKind};
use nlh::{PerPlayer, Player, Street, combo_cards};
use serde::Serialize;

/// One P1 artifact view.
pub enum ExportView {
    Summary,
    Tree,
    Actions,
    Strategy,
    Ev,
    /// `actions`, `strategy` and `ev` together.
    Decision,
    Range,
}
/// Typed data for a selected artifact view.
#[derive(Serialize)]
#[serde(untagged)]
pub enum ExportData {
    Summary(Summary),
    Tree(Vec<TreeRow>),
    Actions(Vec<ActionRow>),
    Strategy(Vec<StrategyRow>),
    Ev(Vec<ValueRow>),
    Decision(DecisionRows),
    Range(Vec<RangeRow>),
}

/// The `actions`, `strategy` and `ev` rows of the same selected nodes, read
/// from one load so a river re-solve serves all three.
#[derive(Clone, Default, Serialize)]
pub struct DecisionRows {
    pub actions: Vec<ActionRow>,
    pub strategy: Vec<StrategyRow>,
    pub ev: Vec<ValueRow>,
}

use crate::artifact::{LoadedSol, SolProvider, StrategyProvider, load_sol};
use crate::sol::{SolMetadata, SolReader};

/// Opt-in re-solve of the river nodes a `no-rivers` artifact does not store,
/// for the per-node views. Each river subgame below one river deal is solved
/// once per export, from the reach the stored strategies give it.
/// River constraints are embedded in the artifact; frequency incentives use
/// the original run's final multipliers. Results are newly computed values.
#[derive(Clone, Copy, Debug)]
pub struct RiverResolve {
    /// Iteration budget of each river subgame.
    pub iterations: u64,
    /// Stop a subgame early once its NashConv drops below this.
    pub target: Option<f64>,
}

/// A selector that cannot name a node accepted by the requested view.
#[derive(Debug, thiserror::Error)]
#[error(transparent)]
pub struct NodeSelectionError(anyhow::Error);

/// The two solutions do not meet the conditions for a node-by-node comparison.
#[derive(Debug, thiserror::Error)]
#[error("{0}")]
pub struct ComparisonMismatch(String);

/// Which nodes a view covers.
enum Selection {
    /// One node, named by history or by slash-separated action labels.
    One(NodeId),
    /// Every action node the artifact stores.
    All,
}

/// Read an artifact and return the selected view as typed data for
/// caller-owned encoding. Node views cover every entry of `nodes` in order,
/// from one load; `summary` and `range` ignore `nodes`. With
/// `rest_of_street`, each selected node is followed by the action nodes after
/// it on its street, as [`preview_tree`] does. `summary` reads only the
/// artifact's metadata, never its stored tree. With `rivers`, `actions`,
/// `strategy`, `ev` and `decision` answer unstored river nodes from a
/// re-solve instead of failing; other views ignore it.
pub fn export(
    path: &Path,
    view: ExportView,
    nodes: &[String],
    rest_of_street: bool,
    rivers: Option<RiverResolve>,
) -> Result<ExportData> {
    if let ExportView::Summary = view {
        let reader =
            SolReader::open(path).with_context(|| format!("reading {}", path.display()))?;
        return Ok(ExportData::Summary(summary(
            reader.metadata(),
            reader.profile(),
        )?));
    }
    let loaded = load_for_export(path, rivers)?;
    let selections = nodes
        .iter()
        .map(|node| {
            resolve_selection(loaded.view(), node).map_err(|error| NodeSelectionError(error).into())
        })
        .collect::<Result<Vec<_>>>()?;
    let mut ids = Vec::new();
    for selection in &selections {
        ids.extend(selected_nodes(&loaded, selection));
    }
    if rest_of_street {
        ids = ids
            .into_iter()
            .flat_map(|id| street_action_nodes(loaded.view(), id))
            .collect();
    }
    Ok(match view {
        ExportView::Summary => unreachable!("answered from metadata above"),
        ExportView::Tree => ExportData::Tree(tree_rows(&loaded, &ids)),
        ExportView::Range => ExportData::Range(range_rows(&loaded)),
        view => {
            let rows = reached_export(&loaded, &ids, rivers, &view)?;
            match view {
                ExportView::Actions => ExportData::Actions(rows.actions),
                ExportView::Strategy => ExportData::Strategy(rows.strategy),
                ExportView::Ev => ExportData::Ev(rows.ev),
                ExportView::Decision => ExportData::Decision(rows),
                _ => unreachable!("non-reach view handled above"),
            }
        }
    })
}

fn load_for_export(path: &Path, rivers: Option<RiverResolve>) -> Result<LoadedSol> {
    match rivers {
        Some(rivers) => load_sol(path, rivers.iterations, rivers.target),
        None => load_sol(path, 0, None),
    }
}

/// Action labels and reachable strategies for a single lock node. Lock export
/// uses labels only; it does not need action frequencies or utility values.
pub fn export_lock(
    path: &Path,
    node: &str,
    rivers: Option<RiverResolve>,
) -> Result<(Vec<String>, Vec<StrategyRow>)> {
    let loaded = load_for_export(path, rivers)?;
    let Selection::One(id) = resolve_selection(loaded.view(), node).map_err(NodeSelectionError)?
    else {
        bail!(NodeSelectionError(anyhow!(
            "export lock node must be exactly one action node"
        )));
    };
    let rows = reached_export(&loaded, &[id], rivers, &ExportView::Strategy)?;
    Ok((
        loaded
            .view()
            .actions(id)
            .into_iter()
            .map(|label| label.to_string())
            .collect(),
        rows.strategy,
    ))
}

/// Where the node views read strategy and value blocks: the stored blocks,
/// and with a resolver also the re-solved blocks of unstored river nodes.
struct Blocks<'a> {
    loaded: &'a LoadedSol,
    resolver: Option<SolProvider<'a>>,
    river_groups: HashMap<NodeId, Vec<NodeId>>,
    river_values: HashMap<NodeId, Vec<f32>>,
}

impl Blocks<'_> {
    fn strategy(&mut self, id: NodeId) -> Result<Vec<f32>> {
        match &mut self.resolver {
            Some(resolver) => resolver.average_strategy(id),
            None => self
                .loaded
                .stored_strategy(id)?
                .ok_or_else(|| unstored(self.loaded, id)),
        }
    }

    /// Per-hand values, OOP's support then IP's.
    fn values(&mut self, id: NodeId) -> Result<Vec<f32>> {
        if let Some(values) = self.loaded.stored_values(id)? {
            return Ok(values);
        }
        let resolver = self
            .resolver
            .as_mut()
            .ok_or_else(|| unstored(self.loaded, id))?;
        let entry = resolver.river_entry_for(id);
        if let Some(nodes) = self.river_groups.remove(&entry) {
            // DFS finishes this river subtree before visiting another, so only
            // one group's not-yet-emitted value blocks are live at a time.
            self.river_values = resolver.river_values(&nodes)?;
        }
        Ok(self
            .river_values
            .remove(&id)
            .expect("requested river values"))
    }
}

// The selector is valid. The requested data is absent from this artifact.
fn unstored(loaded: &LoadedSol, id: NodeId) -> anyhow::Error {
    anyhow!(
        "this artifact stores no strategy or values for {:?}: it was written with \
         [output] solution_streets = \"no-rivers\", which drops river nodes. \
         Re-solve them on demand (export --resolve-rivers) or solve with \
         solution_streets = \"full\" to read river nodes from the artifact",
        loaded.view().history(id)
    )
}

/// Resolves `--node`: `all`, `root`, a betting-line history (`xr10c`), or
/// slash-separated action labels (`check/bet 10`).
fn resolve_selection(view: TreeView<'_>, node: &str) -> Result<Selection> {
    if node == "all" {
        return Ok(Selection::All);
    }
    if node == "root" || node.is_empty() {
        return Ok(Selection::One(0));
    }
    if let Some(id) = view.node_by_history_any(node) {
        return Ok(Selection::One(id));
    }
    // Fall back to the label path the REPL's `go` accepts, so a node the
    // user navigated to interactively can be named the same way here.
    let tree = view.tree;
    let mut current: NodeId = 0;
    for step in node.split('/').filter(|s| !s.trim().is_empty()) {
        let step = step.trim();
        let n = *tree.node(current);
        let children: Vec<NodeId> = tree.children(current).collect();
        let position = match n.kind {
            NodeKind::Action => view
                .resolve_action(current, step)
                .map_err(|e| anyhow!("resolving {node:?} at {:?}: {e}", view.history(current)))?,
            NodeKind::Chance => (0..children.len())
                .find(|&pos| {
                    let label = view.chance_label(current, pos);
                    label.eq_ignore_ascii_case(step)
                        || label.trim_end_matches('*').eq_ignore_ascii_case(step)
                })
                .ok_or_else(|| anyhow!("no dealt card {step:?} at this chance node"))?,
            NodeKind::Terminal => bail!("{node:?} walks past a terminal node"),
        };
        current = children[position];
    }
    Ok(Selection::One(current))
}

/// The selected nodes; `all` retains stored action nodes in tree order.
fn selected_nodes(loaded: &LoadedSol, selection: &Selection) -> Vec<NodeId> {
    match selection {
        Selection::One(id) => vec![*id],
        Selection::All => (0..loaded.game.tree.nodes.len() as NodeId)
            .filter(|&id| loaded.is_stored(id))
            .collect(),
    }
}

fn street_name(street: Street) -> &'static str {
    match street {
        Street::Preflop => "preflop",
        Street::Flop => "flop",
        Street::Turn => "turn",
        Street::River => "river",
    }
}

fn seat_name(player: Player) -> &'static str {
    match player {
        Player::P0 => "oop",
        Player::P1 => "ip",
    }
}

// --- summary ----------------------------------------------------------------

#[derive(Serialize)]
/// Artifact metadata and stored-tree coverage.
pub struct Summary {
    pub utility_unit: String,
    pub board: String,
    pub pot: serde_json::Number,
    pub effective_stack: serde_json::Number,
    pub min_bet: serde_json::Number,
    pub iterations: u64,
    pub ev_oop: f64,
    pub ev_ip: f64,
    pub expl_oop: f64,
    pub expl_ip: f64,
    pub nash_conv: f64,
    pub storage: String,
    pub wall_secs: f64,
    /// `full` or `no-rivers`: which streets carry stored strategies and
    /// values.
    pub streets_stored: String,
    pub nodes: usize,
    pub stored_nodes: usize,
    /// Resolved profile metadata; absent for profile-free solutions.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub profile: Option<Box<crate::run::ProfileReport>>,
    /// Normalized profile input from the solution's embedded configuration.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub profile_config: Option<Box<toml::Value>>,
    /// Present for `freeze_upstream.line` solutions only: strategies and
    /// values below each line are conditional on every hand arriving at
    /// `parent` taking `action`.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub conditional_lines: Option<Vec<ConditionalLine>>,
}

/// One line of a `freeze_upstream.line` solution (NL8).
#[derive(Clone, Debug, PartialEq, Serialize)]
pub struct ConditionalLine {
    /// History of the locked node.
    pub parent: String,
    /// The locked action as written in the lock; absent for a per-combo lock.
    pub action: Option<String>,
}

/// The lines a `freeze_upstream.line` solution is conditional on, from its
/// normalized `[profile]` table and resolved profile. `None` for every other
/// solution. A line solve admits no other profile entry than its line locks.
pub fn conditional_lines(
    profile_config: &toml::Value,
    profile: &crate::run::ProfileReport,
) -> Option<Vec<ConditionalLine>> {
    let config = profile_config.get("profile").unwrap_or(profile_config);
    if config.get("freeze_upstream")?.get("line")?.as_bool() != Some(true) {
        return None;
    }
    let locks = config.get("lock").and_then(toml::Value::as_array);
    Some(
        profile
            .summary
            .resolved_nodes
            .iter()
            .filter(|node| matches!(node.kind, crate::profile::ResolvedNodeKind::Lock))
            .map(|node| ConditionalLine {
                parent: node.history.clone(),
                action: node
                    .entry
                    .and_then(|entry| locks?.get(entry)?.get("strategy")?.as_table())
                    .and_then(|strategy| {
                        strategy.iter().find_map(|(action, probability)| {
                            let one = probability.as_float() == Some(1.0)
                                || probability.as_integer() == Some(1);
                            one.then(|| action.clone())
                        })
                    }),
            })
            .collect(),
    )
}

fn summary(metadata: &SolMetadata, profile: Option<&crate::run::ProfileReport>) -> Result<Summary> {
    spot::require_artifact_config(&metadata.config_toml)?;
    let config = crate::prepare::lower_config(&metadata.config_toml, Path::new("embedded.toml"))
        .map_err(SolError::Config)?;
    let meta = &metadata.meta;
    let profile_config = if profile.is_some() {
        metadata
            .config_toml
            .parse::<toml::Value>()?
            .get("profile")
            .cloned()
            .map(Box::new)
    } else {
        None
    };
    Ok(Summary {
        utility_unit: if matches!(
            spot::Document::parse_embedded(&metadata.config_toml, Path::new("embedded.toml"))?
                .spot
                .economics
                .utility,
            economics::UtilityConfig::ChipEv
        ) {
            "BB"
        } else {
            "prizes"
        }
        .to_owned(),
        board: config
            .board
            .iter()
            .map(nlh::Card::to_string)
            .collect::<Vec<_>>()
            .join(" "),
        pot: amount(config.pot.0, config.scale),
        effective_stack: amount(config.effective_stack.0, config.scale),
        min_bet: amount(config.min_bet.0, config.scale),
        iterations: meta.iterations,
        ev_oop: meta.ev[0],
        ev_ip: meta.ev[1],
        expl_oop: meta.expl[0],
        expl_ip: meta.expl[1],
        nash_conv: meta.nash_conv,
        storage: meta.storage.clone(),
        wall_secs: meta.wall_secs,
        streets_stored: match metadata.mode {
            StreetsStored::Full => "full".into(),
            StreetsStored::NoRivers => "no-rivers".into(),
        },
        nodes: metadata.tree_nodes as usize,
        stored_nodes: metadata.stored_nodes as usize,
        conditional_lines: profile_config
            .as_deref()
            .zip(profile)
            .and_then(|(config, profile)| conditional_lines(config, profile)),
        profile: profile.cloned().map(Box::new),
        profile_config,
    })
}

/// BB number for JSON: the exact decimal when one exists (`2`, `2.5`),
/// otherwise the nearest `f64` (non-decimal tables such as 1/3 BB chips).
fn amount(value: u32, scale: nlh::ChipScale) -> serde_json::Number {
    let chips = nlh::MwChips(value as u64);
    match scale.bb_text(chips) {
        Some(text) => text.parse().expect("BB number"),
        None => serde_json::Number::from_f64(scale.to_bb(chips)).expect("finite BB number"),
    }
}

// --- tree -------------------------------------------------------------------

#[derive(Serialize)]
/// One selected node, with its outgoing edges in tree order.
pub struct TreeRow {
    pub history: String,
    pub kind: String,
    pub street: String,
    pub actor: Option<String>,
    pub pot: Option<serde_json::Number>,
    pub actions: Vec<String>,
    pub children: Vec<String>,
    pub child_kinds: Vec<String>,
    pub stored: bool,
}

/// One selected node of a config's unsolved tree, without artifact storage state.
#[derive(Serialize)]
pub struct PreviewTreeRow {
    pub history: String,
    pub kind: String,
    pub street: String,
    pub actor: Option<String>,
    pub pot: Option<serde_json::Number>,
    /// Human-readable amount with its unit, kept separate from the JSON BB number.
    #[serde(skip)]
    pub pot_text: Option<String>,
    pub actions: Vec<String>,
    pub children: Vec<String>,
    pub child_kinds: Vec<String>,
}

/// Build the same indexed public tree used by solving, without solver storage.
/// Selectors have the artifact tree view's grammar; `all` selects every action node.
/// With `rest_of_street`, each selected node is followed by the action nodes
/// after it on its street, in tree order, stopping at chance and terminal nodes.
pub fn preview_tree(
    raw: &str,
    path: &Path,
    nodes: &[String],
    rest_of_street: bool,
) -> Result<Vec<PreviewTreeRow>> {
    let prepared = crate::prepare::prepare(raw, path)?;
    let (game, index) = crate::run::build_indexed(&prepared)?;
    let view = TreeView {
        tree: &game.tree,
        index: &index,
    };
    let mut ids = Vec::new();
    if nodes.is_empty() {
        ids.push(0);
    }
    for node in nodes {
        match resolve_selection(view, node).map_err(NodeSelectionError)? {
            Selection::One(id) => ids.push(id),
            Selection::All => ids.extend(
                (0..game.tree.nodes.len() as NodeId)
                    .filter(|&id| game.tree.node(id).kind == NodeKind::Action),
            ),
        }
    }
    if rest_of_street {
        ids = ids
            .into_iter()
            .flat_map(|id| street_action_nodes(view, id))
            .collect();
    }
    Ok(ids
        .iter()
        .map(|&id| tree_row(view, id, prepared.config.scale))
        .collect())
}

/// `id`, then the action nodes below it before the next chance or terminal node, in preorder.
fn street_action_nodes(view: TreeView<'_>, id: NodeId) -> Vec<NodeId> {
    let mut out = vec![id];
    if view.tree.node(id).kind != NodeKind::Action {
        return out;
    }
    let mut stack: Vec<NodeId> = view.tree.children(id).collect();
    stack.reverse();
    while let Some(next) = stack.pop() {
        if view.tree.node(next).kind != NodeKind::Action {
            continue;
        }
        out.push(next);
        let start = stack.len();
        stack.extend(view.tree.children(next));
        stack[start..].reverse();
    }
    out
}

fn tree_rows(loaded: &LoadedSol, ids: &[NodeId]) -> Vec<TreeRow> {
    let view = loaded.view();
    ids.iter()
        .map(|&id| {
            let row = tree_row(view, id, loaded.config.scale);
            TreeRow {
                history: row.history,
                kind: row.kind,
                street: row.street,
                actor: row.actor,
                pot: row.pot,
                actions: row.actions,
                children: row.children,
                child_kinds: row.child_kinds,
                stored: loaded.is_stored(id),
            }
        })
        .collect()
}

fn tree_row(view: TreeView<'_>, id: NodeId, scale: nlh::ChipScale) -> PreviewTreeRow {
    let node = view.tree.node(id);
    let street = match (node.kind, view.street(id)) {
        (NodeKind::Chance, Street::Flop) => Street::Turn,
        (NodeKind::Chance, Street::Turn) => Street::River,
        (NodeKind::Chance, _) => unreachable!("chance only follows flop or turn"),
        (_, street) => street,
    };
    let actions = match node.kind {
        NodeKind::Action => view.actions(id).into_iter().map(str::to_string).collect(),
        NodeKind::Chance => (0..node.num_children as usize)
            .map(|pos| view.chance_label(id, pos))
            .collect(),
        NodeKind::Terminal => Vec::new(),
    };
    let mut children = Vec::with_capacity(node.num_children as usize);
    let mut child_kinds = Vec::with_capacity(node.num_children as usize);
    for child in view.tree.children(id) {
        children.push(view.history(child));
        child_kinds.push(kind_name(view.tree.node(child).kind).to_string());
    }
    PreviewTreeRow {
        history: view.history(id),
        kind: kind_name(node.kind).to_string(),
        street: street_name(street).to_string(),
        actor: (node.kind == NodeKind::Action).then(|| seat_name(node.player).to_string()),
        pot: (node.kind == NodeKind::Action).then(|| amount(view.pot(id), scale)),
        pot_text: (node.kind == NodeKind::Action).then(|| {
            let text = scale.amount_text(nlh::MwChips(view.pot(id) as u64));
            if scale.is_decimal() {
                format!("{text} BB")
            } else {
                text
            }
        }),
        actions,
        children,
        child_kinds,
    }
}

fn kind_name(kind: NodeKind) -> &'static str {
    match kind {
        NodeKind::Action => "action",
        NodeKind::Chance => "chance",
        NodeKind::Terminal => "terminal",
    }
}

// --- shared per-node lookup -------------------------------------------------

/// An action node's acting seat, history and strategy shape.
struct ActionNode {
    actor: Player,
    history: String,
    num_actions: usize,
    num_hands: usize,
}

fn action_node(loaded: &LoadedSol, id: NodeId) -> ActionNode {
    let view = loaded.view();
    let node = *view.tree.node(id);
    let sref = view.tree.storage_ref(&node);
    ActionNode {
        actor: node.player,
        history: view.history(id),
        num_actions: sref.num_actions as usize,
        num_hands: sref.num_hands as usize,
    }
}

fn needed_nodes(parents: &[NodeId], ids: &[NodeId]) -> Vec<bool> {
    let mut needed = vec![false; parents.len()];
    for &id in ids {
        let mut current = id;
        while current != NodeId::MAX && !needed[current as usize] {
            needed[current as usize] = true;
            current = parents[current as usize];
        }
    }
    needed
}

type Reach<'a> = PerPlayer<&'a [f32]>;

fn root_reach(loaded: &LoadedSol) -> Reach<'_> {
    loaded.game.index.root_ranges.as_ref().map(Vec::as_slice)
}

/// Walk one or more aligned strategies, decoding an action node once per
/// strategy. Only the current paths' reaches and strategies stay live.
fn walk_reaches<const N: usize>(
    tree: &hu_engine::PublicTree,
    id: NodeId,
    reach: [Reach<'_>; N],
    needed: &[bool],
    buffers: &mut Vec<[Vec<f32>; N]>,
    record: &mut impl FnMut(NodeId, [Reach<'_>; N], bool, &mut [Vec<f32>; N]) -> Result<()>,
) -> Result<()> {
    let children = || tree.children(id).filter(|&child| needed[child as usize]);
    let descend = children().next().is_some();
    let mut strategies = buffers
        .pop()
        .unwrap_or_else(|| std::array::from_fn(|_| Vec::new()));
    record(id, reach, descend, &mut strategies)?;
    if !descend {
        buffers.push(strategies);
        return Ok(());
    }
    let node = tree.node(id);
    let mut scratch: [PerPlayer<Vec<f32>>; N] = std::array::from_fn(|_| PerPlayer::default());
    for child in children() {
        let position = (child - node.first_child) as usize;
        let next = match node.kind {
            NodeKind::Action => {
                let actor = node.player;
                let hands = tree.storage_ref(node).num_hands as usize;
                for (side, out) in scratch.iter_mut().enumerate() {
                    let column = &strategies[side][position * hands..(position + 1) * hands];
                    out[actor].clear();
                    out[actor].extend(reach[side][actor].iter().zip(column).map(|(r, p)| r * p));
                }
                std::array::from_fn(|side| {
                    let mut next = reach[side];
                    next[actor] = &scratch[side][actor];
                    next
                })
            }
            NodeKind::Chance => {
                let deal = tree.deal(node, position);
                for (side, out) in scratch.iter_mut().enumerate() {
                    for seat in Player::BOTH {
                        let map = deal.maps[seat];
                        if !matches!(map, hu_engine::ReachMap::Identity) {
                            let len = tree.mapped_dim(map, reach[side][seat].len() as u32);
                            out[seat].resize(len as usize, 0.0);
                            tree.map_reach_into(map, reach[side][seat], &mut out[seat]);
                        }
                    }
                }
                std::array::from_fn(|side| {
                    PerPlayer::new(Player::P0, Player::P1).map(|seat| {
                        if matches!(deal.maps[seat], hu_engine::ReachMap::Identity) {
                            reach[side][seat]
                        } else {
                            &scratch[side][seat]
                        }
                    })
                })
            }
            NodeKind::Terminal => unreachable!("terminal has no children"),
        };
        walk_reaches(tree, child, next, needed, buffers, record)?;
    }
    buffers.push(strategies);
    Ok(())
}

fn reached_export(
    loaded: &LoadedSol,
    ids: &[NodeId],
    rivers: Option<RiverResolve>,
    view: &ExportView,
) -> Result<DecisionRows> {
    let actions = matches!(view, ExportView::Actions | ExportView::Decision);
    let strategy = matches!(view, ExportView::Strategy | ExportView::Decision);
    let ev = matches!(view, ExportView::Ev | ExportView::Decision);
    let tree = &loaded.game.tree;
    let mut remaining = HashMap::new();
    let mut blocks = Blocks {
        loaded,
        resolver: rivers.map(|_| SolProvider::new(loaded, Box::new(|_| {}))),
        river_groups: HashMap::new(),
        river_values: HashMap::new(),
    };
    for &id in ids {
        if tree.node(id).kind != NodeKind::Action {
            bail!(NodeSelectionError(anyhow!(
                "node is not an action node; only action nodes carry strategies"
            )));
        }
        let count = remaining.entry(id).or_insert(0);
        if ev
            && *count == 0
            && !loaded.is_stored(id)
            && let Some(resolver) = &blocks.resolver
        {
            blocks
                .river_groups
                .entry(resolver.river_entry_for(id))
                .or_default()
                .push(id);
        }
        *count += 1;
    }
    let mut parts = HashMap::with_capacity(remaining.len());
    if !ids.is_empty() {
        let needed = needed_nodes(&loaded.game.index.parents, ids);
        walk_reaches(
            tree,
            0,
            [root_reach(loaded)],
            &needed,
            &mut Vec::new(),
            &mut |id, [reach], descend, [probabilities]| {
                let requested = remaining.contains_key(&id);
                if tree.node(id).kind == NodeKind::Action
                    && (descend || requested && (actions || strategy))
                {
                    *probabilities = blocks.strategy(id)?;
                }
                if requested {
                    let node = action_node(loaded, id);
                    let mut rows = DecisionRows::default();
                    if actions {
                        rows.actions = action_rows(loaded.view(), id, &node, reach, probabilities);
                    }
                    if strategy {
                        rows.strategy =
                            strategy_rows(&loaded.game.index.hands, &node, reach, probabilities);
                    }
                    if ev {
                        rows.ev = value_rows(
                            &loaded.game.index.hands,
                            &node.history,
                            reach,
                            &blocks.values(id)?,
                        );
                    }
                    parts.insert(id, rows);
                }
                Ok(())
            },
        )?;
    }
    let mut rows = DecisionRows::default();
    // Repeated selections repeat rows in selector order.
    for id in ids {
        let count = remaining.get_mut(id).expect("requested node counted");
        *count -= 1;
        let part = if *count == 0 {
            parts.remove(id).expect("requested node visited")
        } else {
            parts[id].clone()
        };
        rows.actions.extend(part.actions);
        rows.strategy.extend(part.strategy);
        rows.ev.extend(part.ev);
    }
    Ok(rows)
}

fn combo_label(index: usize) -> String {
    let (hi, lo) = combo_cards(index);
    format!("{hi}{lo}")
}

// --- actions ----------------------------------------------------------------

#[derive(Clone, Serialize)]
/// One reach-weighted action frequency.
pub struct ActionRow {
    pub history: String,
    pub street: String,
    pub actor: String,
    pub action: String,
    pub frequency: f64,
}

fn action_rows(
    view: TreeView<'_>,
    id: NodeId,
    node: &ActionNode,
    reach: Reach<'_>,
    strategy: &[f32],
) -> Vec<ActionRow> {
    let freqs = crate::prepare::action_frequencies(
        strategy,
        reach[node.actor],
        node.num_actions,
        node.num_hands,
    );
    let street = street_name(view.street(id));
    view.actions(id)
        .into_iter()
        .zip(freqs)
        .map(|(label, frequency)| ActionRow {
            history: node.history.clone(),
            street: street.to_string(),
            actor: seat_name(node.actor).to_string(),
            action: label.to_string(),
            frequency,
        })
        .collect()
}

// --- strategy ---------------------------------------------------------------

#[derive(Clone, Serialize)]
/// One reachable concrete combo and its action probabilities.
pub struct StrategyRow {
    pub history: String,
    pub actor: String,
    pub combo: String,
    pub weight: f32,
    pub probabilities: Vec<f32>,
}

fn strategy_rows(
    hands: &crate::PostflopHands,
    node: &ActionNode,
    reach: Reach<'_>,
    strategy: &[f32],
) -> Vec<StrategyRow> {
    let mut rows = Vec::new();
    for hand in 0..node.num_hands {
        let weight = reach[node.actor][hand];
        if weight <= 0.0 {
            continue;
        }
        rows.push(StrategyRow {
            history: node.history.clone(),
            actor: seat_name(node.actor).to_string(),
            combo: combo_label(hands.combos(node.actor)[hand] as usize),
            weight,
            probabilities: (0..node.num_actions)
                .map(|a| strategy[a * node.num_hands + hand])
                .collect(),
        });
    }
    rows
}

// --- ev ---------------------------------------------------------------------

#[derive(Clone, Serialize)]
/// One reachable concrete combo and its utility.
pub struct ValueRow {
    pub history: String,
    pub seat: String,
    pub combo: String,
    pub weight: f32,
    /// Expected utility relative to the original subgame start, including
    /// wagers already made. Utility units are BB for cash and prize units for ICM.
    pub ev: f32,
}

fn value_rows(
    hands: &crate::PostflopHands,
    history: &str,
    reach: Reach<'_>,
    values: &[f32],
) -> Vec<ValueRow> {
    let mut rows = Vec::new();
    let mut base = 0;
    for seat in Player::BOTH {
        let facing = crate::artifact::compatible_reach(hands, seat, reach[seat.opponent()]);
        for hand in 0..hands.len(seat) {
            let weight = reach[seat][hand];
            if weight <= 0.0 || facing[hand] <= 0.0 {
                continue;
            }
            rows.push(ValueRow {
                history: history.to_owned(),
                seat: seat_name(seat).to_string(),
                combo: combo_label(hands.combos(seat)[hand] as usize),
                weight,
                ev: values[base + hand],
            });
        }
        base += hands.len(seat);
    }
    rows
}

// --- range ------------------------------------------------------------------

#[derive(Serialize)]
/// One concrete combo in a starting range.
pub struct RangeRow {
    pub seat: String,
    pub combo: String,
    pub weight: f32,
}

fn range_rows(loaded: &LoadedSol) -> Vec<RangeRow> {
    let index = &loaded.game.index;
    let mut rows = Vec::new();
    for seat in Player::BOTH {
        for (hand, &weight) in index.root_ranges[seat].iter().enumerate() {
            if weight <= 0.0 {
                continue;
            }
            rows.push(RangeRow {
                seat: seat_name(seat).to_string(),
                combo: combo_label(index.hands.combos(seat)[hand] as usize),
                weight,
            });
        }
    }
    rows
}

fn economics_difference(left: &spot::Economics, right: &spot::Economics) -> Option<&'static str> {
    use economics::UtilityConfig::TournamentIcm;

    if let (
        TournamentIcm {
            payouts: a_payouts,
            outside_field: a_field,
        },
        TournamentIcm {
            payouts: b_payouts,
            outside_field: b_field,
        },
    ) = (&left.utility, &right.utility)
    {
        if a_payouts != b_payouts {
            return Some("economics.payouts");
        }
        if !a_field
            .iter()
            .map(|player| player.stack_chips)
            .eq(b_field.iter().map(|player| player.stack_chips))
        {
            return Some("economics.outside_field");
        }
    }

    use economics::RakeConfig::{Generic, None as NoRake};
    match (&left.rake, &right.rake) {
        (NoRake, NoRake) => None,
        (NoRake, Generic { .. }) | (Generic { .. }, NoRake) => Some("economics.rake"),
        (
            Generic {
                rate: a_rate,
                cap_chips: a_cap,
                when: a_when,
                allocation: a_allocation,
                rounding: a_rounding,
                rounding_unit: a_unit,
            },
            Generic {
                rate: b_rate,
                cap_chips: b_cap,
                when: b_when,
                allocation: b_allocation,
                rounding: b_rounding,
                rounding_unit: b_unit,
            },
        ) => [
            ("economics.rake.rate", a_rate != b_rate),
            ("economics.rake.cap", a_cap != b_cap),
            ("economics.rake.when", a_when != b_when),
            ("economics.rake.allocation", a_allocation != b_allocation),
            ("economics.rake.rounding", a_rounding != b_rounding),
            ("economics.rake.rounding_unit", a_unit != b_unit),
        ]
        .into_iter()
        .find_map(|(key, differs)| differs.then_some(key)),
    }
}

/// Compares two postflop artifacts node by node.
///
/// Both store the tree they were solved on, so the same tree shape means
/// corresponding `sref`s — the only basis on which strategies and values
/// can be lined up. Artifacts of the same shape but with different spot
/// settings or economics are refused unless the caller uses `--cross-game`.
pub fn compare(left_path: &Path, right_path: &Path, cross_game: bool) -> Result<ComparisonReport> {
    let left = load_sol(left_path, 0, None)?;
    let right = crate::artifact::load_sol_sharing(right_path, &left)?;
    let left_ids = selected_nodes(&left, &Selection::All);
    let right_ids = selected_nodes(&right, &Selection::All);
    if left.game.tree.nodes.len() != right.game.tree.nodes.len() || left_ids != right_ids {
        bail!(ComparisonMismatch(format!(
            "artifacts describe different trees ({} vs {} nodes, {} vs {} stored nodes); \
             only solves of the same tree can be compared node by node",
            left.game.tree.nodes.len(),
            right.game.tree.nodes.len(),
            left_ids.len(),
            right_ids.len(),
        )));
    }
    let left_cash = matches!(
        left.nlh.0.economics.utility,
        economics::UtilityConfig::ChipEv
    );
    let right_cash = matches!(
        right.nlh.0.economics.utility,
        economics::UtilityConfig::ChipEv
    );
    if left_cash != right_cash {
        bail!(ComparisonMismatch(
            "artifacts have different utility units (BB vs prize units)".into()
        ));
    }
    for seat in Player::BOTH {
        if left.game.index.hands.combos(seat) != right.game.index.hands.combos(seat) {
            bail!(ComparisonMismatch(format!(
                "artifacts have different {} hand lists; hand-by-hand comparison requires identical supports",
                seat_name(seat)
            )));
        }
    }
    for id in 0..left.game.tree.nodes.len() as NodeId {
        let a = left.game.tree.node(id);
        let b = right.game.tree.node(id);
        if a.kind != b.kind
            || a.num_children != b.num_children
            || a.first_child != b.first_child
            || (a.kind == NodeKind::Action && a.player != b.player)
        {
            bail!(ComparisonMismatch(format!(
                "artifacts have different topology at node {id}"
            )));
        }
        if a.kind == NodeKind::Chance {
            for pos in 0..a.num_children as usize {
                let a_deal = left.game.tree.deal(a, pos);
                let b_deal = right.game.tree.deal(b, pos);
                if left.view().deal_card(id, pos) != right.view().deal_card(id, pos)
                    || a_deal.weight != b_deal.weight
                {
                    bail!(ComparisonMismatch(format!(
                        "artifacts have different chance branches at node {id}"
                    )));
                }
                for seat in Player::BOTH {
                    use hu_engine::ReachMap;
                    let same = match (a_deal.maps[seat], b_deal.maps[seat]) {
                        (ReachMap::Identity, ReachMap::Identity) => true,
                        (ReachMap::Mask(x), ReachMap::Mask(y)) => {
                            left.game.tree.masks[x as usize] == right.game.tree.masks[y as usize]
                        }
                        (ReachMap::Transition(x), ReachMap::Transition(y)) => {
                            let x = &left.game.tree.transitions[x as usize];
                            let y = &right.game.tree.transitions[y as usize];
                            x.in_dim == y.in_dim && x.out_dim == y.out_dim && x.entries == y.entries
                        }
                        _ => false,
                    };
                    if !same {
                        bail!(ComparisonMismatch(format!(
                            "artifacts have different chance branches at node {id}"
                        )));
                    }
                }
            }
        }
    }
    if !cross_game {
        for (name, differs) in [
            ("board", left.config.board != right.config.board),
            ("bb_chips", left.config.scale != right.config.scale),
            ("pot", left.config.pot != right.config.pot),
            (
                "effective stack",
                left.config.effective_stack != right.config.effective_stack,
            ),
        ] {
            if differs {
                bail!(ComparisonMismatch(format!(
                    "artifacts have different {name}; pass --cross-game to compare them anyway"
                )));
            }
        }
        if let Some(key) = economics_difference(&left.nlh.0.economics, &right.nlh.0.economics) {
            bail!(ComparisonMismatch(format!(
                "artifacts have different {key}; pass --cross-game to compare them anyway"
            )));
        }
        // Hand supports and topology must match even for cross-game comparisons.
        for id in 0..left.game.tree.nodes.len() as NodeId {
            let a = left.game.tree.node(id).kind;
            let b = right.game.tree.node(id).kind;
            if (a == NodeKind::Action || b == NodeKind::Action)
                && (a != b
                    || !left
                        .view()
                        .action_labels(id)
                        .eq(right.view().action_labels(id)))
            {
                bail!(ComparisonMismatch(format!(
                    "node {id} ({:?}) has different action labels (including sizes); pass --cross-game to compare them anyway",
                    left.view().history(id)
                )));
            }
        }
    }
    let deltas = comparison_deltas(&left, &right, &left_ids)?;

    let view = left.view();
    let nodes = deltas.len();
    let mut strategy_total = 0.0f64;
    let mut strategy_max: Option<f64> = None;
    let mut strategy_nodes = 0usize;
    let mut worst_strategy = None;
    let mut ev_total = 0.0f64;
    let mut ev_max: Option<f64> = None;
    let mut ev_nodes = 0usize;
    let mut worst_ev = None;
    let mut excluded_strategy_hands = 0usize;
    let mut excluded_ev_hands = 0usize;
    for (id, node_l1, node_ev, excluded, ev_excluded) in deltas {
        excluded_strategy_hands += excluded;
        excluded_ev_hands += ev_excluded;
        if let Some(value) = node_l1 {
            strategy_total += value;
            strategy_nodes += 1;
            if strategy_max.is_none_or(|old| value > old) {
                strategy_max = Some(value);
                worst_strategy = Some(id);
            }
        }
        if let Some(value) = node_ev {
            ev_total += value;
            ev_nodes += 1;
            if ev_max.is_none_or(|old| value > old) {
                ev_max = Some(value);
                worst_ev = Some(id);
            }
        }
    }

    let report = ComparisonReport {
        nodes,
        excluded_strategy_hands,
        excluded_ev_hands,
        mean_strategy_l1: (strategy_nodes > 0).then_some(strategy_total / strategy_nodes as f64),
        max_strategy_l1: strategy_max,
        max_strategy_node: worst_strategy
            .map(|id| view.history(id))
            .unwrap_or_default(),
        mean_max_ev_delta: (ev_nodes > 0).then_some(ev_total / ev_nodes as f64),
        max_ev_delta: ev_max,
        max_ev_node: worst_ev.map(|id| view.history(id)).unwrap_or_default(),
        ev_oop: [left.meta.ev[0], right.meta.ev[0]],
        ev_ip: [left.meta.ev[1], right.meta.ev[1]],
        nash_conv: [left.meta.nash_conv, right.meta.nash_conv],
        profile_conditions: (left.profile_toml.is_some() || right.profile_toml.is_some())
            .then(|| [left.profile_toml.clone(), right.profile_toml.clone()]),
        profile_changed: left.nlh.0.profile != right.nlh.0.profile,
    };
    Ok(report)
}

type NodeDelta = (NodeId, Option<f64>, Option<f64>, usize, usize);

/// The caller has verified matching topology, chance maps and hand supports.
fn comparison_deltas(
    left: &LoadedSol,
    right: &LoadedSol,
    ids: &[NodeId],
) -> Result<Vec<NodeDelta>> {
    if ids.is_empty() {
        return Ok(Vec::new());
    }
    let tree = &left.game.tree;
    let hands = &left.game.index.hands;
    let values_len = hands.len(Player::P0) + hands.len(Player::P1);
    let mut a_values = Vec::new();
    let mut b_values = Vec::new();
    let mut deltas = Vec::with_capacity(ids.len());
    let needed = needed_nodes(&left.game.index.parents, ids);
    walk_reaches(
        tree,
        0,
        [root_reach(left), root_reach(right)],
        &needed,
        &mut Vec::new(),
        &mut |id, [left_reach, right_reach], _, [a_strategy, b_strategy]| {
            let a_node = tree.node(id);
            if a_node.kind != NodeKind::Action {
                return Ok(());
            }
            let b_node = right.game.tree.node(id);
            let a = tree.storage_ref(a_node);
            let b = right.game.tree.storage_ref(b_node);
            if a.num_actions != b.num_actions || a.num_hands != b.num_hands {
                bail!(ComparisonMismatch(format!(
                    "node {:?} has different shapes in the two artifacts",
                    left.view().history(id)
                )));
            }
            for (loaded, aux, strategy, values) in [
                (left, a_node.aux, &mut *a_strategy, &mut a_values),
                (right, b_node.aux, &mut *b_strategy, &mut b_values),
            ] {
                loaded
                    .store
                    .strategy_into(aux, a.num_actions as usize, a.num_hands as usize, strategy)?
                    .ok_or(SolError::Malformed("missing strategy block"))
                    .with_context(|| format!("artifact has no strategy for sref {aux}"))?;
                loaded
                    .store
                    .values_into(aux, values_len, values)?
                    .ok_or(SolError::Malformed("missing value block"))
                    .with_context(|| format!("artifact has no values for sref {aux}"))?;
            }

            let mut node_l1 = 0.0f64;
            let mut strategy_hands = 0usize;
            let mut excluded = 0usize;
            let mut node_ev: Option<f64> = None;
            let mut ev_excluded = 0usize;
            let mut base = 0;
            for seat in Player::BOTH {
                let left_facing =
                    crate::artifact::compatible_reach(hands, seat, left_reach[seat.opponent()]);
                let right_facing =
                    crate::artifact::compatible_reach(hands, seat, right_reach[seat.opponent()]);
                for hand in 0..hands.len(seat) {
                    let actor = seat == a_node.player;
                    if !(left_reach[seat][hand] > 0.0
                        && right_reach[seat][hand] > 0.0
                        && left_facing[hand] > 0.0
                        && right_facing[hand] > 0.0)
                    {
                        ev_excluded += 1;
                        excluded += usize::from(actor);
                        continue;
                    }
                    let delta = (a_values[base + hand] - b_values[base + hand]).abs() as f64;
                    node_ev = Some(node_ev.map_or(delta, |old| old.max(delta)));
                    if actor {
                        strategy_hands += 1;
                        // Per-hand L1 over the action distribution, bounded by 2.
                        for action in 0..a.num_actions as usize {
                            let index = action * a.num_hands as usize + hand;
                            node_l1 += (a_strategy[index] - b_strategy[index]).abs() as f64;
                        }
                    }
                }
                base += hands.len(seat);
            }
            let node_l1 = (strategy_hands > 0).then_some(node_l1 / strategy_hands as f64);
            deltas.push((id, node_l1, node_ev, excluded, ev_excluded));
            Ok(())
        },
    )?;
    // Preserve node order for floating-point sums and first-maximum ties.
    deltas.sort_unstable_by_key(|delta| delta.0);
    Ok(deltas)
}

#[derive(Serialize)]
/// Node-by-node strategy and utility differences between compatible artifacts.
pub struct ComparisonReport {
    pub nodes: usize,
    /// Hand-node observations excluded from strategy and EV comparisons.
    pub excluded_strategy_hands: usize,
    pub excluded_ev_hands: usize,
    /// Mean over nodes of the per-hand-averaged L1 distance between the two
    /// action distributions. `0` is identical play, `2` is disjoint.
    pub mean_strategy_l1: Option<f64>,
    pub max_strategy_l1: Option<f64>,
    pub max_strategy_node: String,
    /// Mean over nodes of that node's largest per-hand EV difference, in
    /// utility units (BB for cash, prize units for ICM).
    pub mean_max_ev_delta: Option<f64>,
    pub max_ev_delta: Option<f64>,
    pub max_ev_node: String,
    pub ev_oop: [f64; 2],
    pub ev_ip: [f64; 2],
    pub nash_conv: [f64; 2],
    /// Whether normalized profile conditions differ.
    #[serde(skip_serializing_if = "is_false")]
    pub profile_changed: bool,
    /// Both normalized profile sections, with None for an unprofiled side.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub profile_conditions: Option<[Option<String>; 2]>,
}

fn is_false(value: &bool) -> bool {
    !value
}
