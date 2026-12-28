//! Product trunk phase orchestration over a prepared game, tables and card source.
//!
//! The caller owns setup, resource admission and publishing the final artifacts.
use std::fs::File;
use std::io::Write;
use std::path::Path;
use std::time::Instant;

use anyhow::{Context, Result, ensure};
use serde::Serialize;
use spot::stop::StopReason;

use crate::checkpoint::{
    CheckpointError, TrunkCheckpoint, TrunkCheckpointMetadata, TrunkCheckpointPhase,
};
use crate::input::{Bunching, invalid};
use crate::metrics::TrunkMetricsRow;
use crate::trunk::tables::{BoardRankTable, DEFAULT_T3_SAMPLES, HuShowdownTable, ThreeWayTable};
use crate::trunk::{l0, l1};

/// Admission estimate before loading/building the large tables or creating a run.
#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct TrunkPreflight {
    #[serde(rename = "nodes")]
    pub tree_nodes: usize,
    pub slots: usize,
    /// f64 slots of the training buffers the run's workers hold at once
    /// (`l1::Layout::training_buffer_slots`), in the larger pass.
    pub training_buffer_slots: usize,
    pub strategy_bytes: u64,
    pub table_bytes: u64,
    pub tree_bytes: u64,
    pub workspace_bytes: u64,
    #[serde(rename = "memoryEstimateBytes")]
    pub required_bytes: u64,
    #[serde(rename = "memoryLimitBytes")]
    pub limit_bytes: u64,
    pub within_limit: bool,
}

/// The three-way table that the trunk model reads: with bunching, the opponents'
/// hands share no card.
fn t3_deal(bunching: bool) -> crate::trunk::tables::OpponentDeal {
    if bunching {
        crate::trunk::tables::OpponentDeal::Disjoint
    } else {
        crate::trunk::tables::OpponentDeal::Independent
    }
}

/// The trunk model's options: bunching accounts for the cards that folded seats hold, in
/// the reach, in the opponents' deal and on the board of a two-player showdown.
fn evaluation_options(bunching: Bunching) -> l0::EvaluationOptions {
    let enabled = bunching.enabled();
    l0::EvaluationOptions {
        fold_cards: enabled,
        disjoint_hands: enabled,
        board_cards: enabled,
        ordered: bunching.ordered(),
        ..Default::default()
    }
}

fn algorithm_fingerprint(
    options: &l1::Options<'_>,
    providers: &crate::mwsol::ValueProviders,
    tree: &l0::Tree,
    bunching: Bunching,
) -> Result<[u8; 32]> {
    let mut algorithm = blake3::Hasher::new();
    algorithm.update(&serde_json::to_vec(options)?);
    algorithm.update(&serde_json::to_vec(providers)?);
    if let Some(solve) = tree.solve_values() {
        algorithm.update(&serde_json::to_vec(solve.options())?);
    }
    if bunching.ordered() {
        algorithm.update(b"bunching.ordered.v1");
    } else if bunching.enabled() {
        algorithm.update(b"bunching.v1");
    }
    Ok(*algorithm.finalize().as_bytes())
}

const TABLE_MISMATCH: &str = "checkpoint table identity mismatch: it was solved with other preflop \
    tables, for example before solver.bunching; re-solve from the current configuration";

/// Loaded once per product run. A two-seat game has no three-way deal.
struct ProductTables {
    t2: HuShowdownTable,
    t3: Option<ThreeWayTable>,
    ranks: Option<BoardRankTable>,
    t2_hash: [u8; 32],
    t3_hash: [u8; 32],
    identity: [u8; 32],
}

impl ProductTables {
    fn load(
        cache: &Path,
        seats: usize,
        bunching: bool,
        saved: Option<&TrunkCheckpointMetadata>,
        observer: &mut dyn FnMut(TrunkRunObservation) -> Result<()>,
    ) -> Result<Self> {
        let dir = cache.join("p2-trunk");
        let start = Instant::now();
        let cached = dir.join("t2-v1.bin").exists();
        if !cached {
            observer(TrunkRunObservation::BuildingTable { table: "T2" })?;
        }
        let t2 = HuShowdownTable::load_or_build(&dir)?;
        observer(TrunkRunObservation::Tables {
            table: "T2",
            cached,
            elapsed_secs: start.elapsed().as_secs_f64(),
        })?;
        let t2_hash = *t2.payload_hash().as_bytes();
        ensure!(
            saved.is_none_or(|m| m.t2_hash == t2_hash),
            CheckpointError::InvalidSnapshot(TABLE_MISMATCH)
        );
        let (t3, t3_hash) = if seats > 2 {
            let start = Instant::now();
            let deal = t3_deal(bunching);
            let cached = dir
                .join(ThreeWayTable::file_name(DEFAULT_T3_SAMPLES, 0, deal))
                .exists();
            if !cached {
                observer(TrunkRunObservation::BuildingTable { table: "T3" })?;
            }
            let t3 = ThreeWayTable::load_or_build_dealt(&dir, DEFAULT_T3_SAMPLES, 0, deal)?;
            observer(TrunkRunObservation::Tables {
                table: "T3",
                cached,
                elapsed_secs: start.elapsed().as_secs_f64(),
            })?;
            let hash = *t3.payload_hash().as_bytes();
            ensure!(
                saved.is_none_or(|m| m.t3_hash == hash),
                CheckpointError::InvalidSnapshot(TABLE_MISMATCH)
            );
            (Some(t3), hash)
        } else {
            ensure!(
                saved.is_none_or(|m| m.t3_hash == [0; 32]),
                CheckpointError::InvalidSnapshot(TABLE_MISMATCH)
            );
            (None, [0; 32])
        };
        let mut identity = blake3::Hasher::new();
        identity.update(&t2_hash);
        identity.update(&t3_hash);
        let ranks = if bunching {
            let start = Instant::now();
            let cached = dir.join(BoardRankTable::FILE_NAME).exists();
            if !cached {
                observer(TrunkRunObservation::BuildingTable {
                    table: "T2 board ranks",
                })?;
            }
            let ranks = BoardRankTable::load_or_build(&dir, &t2)?;
            observer(TrunkRunObservation::Tables {
                table: "T2 board ranks",
                cached,
                elapsed_secs: start.elapsed().as_secs_f64(),
            })?;
            identity.update(ranks.payload_hash().as_bytes());
            Some(ranks)
        } else {
            None
        };
        Ok(Self {
            t2,
            t3,
            ranks,
            t2_hash,
            t3_hash,
            identity: *identity.finalize().as_bytes(),
        })
    }
}

impl l0::Tables for ProductTables {
    fn state_identity(&self) -> [u8; 32] {
        self.identity
    }

    fn t2(&self, c: usize, d: usize) -> Result<[f64; 3]> {
        self.t2.t2(c, d)
    }

    fn p3(&self, c: usize, d: usize, e: usize) -> Result<[f64; 13]> {
        Ok(self
            .t3
            .as_ref()
            .context("three-way deal in heads-up game")?
            .p3(c, d, e)?
            .map(f64::from))
    }

    fn disjoint(&self) -> bool {
        self.t3
            .as_ref()
            .is_some_and(|t| t.deal() == crate::trunk::tables::OpponentDeal::Disjoint)
    }

    fn board_ranks(&self, c: usize, d: usize) -> Result<Option<[[f64; 3]; 13]>> {
        self.ranks
            .as_ref()
            .map(|ranks| ranks.tilt(c, d))
            .transpose()
    }
}

fn card_spec(leaves: &crate::input::Leaves) -> Result<l1::CardSpec> {
    let reach = match leaves.reach.as_str() {
        "current" => l1::RelativeReach::Current,
        "average" => l1::RelativeReach::Average,
        other => {
            return Err(invalid("solver.leaves.reach", format!("invalid reach {other}")).into());
        }
    };
    Ok(l1::CardSpec {
        buckets: [usize::from(leaves.buckets); 3],
        levels: usize::from(leaves.levels),
        prior: leaves.prior,
        reach,
        flops: l1::FlopClusters::from_spec(&leaves.flop_groups)?,
        hand: l1::HandSplit::parse(&leaves.hand)
            .map_err(|e| invalid("solver.leaves.hand", e.to_string()))?,
        #[cfg(any(test, feature = "research"))]
        runout: l1::Runout::default(),
        opponent_levels: l1::parse_streets(&leaves.opponent_levels)
            .map_err(|e| invalid("solver.leaves.opponent_levels", e.to_string()))?,
        low_spr_levels: l1::parse_low_spr_levels(&leaves.low_spr_levels)
            .map_err(|e| invalid("solver.leaves.low_spr_levels", e.to_string()))?,
        leaf_flops: (leaves.leaf_groups == "own").then_some(l1::OWN_FLOP_GROUPS),
    })
}

struct StrengthDimensions;
impl l1::BucketSource for StrengthDimensions {
    fn count(&self, _: nlh::Street) -> usize {
        128
    }
    fn row(&self, _: &[nlh::Card]) -> [u32; nlh::NUM_COMBOS] {
        [0; nlh::NUM_COMBOS]
    }
}

fn provider_tree(
    game: &crate::HoldemGame,
    settings: &crate::input::TrunkSettings,
    phase: TrunkCheckpointPhase,
) -> Result<l0::Tree> {
    match phase {
        TrunkCheckpointPhase::FirstPass => l0::Tree::build_with(game, l0::FlopValues::JOINT),
        TrunkCheckpointPhase::FinalPass => l0::Tree::build_with_options(
            game,
            settings.values.flop(),
            settings.values.solve_options(settings.leaves.buckets),
        ),
    }
}

fn validate_provider_tree(game: &crate::HoldemGame, tree: &l0::Tree) -> Result<()> {
    for leaf in tree.nodes.iter().filter_map(|node| node.terminal.as_ref()) {
        if leaf.provider == Some(l0::FlopProvider::Solve) {
            l0::three::validate_tree(game, leaf).map_err(|e| {
                if e.downcast_ref::<spot::SpotError>().is_some() {
                    return e;
                }
                spot::SpotError::new(spot::Code::NLH003, "tree.script", format!("{e:#}")).into()
            })?;
        }
    }
    Ok(())
}

fn configured_game(config: &crate::input::Lowered) -> Result<crate::HoldemGame> {
    use crate::HoldemGameError;
    if config.trunk.bunching.ordered() {
        ensure!(
            matches!(config.utility, economics::UtilityConfig::ChipEv),
            invalid("solver.bunching", "\"ordered\" requires cash chip EV")
        );
        ensure!(
            config.game.ranges.iter().all(|seat| seat
                .range
                .weights()
                .iter()
                .all(|&weight| weight == 1.0)),
            invalid(
                "solver.bunching",
                "\"ordered\" requires full ranges (every combo at weight 1) for all seats"
            )
        );
    }
    crate::HoldemGame::new(&config.game, &config.utility, &config.rake).map_err(|error| {
        let key = match &error {
            HoldemGameError::Betting(_) => "table",
            HoldemGameError::Icm(_) | HoldemGameError::IcmWithRake => "utility",
            _ => return error.into(),
        };
        invalid(key, error.to_string()).into()
    })
}

/// Validate three-player script limits without preparing any value tables.
pub fn validate_providers(config: &crate::input::Lowered) -> Result<()> {
    let settings = &config.trunk;
    let game = configured_game(config)?;
    let tree = provider_tree(&game, settings, TrunkCheckpointPhase::FinalPass)?;
    validate_provider_tree(&game, &tree)
}

pub fn preflight(config: &crate::input::Lowered) -> Result<TrunkPreflight> {
    Ok(plan_run(config)?.resources)
}

/// The estimate and the exact inputs it admits. The borrow prevents changing
/// settings between directory admission and execution.
pub struct RunPlan<'a> {
    config: &'a crate::input::Lowered,
    game: crate::HoldemGame,
    tree: l0::Tree,
    cards: l1::CardSpec,
    resources: TrunkPreflight,
}

impl RunPlan<'_> {
    pub fn resources(&self) -> &TrunkPreflight {
        &self.resources
    }
}

pub fn plan_run(config: &crate::input::Lowered) -> Result<RunPlan<'_>> {
    plan_phase(
        config,
        TrunkCheckpointPhase::FinalPass,
        config.trunk.leaves.eval_boards,
    )
}

fn plan_phase(
    config: &crate::input::Lowered,
    phase: TrunkCheckpointPhase,
    eval_boards: u32,
) -> Result<RunPlan<'_>> {
    let settings = &config.trunk;
    let game = configured_game(config)?;
    let tree = provider_tree(&game, settings, phase)?;
    validate_provider_tree(&game, &tree)?;
    let cards = card_spec(&settings.leaves)?;
    let strength = StrengthDimensions;
    let base = cards.source(&strength);
    let spec = l1::LeafCardSpec {
        flops: Vec::new(),
        low_spr_levels: cards.low_spr_levels,
    };
    let source = l1::LeafCards::new(&tree, base, &spec)?;
    // Both passes have identical two-player subtrees. An own 49-group
    // mapping can only enlarge a global mapping (none or flop-only).
    let layout = if cards.leaf_flops.is_some() && settings.leaves.flop_groups != "recommended" {
        let own = l1::FlopClusters::recommended();
        let own_spec = l1::LeafCardSpec {
            flops: tree
                .nodes
                .iter()
                .enumerate()
                .filter_map(|(i, node)| node.terminal.as_ref()?.joint().map(|_| (i, Some(&own))))
                .collect(),
            low_spr_levels: cards.low_spr_levels,
        };
        let own_source = l1::LeafCards::new(&tree, base, &own_spec)?;
        l1::Strategies::layout(&tree, &own_source)?
    } else {
        l1::Strategies::layout(&tree, &source)?
    };
    let slots = layout.slots;
    let boards = settings.leaves.boards as usize;
    let threads = config.run.threads;
    let training_buffer_slots = layout.training_buffer_slots(threads, boards);
    let strategy_bytes = (slots as u64)
        .checked_mul(16)
        .ok_or(l1::LayoutOverflow("preflop storage size overflow"))?;
    // T2: 169² triples of u64. T3: 169 times the triangular 169²
    // table of 13 f32. Allow three T3 payloads for loading, hashing and
    // process overhead: a small cached L0 run measured 272 MB peak working
    // set against one 126 MB T3 payload. EHS² additionally needs its board
    // index and cache; reserve one GiB for those.
    let mut table_bytes = 169u64 * 169 * 24
        + if tree.seats > 2 {
            3 * 169 * (169 * 170 / 2) * 13 * 4
        } else {
            0
        }
        + if slots > 0 { 1024 * 1024 * 1024 } else { 0 };
    if settings.bunching.enabled() {
        // T2 by board rank: 169² times 13 ranks of three u64, loaded and hashed,
        // and the model's f32 copy. The folded seats' cards: per terminal,
        // 2 + 2·seats rows of 169 f64, in the current and the evaluated reach,
        // and each class's walk keeps four f64 per node.
        let terminals = tree.nodes.iter().filter(|n| n.terminal.is_some()).count() as u64;
        let seats = tree.seats as u64;
        table_bytes = table_bytes
            .saturating_add(169 * 169 * 13 * 3 * (2 * 8 + 4))
            .saturating_add(terminals.saturating_mul(2 * (2 + 2 * seats) * 169 * 8))
            .saturating_add((tree.nodes.len() as u64).saturating_mul(170 * 4 * 8));
        if !game.is_chip_ev() {
            // With prizes each class's walk also keeps three f64 per fold and seat that
            // has folded by it, at most every seat but one, and the fold's index of them.
            let folds = tree
                .nodes
                .iter()
                .filter(|node| {
                    node.parent
                        .is_some_and(|(parent, action)| tree.nodes[parent].labels[action] == "fold")
                })
                .count() as u64;
            table_bytes = table_bytes
                .saturating_add(folds.saturating_mul((seats - 1) * 170 * 3 * 8 + seats * 8));
        }
    }
    if settings.bunching.ordered() {
        // The current and evaluation reaches can coexist. Allow space at each
        // folded terminal for ordered fold draws and the heads-up outcome matrix.
        const ORDERED_REACH_BYTES_PER_TERMINAL: u64 = 430 * 1024;
        const ORDERED_INDEX_BYTES: u64 = 8 * 1024 * 1024;
        let terminals = tree
            .nodes
            .iter()
            .filter_map(|n| n.terminal.as_ref())
            .filter(|terminal| terminal.active.len() < tree.seats)
            .count() as u64;
        table_bytes = table_bytes
            .saturating_add(ORDERED_INDEX_BYTES)
            .saturating_add(terminals.saturating_mul(2 * ORDERED_REACH_BYTES_PER_TERMINAL));
    }
    // Calibrated (2026-11) against the peaks of 32-thread Linux solves of six
    // trees and of 4-16-thread Windows product solves, one with 128 boards.
    // The training buffers dominate: Linux peaks reached 8.5 bytes per buffer
    // slot (glibc keeps freed buffers in per-thread arenas), Windows 6.0.
    const WORKSPACE_BYTES_PER_BUFFER_SLOT: u64 = 10;
    const WORKSPACE_BYTES_PER_LEAF_BOARD: u64 = 64 * 1024;
    const WORKSPACE_BYTES_PER_THREAD: u64 = 64 * 1024 * 1024;
    // One board pair matrix (12 MiB) and orbit scratch (2 MiB) per worker.
    const ORDERED_WORKSPACE_BYTES_PER_THREAD: u64 = 14 * 1024 * 1024;
    let workspace_bytes_per_thread = WORKSPACE_BYTES_PER_THREAD
        + if settings.bunching.ordered() {
            ORDERED_WORKSPACE_BYTES_PER_THREAD
        } else {
            0
        };
    // Evaluation boards stay resident during training. Unlike training
    // buffers each board is shared by all leaves, not one copy per leaf.
    let evaluation_bytes = l1::Board::estimated_bytes(layout.leaves(), cards.opponent_levels)
        .saturating_mul(u64::from(eval_boards))
        .saturating_add(layout.evaluation_buffer_bytes(threads, tree.seats, eval_boards));
    let workspace_bytes = (training_buffer_slots as u64)
        .saturating_mul(WORKSPACE_BYTES_PER_BUFFER_SLOT)
        .saturating_add(
            (layout.leaves() as u64)
                .saturating_mul(boards as u64)
                .saturating_mul(WORKSPACE_BYTES_PER_LEAF_BOARD),
        )
        .saturating_add(evaluation_bytes)
        .saturating_add((threads as u64).saturating_mul(workspace_bytes_per_thread));
    let mut tree_bytes = (tree.nodes.len() as u64).saturating_mul(4096);
    if config.output.action_ev {
        // The action values of an evaluation: an f32 per class and action, as collected and
        // as copied into the solution, and an f64 per class and node while one seat is
        // collected.
        let actions: u64 = tree.nodes.iter().map(|n| n.children.len() as u64).sum();
        tree_bytes = tree_bytes
            .saturating_add(actions.saturating_mul(169 * 4 * 2))
            .saturating_add((tree.nodes.len() as u64).saturating_mul(169 * 8));
    }
    let required_bytes = strategy_bytes
        .saturating_add(table_bytes)
        .saturating_add(workspace_bytes)
        .saturating_add(tree_bytes);
    let resources = TrunkPreflight {
        tree_nodes: tree.nodes.len(),
        slots,
        training_buffer_slots,
        strategy_bytes,
        table_bytes,
        workspace_bytes,
        tree_bytes,
        required_bytes,
        limit_bytes: config.run.memory_bytes,
        within_limit: required_bytes <= config.run.memory_bytes,
    };
    Ok(RunPlan {
        config,
        game,
        tree,
        cards,
        resources,
    })
}

/// Refuse a solve or resume whose estimated peak exceeds the configured limit.
pub fn check_memory_limit(estimate: &TrunkPreflight) -> Result<()> {
    if !estimate.within_limit {
        return Err(ResourceLimit {
            required: estimate.required_bytes,
            limit: estimate.limit_bytes,
        }
        .into());
    }
    Ok(())
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ProductRunResult {
    pub kind: &'static str,
    pub game_kind: &'static str,
    pub config_schema: &'static str,
    #[serde(skip)]
    pub checkpoint_error: Option<crate::checkpoint::CheckpointError>,
    pub phase: TrunkCheckpointPhase,
    #[serde(serialize_with = "serialize_stop_reason")]
    pub status: StopReason,
    pub iterations: u64,
    pub pass1_iterations: u64,
    pub wall_secs: f64,
    pub evaluation: Option<l1::Evaluation>,
    pub utility_unit: &'static str,
    pub config_hash: String,
    pub value_providers: crate::mwsol::ValueProviders,
}

fn serialize_stop_reason<S: serde::Serializer>(
    reason: &StopReason,
    serializer: S,
) -> Result<S::Ok, S::Error> {
    serializer.serialize_str(reason.as_str())
}

/// Inputs for a product trunk run.
pub struct ProductRunRequest<'a> {
    pub raw_config: &'a str,
    pub plan: RunPlan<'a>,
    pub directory: &'a Path,
    pub config_hash: [u8; 32],
    pub cancel: Option<&'a std::sync::atomic::AtomicBool>,
    pub cache_root: Option<&'a Path>,
}

/// Build the product game, cache-backed tables and card source, then solve and
/// publish the preflop artifact. Progress and run.json belong to the caller.
pub fn product_run(
    request: ProductRunRequest<'_>,
    checkpoint: Option<&Path>,
    observer: &mut (dyn FnMut(TrunkRunObservation) -> Result<()> + Send),
) -> Result<ProductRunResult> {
    product_run_with_checkpoint(request, checkpoint, None, observer)
}

fn product_run_with_checkpoint(
    request: ProductRunRequest<'_>,
    checkpoint: Option<&Path>,
    checkpoint_output: Option<&Path>,
    observer: &mut (dyn FnMut(TrunkRunObservation) -> Result<()> + Send),
) -> Result<ProductRunResult> {
    use crate::card_abstraction::{Ehs2Abstraction, Ehs2Params};
    let RunPlan {
        config,
        game,
        tree,
        cards,
        resources,
    } = request.plan;
    check_memory_limit(&resources)?;
    let settings = &config.trunk;
    let directory = request.directory;
    let cache = require_cache(request.cache_root)?;
    let saved = checkpoint.map(TrunkCheckpoint::open).transpose()?;
    let pool = rayon::ThreadPoolBuilder::new()
        .num_threads(config.run.threads)
        .build()?;
    let tables = pool.install(|| {
        ProductTables::load(
            cache,
            tree.seats,
            settings.bunching.enabled(),
            saved.as_ref().map(|(m, _)| m),
            observer,
        )
    })?;
    let model = l0::Model::new(&game, &tables, evaluation_options(settings.bunching))?;
    let params = Ehs2Params::STANDARD;
    let has_l1 = tree
        .nodes
        .iter()
        .filter_map(|n| n.terminal.as_ref()?.joint())
        .any(|subtree| subtree.nodes.iter().any(|node| node.actor.is_some()));
    let dummy = StrengthDimensions;
    let mut ehs_hash = None;
    let strength_table = if has_l1 {
        let ehs_path = crate::card_abstraction::cache_path(Some(cache), params)?
            .context("missing cache path")?;
        let start = Instant::now();
        let cached = ehs_path.exists();
        if !cached {
            observer(TrunkRunObservation::BuildingTable { table: "EHS2" })?;
        }
        let table = pool.install(|| {
            Ehs2Abstraction::load_or_build(
                params,
                &[nlh::Street::Flop, nlh::Street::Turn, nlh::Street::River],
                Some(&ehs_path),
            )
        });
        ehs_hash = Some(table.content_hash());
        observer(TrunkRunObservation::Tables {
            table: "EHS2",
            cached,
            elapsed_secs: start.elapsed().as_secs_f64(),
        })?;
        Some(table)
    } else {
        None
    };
    let strength: &dyn l1::BucketSource = strength_table
        .as_ref()
        .map_or(&dummy as &dyn l1::BucketSource, |table| table);
    let mut options = l1::Options::default();
    options.trunk.iterations = settings.stop.max_iterations;
    options.trunk.eval_every = settings.stop.check_every;
    options.trunk.target_nash_conv = target_nash_conv(&tree, settings.stop.target);
    options.trunk.k4_samples = Some(crate::trunk::K4_SAMPLES as u64);
    options.trunk.k4_min_samples = Some(crate::trunk::K4_MIN_SAMPLES as u64);
    options.l1_boards = settings.leaves.boards;
    options.l1_eval_boards = settings.leaves.eval_boards;
    options.max_seconds = config.run.max_time_seconds;
    options.cancel = request.cancel;
    options.action_values = config.output.action_ev;
    let checkpoint_path = directory.join(runfiles::RUN_CHECKPOINT_FILE);
    let profile_path = directory.join(runfiles::RUN_PASS1_PROFILE_FILE);
    let t2_hash = tables.t2_hash;
    let t3_hash = tables.t3_hash;
    let phase_request = RunRequest {
        tree: &tree,
        model: &model,
        strength,
        cards: &cards,
        options,
        first_pass_iterations: settings.leaves.first_pass_iterations,
        own_leaf_groups: has_l1 && settings.leaves.leaf_groups == "own",
        profile_path: &profile_path,
        checkpoint_path: Some(checkpoint_output.unwrap_or(&checkpoint_path)),
        checkpoint_interval_secs: config.run.checkpoint_interval_seconds,
        final_checkpoint: config.run.final_checkpoint,
        config_toml: request.raw_config,
        t2_hash,
        t3_hash,
        memory_limit: config.run.memory_bytes,
    };
    let first_pass_tree = (phase_request.own_leaf_groups
        && settings.values.three_way == l0::FlopProvider::Solve
        && saved
            .as_ref()
            .is_none_or(|(m, _)| m.phase == TrunkCheckpointPhase::FirstPass))
    .then(|| provider_tree(&game, settings, TrunkCheckpointPhase::FirstPass))
    .transpose()?;
    let result =
        pool.install(|| drive(phase_request, first_pass_tree.as_ref(), saved, observer))?;
    let value_providers = crate::mwsol::ValueProviders::new(settings.values.flop());
    let evaluation = result
        .solution
        .checkpoints
        .last()
        .filter(|c| c.iteration == result.solution.iterations)
        .map(|c| c.evaluation.clone());
    let status = result_status(&result, options);
    let pass1_iterations = if result.phase == TrunkCheckpointPhase::FirstPass {
        result.solution.iterations
    } else {
        result.pass1_iterations
    };
    let iterations = if result.phase == TrunkCheckpointPhase::FirstPass {
        pass1_iterations
    } else {
        pass1_iterations + result.solution.iterations
    };
    let utility_unit = if matches!(config.utility, economics::UtilityConfig::ChipEv) {
        "BB"
    } else {
        "prizes"
    };
    if result.phase == TrunkCheckpointPhase::FinalPass {
        // Record the value providers and model settings separately from the public tree.
        let algorithm_fingerprint =
            algorithm_fingerprint(&options, &value_providers, &tree, settings.bunching)?;
        let abstraction_fingerprint = result.source_identity;
        let mut identity = blake3::Hasher::new();
        identity.update(&tree.game_fingerprint);
        identity.update(&algorithm_fingerprint);
        identity.update(&abstraction_fingerprint);
        let identities = crate::trunk_solution::TrunkSolutionIdentity {
            algorithm_fingerprint,
            abstraction_fingerprint,
            configuration_fingerprint: *identity.finalize().as_bytes(),
            stop_status: status.as_str().to_owned(),
        };
        let solution = crate::trunk_solution::make_trunk_solution(
            request.raw_config,
            &game,
            &tree,
            &result.solution.average,
            result.solution.action_values.as_ref(),
            identities,
        )?;
        let metadata = crate::mwsol::TrunkSolutionMetadata {
            action_ev: solution
                .strategies
                .iter()
                .any(|block| !block.action_ev.is_empty()),
            iterations,
            pass1_iterations: result.pass1_iterations,
            wall_secs: result.elapsed_secs,
            evaluation: evaluation.as_ref().map(crate::mwsol::TrunkEvaluation::from),
            evaluation_boards: settings.leaves.eval_boards as usize,
            evaluation_seed: options.l1_eval_seed,
            card_spec: serde_json::to_string(&settings.leaves)?,
            leaf_groups: settings.leaves.leaf_groups.clone(),
            pass1_profile_hash: result.pass1_profile_hash,
            flop_groups_id: settings.leaves.flop_groups.clone(),
            ehs2_hash: ehs_hash,
            source_identity: result.source_identity,
            t2_hash,
            t3_hash: if tables.t3.is_some() {
                t3_hash
            } else {
                [0; 32]
            },
            t3_samples: if tables.t3.is_some() {
                DEFAULT_T3_SAMPLES
            } else {
                0
            },
            t3_seed: 0,
            k4_samples: crate::trunk::K4_SAMPLES,
            k4_min_samples: crate::trunk::K4_MIN_SAMPLES,
            alpha: options.trunk.alpha,
            beta: options.trunk.beta,
            gamma: options.trunk.gamma,
            eval_every: options.trunk.eval_every,
            value_providers,
        };
        let storage = match config.output.probability_encoding {
            crate::input::ProbabilityEncoding::U16 => crate::mwsol::MwsolStorage::U16,
            crate::input::ProbabilityEncoding::F32 => crate::mwsol::MwsolStorage::F32,
        };
        let solution_path = directory.join(runfiles::RUN_SOLUTION_FILE);
        crate::mwsol::write_trunk_mwsol_with(&solution_path, &solution, &metadata, storage)?;
    }
    Ok(ProductRunResult {
        kind: "mw-preflop",
        game_kind: "mw-preflop",
        config_schema: "solvers.nlh/v1",
        checkpoint_error: result.checkpoint_error,
        phase: result.phase,
        status,
        iterations,
        pass1_iterations,
        wall_secs: result.elapsed_secs,
        evaluation,
        utility_unit,
        config_hash: runfiles::config_hash_hex(&request.config_hash),
        value_providers,
    })
}

#[derive(Debug)]
pub struct ArtifactEvaluation {
    pub evaluation: l1::Evaluation,
    pub positions: Vec<String>,
    pub unit: &'static str,
}

/// Re-evaluate the exact average stored in a trunk checkpoint. A run directory
/// resolves to its checkpoint; the preflop-only solution cannot provide the
/// postflop average by itself.
pub fn evaluate_artifact(
    path: &Path,
    cache_root: Option<&Path>,
    eval_boards: Option<usize>,
    seed: Option<u64>,
) -> Result<ArtifactEvaluation> {
    with_artifact(
        path,
        cache_root,
        eval_boards,
        |tree, model, source, mut options, state, prepared| {
            if let Some(seed) = seed {
                options.l1_eval_seed = seed;
            }
            let boards = l1::evaluation_boards(source, &options);
            let average = state.average(tree, model);
            let evaluation = l1::evaluate_configured(
                tree,
                &average,
                model,
                state.postflop(),
                &boards,
                &options,
            )?;
            Ok(ArtifactEvaluation {
                evaluation,
                positions: prepared.document.spot.table.positions.as_slice().to_vec(),
                unit: crate::prepare::utility_unit(prepared),
            })
        },
    )
}

/// Write a trunk checkpoint's postflop average in the `P2L1AVG2` format that
/// `l1_leaf_diag --postflop` reads, and its preflop average as a
/// `p2-class-profile` document, so experiments can score a product run's leaves.
#[cfg(any(test, feature = "research"))]
pub fn export_artifact(
    path: &Path,
    cache_root: Option<&Path>,
    postflop: &Path,
    profile: &Path,
) -> Result<()> {
    with_artifact(path, cache_root, None, |tree, model, _, _, state, _| {
        let mut out =
            File::create(postflop).with_context(|| format!("creating {}", postflop.display()))?;
        state.postflop().write_average(tree, &mut out)?;
        let document = serde_json::to_vec(&state.average(tree, model).export(tree))?;
        std::fs::write(profile, document).with_context(|| format!("writing {}", profile.display()))
    })
}

fn require_cache(cache: Option<&Path>) -> Result<&Path> {
    cache.ok_or_else(|| {
        invalid(
            "--cache-dir",
            "the Preflop solver requires a cache directory; pass --cache-dir or set SOLVERS_CACHE_DIR",
        )
        .into()
    })
}

/// Rebuild the game, tables, card source and L1 state of a trunk checkpoint (or
/// a run directory's checkpoint) and hand them to `f`.
fn with_artifact<R: Send>(
    path: &Path,
    cache_root: Option<&Path>,
    eval_boards: Option<usize>,
    f: impl FnOnce(
        &l0::Tree,
        &l0::Model<'_>,
        &dyn l1::BucketSource,
        l1::Options,
        l1::State,
        &crate::prepare::Prepared,
    ) -> Result<R>
    + Send,
) -> Result<R> {
    use crate::card_abstraction::{Ehs2Abstraction, Ehs2Params};
    let checkpoint_path = if path.is_dir() {
        path.join(runfiles::RUN_CHECKPOINT_FILE)
    } else {
        path.to_owned()
    };
    let (metadata, mut file) = TrunkCheckpoint::open(&checkpoint_path)?;
    spot::require_artifact_config(&metadata.config_toml)?;
    let prepared = crate::prepare::prepare_saved(&metadata.config_toml, Path::new("embedded.toml"))
        .map_err(CheckpointError::EmbeddedConfig)?;
    let config = &prepared.lowered;
    let settings = &config.trunk;
    let cache = require_cache(cache_root)?;
    let eval_boards = eval_boards
        .map(u32::try_from)
        .transpose()
        .map_err(|_| invalid("--eval-boards", "evaluation boards must fit in u32"))?
        .unwrap_or(settings.leaves.eval_boards);
    ensure!(
        eval_boards >= 2 && eval_boards.is_multiple_of(2),
        invalid(
            "--eval-boards",
            "evaluation boards must be even and at least two"
        )
    );
    let RunPlan {
        game,
        tree,
        resources,
        cards,
        ..
    } = plan_phase(config, metadata.phase, eval_boards).map_err(|error| {
        if error.is::<spot::SpotError>() {
            CheckpointError::EmbeddedConfig(error).into()
        } else {
            error
        }
    })?;
    check_memory_limit(&resources)?;
    let pool = rayon::ThreadPoolBuilder::new()
        .num_threads(config.run.threads)
        .build()?;
    pool.install(|| {
        let tables = ProductTables::load(
            cache,
            tree.seats,
            settings.bunching.enabled(),
            Some(&metadata),
            &mut |_| Ok(()),
        )?;
        let model = l0::Model::new(&game, &tables, evaluation_options(settings.bunching))?;
        let params = Ehs2Params::STANDARD;
        let has_l1 = tree
            .nodes
            .iter()
            .filter_map(|n| n.terminal.as_ref()?.joint())
            .any(|subtree| subtree.nodes.iter().any(|node| node.actor.is_some()));
        let dummy = StrengthDimensions;
        let strength_table = if has_l1 {
            let ehs_path = crate::card_abstraction::cache_path(Some(cache), params)?
                .context("missing cache path")?;
            Some(Ehs2Abstraction::load_or_build(
                params,
                &[nlh::Street::Flop, nlh::Street::Turn, nlh::Street::River],
                Some(&ehs_path),
            ))
        } else {
            None
        };
        let strength: &dyn l1::BucketSource = strength_table
            .as_ref()
            .map_or(&dummy as &dyn l1::BucketSource, |table| table);
        let groups =
            if has_l1
                && metadata.phase == TrunkCheckpointPhase::FinalPass
                && settings.leaves.leaf_groups == "own"
            {
                let profile = metadata.pass1_profile_json.as_deref().ok_or(
                    CheckpointError::InvalidSnapshot("checkpoint lacks first-pass profile"),
                )?;
                Some(
                    l1::LeafFlopGroups::own_from_profile(
                        &tree,
                        &model,
                        strength,
                        cards.leaf_flops.unwrap_or(l1::OWN_FLOP_GROUPS),
                        profile.as_bytes(),
                    )
                    .map_err(CheckpointError::FirstPassProfile)?,
                )
            } else {
                None
            };
        let base = cards.source(strength);
        let leaf_spec = l1::LeafCardSpec {
            flops: groups
                .iter()
                .flatten()
                .map(|(z, g)| (*z, g.as_ref()))
                .collect(),
            low_spr_levels: cards.low_spr_levels,
        };
        let source = l1::LeafCards::new(&tree, base, &leaf_spec)?;
        let mut options = l1::Options {
            state_phase: if metadata.phase == TrunkCheckpointPhase::FirstPass {
                1
            } else {
                2
            },
            ..Default::default()
        };
        options.trunk.iterations = if metadata.phase == TrunkCheckpointPhase::FirstPass {
            settings.leaves.first_pass_iterations
        } else {
            settings.stop.max_iterations
        };
        options.trunk.eval_every = settings.stop.check_every;
        options.trunk.target_nash_conv = if metadata.phase == TrunkCheckpointPhase::FirstPass {
            None
        } else {
            target_nash_conv(&tree, settings.stop.target)
        };
        options.trunk.k4_samples = Some(crate::trunk::K4_SAMPLES as u64);
        options.trunk.k4_min_samples = Some(crate::trunk::K4_MIN_SAMPLES as u64);
        options.l1_boards = settings.leaves.boards;
        options.l1_eval_boards = settings.leaves.eval_boards;
        options.max_seconds = config
            .run
            .max_time_seconds
            .map(|v| (v - metadata.elapsed_secs).max(0.0));
        let mut state = l1::read_state(&tree, &model, &source, options, &mut file)?;
        state.restore_flop_tables(&tree)?;
        options.l1_eval_boards = eval_boards;
        f(&tree, &model, &source, options, state, &prepared)
    })
}

/// Inputs whose lifetimes span both phases. `options.trunk.iterations` is the
/// final-pass budget; the first-pass budget is additional.
struct RunRequest<'a> {
    tree: &'a l0::Tree,
    model: &'a l0::Model<'a>,
    strength: &'a dyn l1::BucketSource,
    cards: &'a l1::CardSpec,
    options: l1::Options<'a>,
    first_pass_iterations: u64,
    own_leaf_groups: bool,
    profile_path: &'a Path,
    checkpoint_path: Option<&'a Path>,
    checkpoint_interval_secs: f64,
    final_checkpoint: bool,
    config_toml: &'a str,
    t2_hash: [u8; 32],
    t3_hash: [u8; 32],
    memory_limit: u64,
}

#[derive(Debug, Clone, Serialize)]
#[serde(tag = "kind", rename_all = "kebab-case")]
pub enum TrunkRunObservation {
    Warning {
        message: String,
    },
    ValueRefresh(l0::values::ValueRefresh),
    Progress {
        metrics: TrunkMetricsRow,
    },
    Checkpoint {
        phase: TrunkCheckpointPhase,
        iteration: u64,
    },
    Phase {
        phase: TrunkCheckpointPhase,
        slots: usize,
        storage_bytes: u64,
    },
    /// A table is not in the machine cache; building it can take minutes.
    BuildingTable {
        table: &'static str,
    },
    Tables {
        table: &'static str,
        cached: bool,
        elapsed_secs: f64,
    },
}

/// A first-pass result is returned if a wall-time or stop-file limit interrupts
/// that pass. It must not be published as the final own-leaf solution.
struct TrunkRunResult {
    checkpoint_error: Option<crate::checkpoint::CheckpointError>,
    phase: TrunkCheckpointPhase,
    pass1_iterations: u64,
    pass1_profile_hash: Option<[u8; 32]>,
    source_identity: [u8; 32],
    elapsed_secs: f64,
    solution: l1::Solution,
    continue_to_final_pass: bool,
}

fn target_nash_conv(tree: &l0::Tree, target: Option<f64>) -> Option<f64> {
    // The solver compares raw NashConv to the per-seat target times seats.
    target.map(|v| (tree.seats as f64 * v).min(f64::MAX))
}

fn result_status(result: &TrunkRunResult, options: l1::Options<'_>) -> StopReason {
    StopReason::pick(
        result.solution.reached_target,
        result.phase == TrunkCheckpointPhase::FinalPass
            && result.solution.iterations >= options.trunk.iterations,
        result.solution.stopped_by_cancel,
        options
            .max_seconds
            .is_some_and(|s| result.elapsed_secs >= s),
    )
    .unwrap_or(StopReason::MaxIterations)
}

/// A separate error lets the product map admission failure to exit code 75.
#[derive(Debug, thiserror::Error)]
#[error(
    "resource limit: Preflop solver memory estimate {required} bytes exceeds memory limit {limit} bytes"
)]
pub struct ResourceLimit {
    pub required: u64,
    pub limit: u64,
}

fn drive(
    request: RunRequest<'_>,
    first_pass_tree: Option<&l0::Tree>,
    mut saved: Option<(TrunkCheckpointMetadata, File)>,
    observer: &mut (dyn FnMut(TrunkRunObservation) -> Result<()> + Send),
) -> Result<TrunkRunResult> {
    ensure!(
        request.checkpoint_interval_secs.is_finite() && request.checkpoint_interval_secs > 0.0,
        invalid(
            "run.checkpoint_interval",
            "checkpoint interval must be positive and finite"
        )
    );
    ensure!(
        !request.own_leaf_groups || request.first_pass_iterations > 0,
        invalid(
            "solver.leaves.first_pass_iterations",
            "own leaf groups require a positive first-pass budget"
        )
    );
    if let Some((meta, _)) = &saved {
        ensure!(
            meta.t2_hash == request.t2_hash && meta.t3_hash == request.t3_hash,
            CheckpointError::InvalidSnapshot(TABLE_MISMATCH)
        );
        ensure!(
            request.own_leaf_groups || meta.phase == TrunkCheckpointPhase::FinalPass,
            CheckpointError::InvalidSnapshot("checkpoint phase does not match leaf groups")
        );
        if request.own_leaf_groups
            && meta.phase == TrunkCheckpointPhase::FinalPass
            && !request.profile_path.exists()
        {
            let profile =
                meta.pass1_profile_json
                    .as_deref()
                    .ok_or(CheckpointError::InvalidSnapshot(
                        "checkpoint lacks first-pass profile",
                    ))?;
            ensure!(
                meta.pass1_profile_hash == Some(*blake3::hash(profile.as_bytes()).as_bytes()),
                CheckpointError::ChecksumMismatch
            );
            let parent = request
                .profile_path
                .parent()
                .filter(|p| !p.as_os_str().is_empty())
                .unwrap_or(Path::new("."));
            let mut tmp = tempfile::NamedTempFile::new_in(parent)?;
            tmp.write_all(profile.as_bytes())?;
            tmp.as_file().sync_all()?;
            tmp.persist(request.profile_path).map_err(|e| e.error)?;
        }
    }
    let first_phase = request.own_leaf_groups
        && saved
            .as_ref()
            .is_none_or(|(m, _)| m.phase == TrunkCheckpointPhase::FirstPass);
    let mut pass1_iterations = saved.as_ref().map_or(0, |(m, _)| m.pass1_iterations);
    let mut pass1_elapsed = saved.as_ref().map_or(0.0, |(m, _)| m.elapsed_secs);
    let mut profile_hash = saved.as_ref().and_then(|(m, _)| m.pass1_profile_hash);

    if first_phase {
        let first_request = RunRequest {
            tree: first_pass_tree.unwrap_or(request.tree),
            ..request
        };
        let result = solve_phase(
            &first_request,
            TrunkCheckpointPhase::FirstPass,
            0,
            0.0,
            None,
            saved.take(),
            observer,
        )?;
        pass1_iterations = result.solution.iterations;
        pass1_elapsed = result.solution.seconds;
        if !result.continue_to_final_pass {
            return Ok(result);
        }
        let bytes = serde_json::to_vec(&result.solution.average.export(first_request.tree))?;
        let parent = request
            .profile_path
            .parent()
            .filter(|p| !p.as_os_str().is_empty())
            .unwrap_or(Path::new("."));
        let mut tmp = tempfile::NamedTempFile::new_in(parent)?;
        tmp.write_all(&bytes)?;
        tmp.as_file().sync_all()?;
        tmp.persist(request.profile_path).map_err(|e| e.error)?;
        profile_hash = Some(*blake3::hash(&bytes).as_bytes());
    }
    solve_phase(
        &request,
        TrunkCheckpointPhase::FinalPass,
        pass1_iterations,
        pass1_elapsed,
        profile_hash,
        saved,
        observer,
    )
}

fn solve_phase(
    request: &RunRequest<'_>,
    phase: TrunkCheckpointPhase,
    pass1_iterations: u64,
    pass1_elapsed: f64,
    profile_hash: Option<[u8; 32]>,
    saved: Option<(TrunkCheckpointMetadata, File)>,
    observer: &mut (dyn FnMut(TrunkRunObservation) -> Result<()> + Send),
) -> Result<TrunkRunResult> {
    let profile_json = if phase == TrunkCheckpointPhase::FinalPass && request.own_leaf_groups {
        let bytes = std::fs::read(request.profile_path).context("reading first-pass profile")?;
        ensure!(
            profile_hash == Some(*blake3::hash(&bytes).as_bytes()),
            CheckpointError::InvalidSnapshot("first-pass profile does not match checkpoint")
        );
        Some(
            String::from_utf8(bytes)
                .map_err(|error| CheckpointError::FirstPassProfile(error.into()))?,
        )
    } else {
        None
    };
    let groups = profile_json
        .as_ref()
        .map(|profile| {
            l1::LeafFlopGroups::own_from_profile(
                request.tree,
                request.model,
                request.strength,
                request.cards.leaf_flops.unwrap_or(l1::OWN_FLOP_GROUPS),
                profile.as_bytes(),
            )
            .map_err(CheckpointError::FirstPassProfile)
        })
        .transpose()?;
    let base = request.cards.source(request.strength);
    let spec = l1::LeafCardSpec {
        flops: groups
            .iter()
            .flatten()
            .map(|(z, g)| (*z, g.as_ref()))
            .collect(),
        low_spr_levels: request.cards.low_spr_levels,
    };
    let source = l1::LeafCards::new(request.tree, base, &spec)?;
    let identity = l1::BucketSource::state_identity(&source);
    let slots = l1::Strategies::layout(request.tree, &source)?.slots;
    let storage_bytes = (slots as u64)
        .checked_mul(16)
        .ok_or(l1::LayoutOverflow("preflop storage size overflow"))?;
    if storage_bytes > request.memory_limit {
        return Err(ResourceLimit {
            required: storage_bytes,
            limit: request.memory_limit,
        }
        .into());
    }
    observer(TrunkRunObservation::Phase {
        phase,
        slots,
        storage_bytes,
    })?;
    let mut options = request.options;
    options.state_phase = if phase == TrunkCheckpointPhase::FirstPass {
        1
    } else {
        2
    };
    if phase == TrunkCheckpointPhase::FirstPass {
        options.action_values = false;
        options.trunk.iterations = request.first_pass_iterations;
        options.trunk.target_nash_conv = None;
    }
    options.max_seconds = options.max_seconds.map(|v| (v - pass1_elapsed).max(0.0));
    let state = match saved {
        Some((meta, mut file)) => {
            ensure!(
                meta.phase == phase,
                CheckpointError::InvalidSnapshot("checkpoint phase mismatch")
            );
            Some(l1::read_state(
                request.tree,
                request.model,
                &source,
                options,
                &mut file,
            )?)
        }
        None => None,
    };
    let mut checkpoint_error = None;
    let mut last_checkpoint = Instant::now();
    let cancelled = || {
        options
            .cancel
            .is_some_and(|cancel| cancel.load(std::sync::atomic::Ordering::Relaxed))
    };
    let within_time = |seconds| options.max_seconds.is_none_or(|limit| seconds < limit);
    let solution = l1::solve_observed(
        request.tree,
        request.model,
        &source,
        options,
        state,
        |event| {
            let (p, force_save) = match event {
                l1::Observation::Progress(p) => (p, false),
                l1::Observation::BeforeCancelEvaluation(p) => (p, true),
                l1::Observation::Refresh(refresh) => {
                    return observer(TrunkRunObservation::ValueRefresh(refresh));
                }
            };
            if let Some(evaluation) = p.checkpoint {
                observer(TrunkRunObservation::Progress {
                    metrics: TrunkMetricsRow::from_evaluation(
                        phase,
                        pass1_iterations + p.iteration,
                        p.iteration,
                        pass1_elapsed + p.seconds,
                        &evaluation.evaluation,
                    ),
                })?;
            }
            // With final saves disabled, a finished first pass is saved only
            // when the run is about to continue into the final pass.
            let save = if request.final_checkpoint {
                force_save
                    || p.finished
                    || last_checkpoint.elapsed().as_secs_f64() >= request.checkpoint_interval_secs
            } else if p.finished {
                phase == TrunkCheckpointPhase::FirstPass
                    && p.iteration == request.first_pass_iterations
                    && !cancelled()
                    && within_time(p.seconds)
            } else {
                !force_save
                    && !cancelled()
                    && within_time(p.seconds)
                    && last_checkpoint.elapsed().as_secs_f64() >= request.checkpoint_interval_secs
            };
            if let Some(path) = request.checkpoint_path
                && save
            {
                let metadata = TrunkCheckpointMetadata {
                    method: "trunk-dcfr".to_string(),
                    config_toml: request.config_toml.to_string(),
                    phase,
                    pass1_iterations,
                    pass1_profile_hash: profile_hash,
                    pass1_profile_json: profile_json.clone(),
                    t2_hash: request.t2_hash,
                    t3_hash: request.t3_hash,
                    elapsed_secs: pass1_elapsed,
                };
                let saved =
                    TrunkCheckpoint::write_atomic(path, &metadata, |file| p.write_state(file));
                if let Err(error) = saved {
                    match error.downcast::<crate::checkpoint::CheckpointError>() {
                        Ok(error @ crate::checkpoint::CheckpointError::WriteIo { .. }) => {
                            last_checkpoint = Instant::now();
                            if p.finished && phase == TrunkCheckpointPhase::FinalPass {
                                checkpoint_error = Some(error);
                            } else {
                                observer(TrunkRunObservation::Warning {
                                    message: format!(
                                        "checkpoint save failed; will retry at the next interval: {error}"
                                    ),
                                })?;
                            }
                            return Ok(());
                        }
                        Ok(error) => return Err(error.into()),
                        Err(error) => return Err(error),
                    }
                }
                last_checkpoint = Instant::now();
                observer(TrunkRunObservation::Checkpoint {
                    phase,
                    iteration: pass1_iterations + p.iteration,
                })?;
            }
            Ok(())
        },
    )?;
    // Checked after the save: a cancel or the time limit may arrive during it.
    let continue_to_final_pass = phase == TrunkCheckpointPhase::FirstPass
        && solution.iterations == request.first_pass_iterations
        && !solution.stopped_by_cancel
        && within_time(solution.seconds);
    Ok(TrunkRunResult {
        checkpoint_error,
        continue_to_final_pass,
        phase,
        pass1_iterations,
        pass1_profile_hash: profile_hash,
        source_identity: identity,
        elapsed_secs: pass1_elapsed + solution.seconds,
        solution,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::trunk::classes::Classes;
    use crate::trunk::l1::BucketSource;

    #[test]
    fn default_product_cards_keep_the_recommended_abstraction_without_runout_split() {
        let cards = card_spec(&crate::input::Leaves::default()).unwrap();
        let recommended = l1::CardSpec::recommended();
        assert_eq!(cards.runout, l1::Runout::parse("none").unwrap());
        assert_eq!(
            cards.source(&StrengthDimensions).state_identity(),
            recommended.source(&StrengthDimensions).state_identity()
        );
        assert_eq!(cards.leaf_flops, recommended.leaf_flops);
        assert_eq!(cards.low_spr_levels, recommended.low_spr_levels);
    }

    struct Synthetic;
    impl l0::Tables for Synthetic {
        fn t2(&self, c: usize, d: usize) -> Result<[f64; 3]> {
            let k = Classes::get().k(c, d) as f64;
            Ok([k * 0.45, k * 0.1, k * 0.45])
        }
        fn p3(&self, _: usize, _: usize, _: usize) -> Result<[f64; 13]> {
            Ok([1.0 / 13.0; 13])
        }
    }

    #[test]
    fn final_checkpoint_controls_normal_and_interrupted_saves() {
        use std::sync::atomic::{AtomicBool, Ordering};

        let raw = "schema = 'solvers.nlh/v1'\n[table]\nplayers = 2\nstack = 3\n\
                   [ranges]\nBTN = 'AA,KK'\nBB = 'AA,KK'\n\
                   [tree]\nscript = 'preflop { replace raise [a] } flop, turn, river { checkdown }'\n\
                   [run]\nthreads = 1\n";
        let directory = tempfile::tempdir().unwrap();
        let checkpoint = directory.path().join("checkpoint.mwckpt");
        let profile = directory.path().join("pass1.profile.json");
        let prepared = crate::prepare::prepare(raw, Path::new("input.toml")).unwrap();
        let game = configured_game(&prepared.lowered).unwrap();
        let tree = l0::Tree::build_with(&game, l0::FlopValues::CHECKDOWN).unwrap();
        let model = l0::Model::new(&game, &Synthetic, l0::EvaluationOptions::default()).unwrap();
        let cards = card_spec(&prepared.lowered.trunk.leaves).unwrap();
        let cancel = AtomicBool::new(false);
        let mut options = l1::Options {
            cancel: Some(&cancel),
            action_values: true,
            l1_boards: 2,
            l1_eval_boards: 2,
            ..Default::default()
        };
        options.trunk.iterations = 2;
        options.trunk.eval_every = 1;
        let request = |options, final_checkpoint| RunRequest {
            tree: &tree,
            model: &model,
            strength: &StrengthDimensions,
            cards: &cards,
            options,
            first_pass_iterations: 0,
            own_leaf_groups: false,
            profile_path: &profile,
            checkpoint_path: Some(&checkpoint),
            checkpoint_interval_secs: f64::MAX,
            final_checkpoint,
            config_toml: raw,
            t2_hash: [1; 32],
            t3_hash: [2; 32],
            memory_limit: u64::MAX,
        };

        let no_save = drive(request(options, false), None, None, &mut |_| Ok(())).unwrap();
        assert_eq!(result_status(&no_save, options), StopReason::MaxIterations);
        assert!(!checkpoint.exists());
        let saved = drive(request(options, true), None, None, &mut |_| Ok(())).unwrap();
        assert_eq!(result_status(&saved, options), StopReason::MaxIterations);
        let checkpoint_bytes = std::fs::read(&checkpoint).unwrap();
        assert_eq!(
            serde_json::to_vec(&no_save.solution.average.export(&tree)).unwrap(),
            serde_json::to_vec(&saved.solution.average.export(&tree)).unwrap()
        );
        let evaluation = |result: &TrunkRunResult| {
            let mut evaluation = result
                .solution
                .checkpoints
                .last()
                .unwrap()
                .evaluation
                .clone();
            evaluation.seconds = 0.0;
            postcard::to_allocvec(&evaluation).unwrap()
        };
        assert_eq!(evaluation(&no_save), evaluation(&saved));
        let ev = |result: &TrunkRunResult, node, class| {
            result
                .solution
                .action_values
                .as_ref()
                .unwrap()
                .row(&tree, node, class)
                .iter()
                .map(|value| value.to_bits())
                .collect::<Vec<_>>()
        };
        for (node, decision) in tree.nodes.iter().enumerate() {
            if decision.actor.is_some() {
                for class in 0..nlh::NUM_CLASSES {
                    assert_eq!(ev(&no_save, node, class), ev(&saved, node, class));
                }
            }
        }

        for reason in [
            StopReason::TimeLimit,
            StopReason::Cancelled,
            StopReason::TargetReached,
        ] {
            let mut stop = options;
            if reason == StopReason::TimeLimit {
                stop.max_seconds = Some(f64::MIN_POSITIVE);
            }
            if reason == StopReason::TargetReached {
                stop.trunk.target_nash_conv = Some(f64::MAX);
            }
            // Cancel when the phase starts to exercise the before-evaluation save path.
            let result = drive(request(stop, false), None, None, &mut |event| {
                assert!(!matches!(event, TrunkRunObservation::Checkpoint { .. }));
                if reason == StopReason::Cancelled
                    && matches!(event, TrunkRunObservation::Phase { .. })
                {
                    cancel.store(true, Ordering::Relaxed);
                }
                Ok(())
            })
            .unwrap();
            assert_eq!(result_status(&result, stop), reason);
            assert_eq!(std::fs::read(&checkpoint).unwrap(), checkpoint_bytes);
        }

        cancel.store(false, Ordering::Relaxed);
        let mut periodic = request(options, false);
        periodic.checkpoint_interval_secs = f64::MIN_POSITIVE;
        let mut saved_iterations = Vec::new();
        drive(periodic, None, None, &mut |event| {
            if let TrunkRunObservation::Checkpoint { iteration, .. } = event {
                saved_iterations.push(iteration);
            }
            Ok(())
        })
        .unwrap();
        assert_eq!(saved_iterations, [0, 1]);
    }

    #[test]
    fn stop_target_averages_all_seats_and_target_beats_cancel() {
        use std::sync::atomic::{AtomicBool, Ordering};

        for seats in [2, 3] {
            let ranges = if seats == 2 {
                "BTN = 'AA,KK'\nBB = 'AA,KK'"
            } else {
                "BTN = 'AA,KK'\nSB = 'AA,KK'\nBB = 'AA,KK'"
            };
            let raw = include_str!("../../../examples/mw-preflop/3max_smoke.toml")
                .replace("players = 3", &format!("players = {seats}"))
                + &format!("\n[ranges]\n{ranges}\n");
            let game = l0::game_from_config(&raw, Path::new("test.toml")).unwrap();
            let tree = l0::Tree::build_with(&game, l0::FlopValues::CHECKDOWN).unwrap();
            let model =
                l0::Model::new(&game, &Synthetic, l0::EvaluationOptions::default()).unwrap();
            let cards = card_spec(&crate::input::Leaves::default()).unwrap();
            let dir = tempfile::tempdir().unwrap();
            let profile = dir.path().join("pass1.profile.json");
            let checkpoint = dir.path().join("checkpoint.mwckpt");
            let request = |options| RunRequest {
                tree: &tree,
                model: &model,
                strength: &StrengthDimensions,
                cards: &cards,
                options,
                first_pass_iterations: 0,
                own_leaf_groups: false,
                profile_path: &profile,
                checkpoint_path: Some(&checkpoint),
                checkpoint_interval_secs: 3600.0,
                final_checkpoint: true,
                config_toml: &raw,
                t2_hash: [1; 32],
                t3_hash: [2; 32],
                memory_limit: u64::MAX,
            };
            let cancel = AtomicBool::new(false);
            let mut options = l1::Options {
                cancel: Some(&cancel),
                action_values: true,
                l1_boards: 2,
                l1_eval_boards: 2,
                ..Default::default()
            };
            options.trunk.iterations = 2;
            options.trunk.eval_every = 1;
            let baseline = drive(request(options), None, None, &mut |event| {
                if matches!(event, TrunkRunObservation::Progress { metrics } if metrics.iteration == 1) {
                    cancel.store(true, Ordering::Relaxed);
                }
                Ok(())
            })
            .unwrap();
            assert_eq!(result_status(&baseline, options), StopReason::Cancelled);
            assert_eq!(baseline.solution.iterations, 1);
            assert_eq!(baseline.solution.checkpoints.last().unwrap().iteration, 1);
            assert!(baseline.solution.action_values.is_some());
            let raw_nash_conv = baseline.solution.checkpoints[0].evaluation.nash_conv;
            let target = raw_nash_conv * (5.0 / 12.0);
            assert!(
                raw_nash_conv / 3.0 <= target && target < raw_nash_conv / 2.0,
                "{seats} seats: {raw_nash_conv}"
            );
            cancel.store(false, Ordering::Relaxed);
            options.trunk.target_nash_conv = target_nash_conv(&tree, Some(target));
            let result = drive(request(options), None, None, &mut |event| {
                if matches!(event, TrunkRunObservation::Progress { metrics } if metrics.iteration == 0) {
                    cancel.store(true, Ordering::Relaxed);
                }
                Ok(())
            })
            .unwrap();
            assert_eq!(result.solution.iterations, 0);
            assert!(result.solution.stopped_by_cancel);
            assert_eq!(
                result_status(&result, options),
                if seats == 3 {
                    StopReason::TargetReached
                } else {
                    StopReason::Cancelled
                }
            );
        }
    }

    #[test]
    fn product_bucket_dimensions_fail_at_input_with_the_offending_key() {
        let raw = "schema = 'solvers.nlh/v1'\n[table]\nplayers = 2\nstack = 6\n[tree]\nscript = 'flop, turn, river { checkdown }'\n[solver.leaves]\n";
        for (settings, key) in [
            (
                "low_spr_levels = '100:9223372036854775808x2'",
                "low_spr_levels",
            ),
            ("low_spr_levels = '100:4294967295x2'", "low_spr_levels"),
            (
                "flop_groups = 'none'\nlow_spr_levels = '100:6000000x2'",
                "low_spr_levels",
            ),
            ("buckets = 65535\nlevels = 65534", "buckets"),
            ("levels = 3", "levels"),
        ] {
            let error =
                crate::prepare::prepare_saved(&format!("{raw}{settings}"), Path::new("test.toml"))
                    .err()
                    .unwrap();
            let spot = error.downcast_ref::<spot::SpotError>().unwrap();
            assert_eq!(spot.code, spot::Code::NLH003, "{settings}: {spot}");
            assert_eq!(spot.key.as_ref().unwrap(), &format!("solver.leaves.{key}"));
        }
        let boundary = "leaf_groups = 'none'\nflop_groups = 'none'\nhand = 'none'\nlow_spr_levels = '100:4294967295x1'";
        let prepared =
            crate::prepare::prepare_saved(&format!("{raw}{boundary}"), Path::new("test.toml"))
                .unwrap();
        assert_eq!(
            prepared.lowered.trunk.leaves.low_spr_levels,
            "100:4294967295x1"
        );
    }

    const ORDERED_PREFLIGHT: &str = r#"schema = "solvers.nlh/v1"
[table]
players = 3
stack = 6
[tree]
script = 'preflop { remove raise } flop, turn, river { checkdown }'
[run]
threads = 2
memory = "2GiB"
[solver]
bunching = "ordered"
"#;

    #[test]
    fn ordered_bunching_preflight_refuses_prizes_and_partial_ranges() {
        for (section, message) in [
            (
                "\n[economics]\nkind = 'tournament'\npayouts = [100, 60, 0]",
                "\"ordered\" requires cash chip EV",
            ),
            (
                "\n[ranges]\nBTN = 'AA'",
                "\"ordered\" requires full ranges (every combo at weight 1) for all seats",
            ),
            (
                "\n[ranges]\nBTN = '22+,A2+,K2+,Q2+,J2+,T2+,92+,82+,72+,62+,52+,42+,32,AhAd:0.5'",
                "\"ordered\" requires full ranges (every combo at weight 1) for all seats",
            ),
        ] {
            let raw = format!("{ORDERED_PREFLIGHT}{section}");
            let input = crate::prepare::prepare_saved(&raw, Path::new("input.toml")).unwrap();
            let error = preflight(&input.lowered).unwrap_err();
            assert_eq!(
                error.downcast_ref::<spot::SpotError>(),
                Some(&invalid("solver.bunching", message))
            );
        }
    }

    #[test]
    fn ordered_bunching_memory_admission_can_refuse_a_legacy_sized_run() {
        let legacy = ORDERED_PREFLIGHT.replace("\"ordered\"", "true");
        let legacy = crate::prepare::prepare_saved(&legacy, Path::new("input.toml")).unwrap();
        let legacy_bytes = preflight(&legacy.lowered).unwrap().required_bytes;
        let mut ordered =
            crate::prepare::prepare_saved(ORDERED_PREFLIGHT, Path::new("input.toml")).unwrap();
        ordered.lowered.run.memory_bytes = legacy_bytes;
        let estimate = preflight(&ordered.lowered).unwrap();
        assert!(estimate.required_bytes >= legacy_bytes + 2 * 14 * 1024 * 1024);
        assert!(
            check_memory_limit(&estimate)
                .unwrap_err()
                .is::<ResourceLimit>()
        );
    }

    #[test]
    fn ordered_bunching_has_a_distinct_product_algorithm_fingerprint() {
        let prepared =
            crate::prepare::prepare_saved(ORDERED_PREFLIGHT, Path::new("input.toml")).unwrap();
        let plan = plan_run(&prepared.lowered).unwrap();
        let options = l1::Options::default();
        let providers = crate::mwsol::ValueProviders::new(plan.tree.flop_values().unwrap());
        let fingerprint =
            |bunching| algorithm_fingerprint(&options, &providers, &plan.tree, bunching).unwrap();
        let mut legacy = blake3::Hasher::new();
        legacy.update(&serde_json::to_vec(&options).unwrap());
        legacy.update(&serde_json::to_vec(&providers).unwrap());
        if let Some(solve) = plan.tree.solve_values() {
            legacy.update(&serde_json::to_vec(solve.options()).unwrap());
        }
        let off = fingerprint(Bunching::Boolean(false));
        assert_eq!(&off, legacy.finalize().as_bytes());
        legacy.update(b"bunching.v1");
        let on = fingerprint(Bunching::Boolean(true));
        assert_eq!(&on, legacy.finalize().as_bytes());
        let ordered = fingerprint(prepared.lowered.trunk.bunching);
        assert_ne!(ordered, off);
        assert_ne!(ordered, on);
    }

    #[test]
    fn evaluation_boards_are_admitted_before_tables_or_training() {
        let raw = "schema = 'solvers.nlh/v1'\n[table]\nplayers = 2\nstack = 6\n[tree]\nscript = 'preflop { remove raise } flop { replace bet [a] remove raise } turn, river { checkdown }'\n[solver.leaves]\nboards = 2\neval_boards = 2\nflop_groups = 'none'\n[run]\nthreads = 1\n";
        let mut input = crate::prepare::prepare_saved(raw, Path::new("test.toml")).unwrap();
        let small = preflight(&input.lowered).unwrap();
        assert!(small.slots > 0);
        input.lowered.run.memory_bytes = small.required_bytes;
        input.lowered.trunk.leaves.eval_boards = u32::MAX - 1;
        let plan = plan_run(&input.lowered).unwrap();
        let large = plan.resources();
        assert_eq!(large.slots, small.slots);
        assert_eq!(large.training_buffer_slots, small.training_buffer_slots);
        assert!(
            large.workspace_bytes - small.workspace_bytes
                >= (u64::from(u32::MAX) - 3) * size_of::<l1::Board>() as u64
        );
        let dir = tempfile::tempdir().unwrap();
        let result = product_run(
            ProductRunRequest {
                raw_config: &input.effective,
                plan,
                directory: dir.path(),
                config_hash: [0; 32],
                cancel: None,
                cache_root: None,
            },
            None,
            &mut |_| panic!("no table should be touched before admission"),
        );
        assert!(result.err().unwrap().is::<ResourceLimit>());
    }

    #[test]
    fn own_groups_admit_the_larger_layout_even_with_a_coarse_first_pass() {
        let raw = "schema = 'solvers.nlh/v1'\n[table]\nplayers = 3\nstack = 6\n[tree]\nscript = 'preflop { remove raise } flop { replace bet [a] remove raise } turn, river { checkdown }'\n[solver.leaves]\nboards = 2\neval_boards = 2\nflop_groups = 'none'\n";
        let mut input = crate::prepare::prepare_saved(raw, Path::new("test.toml")).unwrap();
        let own = plan_run(&input.lowered).unwrap();
        assert!(own.tree.solve_values().is_some());
        let first = provider_tree(
            &own.game,
            &input.lowered.trunk,
            TrunkCheckpointPhase::FirstPass,
        )
        .unwrap();
        assert!(first.solve_values().is_none());
        assert_eq!(first.nodes.len(), own.tree.nodes.len());
        let admitted = own.resources().slots;
        input.lowered.trunk.leaves.leaf_groups = "none".to_owned();
        let coarse = preflight(&input.lowered).unwrap();
        assert!(coarse.slots > 0);
        assert_eq!(admitted, coarse.slots * l1::OWN_FLOP_GROUPS);
    }

    #[test]
    fn the_memory_estimate_counts_stored_action_values() {
        let raw = r#"schema = "solvers.nlh/v1"
[table]
players = 3
stack = 6
[tree]
script = '''
preflop { remove raise }
flop, turn, river { checkdown }
'''
"#;
        let estimate = |raw: &str| {
            let input = crate::prepare::prepare(raw, Path::new("test.toml")).unwrap();
            preflight(&input.lowered).unwrap()
        };
        let with = estimate(raw);
        let without = estimate(&format!("{raw}[output]\naction_ev = false\n"));
        assert!(with.tree_bytes > without.tree_bytes);
        assert_eq!(
            with.required_bytes - without.required_bytes,
            with.tree_bytes - without.tree_bytes
        );
    }

    #[test]
    fn three_player_values_refresh_only_in_final_pass_and_resume() {
        let raw = r#"schema = "solvers.nlh/v1"
[table]
players = 3
stack = 6
[ranges]
BTN = "AA,KK"
SB = "QQ,JJ"
BB = "TT,99"
[tree]
script = '''
preflop { remove raise }
flop when flop_players == 2 { replace bet [a] remove raise }
flop when flop_players == 3 { replace bet [50%] remove raise }
turn, river { checkdown }
'''
[solver]
bunching = false
[solver.leaves]
buckets = 2
levels = 1
low_spr_levels = "none"
flop_groups = "none"
hand = "none"
opponent_levels = "none"
[solver.values.solve]
flops = 1
training_deals = 8
value_deals = 4
refresh_every = 2
refresh_until = 2
"#;
        let input = crate::prepare::prepare_saved(raw, Path::new("test.toml")).unwrap();
        let settings = &input.lowered.trunk;
        let game = configured_game(&input.lowered).unwrap();
        let make_tree = |phase| provider_tree(&game, settings, phase).unwrap();
        let first_tree = make_tree(TrunkCheckpointPhase::FirstPass);
        let final_tree = make_tree(TrunkCheckpointPhase::FinalPass);
        let straight_tree = make_tree(TrunkCheckpointPhase::FinalPass);
        let resumed_tree = make_tree(TrunkCheckpointPhase::FinalPass);
        let model = l0::Model::new(&game, &Synthetic, l0::EvaluationOptions::default()).unwrap();
        let cards = card_spec(&settings.leaves).unwrap();
        let dir = tempfile::tempdir().unwrap();
        let profile = dir.path().join("pass1.profile.json");
        let checkpoint = dir.path().join("checkpoint.mwckpt");
        let request = |tree, iterations| {
            let mut options = l1::Options::default();
            options.trunk.iterations = iterations;
            options.trunk.eval_every = 1;
            options.l1_boards = 2;
            options.l1_eval_boards = 2;
            RunRequest {
                tree,
                model: &model,
                strength: &StrengthDimensions,
                cards: &cards,
                options,
                first_pass_iterations: 1,
                own_leaf_groups: true,
                profile_path: &profile,
                checkpoint_path: Some(&checkpoint),
                checkpoint_interval_secs: 3600.0,
                final_checkpoint: true,
                config_toml: &input.effective,
                t2_hash: [1; 32],
                t3_hash: [2; 32],
                memory_limit: u64::MAX,
            }
        };
        let run = |tree, iterations, resume_path: Option<&Path>| {
            let mut phase = TrunkCheckpointPhase::FirstPass;
            let mut refreshes = Vec::new();
            let result = drive(
                request(tree, iterations),
                Some(&first_tree),
                resume_path.map(TrunkCheckpoint::open).transpose().unwrap(),
                &mut |event| {
                    match event {
                        TrunkRunObservation::Phase { phase: current, .. } => phase = current,
                        TrunkRunObservation::ValueRefresh(refresh) => {
                            assert_eq!(phase, TrunkCheckpointPhase::FinalPass);
                            assert!(refresh.solved_leaves > 0 && !refresh.interrupted);
                            refreshes.push(refresh.iteration);
                        }
                        _ => {}
                    }
                    Ok(())
                },
            )
            .unwrap();
            (result, refreshes)
        };
        let (straight, full_refreshes) = run(&straight_tree, 3, None);
        let (_, first_refreshes) = run(&final_tree, 2, None);
        let (resumed, later_refreshes) = run(&resumed_tree, 3, Some(checkpoint.as_path()));
        assert_eq!(full_refreshes, [1, 2]);
        assert_eq!(first_refreshes, full_refreshes);
        assert!(later_refreshes.is_empty());
        let straight_json =
            serde_json::to_vec(&straight.solution.average.export(&straight_tree)).unwrap();
        let resumed_json =
            serde_json::to_vec(&resumed.solution.average.export(&resumed_tree)).unwrap();
        assert_eq!(straight_json, resumed_json);
        let straight_tables = straight_tree
            .solve_values()
            .unwrap()
            .encode_state()
            .unwrap();
        assert_eq!(
            straight_tables,
            resumed_tree.solve_values().unwrap().encode_state().unwrap()
        );

        // A fresh tree has no tables until it reads the saved state. Re-evaluation
        // must use those tables even when the scheduled refreshes are over.
        let frozen_tree = make_tree(TrunkCheckpointPhase::FinalPass);
        let (metadata, mut file) = TrunkCheckpoint::open(&checkpoint).unwrap();
        let groups = l1::LeafFlopGroups::Own {
            groups: l1::OWN_FLOP_GROUPS,
            profile: profile.clone(),
        }
        .resolve(&frozen_tree, &model, &StrengthDimensions)
        .unwrap();
        let spec = l1::LeafCardSpec {
            flops: groups
                .iter()
                .flatten()
                .map(|(z, g)| (*z, g.as_ref()))
                .collect(),
            low_spr_levels: cards.low_spr_levels,
        };
        let source =
            l1::LeafCards::new(&frozen_tree, cards.source(&StrengthDimensions), &spec).unwrap();
        let mut options = request(&frozen_tree, 3).options;
        options.state_phase = 2;
        let mut state = l1::read_state(&frozen_tree, &model, &source, options, &mut file).unwrap();
        let average = state.average(&frozen_tree, &model);
        let boards = l1::evaluation_boards(&source, &options);
        let evaluate = |state: &l1::State| {
            l1::evaluate_configured(
                &frozen_tree,
                &average,
                &model,
                state.postflop(),
                &boards,
                &options,
            )
            .unwrap()
        };
        let without = evaluate(&state).nash_conv;
        assert_eq!(metadata.phase, TrunkCheckpointPhase::FinalPass);
        state.restore_flop_tables(&frozen_tree).unwrap();
        let saved = resumed
            .solution
            .checkpoints
            .last()
            .unwrap()
            .evaluation
            .nash_conv;
        let restored = evaluate(&state);
        assert_ne!(without, saved);
        assert_eq!(restored.nash_conv, saved);
        assert_eq!(
            frozen_tree.solve_values().unwrap().encode_state().unwrap(),
            straight_tables
        );
    }

    #[test]
    #[ignore = "requires prebuilt trunk tables in SOLVERS_CACHE_DIR"]
    fn checkpoint_failures_still_publish_product_solution() {
        let cache = std::path::PathBuf::from(std::env::var_os("SOLVERS_CACHE_DIR").unwrap());
        let raw = "schema = 'solvers.nlh/v1'\n[table]\nplayers = 3\nstack = 10\n[tree]\nscript = 'flop, turn, river { checkdown }'\n[solver.stop]\nmax_iterations = 2\ncheck_every = 1\n[solver.leaves]\nboards = 2\neval_boards = 2\n[run]\nthreads = 1\ncheckpoint_interval = '0.000001s'\n";
        for fail_final in [false, true] {
            let prepared = crate::prepare::prepare(raw, Path::new("test.toml")).unwrap();
            let dir = tempfile::tempdir().unwrap();
            let missing = dir.path().join("missing");
            let checkpoint = missing.join("checkpoint.mwckpt");
            let mut warnings = 0;
            let result = product_run_with_checkpoint(
                ProductRunRequest {
                    raw_config: &prepared.effective,
                    plan: plan_run(&prepared.lowered).unwrap(),
                    directory: dir.path(),
                    config_hash: [0; 32],
                    cancel: None,
                    cache_root: Some(&cache),
                },
                None,
                Some(&checkpoint),
                &mut |event| {
                    if let TrunkRunObservation::Warning { .. } = event {
                        warnings += 1;
                        if !fail_final {
                            std::fs::create_dir_all(&missing)?;
                        }
                    }
                    Ok(())
                },
            )
            .unwrap();
            assert!(warnings > 0);
            assert_eq!(result.checkpoint_error.is_some(), fail_final);
            assert!(dir.path().join(runfiles::RUN_SOLUTION_FILE).is_file());
            if let Some(error) = result.checkpoint_error {
                assert!(error.to_string().contains("checkpoint.mwckpt"));
            }
        }
    }

    #[test]
    fn checkpoint_io_failures_are_deferred_but_observer_errors_propagate() {
        let raw = "schema = 'solvers.nlh/v1'\n[table]\nplayers = 3\nstack = 3\n[ranges]\nBTN = 'AA,KK'\nSB = 'AA,KK'\nBB = 'AA,KK'\n[tree]\nscript = '''preflop { replace raise [a] }\npreflop when aggressions >= 1 { remove raise }\nflop { replace bet [a] remove raise }\nturn, river { checkdown }'''\n";
        let game = l0::game_from_config(raw, Path::new("test.toml")).unwrap();
        let tree = l0::Tree::build_with(&game, l0::FlopValues::JOINT).unwrap();
        let model = l0::Model::new(&game, &Synthetic, l0::EvaluationOptions::default()).unwrap();
        let leaves = crate::input::Leaves {
            buckets: 1,
            levels: 1,
            low_spr_levels: "none".into(),
            flop_groups: "none".into(),
            hand: "none".into(),
            opponent_levels: "none".into(),
            ..Default::default()
        };
        let cards = card_spec(&leaves).unwrap();
        let dir = tempfile::tempdir().unwrap();
        let profile = dir.path().join("pass1.profile.json");
        let checkpoint = dir.path().join("missing/checkpoint.mwckpt");
        let mut options = l1::Options::default();
        options.trunk.iterations = 1;
        options.trunk.eval_every = 1;
        options.l1_boards = 2;
        options.l1_eval_boards = 2;
        options.max_seconds = None;
        let request = |options| RunRequest {
            tree: &tree,
            model: &model,
            strength: &StrengthDimensions,
            cards: &cards,
            options,
            first_pass_iterations: 1,
            own_leaf_groups: true,
            profile_path: &profile,
            checkpoint_path: Some(&checkpoint),
            checkpoint_interval_secs: 3600.0,
            final_checkpoint: true,
            config_toml: raw,
            t2_hash: [1; 32],
            t3_hash: [2; 32],
            memory_limit: u64::MAX,
        };

        let mut warnings = 0;
        let mut req = request(options);
        req.own_leaf_groups = false;
        req.checkpoint_interval_secs = f64::MIN_POSITIVE;
        let result = drive(req, None, None, &mut |event| {
            if let TrunkRunObservation::Warning { message } = event {
                assert!(message.contains("writing ") && message.contains("checkpoint.mwckpt"));
                warnings += 1;
            }
            Ok(())
        })
        .unwrap();
        assert!(warnings > 0);
        assert_eq!(result.solution.iterations, 1);
        assert!(matches!(
            result.checkpoint_error,
            Some(crate::checkpoint::CheckpointError::WriteIo { .. })
        ));
        let mut req = request(options);
        req.checkpoint_interval_secs = f64::MIN_POSITIVE;
        let first = solve_phase(
            &req,
            TrunkCheckpointPhase::FirstPass,
            0,
            0.0,
            None,
            None,
            &mut |_| Ok(()),
        )
        .unwrap();
        assert!(first.checkpoint_error.is_none());
        let mut req = request(options);
        req.own_leaf_groups = false;
        req.checkpoint_interval_secs = f64::MIN_POSITIVE;
        let error = drive(req, None, None, &mut |event| {
            if matches!(event, TrunkRunObservation::Warning { .. }) {
                anyhow::bail!("observer refused warning");
            }
            Ok(())
        })
        .err()
        .unwrap();
        assert_eq!(error.to_string(), "observer refused warning");
    }

    #[test]
    fn phases_resume_and_rehydrate_profile_from_checkpoint() {
        let raw = "schema = 'solvers.nlh/v1'\n[table]\nplayers = 3\nstack = 3\n[ranges]\nBTN = 'AA,KK'\nSB = 'AA,KK'\nBB = 'AA,KK'\n[tree]\nscript = '''preflop { replace raise [a] }\npreflop when aggressions >= 1 { remove raise }\nflop { replace bet [a] remove raise }\nturn, river { checkdown }'''\n";
        let game = l0::game_from_config(raw, Path::new("test.toml")).unwrap();
        let tree = l0::Tree::build_with(&game, l0::FlopValues::JOINT).unwrap();
        let model = l0::Model::new(&game, &Synthetic, l0::EvaluationOptions::default()).unwrap();
        let leaves = crate::input::Leaves {
            buckets: 1,
            levels: 1,
            low_spr_levels: "none".into(),
            flop_groups: "none".into(),
            hand: "none".into(),
            opponent_levels: "none".into(),
            ..Default::default()
        };
        let cards = card_spec(&leaves).unwrap();
        let dir = tempfile::tempdir().unwrap();
        let profile = dir.path().join("pass1.profile.json");
        let checkpoint = dir.path().join("checkpoint.mwckpt");
        let mut options = l1::Options::default();
        options.trunk.iterations = 1;
        options.trunk.eval_every = 1;
        options.l1_boards = 2;
        options.l1_eval_boards = 2;
        options.max_seconds = Some(f64::MIN_POSITIVE);
        let request = |options| RunRequest {
            tree: &tree,
            model: &model,
            strength: &StrengthDimensions,
            cards: &cards,
            options,
            first_pass_iterations: 1,
            own_leaf_groups: true,
            profile_path: &profile,
            checkpoint_path: Some(&checkpoint),
            checkpoint_interval_secs: 3600.0,
            final_checkpoint: true,
            config_toml: raw,
            t2_hash: [1; 32],
            t3_hash: [2; 32],
            memory_limit: u64::MAX,
        };
        let first = drive(request(options), None, None, &mut |_| Ok(())).unwrap();
        assert_eq!(first.phase, TrunkCheckpointPhase::FirstPass);
        assert_eq!(result_status(&first, options), StopReason::TimeLimit);
        assert!(checkpoint.is_file());
        let first_bytes = std::fs::read(&checkpoint).unwrap();
        let mut suspended = request(options);
        suspended.final_checkpoint = false;
        let suspended = drive(suspended, None, None, &mut |_| Ok(())).unwrap();
        assert_eq!(suspended.phase, TrunkCheckpointPhase::FirstPass);
        assert_eq!(result_status(&suspended, options), StopReason::TimeLimit);
        assert_eq!(std::fs::read(&checkpoint).unwrap(), first_bytes);
        // A checkpoint solved with other tables, for example a chip EV one from
        // before solver.bunching, is refused rather than resumed.
        let mut other_tables = request(options);
        other_tables.t3_hash = [3; 32];
        let Err(refused) = drive(
            other_tables,
            None,
            Some(TrunkCheckpoint::open(&checkpoint).unwrap()),
            &mut |_| Ok(()),
        ) else {
            panic!("a checkpoint of other tables resumed");
        };
        assert!(refused.to_string().contains("table identity mismatch"));
        let mut boundary = request(options);
        boundary.options.max_seconds = None;
        boundary.final_checkpoint = false;
        let mut phase_saves = Vec::new();
        let boundary_run = drive(boundary, None, None, &mut |event| {
            if let TrunkRunObservation::Checkpoint { phase, iteration } = event {
                phase_saves.push((phase, iteration));
            }
            Ok(())
        })
        .unwrap();
        assert_eq!(boundary_run.phase, TrunkCheckpointPhase::FinalPass);
        assert_eq!(phase_saves, [(TrunkCheckpointPhase::FirstPass, 1)]);
        assert_eq!(
            TrunkCheckpoint::open(&checkpoint).unwrap().0.phase,
            TrunkCheckpointPhase::FirstPass
        );
        options.max_seconds = None;
        let final_run = drive(
            request(options),
            None,
            Some(TrunkCheckpoint::open(&checkpoint).unwrap()),
            &mut |_| Ok(()),
        )
        .unwrap();
        assert_eq!(final_run.phase, TrunkCheckpointPhase::FinalPass);
        assert_eq!(final_run.pass1_iterations, 1);
        let mut crossed_during_final_eval = options;
        crossed_during_final_eval.max_seconds = Some(f64::MIN_POSITIVE);
        assert_eq!(
            result_status(&final_run, crossed_during_final_eval),
            StopReason::MaxIterations
        );
        assert!(profile.is_file());
        // The first pass has consumed the whole cumulative budget. Even
        // though final-pass options still request one iteration, it must not
        // train when the phase receives zero remaining time.
        let mut limited = options;
        limited.max_seconds = Some(1.0);
        let mut limited_request = request(limited);
        limited_request.checkpoint_path = None;
        let exhausted = solve_phase(
            &limited_request,
            TrunkCheckpointPhase::FinalPass,
            1,
            1.0,
            final_run.pass1_profile_hash,
            None,
            &mut |_| Ok(()),
        )
        .unwrap();
        assert_eq!(exhausted.solution.iterations, 0);
        assert_eq!(result_status(&exhausted, limited), StopReason::TimeLimit);
        std::fs::remove_file(&profile).unwrap();
        let resumed = drive(
            request(options),
            None,
            Some(TrunkCheckpoint::open(&checkpoint).unwrap()),
            &mut |_| Ok(()),
        )
        .unwrap();
        assert_eq!(resumed.phase, TrunkCheckpointPhase::FinalPass);
        assert!(profile.is_file());
        assert_eq!(resumed.solution.iterations, final_run.solution.iterations);
        for (index, node) in tree.nodes.iter().enumerate() {
            if node.actor.is_some() {
                for class in 0..169 {
                    assert_eq!(
                        resumed.solution.average.row(&tree, index, class),
                        final_run.solution.average.row(&tree, index, class)
                    );
                }
            }
        }
    }
}
