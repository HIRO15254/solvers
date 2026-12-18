//! P1 artifact export, verified loading and lazy river strategy queries.
//! `sol` owns the codec and `index` the stored tree. This module owns
//! loading them and the reach-weighted river solve; callers render the
//! emitted diagnostics.

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::time::Instant;

use crate::index::{GameIndex, IndexedTree, TreeView};
use crate::sol::{
    SolFileWriter, SolMeta, SolMetadata, SolReader, SolStore, StreetsStored, quantize_probs,
    quantize_values,
};
use crate::{PostflopConfig, PostflopEvaluator, river_entry_state, river_resolve_config};
use anyhow::{Context, Result, anyhow, bail};
use hu_engine::{
    F32Storage, I16Storage, MixedStorage, NodeId, NodeKind, Solver, Storage, pair_subtrees,
    reach_on_path,
};
use nlh::{Card, PerPlayer, Player, Street};
use rayon::prelude::*;
use std::sync::Arc;

use crate::run::RunSummary;

/// Which streets get stored strategy blocks in a `.sol`
/// export. Mirrors `crate::sol::StreetsStored` one-to-one.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum SolStreets {
    NoRivers,
    Full,
}

impl From<SolStreets> for StreetsStored {
    fn from(mode: SolStreets) -> Self {
        match mode {
            SolStreets::NoRivers => StreetsStored::NoRivers,
            SolStreets::Full => StreetsStored::Full,
        }
    }
}

/// Starting street for a postflop subgame, derived from its board length --
/// mirrors `crate::build_postflop_game`'s own board-length dispatch (3 =
/// flop, 4 = turn, 5 = river) so callers never duplicate or drift from that
/// match.
pub(crate) fn start_street_from_board_len(len: usize) -> Street {
    match len {
        3 => Street::Flop,
        4 => Street::Turn,
        5 => Street::River,
        other => panic!("board must have 3 (flop), 4 (turn), or 5 (river) cards, got {other}"),
    }
}

// --- export (`solve --sol`) ------------------------------------------------

/// Specification built after the convergence loop for the one `.sol` export.
pub(crate) struct SolExportSpec {
    pub path: PathBuf,
    pub mode: SolStreets,
    /// Normalized effective config with resolved storage and inlined tree source.
    /// Becomes `SolMetadata::config_toml` for history replay and river re-solves.
    pub config_toml: String,
    /// The backend the solve ran with (`SolMeta::storage`): "f32", "i16", or
    /// "i16-f32avg". Resolves `storage = "auto"` when the artifact is loaded.
    pub storage_name: String,
}

/// Per-hand opponent reach compatible with each of `p`'s hands.
///
/// A counterfactual value `v[h]` is `sum over opponent hands o of
/// reach(o) * payoff(h, o)`, so turning it into a per-hand utility value
/// means dividing by the reach that could actually be facing `h`. Hands
/// sharing a card with `h` cannot, which is the usual inclusion-exclusion:
/// total, minus the reach through each of `h`'s two cards, plus the one
/// combo that is both of them and was therefore subtracted twice.
pub(crate) fn compatible_reach(
    hands: &crate::PostflopHands,
    p: Player,
    opp_reach: &[f32],
) -> Vec<f32> {
    let total: f64 = opp_reach.iter().map(|&r| r as f64).sum();
    let mut per_card = [0.0f64; 52];
    for (&combo, &reach) in hands.combos(p.opponent()).iter().zip(opp_reach) {
        if reach == 0.0 {
            continue;
        }
        let (hi, lo) = nlh::combo_cards(combo as usize);
        per_card[hi.index()] += reach as f64;
        per_card[lo.index()] += reach as f64;
    }
    hands
        .combos(p)
        .iter()
        .enumerate()
        .map(|(i, &combo)| {
            let (hi, lo) = nlh::combo_cards(combo as usize);
            let same = hands.same[p][i];
            let r = if same == crate::hands::ABSENT {
                0.0
            } else {
                opp_reach[same as usize] as f64
            };
            (total - per_card[hi.index()] - per_card[lo.index()] + r).max(0.0) as f32
        })
        .collect()
}

/// Walks the tree once carrying both players' reach, calling `visit` at
/// every action node.
///
/// `hu_engine::reach_at` answers one node by re-walking the path to it, which
/// is the right shape for a viewer but quadratic when every node needs an
/// answer. Only the current path's reaches are alive at a time, so this
/// stays linear in memory as well as in work.
#[cfg(test)]
fn walk_reaches<F>(
    tree: &hu_engine::PublicTree,
    node_id: NodeId,
    reach: &PerPlayer<Vec<f32>>,
    strategy: &dyn Fn(NodeId) -> Vec<f32>,
    visit: &mut F,
) where
    F: FnMut(NodeId, &PerPlayer<Vec<f32>>),
{
    let node = *tree.node(node_id);
    match node.kind {
        NodeKind::Terminal => {}
        NodeKind::Action => {
            visit(node_id, reach);
            let sref = tree.storage_ref(&node);
            let num_hands = sref.num_hands as usize;
            let sigma = strategy(node_id);
            for (position, child) in tree.children(node_id).enumerate() {
                let column = &sigma[position * num_hands..(position + 1) * num_hands];
                let mut next = reach.clone();
                for (r, &c) in next[node.player].iter_mut().zip(column) {
                    *r *= c;
                }
                walk_reaches(tree, child, &next, strategy, visit);
            }
        }
        NodeKind::Chance => {
            for (position, child) in tree.children(node_id).enumerate() {
                let deal = *tree.deal(&node, position);
                let mut next = PerPlayer::new(Vec::new(), Vec::new());
                for player in Player::BOTH {
                    let map = deal.maps[player];
                    let len = tree.mapped_dim(map, reach[player].len() as u32) as usize;
                    let mut mapped = vec![0.0f32; len];
                    tree.map_reach_into(map, &reach[player], &mut mapped);
                    next[player] = mapped;
                }
                walk_reaches(tree, child, &next, strategy, visit);
            }
        }
    }
}

/// Exports a `.sol` viewer artifact for a completed postflop solve.
///
/// `start_street` is the subgame's starting street (from the built config's
/// board length, via [`start_street_from_board_len`]); when it is
/// [`Street::River`] the whole config IS the river, so `NoRivers` mode would
/// store nothing at all -- this forces `Full` instead, printing a note only
/// when that actually overrides the caller's requested mode.
///
/// `summary` supplies the iteration count and exploitability from the just-
/// finished run. Both root EVs come from that same evaluation boundary;
/// action-node values are produced by the streaming two-seat profile pass.
/// `index` is the solved game's viewer index, stored with its tree.
pub(crate) fn export_sol<S: Storage>(
    spec: &SolExportSpec,
    solver: &Solver<PostflopEvaluator, S>,
    index: &GameIndex,
    ev_offset: PerPlayer<f64>,
    start_street: Street,
    summary: &RunSummary,
    diagnostics: &mut dyn FnMut(Diagnostic),
) -> Result<()> {
    let tree = &solver.game().tree;
    let streets = &index.streets;

    let mode = if start_street == Street::River {
        if spec.mode != SolStreets::Full {
            diagnostics(Diagnostic::RiverFull);
        }
        SolStreets::Full
    } else {
        spec.mode
    };

    // Node ids need not be ordered by sref. Index the mode selection instead
    // of sorting/retaining packed strategies or a node-id list.
    let mut stored = vec![false; tree.storage_refs.len()];
    let mut profile_nodes = if solver.profile().is_some() {
        vec![0; tree.storage_refs.len()]
    } else {
        Vec::new()
    };
    for (id, node) in tree.nodes.iter().enumerate() {
        if node.kind == NodeKind::Action
            && (mode == SolStreets::Full || streets[id] != Street::River)
        {
            stored[node.aux as usize] = true;
        }
        if node.kind == NodeKind::Action && !profile_nodes.is_empty() {
            profile_nodes[node.aux as usize] = id as NodeId;
        }
    }
    let block_count = stored.iter().filter(|&&keep| keep).count();
    let meta = SolMeta {
        iterations: summary.iterations,
        expl: [summary.expl_p0, summary.expl_p1],
        // Already on the subgame-start basis, as printed by `done:`.
        ev: [summary.ev[Player::P0], summary.ev[Player::P1]],
        nash_conv: summary.nash_conv,
        storage: spec.storage_name.clone(),
        wall_secs: summary.wall.as_secs_f64(),
    };
    let write = || -> Result<(), crate::sol::SolError> {
        let mut writer = SolFileWriter::create_with_profile(
            &spec.path,
            &SolMetadata {
                config_toml: spec.config_toml.clone(),
                meta: meta.clone(),
                mode: StreetsStored::from(mode),
                tree_nodes: tree.nodes.len() as u64,
                stored_nodes: block_count as u64,
            },
            summary.profile.as_ref(),
            |out| crate::index::write_index(out, tree, index),
        )?;
        let mut start = 0;
        while start < stored.len() {
            let (end, count) = strategy_batch_end(
                &tree.storage_refs,
                &stored,
                start,
                crate::sol::STRATEGY_BATCH_ELEMENTS,
            );
            // Exact capacity: no growing lists or unindexed parallel collect.
            // One batch lives at a time, including while it is written.
            let mut batch = Vec::with_capacity(count);
            batch.extend(
                tree.storage_refs[start..end]
                    .iter()
                    .zip(&stored[start..end])
                    .filter(|(_, keep)| **keep)
                    .map(|(sref, _)| (*sref, Vec::new())),
            );
            batch.par_iter_mut().for_each(|(sref, bytes)| {
                let avg = if profile_nodes.is_empty() {
                    let mut avg = vec![0.0; sref.len()];
                    solver
                        .storage()
                        .average_strategy(*sref, sref.index, &mut avg);
                    avg
                } else {
                    solver.average_strategy_at(profile_nodes[sref.index as usize])
                };
                *bytes = quantize_probs(&avg);
            });
            for (sref, bytes) in batch {
                writer.strategy(sref.index, &bytes)?;
            }
            start = end;
        }

        // Only packed values survive this pass; reaches/values are path-local.
        let slots: Vec<_> = (0..tree.storage_refs.len())
            .map(|_| parking_lot::Mutex::new(None::<(f32, Vec<u8>)>))
            .collect();
        solver.visit_expected_values(|id, reach, per_hand, _avg| {
            if mode == SolStreets::NoRivers && streets[id as usize] == Street::River {
                return;
            }
            let node = tree.node(id);
            let mut per_node =
                Vec::with_capacity(per_hand[Player::P0].len() + per_hand[Player::P1].len());
            for player in Player::BOTH {
                let compatible = compatible_reach(
                    &solver.game().evaluator.hands,
                    player,
                    reach[player.opponent()],
                );
                let offset = ev_offset[player] as f32;
                per_node.extend(
                    per_hand[player]
                        .iter()
                        .zip(&compatible)
                        .zip(reach[player])
                        .map(|((&value, &facing), &here)| {
                            if here > 0.0 && facing > 0.0 {
                                value / facing + offset
                            } else {
                                0.0
                            }
                        }),
                );
            }
            *slots[node.aux as usize].lock() = Some(quantize_values(&per_node));
        });
        for (sref, slot) in slots.into_iter().enumerate() {
            if let Some((scale, bytes)) = slot.into_inner() {
                writer.values(sref as u32, scale, &bytes)?;
            }
        }
        if mode == SolStreets::NoRivers
            && let Some(profile) = solver.profile()
        {
            for (sref, &node_id) in profile_nodes.iter().enumerate() {
                if streets[node_id as usize] != Street::River {
                    continue;
                }
                let lock = &profile.locks[sref];
                let incentive = &profile.incentives[sref];
                if lock.is_none() && incentive.is_none() {
                    continue;
                }
                writer.river_constraint(
                    sref as u32,
                    &crate::sol::RiverConstraintRef {
                        fixed: lock.as_ref().map(|lock| lock.fixed.as_slice()),
                        confidence: lock.as_ref().map(|lock| lock.confidence.as_slice()),
                        bonus: incentive.as_ref().map(|entry| entry.bonus.as_slice()),
                    },
                )?;
            }
        }
        writer.finish()
    };
    write().with_context(|| format!("writing {}", spec.path.display()))?;

    let size = std::fs::metadata(&spec.path).map(|m| m.len()).unwrap_or(0);
    diagnostics(Diagnostic::Written {
        path: spec.path.clone(),
        bytes: size,
        blocks: block_count,
        mode,
    });
    Ok(())
}

/// Contiguous sref interval; skipped streets cost no strategy elements.
/// An oversized node occupies a batch by itself.
fn strategy_batch_end(
    refs: &[hu_engine::StorageRef],
    stored: &[bool],
    start: usize,
    limit: usize,
) -> (usize, usize) {
    let mut end = start;
    let mut elements = 0;
    let mut count = 0;
    while end < refs.len() {
        if stored[end] {
            let len = refs[end].len();
            if count > 0 && len > limit.saturating_sub(elements) {
                break;
            }
            elements += len;
            count += 1;
        }
        end += 1;
    }
    (end, count)
}

// --- load (`inspect --sol`) -------------------------------------------------

/// A loaded `.sol` artifact: the stored tree and its viewer index, the
/// parsed config and payoff models (needed again to replay a history and
/// re-solve a river), the cached metadata, and everything [`SolProvider`]
/// needs to answer strategy queries against it.
pub struct LoadedSol {
    /// Stored tree and index; shared by loads with identical stored index
    /// checksums (see [`load_sol_sharing`]).
    pub game: Arc<IndexedTree>,
    pub config: PostflopConfig,
    index_checksum: [u8; 32],
    pub meta: SolMeta,
    pub profile: Option<crate::run::ProfileReport>,
    /// Normalized profile section from the artifact's identity config.
    pub profile_toml: Option<String>,
    pub mode: StreetsStored,
    /// Stored blocks keyed by `sref` (== the action node's `Node::aux`),
    /// read chunk by chunk on demand; strategies and per-hand values (OOP's
    /// hands then IP's, on the subgame-start basis) are dequantized per
    /// query.
    pub store: SolStore,
    pub board: Vec<Card>,
    pub river_iterations: u64,
    pub river_target: Option<f64>,
    pub nlh: (spot::Spot, crate::input::Settings<crate::input::Storage>),
}

impl LoadedSol {
    pub fn view(&self) -> TreeView<'_> {
        self.game.view()
    }

    /// Whether the artifact's mode stores blocks for `node`.
    pub fn is_stored(&self, node: NodeId) -> bool {
        self.game.tree.node(node).kind == NodeKind::Action
            && (self.mode == StreetsStored::Full
                || self.game.index.streets[node as usize] != Street::River)
    }

    /// Dequantized strategy at an action node, `None` when the mode does not
    /// store the node. A node the mode stores but the file lacks, or whose
    /// block has another shape, means the blocks do not belong to the tree.
    pub fn stored_strategy(&self, node: NodeId) -> Result<Option<Vec<f32>>> {
        if !self.is_stored(node) {
            return Ok(None);
        }
        let tree = &self.game.tree;
        let n = tree.node(node);
        let sref = tree.storage_ref(n);
        self.store
            .strategy(n.aux, sref.num_actions as usize, sref.num_hands as usize)
            .map_err(|e| mismatch(n.aux, e))?
            .map(Some)
            .ok_or_else(|| missing(n.aux))
    }

    /// Decode a stored strategy into caller-owned storage without allocating.
    /// Returns false for nodes omitted by the artifact's street mode.
    pub(crate) fn stored_strategy_into(&self, node: NodeId, out: &mut [f32]) -> Result<bool> {
        if !self.is_stored(node) {
            return Ok(false);
        }
        let tree = &self.game.tree;
        let n = tree.node(node);
        let sref = tree.storage_ref(n);
        self.store
            .strategy_into_slice(
                n.aux,
                sref.num_actions as usize,
                sref.num_hands as usize,
                out,
            )
            .map_err(|e| mismatch(n.aux, e))?
            .map(|_| true)
            .ok_or_else(|| missing(n.aux))
    }

    /// Dequantized per-hand values at a stored action node (OOP's support
    /// then IP's), `None` when the mode does not store the node.
    pub fn stored_values(&self, node: NodeId) -> Result<Option<Vec<f32>>> {
        if !self.is_stored(node) {
            return Ok(None);
        }
        let hands = &self.game.index.hands;
        let aux = self.game.tree.node(node).aux;
        self.store
            .values(aux, hands.len(Player::P0) + hands.len(Player::P1))
            .map_err(|e| mismatch(aux, e))?
            .map(Some)
            .ok_or_else(|| missing(aux))
    }
}

fn missing(sref: u32) -> anyhow::Error {
    anyhow!(crate::sol::SolError::Malformed("missing stored block")).context(format!(
        "artifact does not match its stored tree: no stored block for sref {sref}"
    ))
}

fn mismatch(sref: u32, error: crate::sol::SolError) -> anyhow::Error {
    match error {
        error @ crate::sol::SolError::Truncated { .. } => anyhow!(error).context(format!(
            "artifact block for sref {sref} does not match its node's shape"
        )),
        other => other.into(),
    }
}

/// Opens and verifies a `.sol` artifact: `SolReader::open` verifies the
/// header, metadata and directory (including the header hash against the
/// embedded config text) -> parse the embedded common-input P1 spot ->
/// decode the stored tree and index -> verify the tree size and the
/// mode-implied stored node count against the metadata. Blocks are read on
/// demand; each read checks its chunk hash, that the node is present and
/// that the block matches the node's shape.
pub fn load_sol(
    path: &Path,
    river_iterations: u64,
    river_target: Option<f64>,
) -> Result<LoadedSol> {
    load(
        path,
        SolReader::open(path),
        river_iterations,
        river_target,
        None,
    )
}

pub(crate) fn load_verified_base(path: &Path, file: std::fs::File) -> Result<LoadedSol> {
    load(path, SolReader::from_file(file), 0, None, None)
}

/// [`load_sol`] without river re-solves that reuses `other`'s tree and index
/// when stored index checksums and config-derived supports, root ranges and
/// starting street match. The right index frame is still verified.
pub fn load_sol_sharing(path: &Path, other: &LoadedSol) -> Result<LoadedSol> {
    load(path, SolReader::open(path), 0, None, Some(other))
}

fn load(
    path: &Path,
    reader: Result<SolReader, crate::sol::SolError>,
    river_iterations: u64,
    river_target: Option<f64>,
    share: Option<&LoadedSol>,
) -> Result<LoadedSol> {
    let context = || format!("reading {}", path.display());
    let mut reader = reader.with_context(context)?;
    let metadata = reader.metadata().clone();

    spot::require_artifact_config(&metadata.config_toml)?;
    let p = crate::prepare::prepare_artifact(
        &metadata.config_toml,
        Path::new("embedded.toml"),
        &metadata.meta.storage,
    )
    .map_err(crate::sol::SolError::Config)?;
    let pf_config = p.config;
    let nlh = (p.spot, p.settings);
    let profile_toml = if nlh.0.profile.is_some() {
        let mut document: toml_edit::DocumentMut = metadata.config_toml.parse()?;
        let keys: Vec<_> = document.iter().map(|(key, _)| key.to_owned()).collect();
        for key in keys {
            if key != "profile" {
                document.remove(&key);
            }
        }
        Some(document.to_string())
    } else {
        None
    };
    let board_cards = pf_config.board.clone();
    let index_checksum = reader.index_checksum();
    let profile = reader.profile().cloned();
    // The stream stores tree/viewer fields, but support and root ranges are
    // reconstructed from config. Equal frame bytes alone cannot share those.
    let hands = crate::PostflopHands::new(&pf_config.board, &pf_config.ranges);
    let root_ranges = crate::postflop::root_ranges(&pf_config, &hands);

    let game = match share.filter(|other| {
        other.index_checksum == index_checksum
            && other.config.board.len() == pf_config.board.len()
            && Player::BOTH.into_iter().all(|seat| {
                other.game.index.hands.combos(seat) == hands.combos(seat)
                    && other.game.index.root_ranges[seat] == root_ranges[seat]
            })
    }) {
        Some(other) => {
            reader.verify_index().with_context(context)?;
            Arc::clone(&other.game)
        }
        None => Arc::new(
            reader
                .read_index(|stream| {
                    crate::index::read_index(stream, &pf_config, metadata.tree_nodes)
                })
                .with_context(context)?,
        ),
    };

    let tree = &game.tree;
    let expected = tree
        .nodes
        .iter()
        .zip(&game.index.streets)
        .filter(|(node, street)| {
            node.kind == NodeKind::Action
                && (metadata.mode == StreetsStored::Full || **street != Street::River)
        })
        .count();
    if metadata.tree_nodes != tree.nodes.len() as u64 || metadata.stored_nodes != expected as u64 {
        return Err(crate::sol::SolError::Malformed(
            "stored tree metadata mismatch",
        ))
        .with_context(|| {
            format!(
                "artifact does not match its stored tree: {} node(s) with {} stored vs {} \
                 stored-tree node(s) with {} expected action node(s) for mode {:?}",
                metadata.tree_nodes,
                metadata.stored_nodes,
                tree.nodes.len(),
                expected,
                metadata.mode,
            )
        });
    }

    Ok(LoadedSol {
        game,
        config: pf_config,
        index_checksum,
        meta: metadata.meta,
        profile,
        profile_toml,
        mode: metadata.mode,
        store: reader.into_store(),
        board: board_cards,
        river_iterations,
        river_target,
        nlh,
    })
}

/// Product artifact diagnostics; callers choose their display destination.
pub enum Diagnostic {
    RiverFull,
    Written {
        path: PathBuf,
        bytes: u64,
        blocks: usize,
        mode: SolStreets,
    },
    RiverStart {
        history: String,
        iterations: u64,
    },
    RiverDone {
        iterations: u64,
        secs: f64,
        nash_conv: f64,
    },
}
/// Root values from a live solve or from artifact export metadata.
pub struct EvSummary {
    pub ev: [f64; 2],
    pub expl: [f64; 2],
    pub nash_conv: f64,
    pub iterations: u64,
    pub at_export: bool,
}

// --- strategy-source seam ---------------------------------------------------

/// Source of average strategies and typed root values for `inspect`'s
/// REPL, abstracting over "a live in-process solve" ([`crate::queries::LiveProvider`]) and
/// "a loaded `.sol` artifact, re-solving river subgames lazily"
/// ([`SolProvider`]) so `inspect.rs`'s `Repl` has exactly one code path for
/// both.
pub trait StrategyProvider {
    /// Normalized A*H action-major average strategy at an Action node.
    fn average_strategy(&mut self, node: NodeId) -> Result<Vec<f32>>;
    /// Root values and whether they describe the original artifact export.
    fn ev_summary(&self) -> EvSummary;
}

/// A cached river re-solve: the fresh subgame's own solver, plus the map
/// from trunk node ids (rooted at the river-entry node) to this subgame's
/// node ids (from `hu_engine::pair_subtrees`), needed to translate a query
/// against the trunk into a query against the re-solved subgame.
struct RiverSolve {
    solver: RiverSolver,
    map: HashMap<NodeId, NodeId>,
}

enum RiverSolver {
    F32(Solver<PostflopEvaluator, F32Storage>),
    I16(Solver<PostflopEvaluator, I16Storage>),
    Mixed(Solver<PostflopEvaluator, MixedStorage>),
}

impl RiverSolver {
    fn game(&self) -> &hu_engine::CompiledGame<PostflopEvaluator> {
        match self {
            Self::F32(s) => s.game(),
            Self::I16(s) => s.game(),
            Self::Mixed(s) => s.game(),
        }
    }
    fn average_strategy_at(&self, node: NodeId) -> Vec<f32> {
        match self {
            Self::F32(solver) => solver.average_strategy_at(node),
            Self::I16(solver) => solver.average_strategy_at(node),
            Self::Mixed(solver) => solver.average_strategy_at(node),
        }
    }
    fn visit_expected_values<R>(&self, record: R)
    where
        R: Fn(NodeId, PerPlayer<&[f32]>, PerPlayer<&[f32]>, &[f32]) + Sync,
    {
        match self {
            Self::F32(solver) => solver.visit_expected_values(record),
            Self::I16(solver) => solver.visit_expected_values(record),
            Self::Mixed(solver) => solver.visit_expected_values(record),
        }
    }
}

/// Serves strategies from a loaded `.sol` artifact: a stored block is
/// dequantized directly (this covers every non-river node always, and every
/// node at all in `Full` mode); a river node with no stored block (`NoRivers`
/// mode) triggers a lazy re-solve of its whole river-entry subtree the first
/// time any node in it is queried, cached by entry node thereafter.
///
/// Dequantization happens fresh on every call rather than being cached: it's
/// a single pass over `num_actions * num_hands` `u16`s (at most a few
/// thousand elements even for a full 1,326-combo river node), cheap enough
/// next to a REPL's human-paced query rate that a `HashMap<NodeId, Vec<f32>>`
/// cache would only add bookkeeping for no measurable benefit.
pub struct SolProvider<'a> {
    loaded: &'a LoadedSol,
    river_solves: HashMap<NodeId, RiverSolve>,
    diagnostics: Box<dyn FnMut(Diagnostic) + 'a>,
}

impl<'a> SolProvider<'a> {
    /// Create a query source with caller-owned diagnostic rendering.
    pub fn new(loaded: &'a LoadedSol, diagnostics: Box<dyn FnMut(Diagnostic) + 'a>) -> Self {
        SolProvider {
            loaded,
            river_solves: HashMap::new(),
            diagnostics,
        }
    }

    /// The river-entry ancestor of a river-street node: walks parents
    /// upward while they stay on the river street, stopping at the highest
    /// such node (whose parent is the chance node that dealt the river, or
    /// -- for a river-start artifact, forced to `Full` mode so this path is
    /// never actually taken -- the tree root). If `node` itself has no
    /// river-street parent, it IS the entry.
    pub(crate) fn river_entry_for(&self, node: NodeId) -> NodeId {
        let streets = &self.loaded.game.index.streets;
        let parents = &self.loaded.game.index.parents;
        let mut cur = node;
        loop {
            let parent = parents[cur as usize];
            if parent == NodeId::MAX || streets[parent as usize] != Street::River {
                return cur;
            }
            cur = parent;
        }
    }

    /// Re-solves the river subgame rooted at `entry` and caches it: replays
    /// `entry`'s history against the trunk config to get the completed
    /// board/pot/stack, reconstructs both players' reach at `entry` from the
    /// trunk's stored (non-river, hence always present) blocks, builds and
    /// solves a fresh river-only subgame, and pairs its tree against the
    /// trunk's subtree so later queries can translate node ids.
    fn solve_river(&mut self, entry: NodeId) -> Result<()> {
        let loaded = self.loaded;
        let trunk_tree = &loaded.game.tree;
        if entry == 0 {
            bail!("the river-entry node is the root, which a river-start artifact stores");
        }
        if loaded.river_iterations == 0
            || loaded
                .river_target
                .is_some_and(|target| !target.is_finite() || target < 0.0)
        {
            return Err(spot::SpotError::new(
                spot::Code::NLH003,
                "river re-solve",
                "river iterations must be positive and river target finite and non-negative",
            )
            .into());
        }
        let history = loaded.view().history(entry);

        let root_ranges = &loaded.game.index.root_ranges;
        let root_slices = PerPlayer::new(
            root_ranges[Player::P0].as_slice(),
            root_ranges[Player::P1].as_slice(),
        );
        let mut failure = None;
        let path = hu_engine::path_from_root(&loaded.game.index.parents, entry);
        let reach = reach_on_path(trunk_tree, root_slices, &path, |_id, sref, out| {
            // Every strict ancestor of a river-entry node is non-river by
            // construction, so its block is always present regardless of
            // `loaded.mode`; `load_sol` verified the stored set.
            match loaded.store.strategy(
                sref.index,
                sref.num_actions as usize,
                sref.num_hands as usize,
            ) {
                Ok(Some(probs)) => out.copy_from_slice(&probs),
                Ok(None) => failure = Some(missing(sref.index)),
                Err(error) => failure = Some(mismatch(sref.index, error)),
            }
        });
        if let Some(error) = failure {
            return Err(error);
        }

        // Reject lines whose reach is too small to build a stable subgame.
        for p in Player::BOTH {
            if !reach[p].iter().any(|&r| r > 1e-9) {
                bail!(
                    "cannot re-solve river at {history:?}: no hand for {} has \
                     reach greater than 1e-9",
                    if p == Player::P0 { "oop" } else { "ip" },
                );
            }
        }

        let internal_history = crate::prepare::internal_history(&history, loaded.config.scale)
            .with_context(|| format!("invalid action label in river history {history:?}"))?;
        let state = river_entry_state(&loaded.config, &internal_history)
            .with_context(|| format!("replaying history {history:?} for river entry {entry}"))?;
        let sub_cfg = river_resolve_config(&loaded.config, &state, &reach);

        (self.diagnostics)(Diagnostic::RiverStart {
            history: history.clone(),
            iterations: loaded.river_iterations,
        });
        let start = Instant::now();
        // The synthetic river tree starts after both players' sunk wagers.
        // Rebind the v1 payoff to their actual stacks at this entry, keeping
        // folded table players and the outside field unchanged.
        let mut spot = loaded.nlh.0.clone();
        let spent = loaded.config.effective_stack.0 - state.effective_stack.0;
        for player in [&spot.context.oop, &spot.context.ip] {
            let seat = &mut spot.context.seats[player.as_ref().expect("P1 player").seat.index()];
            seat.remaining_stack.0 -= spent as u64;
            seat.total_contribution.0 += spent as u64;
        }
        spot.context.pot.0 = state.pot.0 as u64;
        spot.context.effective_stack = Some(nlh::MwChips(state.effective_stack.0 as u64));
        let payoff = crate::input::NlhPayoff::new(&spot)?;
        let sub_game = build_river_game(&sub_cfg, payoff.pipeline(), &history)?;
        let rs = match loaded.nlh.1.solver.storage {
            crate::input::Storage::F32 => resolve_river::<F32Storage>(
                loaded,
                sub_game.game,
                &sub_cfg.board,
                entry,
                start,
                RiverSolver::F32,
                &mut self.diagnostics,
            )?,
            crate::input::Storage::I16 => resolve_river::<I16Storage>(
                loaded,
                sub_game.game,
                &sub_cfg.board,
                entry,
                start,
                RiverSolver::I16,
                &mut self.diagnostics,
            )?,
            crate::input::Storage::I16F32Avg => resolve_river::<MixedStorage>(
                loaded,
                sub_game.game,
                &sub_cfg.board,
                entry,
                start,
                RiverSolver::Mixed,
                &mut self.diagnostics,
            )?,
        };
        self.river_solves.insert(entry, rs);
        Ok(())
    }

    /// The cached re-solve of an unstored river node's subtree, solving it on
    /// first use, and the node's id in that subgame.
    fn river_subgame(&mut self, node: NodeId) -> Result<(&RiverSolve, NodeId)> {
        if self.loaded.game.index.streets[node as usize] != Street::River {
            bail!(
                "artifact does not match its stored tree: no stored block for non-river node {node}"
            );
        }
        let entry = self.river_entry_for(node);
        if !self.river_solves.contains_key(&entry) {
            self.solve_river(entry)?;
        }
        let rs = &self.river_solves[&entry];
        let sub_node = *rs.map.get(&node).ok_or_else(|| {
            anyhow!("node {node} not found in the re-solved river subtree for entry {entry}")
        })?;
        Ok((rs, sub_node))
    }

    /// Per-hand values at an action node, OOP's support then IP's, on the
    /// subgame-start basis of the stored blocks: the stored block, or for an
    /// unstored river node the values of its re-solved river subgame. Hands
    /// the re-solve does not reach are zero, as in a stored block.
    pub fn values(&mut self, node: NodeId) -> Result<Vec<f32>> {
        let loaded = self.loaded;
        if loaded.game.tree.node(node).kind != NodeKind::Action {
            bail!("node {node} is not an action node");
        }
        if let Some(values) = loaded.stored_values(node)? {
            return Ok(values);
        }
        Ok(self
            .river_values(&[node])?
            .remove(&node)
            .expect("requested river values"))
    }

    /// Evaluate one river subtree from its entry, recording only requested
    /// nodes. Starting at the entry preserves the original reach of each node.
    pub(crate) fn river_values(&mut self, nodes: &[NodeId]) -> Result<HashMap<NodeId, Vec<f32>>> {
        let Some(&first) = nodes.first() else {
            return Ok(HashMap::new());
        };
        let loaded = self.loaded;
        // The re-solve's payoff keeps the trunk's baseline, so its values
        // differ from the trunk's only by the trunk's offset to the start.
        let offset = crate::input::NlhPayoff::new(&loaded.nlh.0)?.ev_offset();
        let entry = self.river_entry_for(first);
        let (rs, _) = self.river_subgame(first)?;
        let mut requested = HashMap::with_capacity(nodes.len());
        for &node in nodes {
            let sub_node = *rs.map.get(&node).ok_or_else(|| {
                anyhow!("node {node} not found in the re-solved river subtree for entry {entry}")
            })?;
            requested.insert(sub_node, node);
        }

        let sub_hands = &rs.solver.game().evaluator.hands;
        let trunk_hands = &loaded.game.index.hands;
        let trunk_dim = trunk_hands.len(Player::P0) + trunk_hands.len(Player::P1);
        let trunk_indices = |player, base| {
            sub_hands
                .combos(player)
                .iter()
                .map(|&global| {
                    let local = trunk_hands
                        .local(player, global as usize)
                        .ok_or_else(|| anyhow!("river support is outside parent range"))?;
                    Ok(base + local)
                })
                .collect::<Result<Vec<_>>>()
        };
        let indices = PerPlayer::new(
            trunk_indices(Player::P0, 0)?,
            trunk_indices(Player::P1, trunk_hands.len(Player::P0))?,
        );
        let found = parking_lot::Mutex::new(HashMap::with_capacity(requested.len()));
        rs.solver
            .visit_expected_values(|id, reach, per_hand, _avg| {
                let Some(&node) = requested.get(&id) else {
                    return;
                };
                let mut values = vec![0.0; trunk_dim];
                for player in Player::BOTH {
                    let facing = compatible_reach(sub_hands, player, reach[player.opponent()]);
                    for (hand, &index) in indices[player].iter().enumerate() {
                        if reach[player][hand] > 0.0 && facing[hand] > 0.0 {
                            values[index] =
                                per_hand[player][hand] / facing[hand] + offset[player] as f32;
                        }
                    }
                }
                found.lock().insert(node, values);
            });
        let found = found.into_inner();
        if found.len() != requested.len() {
            let node = nodes
                .iter()
                .find(|node| !found.contains_key(node))
                .expect("unrecorded node");
            bail!("the river re-solve produced no values for node {node}");
        }
        Ok(found)
    }
}

fn build_river_game(
    config: &PostflopConfig,
    pipeline: crate::game::PayoffPipeline<'_>,
    history: &str,
) -> Result<crate::PostflopGame> {
    crate::try_build_postflop_game(config, pipeline).map_err(|error| match error {
        crate::TreeBuildError::NoCompatibleMass => anyhow!(error).context(format!(
            "cannot re-solve river at {history:?}: reaching ranges have no compatible hand-pair mass at numeric precision"
        )),
        error => anyhow!(error).context(format!("building river re-solve at {history:?}")),
    })
}

fn resolve_river<S: Storage>(
    loaded: &LoadedSol,
    mut game: hu_engine::CompiledGame<PostflopEvaluator>,
    board: &[nlh::Card],
    entry: NodeId,
    start: Instant,
    wrap: impl FnOnce(Solver<PostflopEvaluator, S>) -> RiverSolver,
    diagnostics: &mut dyn FnMut(Diagnostic),
) -> Result<RiverSolve> {
    let map: HashMap<NodeId, NodeId> = pair_subtrees(&loaded.game.tree, entry, &game.tree, 0)
        .context("river re-solve produced a structurally different subtree")?
        .into_iter()
        .collect();
    let mut profile = None;
    let mut space = None;
    for (&parent_id, &sub_id) in &map {
        let parent_node = loaded.game.tree.node(parent_id);
        if parent_node.kind != NodeKind::Action {
            continue;
        }
        let Some(saved) = loaded.store.river_constraint(parent_node.aux)? else {
            continue;
        };
        let profile = profile.get_or_insert_with(|| hu_engine::Profile {
            locks: vec![None; game.tree.storage_refs.len()],
            incentives: vec![None; game.tree.storage_refs.len()],
        });
        let space = *space.get_or_insert_with(|| game.evaluator.register_profile_board(board));
        let sub_node = game.tree.node(sub_id);
        let parent_hands = &loaded.game.index.hands;
        let sub_hands = &game.evaluator.hands;
        let player = parent_node.player;
        let parent_len = parent_hands.len(player);
        let sub_len = sub_hands.len(player);
        let actions = parent_node.num_children as usize;
        let hand_map: Vec<usize> = sub_hands
            .combos(player)
            .iter()
            .map(|&global| {
                parent_hands
                    .local(player, global as usize)
                    .ok_or_else(|| anyhow!("river support is outside parent range"))
            })
            .collect::<Result<_>>()?;
        let remap = |values: &[f32], rows: usize| -> Result<Vec<f32>> {
            if values.len() != rows * parent_len {
                bail!("river constraint has invalid dimensions");
            }
            let mut result = Vec::with_capacity(rows * sub_len);
            for a in 0..rows {
                result.extend(hand_map.iter().map(|&h| values[a * parent_len + h]));
            }
            Ok(result)
        };
        match (saved.fixed, saved.confidence) {
            (Some(fixed), Some(confidence)) => {
                profile.locks[sub_node.aux as usize] = Some(hu_engine::NodeLock {
                    fixed: remap(&fixed, actions)?,
                    confidence: remap(&confidence, 1)?,
                });
            }
            (None, None) => {}
            _ => bail!("river constraint has incomplete lock"),
        }
        if let Some(bonus) = saved.bonus {
            profile.incentives[sub_node.aux as usize] = Some(hu_engine::NodeIncentive {
                bonus: remap(&bonus, actions)?,
                space,
            });
        }
    }
    let settings = &loaded.nlh.1;
    let schedule = crate::run::schedule(&settings.solver.algorithm);
    let mut solver =
        Solver::<PostflopEvaluator, S>::new(game, schedule, Some(loaded.river_iterations));
    if let Some(profile) = profile {
        solver
            .set_profile(profile)
            .context("invalid river constraint")?;
    }
    solver.set_cfr_precision(settings.solver.cfr_precision);
    solver.set_par(hu_engine::ParConfig {
        chance_depth: settings.solver.parallel.chance_depth,
        min_children: settings.solver.parallel.min_children,
    });
    let mut done = 0u64;
    while done < loaded.river_iterations {
        let chunk = 100.min(loaded.river_iterations - done);
        solver.run(chunk);
        done += chunk;
        if let Some(target) = loaded.river_target {
            let expl = solver.exploitability();
            if expl[Player::P0] + expl[Player::P1] < target {
                break;
            }
        }
    }
    let expl = solver.exploitability();
    let nash_conv = expl[Player::P0] + expl[Player::P1];
    diagnostics(Diagnostic::RiverDone {
        iterations: solver.iteration(),
        secs: start.elapsed().as_secs_f64(),
        nash_conv,
    });

    Ok(RiverSolve {
        solver: wrap(solver),
        map,
    })
}

impl StrategyProvider for SolProvider<'_> {
    fn average_strategy(&mut self, node: NodeId) -> Result<Vec<f32>> {
        let loaded = self.loaded;
        let tree = &loaded.game.tree;
        let n = tree.node(node);
        if n.kind != NodeKind::Action {
            bail!("node {node} is not an action node");
        }
        if let Some(avg) = loaded.stored_strategy(node)? {
            return Ok(avg);
        }
        let sref = tree.storage_ref(n);
        let (rs, sub_node) = self.river_subgame(node)?;
        let sub_avg = rs.solver.average_strategy_at(sub_node);
        let sub_hands = &rs.solver.game().evaluator.hands;
        let trunk_hands = &loaded.game.index.hands;
        let mut avg = vec![
            1.0 / sref.num_actions as f32;
            sref.num_actions as usize * sref.num_hands as usize
        ];
        // A hand absent from the river support still has a defined hard lock.
        // Fill that fallback before overriding reachable hands from the solve.
        if let Some(saved) = loaded.store.river_constraint(n.aux)?
            && let (Some(fixed), Some(confidence)) = (saved.fixed, saved.confidence)
        {
            let hands = sref.num_hands as usize;
            let actions = sref.num_actions as usize;
            if fixed.len() != actions * hands || confidence.len() != hands {
                bail!("river constraint has invalid dimensions");
            }
            for (h, &c) in confidence.iter().enumerate() {
                if c != 1.0 {
                    continue;
                }
                let mut sum = 0.0;
                let mut free = 0;
                for a in 0..actions {
                    let value = fixed[a * hands + h];
                    if value.is_nan() {
                        free += 1;
                    } else {
                        sum += value;
                    }
                }
                for a in 0..actions {
                    let value = fixed[a * hands + h];
                    avg[a * hands + h] = if value.is_nan() {
                        (1.0 - sum).max(0.0) / free as f32
                    } else {
                        value
                    };
                }
            }
        }
        for (i, &global) in sub_hands.combos(n.player).iter().enumerate() {
            let j = trunk_hands
                .local(n.player, global as usize)
                .ok_or_else(|| anyhow!("river support is outside parent range"))?;
            for a in 0..sref.num_actions as usize {
                avg[a * sref.num_hands as usize + j] = sub_avg[a * sub_hands.len(n.player) + i];
            }
        }
        Ok(avg)
    }

    fn ev_summary(&self) -> EvSummary {
        let m = &self.loaded.meta;
        EvSummary {
            ev: m.ev,
            expl: m.expl,
            nash_conv: m.nash_conv,
            iterations: m.iterations,
            at_export: true,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::build_postflop_game;
    use crate::game::{PayoffPipeline, UtilityModel};
    use crate::node_streets;
    use crate::sol::{dequantize_values, read_sol};
    use hu_engine::{I16Storage, parent_array};
    use std::collections::HashSet;
    use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};

    static COUNTER: AtomicU64 = AtomicU64::new(0);
    #[test]
    fn no_rivers_replays_profile_and_frozen_ancestors_without_base_file() {
        use crate::run::{RunRequest, run};
        use std::time::Duration;
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("spot.toml");
        let raw = r#"
schema = "solvers.nlh/v1"
[table]
players = 2
stack = 21
[spot]
line = "BTN c, BB x / BB x, BTN x"
board = "2s 7s Ks 4s"
[ranges]
BB = "AcKd,AhAd"
BTN = "QhQd,JhJd,ThTd"
[tree]
script = "turn { checkdown } river { replace bet [50%] } river when aggressions >= 1 { remove raise }"
[solver]
storage = "f32"
iso_merging = true
[solver.stop]
max_iterations = 5000
check_every = 100
[run]
memory = "1GiB"
threads = 1
"#;
        let cancel = AtomicBool::new(false);
        let execute = |input: &str, name: &str| {
            let p = crate::prepare::prepare(input, &path).unwrap();
            let checkpoint = dir.path().join(format!("{name}.ckpt"));
            let solution = dir.path().join(format!("{name}.sol"));
            let summary = run(
                RunRequest {
                    prepared: &p,
                    checkpoint: &checkpoint,
                    solution: &solution,
                    state: None,
                    evaluation_history: Vec::new(),
                    elapsed_before: Duration::ZERO,
                    cancel: &cancel,
                },
                &mut |_| Ok(()),
                &mut |_| {},
            )
            .unwrap();
            (solution, summary)
        };
        let (base_path, _) = execute(raw, "base");
        let input = format!(
            r#"{raw}
[profile]
freeze_upstream = {{ solution = '{}' }}
[[profile.lock]]
node = 'xx[?]x'
hands = 'QQ'
strategy = {{ check = 0.3 }}
[[profile.lock]]
node = 'xx[?]x'
hands = 'JJ'
strategy = {{ check = 0.4, '1' = 0.6 }}
confidence = 0.5
[[profile.incentive]]
node = 'xx[?]x'
category = 'secondpair'
action = 'check'
bb = -2.0
[[profile.frequency]]
node = 'xx[?]x'
hands = 'TT'
action = 'check'
target = 1.0
"#,
            base_path.to_string_lossy().replace('\\', "/")
        );
        let (full_path, full_summary) = execute(&input, "full");
        let small_input = format!("{input}\n[output]\nsolution_streets='no-rivers'\n");
        let (small_path, small_summary) = execute(&small_input, "small");
        let incentive_input = input.split("[[profile.frequency]]").next().unwrap();
        let neutral_input = input.split("[[profile.incentive]]").next().unwrap();
        let (incentive_path, _) = execute(
            &format!("{incentive_input}\n[output]\nsolution_streets='no-rivers'\n"),
            "incentive",
        );
        let (neutral_path, _) = execute(
            &format!("{neutral_input}\n[output]\nsolution_streets='no-rivers'\n"),
            "neutral",
        );
        let prepared = crate::prepare::prepare(&small_input, &path).unwrap();
        let checkpoint = dir.path().join("small.ckpt");
        let resumed_path = dir.path().join("resumed.sol");
        let state = crate::checkpoint::CheckpointReader::open(&checkpoint).unwrap();
        let resumed = run(
            RunRequest {
                prepared: &prepared,
                checkpoint: &checkpoint,
                solution: &resumed_path,
                state: Some(state),
                evaluation_history: Vec::new(),
                elapsed_before: Duration::ZERO,
                cancel: &cancel,
            },
            &mut |_| Ok(()),
            &mut |_| {},
        )
        .unwrap();
        assert_eq!(
            small_summary.frequencies[0].lambda,
            resumed.frequencies[0].lambda
        );
        assert!(!small_summary.frequencies.is_empty());
        assert_eq!(
            full_summary.frequencies.len(),
            small_summary.frequencies.len()
        );
        assert!(
            full_summary.nash_conv < 0.0001,
            "full NashConv: {}",
            full_summary.nash_conv
        );
        assert!(
            small_summary.nash_conv < 0.0001,
            "no-rivers NashConv: {}",
            small_summary.nash_conv
        );
        let base = load_sol(&base_path, 5000, None).unwrap();
        let full = load_sol(&full_path, 5000, None).unwrap();
        let small = load_sol(&small_path, 5000, None).unwrap();
        let resumed = load_sol(&resumed_path, 5000, None).unwrap();
        let incentive = load_sol(&incentive_path, 5000, None).unwrap();
        let neutral = load_sol(&neutral_path, 5000, None).unwrap();
        let mut incentive_provider = SolProvider::new(&incentive, Box::new(|_| {}));
        let mut neutral_provider = SolProvider::new(&neutral, Box::new(|_| {}));
        let mut resumed_provider = SolProvider::new(&resumed, Box::new(|_| {}));
        let entry = small.view().node_by_history("xx[3c]").unwrap();
        let child = small.view().node_by_history("xx[3c]x").unwrap();
        let base_avg = base.stored_strategy(entry).unwrap().unwrap();
        drop(base);
        std::fs::remove_file(&base_path).unwrap();
        let resumed_avg = resumed_provider.average_strategy(child).unwrap();
        let incentive_avg = incentive_provider.average_strategy(child).unwrap();
        let neutral_avg = neutral_provider.average_strategy(child).unwrap();
        let metric = small_summary
            .frequencies
            .iter()
            .find(|metric| metric.node == child)
            .unwrap();
        let achieved = metric.achieved.unwrap();
        assert!((achieved - 1.0).abs() < 0.02);
        assert!(metric.lambda > 1.0);
        let mut provider = SolProvider::new(&small, Box::new(|_| {}));
        assert_eq!(provider.average_strategy(child).unwrap(), resumed_avg);
        let frozen = provider.average_strategy(entry).unwrap();
        let sub = &provider.river_solves[&entry];
        let RiverSolver::F32(solver) = &sub.solver else {
            panic!("expected f32 solver")
        };
        let expl = solver.exploitability();
        let river_nash = expl[Player::P0] + expl[Player::P1];
        assert!(river_nash < 0.005, "river NashConv: {river_nash}");
        let player = small.game.tree.node(entry).player;
        for &global in sub.solver.game().evaluator.hands.combos(player) {
            let h = small
                .game
                .index
                .hands
                .local(player, global as usize)
                .unwrap();
            let hands = small.game.index.hands.len(player);
            for a in 0..small.game.tree.node(entry).num_children as usize {
                assert!((frozen[a * hands + h] - base_avg[a * hands + h]).abs() < 1e-5);
            }
        }
        let avg = provider.average_strategy(child).unwrap();
        let full_avg = full.stored_strategy(child).unwrap().unwrap();
        let node = small.game.tree.node(child);
        let hand_count = small.game.index.hands.len(node.player);
        let qq: nlh::Range = "QQ".parse().unwrap();
        let jj: nlh::Range = "JJ".parse().unwrap();
        let tt: nlh::Range = "TT".parse().unwrap();
        let mut frequency_sum = 0.0;
        let mut frequency_count = 0;
        let sub = &provider.river_solves[&entry];
        let mut checked = 0;
        let mut checked_soft = 0;
        for &global in sub.solver.game().evaluator.hands.combos(node.player) {
            let h = small
                .game
                .index
                .hands
                .local(node.player, global as usize)
                .unwrap();
            if qq.weight(global as usize) > 0.0 {
                assert!((avg[h] - 0.3).abs() < 1e-6);
                checked += 1;
            }
            if jj.weight(global as usize) > 0.0 {
                assert!((0.2..=0.7).contains(&avg[h]));
                assert!(neutral_avg[h] - incentive_avg[h] > 0.45);
                assert!((avg[h] - incentive_avg[h]).abs() < 0.02);
                checked_soft += 1;
            }
            if tt.weight(global as usize) > 0.0 {
                frequency_sum += avg[h];
                frequency_count += 1;
                assert!(avg[h] - incentive_avg[h] > 0.95);
                assert!((avg[h] - achieved as f32).abs() < 0.02);
            }
            for a in 0..node.num_children as usize {
                assert!((avg[a * hand_count + h] - full_avg[a * hand_count + h]).abs() < 0.02);
            }
        }
        assert!(checked > 0);
        assert!(checked_soft > 0);
        assert!(frequency_count > 0);
        assert!((frequency_sum / frequency_count as f32 - 1.0).abs() < 0.02);
    }

    #[test]
    fn river_rejects_mutually_incompatible_reaching_ranges() {
        let p = crate::prepare::prepare(TINY_RIVER_TOML, Path::new("test.toml")).unwrap();
        let hands = crate::PostflopHands::new(&p.config.board, &p.config.ranges);
        let combo = hands.combos(Player::P0)[0] as usize;
        let mut config = p.config.clone();
        for player in Player::BOTH {
            config.ranges[player] = nlh::Range::default();
            config.ranges[player].set_weight(combo, 1.0);
        }
        let error = match build_river_game(&config, p.payoff.pipeline(), "xx[9d]") {
            Ok(_) => panic!("overlapping ranges must not produce a river game"),
            Err(error) => error,
        };
        assert!(error.to_string().contains("cannot re-solve river"));
        assert!(error.to_string().contains("no compatible hand-pair mass"));
    }

    #[test]
    fn v1_river_resolve_uses_embedded_vanilla_and_i16() {
        let raw = r#"schema='solvers.nlh/v1'
[table]
players=2
stack=21
[spot]
line='BTN c, BB x / BB x, BTN x'
board='2s 7s Ks 2h'
[ranges]
BB='44,55'
BTN='33,66'
[tree]
script='turn { replace bet [75%] } river { replace bet [100%] } turn when aggressions >= 1 { remove raise } river when aggressions >= 1 { remove raise }'
[solver]
storage='i16'
iso_merging=false
[solver.algorithm]
schedule='vanilla'
[solver.parallel]
chance_depth=0
[solver.stop]
max_iterations=8
check_every=8
[output]
solution_streets='no-rivers'
[run]
threads=1
memory='1GiB'
"#;
        let p = crate::prepare::prepare(raw, Path::new("test.toml")).unwrap();
        let (solver, index, _, _) =
            crate::run::query::<I16Storage>(&p, None, None, &AtomicBool::new(false)).unwrap();
        let offset = p.payoff.ev_offset();
        let expl = solver.exploitability();
        let summary = RunSummary {
            stop_reason: None,
            iterations: 8,
            wall: std::time::Duration::ZERO,
            ev: crate::run::subgame_ev(crate::run::solver_ev(&solver), offset),
            expl_p0: expl[Player::P0],
            expl_p1: expl[Player::P1],
            nash_conv: expl[Player::P0] + expl[Player::P1],
            frequencies: Vec::new(),
            profile: None,
            solve_scope: None,
            lines: Vec::new(),
        };
        let temp = tempfile::tempdir().unwrap();
        let path = temp.path().join("test.sol");
        super::export_sol(
            &SolExportSpec {
                path: path.clone(),
                mode: SolStreets::NoRivers,
                config_toml: p.document.normalize(&crate::input::P1Sections).unwrap(),
                storage_name: "i16".into(),
            },
            &solver,
            &index,
            offset,
            Street::Turn,
            &summary,
            &mut |_| {},
        )
        .unwrap();
        let loaded = load_sol(&path, 8, None).unwrap();
        let entry = loaded.view().node_by_history("xr1.5c[9d]").unwrap();
        let mut provider = SolProvider::new(&loaded, Box::new(|_| {}));
        provider.average_strategy(entry).unwrap();
        let resolved = &provider.river_solves[&entry];
        assert!(matches!(resolved.solver, RiverSolver::I16(_)));
        // Independent symmetric cash reference: old chip utility expressed in
        // BB, with the embedded non-default vanilla schedule and i16 storage.
        struct BbUtility;
        impl UtilityModel for BbUtility {
            fn utility(&self, s: &PerPlayer<f64>) -> PerPlayer<f64> {
                s.map(|v| v / nlh::ChipScale::DEFAULT.chips_per_bb() as f64)
            }
            fn is_zero_sum_affine(&self) -> bool {
                true
            }
        }
        let root = &loaded.game.index.root_ranges;
        let reach = hu_engine::reach_at(
            &loaded.game.tree,
            PerPlayer::new(root[Player::P0].as_slice(), root[Player::P1].as_slice()),
            entry,
            |id, _, out| out.copy_from_slice(&provider.average_strategy(id).unwrap()),
        );
        let state = river_entry_state(&loaded.config, "xr1500c[9d]").unwrap();
        let cfg = river_resolve_config(&loaded.config, &state, &reach);
        let game = build_postflop_game(
            &cfg,
            PayoffPipeline {
                rake: &crate::game::NoRake,
                utility: &BbUtility,
            },
        );
        let mut reference =
            Solver::<_, I16Storage>::new(game.game, Box::new(hu_engine::Vanilla), Some(8));
        reference.set_par(hu_engine::ParConfig {
            chance_depth: 0,
            min_children: 12,
        });
        reference.run(8);
        for (trunk, sub) in provider.river_solves[&entry].map.clone() {
            if reference.game().tree.node(sub).kind == NodeKind::Action {
                assert_eq!(
                    provider.average_strategy(trunk).unwrap(),
                    reference.average_strategy_at(sub)
                );
            }
        }
    }

    fn export_sol<S: Storage>(
        spec: &SolExportSpec,
        solver: &Solver<PostflopEvaluator, S>,
        index: &GameIndex,
        start_street: Street,
        summary: &RunSummary,
    ) -> Result<()> {
        let internal = crate::run::solver_ev(solver);
        let offset = PerPlayer::new(
            summary.ev[Player::P0] - internal[Player::P0],
            summary.ev[Player::P1] - internal[Player::P1],
        );
        super::export_sol(
            spec,
            solver,
            index,
            offset,
            start_street,
            summary,
            &mut |_| {},
        )
    }

    fn temp_path(name: &str) -> PathBuf {
        let id = COUNTER.fetch_add(1, Ordering::Relaxed);
        std::env::temp_dir().join(format!(
            "cli-sol-test-{}-{}-{}",
            std::process::id(),
            id,
            name
        ))
    }

    /// Small turn-start config (board "2s 7s Ks 2h", ranges "44,55" vs
    /// "33,66", pot 2, stack 20, turn [2bb], river [100%], no raises),
    /// copied from `crates/hu-postflop/tests/viewer.rs`'s `small_turn_config`.
    /// The river is dealt after three turn lines: x-x, x-b-c and b-c.
    const TINY_TURN_TOML: &str = r#"
schema = "solvers.nlh/v1"
[table]
players = 2
stack = 21
[spot]
line = "BTN c, BB x / BB x, BTN x"
board = "2s 7s Ks 2h"
[ranges]
BB = "44,55"
BTN = "33,66"
[tree]
script = "turn { replace bet [2bb] } river { replace bet [100%] } turn when aggressions >= 1 { remove raise } river when aggressions >= 1 { remove raise }"
[solver.stop]
max_iterations = 32
check_every = 32
[run]
memory = "1GiB"
"#;

    /// River-start variant used to verify forced full-street export.
    const TINY_RIVER_TOML: &str = r#"
schema = "solvers.nlh/v1"
[table]
players = 2
stack = 21
[spot]
line = "BTN c, BB x / BB x, BTN x / BB x, BTN x"
board = "2s 7s Ks 2h 9d"
[ranges]
BB = "44,55"
BTN = "33,66"
[tree]
script = "river { replace bet [100%] } river when aggressions >= 1 { remove raise }"
[solver.stop]
max_iterations = 16
check_every = 16
[run]
memory = "1GiB"
"#;

    /// Builds and solves a common-input P1 fixture and returns everything
    /// `export_sol` needs. Uses the configured parallel `ParConfig`.
    /// Reductions run in fixed order; the streamed test checks identical
    /// payloads across one- and eight-thread pools.
    fn build_and_solve<S: Storage>(
        raw: &str,
        iterations: u64,
    ) -> (Solver<PostflopEvaluator, S>, GameIndex, Street, RunSummary) {
        let p = crate::prepare::prepare(raw, Path::new("test.toml"))
            .expect("parse common-input fixture");
        let start_street = p.document.spot.context.street;
        let ev_offset = p.payoff.ev_offset();
        let pf_game = build_postflop_game(&p.config, p.payoff.pipeline());
        let index = GameIndex::from_game(
            &pf_game.game,
            &pf_game.node_info,
            start_street,
            p.config.scale,
            p.config.chip_rounding,
        );
        let mut solver = Solver::<_, S>::new(
            pf_game.game,
            crate::run::schedule(&p.settings.solver.algorithm),
            Some(iterations),
        );
        solver.set_par(hu_engine::ParConfig {
            chance_depth: p.settings.solver.parallel.chance_depth,
            min_children: p.settings.solver.parallel.min_children,
        });
        let start = Instant::now();
        solver.run(iterations);
        let elapsed = start.elapsed();
        let expl = solver.exploitability();
        let nash_conv = expl[Player::P0] + expl[Player::P1];
        let summary = RunSummary {
            stop_reason: None,
            iterations: solver.iteration(),
            wall: elapsed,
            ev: crate::run::subgame_ev(crate::run::solver_ev(&solver), ev_offset),
            expl_p0: expl[Player::P0],
            expl_p1: expl[Player::P1],
            nash_conv,
            frequencies: Vec::new(),
            profile: None,
            solve_scope: None,
            lines: Vec::new(),
        };
        (solver, index, start_street, summary)
    }

    #[test]
    fn strategy_batches_bound_elements_and_skip_unstored_nodes() {
        let refs: Vec<_> = [3, 2, 99, 11, 2]
            .into_iter()
            .enumerate()
            .map(|(index, len)| hu_engine::StorageRef {
                offset: 0,
                num_actions: 1,
                num_hands: len,
                index: index as u32,
            })
            .collect();
        let stored = [true, true, false, true, true];
        assert_eq!(strategy_batch_end(&refs, &stored, 0, 5), (3, 2));
        assert_eq!(strategy_batch_end(&refs, &stored, 3, 5), (4, 1));
        assert_eq!(strategy_batch_end(&refs, &stored, 4, 5), (5, 1));
        assert_eq!(strategy_batch_end(&refs, &[false; 5], 0, 5), (5, 0));
        assert_eq!(strategy_batch_end(&refs, &stored, 0, 16), (4, 3));
    }

    #[test]
    fn streamed_strategies_match_ev_pass_and_whole_payload_bits() {
        fn check<S: Storage>(raw: &str, storage_name: &str) -> Vec<Vec<u8>> {
            let (solver, index, start_street, mut summary) = build_and_solve::<S>(raw, 3);
            summary.wall = std::time::Duration::ZERO;
            let tree = &solver.game().tree;
            let reference = parking_lot::Mutex::new(HashMap::new());
            solver.visit_expected_values(|id, _, _, avg| {
                let sref = tree.storage_ref(tree.node(id));
                let mut direct = vec![0.0; sref.len()];
                solver
                    .storage()
                    .average_strategy(sref, sref.index, &mut direct);
                assert_eq!(
                    avg.iter().map(|v| v.to_bits()).collect::<Vec<_>>(),
                    direct.iter().map(|v| v.to_bits()).collect::<Vec<_>>()
                );
                reference.lock().insert(sref.index, quantize_probs(avg));
            });
            let reference = reference.into_inner();
            let mut outputs = Vec::new();
            for mode in [SolStreets::Full, SolStreets::NoRivers] {
                let path = temp_path("streamed.sol");
                let spec = SolExportSpec {
                    path: path.clone(),
                    mode,
                    config_toml: raw.to_string(),
                    storage_name: storage_name.to_string(),
                };
                export_sol(&spec, &solver, &index, start_street, &summary).unwrap();
                let payload = read_sol(&path).unwrap();
                let streets = node_streets(tree, start_street);
                let expected: HashSet<_> = tree
                    .nodes
                    .iter()
                    .enumerate()
                    .filter(|(id, node)| {
                        node.kind == NodeKind::Action
                            && (mode == SolStreets::Full
                                || start_street == Street::River
                                || streets[*id] != Street::River)
                    })
                    .map(|(_, node)| node.aux)
                    .collect();
                assert_eq!(payload.blocks.len(), expected.len());
                assert_eq!(
                    payload
                        .values
                        .iter()
                        .map(|b| b.sref)
                        .collect::<HashSet<_>>(),
                    expected
                );
                assert!(payload.blocks.windows(2).all(|w| w[0].sref < w[1].sref));
                for block in &payload.blocks {
                    assert!(expected.contains(&block.sref));
                    assert_eq!(&block.probs, &reference[&block.sref]);
                }
                let bytes = std::fs::read(&path).unwrap();
                let whole_path = temp_path("whole.sol");
                crate::sol::write_sol(&whole_path, &payload).unwrap();
                assert_eq!(bytes, std::fs::read(&whole_path).unwrap());
                outputs.push(bytes);
                std::fs::remove_file(path).unwrap();
                std::fs::remove_file(whole_path).unwrap();
            }
            outputs
        }
        let mut reference = None;
        for threads in [1, 8] {
            let outputs = rayon::ThreadPoolBuilder::new()
                .num_threads(threads)
                .build()
                .unwrap()
                .install(|| {
                    let mut outputs = Vec::new();
                    for raw in [TINY_TURN_TOML, TINY_RIVER_TOML] {
                        outputs.extend(check::<F32Storage>(raw, "f32"));
                        outputs.extend(check::<I16Storage>(raw, "i16"));
                        outputs.extend(check::<MixedStorage>(raw, "i16-f32avg"));
                    }
                    outputs
                });
            if let Some(reference) = &reference {
                assert_eq!(
                    &outputs, reference,
                    "compressed bytes differ across threads"
                );
            }
            reference = Some(outputs);
        }
    }

    /// Covers both "round trip" and "`SolProvider` seam" test concerns in one
    /// function, sharing a single (expensive: this fixture's actual CFR
    /// solve is the dominant cost in this module's test suite, per
    /// `build_and_solve`'s doc comment) build+solve+export+load rather than
    /// repeating it once per concern:
    /// 1. every stored block dequantizes to within `1e-3` of the live
    ///    solver's own `average_strategy_at` at the same node, and river
    ///    action nodes have no stored block in `NoRivers` mode;
    /// 2. `SolProvider` serves a non-river node matching the live solver,
    ///    and a river-node query triggers a re-solve that returns a valid
    ///    (per-hand-normalized) strategy of the right shape, then caches it
    ///    (a second query to the same entry does not re-solve).

    #[test]
    fn round_trip_and_sol_provider_no_rivers_f32() {
        let (solver, index, start_street, summary) =
            build_and_solve::<F32Storage>(TINY_TURN_TOML, 32);
        let path = temp_path("roundtrip.sol");
        let spec = SolExportSpec {
            path: path.clone(),
            mode: SolStreets::NoRivers,
            config_toml: TINY_TURN_TOML.to_string(),
            storage_name: "f32".to_string(),
        };
        export_sol(&spec, &solver, &index, start_street, &summary).expect("export");

        let loaded = load_sol(&path, 64, None).expect("load");
        assert_eq!(loaded.mode, StreetsStored::NoRivers);

        // --- 1. round trip: every stored block matches the live solver ---
        let tree = &solver.game().tree;
        let streets = node_streets(tree, start_street);
        let mut river_node = None;
        let mut checked_any = false;
        for id in 0..tree.nodes.len() as NodeId {
            let node = tree.node(id);
            if node.kind != NodeKind::Action {
                continue;
            }
            let sref = tree.storage_ref(node);
            let stored = loaded
                .store
                .strategy(node.aux, sref.num_actions as usize, sref.num_hands as usize)
                .unwrap();
            if streets[id as usize] == Street::River {
                assert!(
                    stored.is_none(),
                    "river node {id} must have no stored block in NoRivers mode"
                );
                river_node.get_or_insert(id);
                continue;
            }
            let dequant = stored.unwrap_or_else(|| panic!("missing block for non-river node {id}"));
            let live = solver.average_strategy_at(id);
            for (a, b) in dequant.iter().zip(live.iter()) {
                assert!(
                    (a - b).abs() < 1e-3,
                    "node {id}: dequantized {a} vs live {b}"
                );
            }
            checked_any = true;
        }
        assert!(checked_any, "expected at least one non-river action node");
        let river_node = river_node.expect("fixture must have a river action node");

        let lock_error = crate::views::export_lock(&path, "all", None)
            .err()
            .expect("export lock requires one action node");
        assert!(lock_error.is::<crate::views::NodeSelectionError>());

        let full_path = temp_path("roundtrip-full.sol");
        let full_spec = SolExportSpec {
            path: full_path.clone(),
            mode: SolStreets::Full,
            ..spec
        };
        export_sol(&full_spec, &solver, &index, start_street, &summary).expect("full export");
        let comparison_error = crate::views::compare(&path, &full_path, true)
            .err()
            .expect("full and no-rivers artifacts cannot be compared");
        assert!(comparison_error.is::<crate::views::ComparisonMismatch>());
        let _ = std::fs::remove_file(full_path);

        // --- 2. SolProvider: non-river direct, river lazy-resolve+cache ---
        let mut provider = SolProvider::new(&loaded, Box::new(|_| {}));

        let sol_avg = provider.average_strategy(0).expect("root strategy");
        let live_avg = solver.average_strategy_at(0);
        for (a, b) in sol_avg.iter().zip(live_avg.iter()) {
            assert!((a - b).abs() < 1e-3, "root: sol {a} vs live {b}");
        }

        let strategy = provider
            .average_strategy(river_node)
            .expect("river re-solve strategy");
        let sref = tree.storage_ref(tree.node(river_node));
        assert_eq!(strategy.len(), sref.len());
        let num_hands = sref.num_hands as usize;
        let num_actions = sref.num_actions as usize;
        for h in 0..num_hands {
            let sum: f32 = (0..num_actions).map(|a| strategy[a * num_hands + h]).sum();
            assert!(
                (sum - 1.0).abs() < 1e-3,
                "hand {h} action probabilities should sum to 1, got {sum}"
            );
        }
        assert_eq!(provider.river_solves.len(), 1);

        // A second query into the same river-entry subtree must reuse the
        // cached re-solve, not trigger another one.
        let _ = provider
            .average_strategy(river_node)
            .expect("cached river strategy");
        assert_eq!(
            provider.river_solves.len(),
            1,
            "second query to the same entry must not re-solve"
        );

        let entry = provider.river_entry_for(river_node);
        let child = tree
            .children(entry)
            .find(|&id| tree.node(id).kind == NodeKind::Action)
            .expect("river entry has an action child");
        let grouped = provider.river_values(&[child, entry]).unwrap();
        assert_eq!(grouped[&entry], provider.values(entry).unwrap());
        assert_eq!(grouped[&child], provider.values(child).unwrap());
        let histories = [loaded.view().history(child), loaded.view().history(entry)];
        let rows = crate::views::export(
            &path,
            crate::views::ExportView::Decision,
            &histories,
            false,
            Some(crate::views::RiverResolve {
                iterations: 64,
                target: None,
            }),
        )
        .unwrap();
        let crate::views::ExportData::Decision(rows) = rows else {
            panic!("expected decision rows");
        };
        assert_eq!(rows.ev.first().unwrap().history, histories[0]);
        assert_eq!(rows.ev.last().unwrap().history, histories[1]);

        let payload = crate::sol::read_sol(&path).unwrap();
        let report = crate::views::compare(&path, &path, false).unwrap();
        assert_eq!(report.nodes, payload.blocks.len());
        assert_eq!(report.mean_strategy_l1, Some(0.0));
        assert_eq!(report.max_ev_delta, Some(0.0));

        // Rewrite valid frames with invalid node coverage or dimensions.
        // Matching tree checksums must not mask malformed strategy/value blocks.
        let invalid_path = temp_path("invalid-block.sol");
        for malformed in ["missing", "strategy shape", "value shape"] {
            let mut invalid = payload.clone();
            match malformed {
                "missing" => {
                    invalid.blocks.last_mut().unwrap().sref += 1;
                    invalid.values.last_mut().unwrap().sref += 1;
                }
                "strategy shape" => invalid.blocks.last_mut().unwrap().probs.extend([0, 0]),
                "value shape" => invalid.values.last_mut().unwrap().values.extend([0, 0]),
                _ => unreachable!(),
            }
            crate::sol::write_sol(&invalid_path, &invalid).unwrap();
            let error = crate::views::compare(&path, &invalid_path, false)
                .err()
                .expect("malformed blocks must fail comparison");
            if malformed == "missing" {
                assert!(
                    matches!(
                        error.downcast_ref::<crate::sol::SolError>(),
                        Some(crate::sol::SolError::Malformed("missing strategy block"))
                    ),
                    "{error:#}"
                );
            } else {
                assert!(
                    matches!(
                        error.downcast_ref::<crate::sol::SolError>(),
                        Some(crate::sol::SolError::Truncated { .. })
                    ),
                    "{malformed}: {error:#}"
                );
            }
        }
        let _ = std::fs::remove_file(&invalid_path);
        let _ = std::fs::remove_file(&path);
    }

    #[test]
    fn i16_export_dequantizes_to_valid_distributions() {
        let (solver, index, start_street, summary) =
            build_and_solve::<I16Storage>(TINY_TURN_TOML, 32);
        let path = temp_path("i16.sol");
        let spec = SolExportSpec {
            path: path.clone(),
            mode: SolStreets::NoRivers,
            config_toml: TINY_TURN_TOML.to_string(),
            storage_name: "i16".to_string(),
        };
        export_sol(&spec, &solver, &index, start_street, &summary).expect("export");

        let loaded = load_sol(&path, 64, None).expect("load");
        let tree = &solver.game().tree;
        let mut checked_any = false;
        for id in 0..tree.nodes.len() as NodeId {
            let node = tree.node(id);
            if node.kind != NodeKind::Action {
                continue;
            }
            let sref = tree.storage_ref(node);
            let num_hands = sref.num_hands as usize;
            let num_actions = sref.num_actions as usize;
            let Some(probs) = loaded
                .store
                .strategy(node.aux, num_actions, num_hands)
                .unwrap()
            else {
                continue;
            };
            for h in 0..num_hands {
                let sum: f32 = (0..num_actions).map(|a| probs[a * num_hands + h]).sum();
                assert!((sum - 1.0).abs() < 1e-3, "hand {h} column sum {sum}");
            }
            checked_any = true;
        }
        assert!(checked_any);
        let _ = std::fs::remove_file(&path);
    }

    #[test]
    fn full_mode_forced_on_river_start_config() {
        let (solver, index, start_street, summary) =
            build_and_solve::<F32Storage>(TINY_RIVER_TOML, 16);
        assert_eq!(start_street, Street::River);
        let path = temp_path("river-full.sol");
        // Deliberately request NoRivers: export_sol must force Full anyway.
        let spec = SolExportSpec {
            path: path.clone(),
            mode: SolStreets::NoRivers,
            config_toml: TINY_RIVER_TOML.to_string(),
            storage_name: "f32".to_string(),
        };
        export_sol(&spec, &solver, &index, start_street, &summary).expect("export");

        let loaded = load_sol(&path, 10, None).expect("load");
        assert_eq!(loaded.mode, StreetsStored::Full);

        let tree = &solver.game().tree;
        let mut checked_any = false;
        for id in 0..tree.nodes.len() as NodeId {
            let node = tree.node(id);
            if node.kind == NodeKind::Action {
                assert!(
                    loaded.stored_strategy(id).unwrap().is_some(),
                    "action node {id} must have a stored block in Full mode"
                );
                checked_any = true;
            }
        }
        assert!(checked_any);
        let _ = std::fs::remove_file(&path);
    }

    /// Validates the lazy river re-solve's *accuracy*, not just its shape:
    /// solves `TINY_TURN_TOML` tightly (3000 iterations, well past the point
    /// this tiny fixture's own `nash_conv` bottoms out) so the trunk's own
    /// average strategy at each river-entry node is a meaningful ground
    /// truth, exports `NoRivers`, then re-solves several river-entry
    /// subgames (via `SolProvider`, `river_iterations = 2000`,
    /// `river_target = Some(0.002)` -- a tight budget relative to this
    /// fixture's entry pots) and compares the result against the trunk's own
    /// `average_strategy_at` at the *same* node id (no trunk<->subtree
    /// mapping needed on the trunk side -- `SolProvider::average_strategy`
    /// already translates its answer back to trunk coordinates).
    ///
    /// As `crate::viewer`'s module doc spells out, a reach-weighted fresh
    /// subgame solve reproduces the trunk's river strategy only
    /// approximately: the trunk solved the whole game jointly, so its river
    /// strategy is correlated with every other river-entry node through the
    /// shared regret-matching/averaging dynamics, whereas the re-solve seeds
    /// each subgame independently from a snapshotted reach and solves it in
    /// isolation. The two agree in the limit of exact convergence (both are
    /// best responses to the same fixed opponent range) but not bit-for-bit
    /// at any finite iteration count -- and near-indifferent hands (multiple
    /// actions roughly tied in EV) can land on different points of the same
    /// equilibrium set between the two solves. So per-hand tolerance here is
    /// deliberately loose (0.15 absolute, and only for the acting player's
    /// hands with non-negligible reach at the node) while the tight,
    /// load-bearing assertion is the reach-weighted aggregate per action
    /// (0.03): a real bug (wrong reach reconstruction, a wrong trunk<->
    /// subtree node mapping) shows up as a large *aggregate* disagreement,
    /// not just a few wandering indifferent hands.
    ///
    /// Candidates are restricted to river-entry nodes whose acting-player
    /// reach vector has genuine per-hand **spread** (see the `candidates`
    /// loop below for the precise definition) -- a filter earned the hard
    /// way while tuning this test against the real fixture. This tiny
    /// config's root decision (turn check vs. bet) converges to an
    /// essentially pure "always check" for *every* hand after 3000
    /// iterations, so every river-entry node under the check-check line
    /// inherits identical reach for every hand regardless of which specific
    /// river card falls -- and that turns out to correlate with a genuine
    /// equilibrium tie at the river action itself (confirmed empirically:
    /// an isolated re-solve there reaches `nash_conv` on the order of
    /// `1e-8`, an essentially exact equilibrium of the *isolated* subgame,
    /// while still landing on a non-corner mixed strategy identical across
    /// every hand in the range -- only possible when the two actions are
    /// nearly exactly tied in EV). That is not "some hands wander," it's
    /// the whole node's decision being indeterminate: an artifact of this
    /// fixture's tiny two-rank-per-side ranges having no natural way to
    /// differentiate once the upstream decision doesn't depend on hand
    /// strength either, not a re-solve defect. Symmetrically, a node the
    /// trunk's average strategy essentially never reaches (e.g. anything
    /// under the root's `bet` line) has an all-but-empty reach vector (no
    /// two survivors to compute a spread from, so it's filtered out too).
    /// The re-solve rejects a seat whose reaches are all at most 1e-9.
    /// The one spread-passing line this fixture has (facing a turn bet,
    /// where OOP's call/fold split genuinely depends on hand strength)
    /// checks out beautifully (aggregate diffs several orders of magnitude
    /// under tolerance) -- exactly the well-identified case this test is
    /// meant to validate.
    #[test]
    #[ignore = "slow unoptimized; CI runs it in release with --include-ignored"]
    fn river_resolve_accuracy() {
        let (solver, index, start_street, summary) =
            build_and_solve::<F32Storage>(TINY_TURN_TOML, 3000);
        let path = temp_path("river-accuracy.sol");
        let spec = SolExportSpec {
            path: path.clone(),
            mode: SolStreets::NoRivers,
            config_toml: TINY_TURN_TOML.to_string(),
            storage_name: "f32".to_string(),
        };
        export_sol(&spec, &solver, &index, start_street, &summary).expect("export");
        // The same solve stored in full: what the river re-solve approximates.
        let full_path = temp_path("river-accuracy-full.sol");
        let full_spec = SolExportSpec {
            path: full_path.clone(),
            mode: SolStreets::Full,
            ..spec
        };
        export_sol(&full_spec, &solver, &index, start_street, &summary).expect("full export");
        let full = load_sol(&full_path, 0, None).expect("load full");

        let loaded = load_sol(&path, 2000, Some(0.002)).expect("load");
        let mut provider = SolProvider::new(&loaded, Box::new(|_| {}));
        let hands = &loaded.game.index.hands;

        let tree = &solver.game().tree;
        let streets = node_streets(tree, start_street);
        let parents = parent_array(tree);
        let root_ranges = &solver.game().root_ranges;
        let root_slices = PerPlayer::new(
            root_ranges[Player::P0].as_slice(),
            root_ranges[Player::P1].as_slice(),
        );
        // River-entry nodes: Action nodes on the river street whose parent
        // is a Chance node -- the same definition `SolProvider::river_entry_for`
        // walks toward, applied directly here since we already have the
        // trunk's own `streets`/`parents` in hand. For each, compute the
        // acting player's reach up front (cheap: `reach_at` is one pass over
        // the short path to the node), then keep only nodes whose reach
        // vector has genuine per-hand *spread* among the hands that are
        // both originally in range and still card-compatible with this
        // node's board (i.e. `min`/`max` computed only over survivors of
        // card removal, so a river card that happens to block a few combos
        // doesn't get mistaken for real strategic differentiation): this is
        // this test's own doc comment's filter, discovered empirically to
        // cleanly separate this fixture's two lines -- every "check-check"
        // river entry has *zero* spread (every surviving hand reaches with
        // identical probability, root's own check decision being pure) vs.
        // the "bet-call" line's ~0.013 spread (a genuinely hand-dependent
        // call/fold split upstream).
        let mut candidates: Vec<(NodeId, PerPlayer<Vec<f32>>, f64)> = Vec::new();
        for id in 0..tree.nodes.len() as NodeId {
            let node = *tree.node(id);
            if node.kind != NodeKind::Action || streets[id as usize] != Street::River {
                continue;
            }
            let parent = parents[id as usize];
            if parent == NodeId::MAX || tree.node(parent).kind != NodeKind::Chance {
                continue;
            }
            let reach = hu_engine::reach_at(tree, root_slices, id, |aid, _sref, out| {
                out.copy_from_slice(&solver.average_strategy_at(aid));
            });
            let acting_reach = &reach[node.player];
            let reach_sum: f64 = acting_reach.iter().map(|&r| f64::from(r)).sum();
            let root_full = root_slices[node.player];
            let mut min = f64::INFINITY;
            let mut max = f64::NEG_INFINITY;
            for h in 0..acting_reach.len() {
                if root_full[h] <= 0.5 || acting_reach[h] <= 1e-6 {
                    continue;
                }
                let v = f64::from(acting_reach[h]);
                min = min.min(v);
                max = max.max(v);
            }
            if max - min <= 0.005 {
                continue;
            }
            candidates.push((id, reach, reach_sum));
        }
        assert!(
            candidates.len() >= 3,
            "expected at least 3 river-entry nodes with genuine per-hand reach spread, found {}",
            candidates.len()
        );

        // Sample a spread across the filtered candidates (first, last, and
        // evenly spaced in between) rather than only whichever nodes happen
        // to sort first by id.
        let sample_count = 4.min(candidates.len());
        let mut sample_idx: Vec<usize> = Vec::new();
        for i in 0..sample_count {
            sample_idx.push(i * (candidates.len() - 1) / (sample_count - 1).max(1));
        }
        sample_idx.dedup();

        let mut max_per_action_diff = 0.0f32;
        let mut max_aggregate_diff = 0.0f32;
        let mut max_value_diff = 0.0f64;

        for &idx in &sample_idx {
            let (entry, ref reach, reach_sum) = candidates[idx];
            let node = *tree.node(entry);
            let acting_reach = &reach[node.player];
            let sref = tree.storage_ref(&node);
            let num_actions = sref.num_actions as usize;
            let num_hands = sref.num_hands as usize;
            assert_eq!(acting_reach.len(), num_hands);

            let sol_avg = provider
                .average_strategy(entry)
                .expect("provider river re-solve query");
            let trunk_avg = solver.average_strategy_at(entry);
            assert_eq!(sol_avg.len(), trunk_avg.len());

            // Check the re-solved strategy's shape and normalization, not convergence.
            for h in 0..num_hands {
                let sum: f32 = (0..num_actions).map(|a| sol_avg[a * num_hands + h]).sum();
                assert!(
                    (sum - 1.0).abs() < 1e-3,
                    "entry {entry} hand {h}: re-solved column sums to {sum}, expected 1.0"
                );
            }

            let mut agg_diff = vec![0.0f64; num_actions];
            for h in 0..num_hands {
                let r = f64::from(acting_reach[h]);
                for a in 0..num_actions {
                    let sol_p = sol_avg[a * num_hands + h];
                    let trunk_p = trunk_avg[a * num_hands + h];
                    agg_diff[a] += r * f64::from(sol_p - trunk_p);
                    if r >= 1e-3 {
                        let diff = (sol_p - trunk_p).abs();
                        max_per_action_diff = max_per_action_diff.max(diff);
                        assert!(
                            diff <= 0.15,
                            "entry {entry} hand {h} action {a}: reach={r:.4} sol={sol_p:.4} \
                             trunk={trunk_p:.4} diff={diff:.4} exceeds 0.15"
                        );
                    }
                }
            }
            for (a, diff_sum) in agg_diff.iter().enumerate() {
                let diff = (diff_sum / reach_sum).abs() as f32;
                max_aggregate_diff = max_aggregate_diff.max(diff);
                assert!(
                    diff <= 0.03,
                    "entry {entry} action {a}: reach-weighted diff {diff:.4} exceeds 0.03"
                );
            }

            // Re-solved values share the stored values' subgame-start basis:
            // each seat's reach-weighted mean matches the full export's.
            let resolved = provider
                .values(entry)
                .expect("provider river re-solve values");
            let stored = full
                .stored_values(entry)
                .expect("full values")
                .expect("a full export stores river values");
            assert_eq!(resolved.len(), stored.len());
            for seat in Player::BOTH {
                let base = match seat {
                    Player::P0 => 0,
                    Player::P1 => hands.len(Player::P0),
                };
                let mut weight = 0.0f64;
                let mut diff = 0.0f64;
                for h in 0..hands.len(seat) {
                    let r = f64::from(reach[seat][h]);
                    weight += r;
                    diff += r * f64::from(resolved[base + h] - stored[base + h]);
                }
                let diff = (diff / weight).abs();
                max_value_diff = max_value_diff.max(diff);
                assert!(
                    diff <= 0.02,
                    "entry {entry} seat {seat:?}: reach-weighted value diff {diff:.4} exceeds 0.02"
                );
            }
        }

        eprintln!(
            "river_resolve_accuracy: sampled {} of {} candidate entries, \
             max_per_action_diff={max_per_action_diff:.8}, max_aggregate_diff={max_aggregate_diff:.8}, \
             max_value_diff={max_value_diff:.8}",
            sample_idx.len(),
            candidates.len(),
        );

        let _ = std::fs::remove_file(&path);
        let _ = std::fs::remove_file(&full_path);
    }

    /// Value slots exist only for root support. Runout-blocked or otherwise
    /// unreachable hands inside that support carry zero at the node.
    #[test]
    fn unreachable_hands_are_stored_as_zero() {
        let (solver, index, start_street, summary) =
            build_and_solve::<F32Storage>(TINY_TURN_TOML, 64);
        let path = temp_path("value-sparsity.sol");
        let spec = SolExportSpec {
            path: path.clone(),
            mode: SolStreets::Full,
            config_toml: TINY_TURN_TOML.to_string(),
            storage_name: "f32".to_string(),
        };
        export_sol(&spec, &solver, &index, start_street, &summary).expect("export");
        let payload = read_sol(&path).expect("read");
        let report = crate::views::compare(&path, &path, false).unwrap();
        let _ = std::fs::remove_file(&path);

        let tree = &solver.game().tree;
        let hands = &solver.game().evaluator.hands;
        let value_len = hands.len(Player::P0) + hands.len(Player::P1);
        assert!(value_len < 2 * nlh::NUM_COMBOS);
        let blocks: HashMap<_, _> = payload.values.iter().map(|b| (b.sref, b)).collect();
        let mut zero_slots = 0;
        walk_reaches(
            tree,
            0,
            &solver.game().root_ranges,
            &|id| solver.average_strategy_at(id),
            &mut |id, reach| {
                let block = blocks[&tree.node(id).aux];
                let stored = dequantize_values(&block.values, block.scale, value_len)
                    .expect("compact values");
                for seat in Player::BOTH {
                    let base = if seat == Player::P0 {
                        0
                    } else {
                        hands.len(Player::P0)
                    };
                    for (i, &here) in reach[seat].iter().enumerate() {
                        if here <= 0.0 {
                            zero_slots += 1;
                            assert_eq!(stored[base + i], 0.0, "{id} {seat:?} {i}");
                        }
                    }
                }
            },
        );
        assert!(
            zero_slots > 0,
            "the fixture must exercise unreachable support slots"
        );
        assert!(report.excluded_ev_hands >= zero_slots);
        assert!(report.excluded_strategy_hands > 0);
        assert_eq!(report.max_ev_delta, Some(0.0));
    }

    /// The per-hand values a `.sol` stores must aggregate back to the root
    /// EV the same artifact reports in its metadata, or the `ev` view and
    /// the `summary` view would describe different solves.
    ///
    /// The weights are reach times compatible-opponent-reach: a
    /// counterfactual value was divided by the latter to become a per-hand
    /// utility value (BB for cash), so putting it back re-forms the aggregate.
    #[test]
    fn stored_values_aggregate_to_the_reported_root_ev() {
        let (solver, index, start_street, summary) =
            build_and_solve::<F32Storage>(TINY_RIVER_TOML, 256);
        let path = temp_path("value-aggregate.sol");
        let spec = SolExportSpec {
            path: path.clone(),
            mode: SolStreets::Full,
            config_toml: TINY_RIVER_TOML.to_string(),
            storage_name: "f32".to_string(),
        };
        export_sol(&spec, &solver, &index, start_street, &summary).expect("export");
        let payload = read_sol(&path).expect("read");
        let _ = std::fs::remove_file(&path);

        let tree = &solver.game().tree;
        let root_aux = tree.node(0).aux;
        let block = payload
            .values
            .iter()
            .find(|b| b.sref == root_aux)
            .expect("root value block");
        let hands = &solver.game().evaluator.hands;
        let value_len = hands.len(Player::P0) + hands.len(Player::P1);
        let stored =
            dequantize_values(&block.values, block.scale, value_len).expect("decode values");

        for seat in Player::BOTH {
            let own = &solver.game().root_ranges[seat];
            let facing = compatible_reach(
                &solver.game().evaluator.hands,
                seat,
                &solver.game().root_ranges[seat.opponent()],
            );
            let num_hands = hands.len(seat);
            let base = if seat == Player::P0 {
                0
            } else {
                hands.len(Player::P0)
            };
            let mut weighted = 0.0f64;
            let mut total = 0.0f64;
            for hand in 0..num_hands {
                let weight = own[hand] as f64 * facing[hand] as f64;
                if weight <= 0.0 {
                    continue;
                }
                weighted += weight * stored[base + hand] as f64;
                total += weight;
            }
            let aggregated = weighted / total;
            let reported = summary.ev[seat];
            assert!(
                (aggregated - reported).abs() < 0.05,
                "{seat:?}: stored values aggregate to {aggregated}, artifact reports {reported}"
            );
        }
    }

    /// The batched strategy loop and separate two-seat EV pass must select
    /// exactly the same nodes: a reader that found a strategy can always
    /// find its values. `NoRivers` drops both together — a river node that
    /// has no stored strategy must not have stored values either, or a
    /// reader would think it could answer a node it cannot replay.
    #[test]
    fn stored_values_cover_exactly_the_stored_strategy_nodes() {
        for mode in [SolStreets::NoRivers, SolStreets::Full] {
            let (solver, index, start_street, summary) =
                build_and_solve::<F32Storage>(TINY_TURN_TOML, 16);
            let path = temp_path("value-coverage.sol");
            let spec = SolExportSpec {
                path: path.clone(),
                mode,
                config_toml: TINY_TURN_TOML.to_string(),
                storage_name: "f32".to_string(),
            };
            export_sol(&spec, &solver, &index, start_street, &summary).expect("export");
            let payload = read_sol(&path).expect("read");
            let _ = std::fs::remove_file(&path);

            let strategy_srefs: Vec<u32> = payload.blocks.iter().map(|b| b.sref).collect();
            let value_srefs: Vec<u32> = payload.values.iter().map(|b| b.sref).collect();
            assert_eq!(strategy_srefs, value_srefs, "{mode:?}");
            assert!(!strategy_srefs.is_empty(), "{mode:?}: nothing stored");

            let tree = &solver.game().tree;
            let streets = node_streets(tree, start_street);
            let mut saw_river = false;
            for id in 0..tree.nodes.len() as NodeId {
                let node = tree.node(id);
                if node.kind != NodeKind::Action || streets[id as usize] != Street::River {
                    continue;
                }
                saw_river = true;
                let stored = value_srefs.contains(&node.aux);
                match mode {
                    SolStreets::NoRivers => assert!(
                        !stored,
                        "no-rivers stored values for river node {id}; the viewer re-solves \
                         those subtrees, so their values would be unreplayable"
                    ),
                    SolStreets::Full => assert!(stored, "full omitted river node {id}"),
                }
            }
            assert!(
                saw_river,
                "{mode:?}: fixture has no river action node to check"
            );
        }
    }
}
