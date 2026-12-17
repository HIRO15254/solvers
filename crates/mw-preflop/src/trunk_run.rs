//! Product trunk phase orchestration over a prepared game, tables and card source.
//!
//! The caller owns setup, resource admission and publishing the final artifacts.
use std::fs::File;
use std::io::Write;
use std::path::Path;
use std::time::Instant;

use anyhow::{Context, Result, ensure};
use serde::Serialize;

use crate::checkpoint::{TrunkCheckpoint, TrunkCheckpointMetadata, TrunkCheckpointPhase};
use crate::metrics::TrunkMetricsRow;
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
fn evaluation_options(bunching: bool) -> l0::EvaluationOptions {
    l0::EvaluationOptions {
        fold_cards: bunching,
        disjoint_hands: bunching,
        board_cards: bunching,
        ..Default::default()
    }
}

const TABLE_MISMATCH: &str = "checkpoint table identity mismatch: it was solved with other preflop \
    tables, for example before solver.bunching; re-solve from the current configuration";

fn card_spec(leaves: &crate::input::Leaves) -> Result<l1::CardSpec> {
    let mut cards = l1::CardSpec::recommended();
    cards.buckets = [usize::from(leaves.buckets); 3];
    cards.levels = usize::from(leaves.levels);
    cards.prior = leaves.prior;
    cards.reach = match leaves.reach.as_str() {
        "current" => l1::RelativeReach::Current,
        "average" => l1::RelativeReach::Average,
        other => anyhow::bail!("invalid reach {other}"),
    };
    cards.flops = l1::FlopClusters::from_spec(&leaves.flop_groups)?;
    cards.hand = l1::HandSplit::parse(&leaves.hand)?;
    cards.opponent_levels = l1::parse_streets(&leaves.opponent_levels)?;
    cards.low_spr_levels = l1::parse_low_spr_levels(&leaves.low_spr_levels)?;
    cards.leaf_flops = (leaves.leaf_groups == "own").then_some(l1::OWN_FLOP_GROUPS);
    Ok(cards)
}

struct StrengthDimensions;
impl l1::BucketSource for StrengthDimensions {
    fn count(&self, _: crate::Street) -> usize {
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

/// Validate three-player script limits without preparing any value tables.
pub fn validate_providers(config: &crate::input::Lowered) -> Result<()> {
    let settings = &config.trunk;
    let game = crate::HoldemGame::new(&config.game, &config.utility, &config.rake)?;
    let tree = provider_tree(&game, settings, TrunkCheckpointPhase::FinalPass)?;
    validate_provider_tree(&game, &tree)?;
    Ok(())
}

pub fn preflight(config: &crate::input::Lowered) -> Result<TrunkPreflight> {
    let settings = &config.trunk;
    let game = crate::HoldemGame::new(&config.game, &config.utility, &config.rake)?;
    let tree = provider_tree(&game, settings, TrunkCheckpointPhase::FinalPass)?;
    validate_provider_tree(&game, &tree)?;
    let cards = card_spec(&settings.leaves)?;
    let strength = StrengthDimensions;
    let base = cards.source(&strength);
    let spec = l1::LeafCardSpec {
        flops: Vec::new(),
        low_spr_levels: cards.low_spr_levels,
    };
    let source = l1::LeafCards::new(&tree, base, &spec)?;
    let pass1 = l1::Strategies::layout(&tree, &source);
    // Own 49-group mappings may be larger than a coarser global mapping.
    let own = l1::FlopClusters::recommended();
    let own_spec = l1::LeafCardSpec {
        flops: if settings.leaves.leaf_groups == "own" {
            tree.nodes
                .iter()
                .enumerate()
                .filter_map(|(i, node)| {
                    node.terminal
                        .as_ref()
                        .and_then(|t| t.joint())
                        .map(|_| (i, Some(&own)))
                })
                .collect()
        } else {
            Vec::new()
        },
        low_spr_levels: cards.low_spr_levels,
    };
    let own_source = l1::LeafCards::new(&tree, base, &own_spec)?;
    let last = l1::Strategies::layout(&tree, &own_source);
    let slots = pass1.slots.max(last.slots);
    let boards = settings.leaves.boards as usize;
    let threads = config.run.threads;
    let training_buffer_slots = pass1
        .training_buffer_slots(threads, boards)
        .max(last.training_buffer_slots(threads, boards));
    let strategy_bytes = (slots as u64)
        .checked_mul(16)
        .context("preflop storage size overflow")?;
    // T2: 169² triples of u64. T3: 169 times the triangular 169²
    // table of 13 f32. Allow three T3 payloads for loading, hashing and
    // process overhead: a small cached L0 run measured 272 MB peak working
    // set against one 126 MB T3 payload. EHS² additionally needs its board
    // index and cache; reserve one GiB for those.
    let mut table_bytes = 169u64 * 169 * 24
        + 3 * 169 * (169 * 170 / 2) * 13 * 4
        + if last.slots > 0 {
            1024 * 1024 * 1024
        } else {
            0
        };
    if settings.bunching {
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
    // Calibrated (2026-11) against the peaks of 32-thread Linux solves of six
    // trees and of 4-16-thread Windows product solves, one with 128 boards.
    // The training buffers dominate: Linux peaks reached 8.5 bytes per buffer
    // slot (glibc keeps freed buffers in per-thread arenas), Windows 6.0.
    const WORKSPACE_BYTES_PER_BUFFER_SLOT: u64 = 10;
    const WORKSPACE_BYTES_PER_LEAF_BOARD: u64 = 64 * 1024;
    const WORKSPACE_BYTES_PER_THREAD: u64 = 64 * 1024 * 1024;
    let workspace_bytes = (training_buffer_slots as u64)
        .saturating_mul(WORKSPACE_BYTES_PER_BUFFER_SLOT)
        .saturating_add(
            (last.leaves() as u64)
                .saturating_mul(boards as u64)
                .saturating_mul(WORKSPACE_BYTES_PER_LEAF_BOARD),
        )
        .saturating_add((threads as u64).saturating_mul(WORKSPACE_BYTES_PER_THREAD));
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
    let result = TrunkPreflight {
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
    Ok(result)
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
/// Inspect the saved phase and iteration before adopting a resume destination.
pub fn checkpoint_iteration(path: &Path) -> Result<(TrunkCheckpointPhase, u64)> {
    let (metadata, mut file) = TrunkCheckpoint::open(path)?;
    let iteration = l1::peek_iteration(&mut file)
        .map_err(|error| crate::checkpoint::CheckpointError::TrunkState(format!("{error:#}")))?;
    Ok((metadata.phase, iteration))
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
    pub status: String,
    pub iterations: u64,
    pub pass1_iterations: u64,
    pub wall_secs: f64,
    pub evaluation: Option<l1::Evaluation>,
    pub utility_unit: &'static str,
    pub config_hash: String,
    pub value_providers: crate::mwsol::ValueProviders,
}

/// Inputs for a product trunk run.
pub struct ProductRunRequest<'a> {
    pub raw_config: &'a str,
    pub config: crate::input::Lowered,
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
    use crate::trunk::tables::{
        BoardRankTable, DEFAULT_T3_SAMPLES, HuShowdownTable, ThreeWayTable,
    };
    check_memory_limit(&preflight(&request.config)?)?;
    let settings = &request.config.trunk;
    let directory = request.directory;
    let cache = request
        .cache_root
        .context("P2 requires a cache directory; pass --cache-dir or set SOLVERS_CACHE_DIR")?;
    let game = crate::HoldemGame::new(
        &request.config.game,
        &request.config.utility,
        &request.config.rake,
    )?;
    let tree = provider_tree(&game, settings, TrunkCheckpointPhase::FinalPass)?;
    let pool = rayon::ThreadPoolBuilder::new()
        .num_threads(request.config.run.threads)
        .build()?;
    let tables_path = cache.join("p2-trunk");
    let start = Instant::now();
    let cached = tables_path.join("t2-v1.bin").exists();
    let t2 = pool.install(|| HuShowdownTable::load_or_build(&tables_path))?;
    observer(TrunkRunObservation::Tables {
        table: "T2",
        cached,
        elapsed_secs: start.elapsed().as_secs_f64(),
    })?;
    let start = Instant::now();
    let deal = t3_deal(settings.bunching);
    let cached = tables_path
        .join(ThreeWayTable::file_name(DEFAULT_T3_SAMPLES, 0, deal))
        .exists();
    let t3 = pool.install(|| {
        ThreeWayTable::load_or_build_dealt(&tables_path, DEFAULT_T3_SAMPLES, 0, deal)
    })?;
    observer(TrunkRunObservation::Tables {
        table: "T3",
        cached,
        elapsed_secs: start.elapsed().as_secs_f64(),
    })?;
    let ranks = if settings.bunching {
        let start = Instant::now();
        let cached = tables_path.join(BoardRankTable::FILE_NAME).exists();
        let ranks = pool.install(|| BoardRankTable::load_or_build(&tables_path, &t2))?;
        observer(TrunkRunObservation::Tables {
            table: "T2 board ranks",
            cached,
            elapsed_secs: start.elapsed().as_secs_f64(),
        })?;
        Some(ranks)
    } else {
        None
    };
    let table_refs = (&t2, &t3, ranks.as_ref());
    let model = l0::Model::new(&game, &table_refs, evaluation_options(settings.bunching))?;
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
        let table = pool.install(|| {
            Ehs2Abstraction::load_or_build(
                params,
                &[
                    crate::Street::Flop,
                    crate::Street::Turn,
                    crate::Street::River,
                ],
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
    let cards = card_spec(&settings.leaves)?;
    let mut options = l1::Options::default();
    options.trunk.iterations = settings.stop.max_iterations;
    options.trunk.eval_every = settings.stop.check_every;
    options.trunk.target_nash_conv = target_nash_conv(&tree, settings.stop.target);
    options.trunk.k4_samples = Some(crate::trunk::K4_SAMPLES as u64);
    options.trunk.k4_min_samples = Some(crate::trunk::K4_MIN_SAMPLES as u64);
    options.l1_boards = settings.leaves.boards;
    options.l1_eval_boards = settings.leaves.eval_boards;
    options.max_seconds = request.config.run.max_time_seconds;
    options.cancel = request.cancel;
    options.action_values = request.config.output.action_ev;
    let checkpoint_path = directory.join(runfiles::RUN_CHECKPOINT_FILE);
    let profile_path = directory.join(runfiles::RUN_PASS1_PROFILE_FILE);
    let t2_hash = *t2.payload_hash().as_bytes();
    let t3_hash = *t3.payload_hash().as_bytes();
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
        checkpoint_interval_secs: request.config.run.checkpoint_interval_seconds,
        config_toml: request.raw_config,
        t2_hash,
        t3_hash,
        memory_limit: request.config.run.memory_bytes,
    };
    let first_pass_tree = (phase_request.own_leaf_groups
        && settings.values.three_way == l0::FlopProvider::Solve)
        .then(|| provider_tree(&game, settings, TrunkCheckpointPhase::FirstPass))
        .transpose()?;
    let result = pool.install(|| {
        drive(
            phase_request,
            first_pass_tree.as_ref(),
            checkpoint,
            observer,
        )
    })?;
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
    let utility_unit = if matches!(request.config.utility, crate::UtilityConfig::ChipEv) {
        "BB"
    } else {
        "prizes"
    };
    if result.phase == TrunkCheckpointPhase::FinalPass {
        // Record the value providers and model settings separately from the public tree.
        let mut algorithm = blake3::Hasher::new();
        algorithm.update(&serde_json::to_vec(&options)?);
        algorithm.update(&serde_json::to_vec(&value_providers)?);
        if let Some(solve) = tree.solve_values() {
            algorithm.update(&serde_json::to_vec(solve.options())?);
        }
        if settings.bunching {
            algorithm.update(b"bunching.v1");
        }
        let algorithm_fingerprint = *algorithm.finalize().as_bytes();
        let abstraction_fingerprint = result.source_identity;
        let mut identity = blake3::Hasher::new();
        identity.update(&tree.game_fingerprint);
        identity.update(&algorithm_fingerprint);
        identity.update(&abstraction_fingerprint);
        let identities = crate::trunk_solution::TrunkSolutionIdentity {
            algorithm_fingerprint,
            abstraction_fingerprint,
            configuration_fingerprint: *identity.finalize().as_bytes(),
            stop_status: status.to_owned(),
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
            t3_hash,
            t3_samples: DEFAULT_T3_SAMPLES,
            t3_seed: 0,
            k4_samples: crate::trunk::K4_SAMPLES,
            k4_min_samples: crate::trunk::K4_MIN_SAMPLES,
            eval_seed: options.l1_eval_seed,
            alpha: options.trunk.alpha,
            beta: options.trunk.beta,
            gamma: options.trunk.gamma,
            eval_every: options.trunk.eval_every,
            value_providers,
        };
        let storage = match request.config.output.probability_encoding {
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
        status: status.to_owned(),
        iterations,
        pass1_iterations,
        wall_secs: result.elapsed_secs,
        evaluation,
        utility_unit,
        config_hash: runfiles::config_hash_hex(&request.config_hash),
        value_providers,
    })
}

/// Re-evaluate the exact average stored in a trunk checkpoint. A run directory
/// resolves to its checkpoint; the preflop-only solution cannot provide the
/// postflop average by itself.
pub fn evaluate_artifact(
    path: &Path,
    cache_root: Option<&Path>,
    eval_boards: Option<usize>,
    seed: Option<u64>,
) -> Result<l1::Evaluation> {
    with_artifact(
        path,
        cache_root,
        |tree, model, source, mut options, state| {
            if let Some(n) = eval_boards {
                options.l1_eval_boards =
                    u32::try_from(n).context("evaluation board count exceeds u32")?;
            }
            ensure!(
                options.l1_eval_boards >= 2 && options.l1_eval_boards.is_multiple_of(2),
                "evaluation boards must be even and at least two"
            );
            if let Some(seed) = seed {
                options.l1_eval_seed = seed;
            }
            let boards = l1::evaluation_boards(source, &options);
            let average = state.average(tree, model);
            l1::evaluate(
                tree,
                &average,
                model,
                state.postflop(),
                &boards,
                (options.l1_eval_control, options.l1_eval_regression),
            )
        },
    )
}

/// Write a trunk checkpoint's postflop average in the `P2L1AVG2` format that
/// `l1_leaf_diag --postflop` reads, and its preflop average as a
/// `p2-class-profile` document, so experiments can score a product run's leaves.
pub fn export_artifact(
    path: &Path,
    cache_root: Option<&Path>,
    postflop: &Path,
    profile: &Path,
) -> Result<()> {
    with_artifact(path, cache_root, |tree, model, _, _, state| {
        let mut out =
            File::create(postflop).with_context(|| format!("creating {}", postflop.display()))?;
        state.postflop().write_average(tree, &mut out)?;
        let document = serde_json::to_vec(&state.average(tree, model).export(tree))?;
        std::fs::write(profile, document).with_context(|| format!("writing {}", profile.display()))
    })
}

/// Rebuild the game, tables, card source and L1 state of a trunk checkpoint (or
/// a run directory's checkpoint) and hand them to `f`.
fn with_artifact<R>(
    path: &Path,
    cache_root: Option<&Path>,
    f: impl FnOnce(
        &l0::Tree,
        &l0::Model<'_>,
        &dyn l1::BucketSource,
        l1::Options,
        l1::State,
    ) -> Result<R>,
) -> Result<R> {
    use crate::card_abstraction::{Ehs2Abstraction, Ehs2Params};
    use crate::trunk::tables::{
        BoardRankTable, DEFAULT_T3_SAMPLES, HuShowdownTable, ThreeWayTable,
    };
    let checkpoint_path = if path.is_dir() {
        path.join(runfiles::RUN_CHECKPOINT_FILE)
    } else {
        path.to_owned()
    };
    let (metadata, mut file) = TrunkCheckpoint::open(&checkpoint_path)?;
    let prepared = crate::prepare::prepare(&metadata.config_toml, Path::new("embedded.toml"))?;
    let config = &prepared.lowered;
    let settings = &config.trunk;
    let cache = cache_root
        .context("P2 requires a cache directory; pass --cache-dir or set SOLVERS_CACHE_DIR")?;
    let game = crate::HoldemGame::new(&config.game, &config.utility, &config.rake)?;
    let tree = provider_tree(&game, settings, metadata.phase)?;
    let table_dir = cache.join("p2-trunk");
    let t2 = HuShowdownTable::load_or_build(&table_dir)?;
    let t3 = ThreeWayTable::load_or_build_dealt(
        &table_dir,
        DEFAULT_T3_SAMPLES,
        0,
        t3_deal(settings.bunching),
    )?;
    ensure!(
        *t2.payload_hash().as_bytes() == metadata.t2_hash
            && *t3.payload_hash().as_bytes() == metadata.t3_hash,
        TABLE_MISMATCH
    );
    let ranks = settings
        .bunching
        .then(|| BoardRankTable::load_or_build(&table_dir, &t2))
        .transpose()?;
    let tables = (&t2, &t3, ranks.as_ref());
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
            &[
                crate::Street::Flop,
                crate::Street::Turn,
                crate::Street::River,
            ],
            Some(&ehs_path),
        ))
    } else {
        None
    };
    let strength: &dyn l1::BucketSource = strength_table
        .as_ref()
        .map_or(&dummy as &dyn l1::BucketSource, |table| table);
    let cards = card_spec(&settings.leaves)?;
    let groups = if has_l1
        && metadata.phase == TrunkCheckpointPhase::FinalPass
        && settings.leaves.leaf_groups == "own"
    {
        let profile = metadata
            .pass1_profile_json
            .as_deref()
            .context("checkpoint lacks first-pass profile")?;
        ensure!(
            metadata.pass1_profile_hash == Some(*blake3::hash(profile.as_bytes()).as_bytes()),
            "embedded first-pass profile checksum mismatch"
        );
        let mut tmp = tempfile::NamedTempFile::new()?;
        tmp.write_all(profile.as_bytes())?;
        l1::LeafFlopGroups::Own {
            groups: cards.leaf_flops.unwrap_or(l1::OWN_FLOP_GROUPS),
            profile: tmp.path().to_owned(),
        }
        .resolve(&tree, &model, strength)?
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
    let mut state = l1::read_state(&tree, &model, &source, options, &mut file)
        .map_err(|e| crate::checkpoint::CheckpointError::TrunkState(format!("{e:#}")))?;
    state.restore_flop_tables(&tree)?;
    f(&tree, &model, &source, options, state)
}

/// Inputs whose lifetimes span both phases. `options.trunk.iterations` is the
/// final-pass budget; the first-pass budget is additional.
pub struct RunRequest<'a> {
    pub tree: &'a l0::Tree,
    pub model: &'a l0::Model<'a>,
    pub strength: &'a dyn l1::BucketSource,
    pub cards: &'a l1::CardSpec,
    pub options: l1::Options<'a>,
    pub first_pass_iterations: u64,
    pub own_leaf_groups: bool,
    pub profile_path: &'a Path,
    pub checkpoint_path: Option<&'a Path>,
    pub checkpoint_interval_secs: f64,
    pub config_toml: &'a str,
    pub t2_hash: [u8; 32],
    pub t3_hash: [u8; 32],
    pub memory_limit: u64,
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
    Tables {
        table: &'static str,
        cached: bool,
        elapsed_secs: f64,
    },
}

/// A first-pass result is returned if a wall-time or stop-file limit interrupts
/// that pass. It must not be published as the final own-leaf solution.
pub struct TrunkRunResult {
    pub checkpoint_error: Option<crate::checkpoint::CheckpointError>,
    pub phase: TrunkCheckpointPhase,
    pub pass1_iterations: u64,
    pub pass1_profile_hash: Option<[u8; 32]>,
    pub source_identity: [u8; 32],
    pub elapsed_secs: f64,
    pub solution: l1::Solution,
}

fn target_nash_conv(tree: &l0::Tree, target: Option<f64>) -> Option<f64> {
    // The solver compares raw NashConv to the per-seat target times seats.
    target.map(|v| (tree.seats as f64 * v).min(f64::MAX))
}

fn result_status(result: &TrunkRunResult, options: l1::Options<'_>) -> &'static str {
    use spot::stop::StopReason;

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
    .as_str()
}

/// A separate error lets the product map admission failure to exit code 75.
#[derive(Debug, thiserror::Error)]
#[error("resource limit: P2 memory estimate {required} bytes exceeds memory limit {limit} bytes")]
pub struct ResourceLimit {
    pub required: u64,
    pub limit: u64,
}

pub fn run(
    request: RunRequest<'_>,
    observer: &mut (dyn FnMut(TrunkRunObservation) -> Result<()> + Send),
) -> Result<TrunkRunResult> {
    drive(request, None, None, observer)
}

pub fn resume(
    request: RunRequest<'_>,
    checkpoint: &Path,
    observer: &mut (dyn FnMut(TrunkRunObservation) -> Result<()> + Send),
) -> Result<TrunkRunResult> {
    drive(request, None, Some(checkpoint), observer)
}

fn drive(
    request: RunRequest<'_>,
    first_pass_tree: Option<&l0::Tree>,
    checkpoint: Option<&Path>,
    observer: &mut (dyn FnMut(TrunkRunObservation) -> Result<()> + Send),
) -> Result<TrunkRunResult> {
    ensure!(
        request.checkpoint_interval_secs.is_finite() && request.checkpoint_interval_secs > 0.0,
        "checkpoint interval must be positive and finite"
    );
    ensure!(
        !request.own_leaf_groups || request.first_pass_iterations > 0,
        "own leaf groups require a positive first-pass budget"
    );
    let mut saved = checkpoint.map(TrunkCheckpoint::open).transpose()?;
    if let Some((meta, _)) = &saved {
        ensure!(
            meta.t2_hash == request.t2_hash && meta.t3_hash == request.t3_hash,
            TABLE_MISMATCH
        );
        ensure!(
            request.own_leaf_groups || meta.phase == TrunkCheckpointPhase::FinalPass,
            "checkpoint phase does not match leaf groups"
        );
        if request.own_leaf_groups
            && meta.phase == TrunkCheckpointPhase::FinalPass
            && !request.profile_path.exists()
        {
            let profile = meta
                .pass1_profile_json
                .as_deref()
                .context("checkpoint lacks first-pass profile")?;
            ensure!(
                meta.pass1_profile_hash == Some(*blake3::hash(profile.as_bytes()).as_bytes()),
                "embedded first-pass profile checksum mismatch"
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
        if pass1_iterations < request.first_pass_iterations
            || result.solution.stopped_by_cancel
            || request
                .options
                .max_seconds
                .is_some_and(|limit| pass1_elapsed >= limit)
        {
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
    if request.own_leaf_groups {
        let bytes = std::fs::read(request.profile_path).context("reading first-pass profile")?;
        ensure!(
            profile_hash == Some(*blake3::hash(&bytes).as_bytes()),
            "first-pass profile does not match checkpoint"
        );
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
        Some(std::fs::read_to_string(request.profile_path).context("reading first-pass profile")?)
    } else {
        None
    };
    let groups = if phase == TrunkCheckpointPhase::FinalPass && request.own_leaf_groups {
        l1::LeafFlopGroups::Own {
            groups: request.cards.leaf_flops.unwrap_or(l1::OWN_FLOP_GROUPS),
            profile: request.profile_path.to_owned(),
        }
        .resolve(request.tree, request.model, request.strength)?
    } else {
        None
    };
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
    let slots = l1::Strategies::layout(request.tree, &source).slots;
    let storage_bytes = (slots as u64)
        .checked_mul(16)
        .context("preflop storage size overflow")?;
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
            ensure!(meta.phase == phase, "checkpoint phase mismatch");
            Some(
                l1::read_state(request.tree, request.model, &source, options, &mut file).map_err(
                    |e| crate::checkpoint::CheckpointError::TrunkState(format!("{e:#}")),
                )?,
            )
        }
        None => None,
    };
    let mut checkpoint_error = None;
    let mut last_checkpoint = Instant::now();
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
            if let Some(path) = request.checkpoint_path
                && (force_save
                    || p.finished
                    || last_checkpoint.elapsed().as_secs_f64() >= request.checkpoint_interval_secs)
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
    Ok(TrunkRunResult {
        checkpoint_error,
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
            let baseline = run(request(options), &mut |event| {
                if matches!(event, TrunkRunObservation::Progress { metrics } if metrics.iteration == 1) {
                    cancel.store(true, Ordering::Relaxed);
                }
                Ok(())
            })
            .unwrap();
            assert_eq!(result_status(&baseline, options), "cancelled");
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
            let result = run(request(options), &mut |event| {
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
                    "target-reached"
                } else {
                    "cancelled"
                }
            );
        }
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
        let input = crate::prepare::prepare(raw, Path::new("test.toml")).unwrap();
        let settings = &input.lowered.trunk;
        let game = l0::game_from_config(raw, Path::new("test.toml")).unwrap();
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
                config_toml: &input.effective,
                t2_hash: [1; 32],
                t3_hash: [2; 32],
                memory_limit: u64::MAX,
            }
        };
        let run = |tree, iterations, resume_path| {
            let mut phase = TrunkCheckpointPhase::FirstPass;
            let mut refreshes = Vec::new();
            let result = drive(
                request(tree, iterations),
                Some(&first_tree),
                resume_path,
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
            l1::evaluate(
                &frozen_tree,
                &average,
                &model,
                state.postflop(),
                &boards,
                (options.l1_eval_control, options.l1_eval_regression),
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
        let raw = "schema = 'solvers.nlh/v1'\n[table]\nplayers = 3\nstack = 10\n[tree]\nscript = 'flop, turn, river { checkdown }'\n[solver.stop]\nmax_iterations = 2\ncheck_every = 1\n[solver.leaves]\nleaf_groups = 'none'\nboards = 2\neval_boards = 2\n[run]\nthreads = 1\ncheckpoint_interval = '0.000001s'\n";
        for fail_final in [false, true] {
            let prepared = crate::prepare::prepare(raw, Path::new("test.toml")).unwrap();
            let dir = tempfile::tempdir().unwrap();
            let missing = dir.path().join("missing");
            let checkpoint = missing.join("checkpoint.mwckpt");
            let mut warnings = 0;
            let result = product_run_with_checkpoint(
                ProductRunRequest {
                    raw_config: &prepared.effective,
                    config: prepared.lowered,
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
            config_toml: raw,
            t2_hash: [1; 32],
            t3_hash: [2; 32],
            memory_limit: u64::MAX,
        };

        let mut warnings = 0;
        let mut req = request(options);
        req.own_leaf_groups = false;
        req.checkpoint_interval_secs = f64::MIN_POSITIVE;
        let result = run(req, &mut |event| {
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
        let error = run(req, &mut |event| {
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
            config_toml: raw,
            t2_hash: [1; 32],
            t3_hash: [2; 32],
            memory_limit: u64::MAX,
        };
        let first = run(request(options), &mut |_| Ok(())).unwrap();
        assert_eq!(first.phase, TrunkCheckpointPhase::FirstPass);
        assert_eq!(result_status(&first, options), "time-limit");
        assert!(checkpoint.is_file());
        // A checkpoint solved with other tables, for example a chip EV one from
        // before solver.bunching, is refused rather than resumed.
        let mut other_tables = request(options);
        other_tables.t3_hash = [3; 32];
        let Err(refused) = resume(other_tables, &checkpoint, &mut |_| Ok(())) else {
            panic!("a checkpoint of other tables resumed");
        };
        assert!(refused.to_string().contains("table identity mismatch"));
        options.max_seconds = None;
        let final_run = resume(request(options), &checkpoint, &mut |_| Ok(())).unwrap();
        assert_eq!(final_run.phase, TrunkCheckpointPhase::FinalPass);
        assert_eq!(final_run.pass1_iterations, 1);
        let mut crossed_during_final_eval = options;
        crossed_during_final_eval.max_seconds = Some(f64::MIN_POSITIVE);
        assert_eq!(
            result_status(&final_run, crossed_during_final_eval),
            "max-iterations"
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
        assert_eq!(result_status(&exhausted, limited), "time-limit");
        std::fs::remove_file(&profile).unwrap();
        let resumed = resume(request(options), &checkpoint, &mut |_| Ok(())).unwrap();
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
