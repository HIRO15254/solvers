use super::{
    ActionValues, Board, BucketSource, Evaluation, LeafStrategy, Sampling, Strategies,
    cards::{boards, boards_into},
    eval::evaluate_with_action_values,
    pass::{
        CHUNK, FoldedSums, Mapping, Pass, class_values, discount, folded_expectations,
        folded_seat_values, inputs, mapping_inputs, scratch,
    },
};
#[cfg(any(test, feature = "research"))]
use super::{
    FixedFlops,
    cards::{runouts_into, weighted_runouts_into},
};
use crate::input::invalid;
use crate::trunk::l0::{
    Model, Profile, SolveOptions, SolveTimings, Tree,
    eval::{Reach, solver_reaches, update_reach},
    leaves::training_leaves,
    solve::{Discounts, average_profile, backward_values, update_rows},
};
use anyhow::{Result, ensure};
use rayon::prelude::*;
use serde::Serialize;
use std::{path::Path, sync::Mutex, time::Instant};

// Chunk results are reduced on the leaf worker, which may differ from the
// worker that allocated them. Count checked-out and idle buffers together so
// nested jobs cannot retain a second full set on top of active chunk results.
struct UpdatePool {
    state: Mutex<UpdatePoolState>,
    limit: usize,
}

#[derive(Default)]
struct UpdatePoolState {
    buffers: Vec<Vec<f64>>,
    checked_out: usize,
}

impl Default for UpdatePool {
    fn default() -> Self {
        Self {
            state: Mutex::new(UpdatePoolState::default()),
            limit: 4 * rayon::current_num_threads() + 2,
        }
    }
}

impl UpdatePool {
    fn put(&self, values: Vec<f64>) {
        let mut state = self.state.lock().unwrap();
        state.checked_out -= 1;
        if state.buffers.len() + state.checked_out < self.limit {
            state.buffers.push(values);
        } else if let Some((i, smallest)) = state
            .buffers
            .iter()
            .enumerate()
            .min_by_key(|(_, buffer)| buffer.capacity())
            && values.capacity() > smallest.capacity()
        {
            state.buffers[i] = values;
        }
    }
}

fn trace_phases() -> bool {
    static ENABLED: std::sync::LazyLock<bool> =
        std::sync::LazyLock::new(|| std::env::var_os("MW_PREFLOP_L1_TIMINGS").is_some());
    *ENABLED
}

fn updates(pool: &UpdatePool, size: usize) -> Vec<f64> {
    let mut state = pool.state.lock().unwrap();
    state.checked_out += 1;
    let index = state
        .buffers
        .iter()
        .enumerate()
        .filter(|(_, values)| values.capacity() >= size)
        .min_by_key(|(_, values)| values.capacity())
        .or_else(|| {
            state
                .buffers
                .iter()
                .enumerate()
                .max_by_key(|(_, values)| values.capacity())
        })
        .map(|(i, _)| i);
    let mut values = index.map_or_else(Vec::new, |i| state.buffers.swap_remove(i));
    drop(state);
    values.truncate(size);
    values.fill(0.0);
    values.resize(size, 0.0);
    values
}

/// Per-iteration decay of the moments behind the training regression
/// coefficient. Only earlier iterations' boards enter it, so each iteration's
/// estimate stays unbiased.
const REGRESSION_DECAY: f64 = 0.95;

/// Decayed sums over boards of the checkdown `x`, `x²`, the difference
/// `d = L1 − x` and `d·x`, per class.
#[derive(Clone)]
pub(super) struct Moments {
    pub(super) weight: f64,
    pub(super) sums: [[f64; 169]; 4],
}

#[derive(Clone, Copy, Debug)]
pub struct Options<'a> {
    /// Total solve wall time, including saved elapsed time; checked after each iteration.
    pub max_seconds: Option<f64>,
    /// Stop after a finished iteration when this file exists.
    #[cfg(any(test, feature = "research"))]
    pub stop_file: Option<&'a Path>,
    /// Cooperative cancellation, checked at finished iteration boundaries.
    pub cancel: Option<&'a std::sync::atomic::AtomicBool>,
    /// Collect Preflop per-class action values from the final checkpoint.
    pub action_values: bool,
    /// Product phase is part of the resume identity.
    pub state_phase: u8,
    pub trunk: SolveOptions,
    pub l1_boards: u32,
    pub l1_seed: u64,
    pub l1_eval_boards: u32,
    pub l1_eval_seed: u64,
    /// Train on the exact L0 checkdown value plus the sampled boards' mean
    /// L1-minus-checkdown difference (an unbiased control variate).
    #[cfg(any(test, feature = "research"))]
    pub l1_train_control: bool,
    /// Scale the training control variate by a regression coefficient per
    /// leaf, seat and class fitted on earlier iterations (requires
    /// `l1_train_control`).
    #[cfg(any(test, feature = "research"))]
    pub l1_train_regression: bool,
    /// The same control variate for the evaluator's leaf estimates.
    #[cfg(any(test, feature = "research"))]
    pub l1_eval_control: bool,
    /// Scale the evaluator's control variate by each half's fitted regression
    /// coefficient per leaf and class (requires `l1_eval_control`).
    #[cfg(any(test, feature = "research"))]
    pub l1_eval_regression: bool,
    pub l1_sampling: Sampling,
    pub l1_eval_sampling: Sampling,
    /// DCFR's nonpositive-regret exponent for the postflop strategies; the
    /// trunk's `alpha` and `gamma` apply to both.
    pub l1_postflop_beta: f64,
}

impl<'a> Options<'a> {
    /// Effective (checkdown control variate, regression) switches for training.
    pub const fn training_variates(&self) -> (bool, bool) {
        #[cfg(any(test, feature = "research"))]
        {
            (self.l1_train_control, self.l1_train_regression)
        }
        #[cfg(not(any(test, feature = "research")))]
        {
            (true, true)
        }
    }

    /// Effective (checkdown control variate, regression) switches for evaluation.
    pub const fn evaluation_variates(&self) -> (bool, bool) {
        #[cfg(any(test, feature = "research"))]
        {
            (self.l1_eval_control, self.l1_eval_regression)
        }
        #[cfg(not(any(test, feature = "research")))]
        {
            (true, true)
        }
    }

    fn stop_file(&self) -> Option<&'a Path> {
        #[cfg(any(test, feature = "research"))]
        {
            self.stop_file
        }
        #[cfg(not(any(test, feature = "research")))]
        {
            None
        }
    }

    fn stop_file_requested(&self) -> bool {
        #[cfg(any(test, feature = "research"))]
        {
            self.stop_file.is_some_and(Path::exists)
        }
        #[cfg(not(any(test, feature = "research")))]
        {
            false
        }
    }
}

impl Serialize for Options<'_> {
    fn serialize<S: serde::Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        // State identity hashes these JSON bytes. Keep the original keys and
        // order, including the effective switches in every build.
        #[derive(Serialize)]
        #[serde(rename = "Options")]
        struct Effective<'a> {
            max_seconds: Option<f64>,
            #[serde(skip_serializing_if = "Option::is_none")]
            stop_file: Option<&'a Path>,
            state_phase: u8,
            #[serde(flatten)]
            trunk: &'a SolveOptions,
            l1_boards: u32,
            l1_seed: u64,
            l1_eval_boards: u32,
            l1_eval_seed: u64,
            l1_train_control: bool,
            l1_train_regression: bool,
            l1_eval_control: bool,
            l1_eval_regression: bool,
            l1_sampling: Sampling,
            l1_eval_sampling: Sampling,
            l1_postflop_beta: f64,
        }

        let (l1_train_control, l1_train_regression) = self.training_variates();
        let (l1_eval_control, l1_eval_regression) = self.evaluation_variates();
        Effective {
            max_seconds: self.max_seconds,
            stop_file: self.stop_file(),
            state_phase: self.state_phase,
            trunk: &self.trunk,
            l1_boards: self.l1_boards,
            l1_seed: self.l1_seed,
            l1_eval_boards: self.l1_eval_boards,
            l1_eval_seed: self.l1_eval_seed,
            l1_train_control,
            l1_train_regression,
            l1_eval_control,
            l1_eval_regression,
            l1_sampling: self.l1_sampling,
            l1_eval_sampling: self.l1_eval_sampling,
            l1_postflop_beta: self.l1_postflop_beta,
        }
        .serialize(serializer)
    }
}

/// The settings S4-2a measured on B6: 32 stratified boards per iteration, both
/// control variates with their regression coefficients, and DCFR's
/// nonpositive-regret exponent 1 for the trunk instead of L0's 0, which keeps
/// the trunk from chasing the boards' noise. The postflop strategies keep 0:
/// 1 there did not lower the primary metric and made them more exploitable
/// with the real board.
impl Default for Options<'_> {
    fn default() -> Self {
        Self {
            max_seconds: None,
            #[cfg(any(test, feature = "research"))]
            stop_file: None,
            cancel: None,
            action_values: false,
            state_phase: 0,
            trunk: SolveOptions {
                beta: 1.0,
                ..SolveOptions::default()
            },
            l1_boards: 32,
            l1_seed: 0,
            l1_eval_boards: 1024,
            l1_eval_seed: 0,
            #[cfg(any(test, feature = "research"))]
            l1_train_control: true,
            #[cfg(any(test, feature = "research"))]
            l1_train_regression: true,
            #[cfg(any(test, feature = "research"))]
            l1_eval_control: true,
            #[cfg(any(test, feature = "research"))]
            l1_eval_regression: true,
            l1_sampling: Sampling::Stratified,
            l1_eval_sampling: Sampling::Random,
            l1_postflop_beta: 0.0,
        }
    }
}

#[derive(Debug, Default, Clone, Serialize)]
pub struct Timings {
    #[serde(flatten)]
    pub trunk: SolveTimings,
    pub board_preparation: f64,
    pub postflop: f64,
    pub evaluation_board_preparation: f64,
}

#[derive(Debug, Clone, Serialize)]
pub struct Checkpoint {
    pub iteration: u64,
    #[serde(flatten)]
    pub evaluation: Evaluation,
    pub seconds: f64,
}

pub struct Progress<'a> {
    pub iteration: u64,
    pub timings: &'a Timings,
    pub checkpoint: Option<&'a Checkpoint>,
    /// Borrowed average only when computed for this checkpoint/final iteration.
    pub average: Option<&'a Profile>,
    pub postflop: &'a Strategies,
    pub seconds: f64,
    pub finished: bool,
    state: super::state::StateRef<'a>,
}

impl Progress<'_> {
    /// Stream a complete finished-iteration state without cloning solver arrays.
    pub fn write_state(&self, out: &mut impl std::io::Write) -> Result<()> {
        self.state.write(out)
    }
}

pub struct Solution {
    /// Total wall time spent inside solve across all invocations.
    pub seconds: f64,
    pub iterations: u64,
    pub reached_target: bool,
    #[cfg(any(test, feature = "research"))]
    pub stopped_by_stop_file: bool,
    pub stopped_by_cancel: bool,
    pub average: Profile,
    pub postflop: Strategies,
    pub checkpoints: Vec<Checkpoint>,
    pub action_values: Option<ActionValues>,
    pub timings: Timings,
}

/// The evaluator's boards. It picks a best response on the even boards and
/// scores it on the odd ones, and the reverse, so the halves must be
/// independent: stratified halves each get their own random shift and are
/// interleaved, rather than splitting one stratified sample.
pub fn evaluation_boards(source: &dyn BucketSource, options: &Options) -> Vec<Board> {
    let count = options.l1_eval_boards;
    let seed = options.l1_eval_seed;
    if options.l1_eval_sampling == Sampling::Random {
        return boards(
            source,
            b"solvers.p2.trunk.l1.eval.v1",
            seed,
            None,
            count,
            Sampling::Random,
        );
    }
    let [even, odd] = [
        b"solvers.p2.trunk.l1.eval.v1.even".as_slice(),
        b"solvers.p2.trunk.l1.eval.v1.odd",
    ]
    .map(|domain| boards(source, domain, seed, None, count / 2, Sampling::Stratified));
    even.into_iter()
        .zip(odd)
        .flat_map(|(a, b)| [a, b])
        .collect()
}

pub fn solve(
    tree: &Tree,
    model: &Model<'_>,
    source: &dyn BucketSource,
    options: Options,
    mut observer: impl FnMut(&Progress<'_>),
) -> Result<Solution> {
    solve_with_state(tree, model, source, options, None, |p| {
        observer(p);
        Ok(())
    })
}

/// Resume at the next iteration. The iteration upper bound and time limit may
/// change; all settings that affect updates/evaluation must match the state.
pub fn solve_with_state(
    tree: &Tree,
    model: &Model<'_>,
    source: &dyn BucketSource,
    options: Options,
    state: Option<super::State>,
    mut observer: impl FnMut(&Progress<'_>) -> Result<()>,
) -> Result<Solution> {
    solve_observed(tree, model, source, options, state, |event| match event {
        Observation::Progress(p) | Observation::BeforeCancelEvaluation(p) => observer(p),
        Observation::Refresh(r) => {
            eprintln!(
                "leaf3 refresh iteration={} solved={} fallbacks={} seconds={:.3}{}",
                r.iteration,
                r.solved_leaves,
                r.fallback_leaves,
                r.seconds,
                if r.interrupted { " (interrupted)" } else { "" }
            );
            Ok(())
        }
    })
}

pub(crate) enum Observation<'a> {
    Progress(&'a Progress<'a>),
    BeforeCancelEvaluation(&'a Progress<'a>),
    Refresh(crate::trunk::l0::values::ValueRefresh),
}

pub(crate) fn solve_observed(
    tree: &Tree,
    model: &Model<'_>,
    source: &dyn BucketSource,
    options: Options,
    state: Option<super::State>,
    mut observe: impl FnMut(Observation<'_>) -> Result<()>,
) -> Result<Solution> {
    let o = options.trunk;
    ensure!(
        options
            .max_seconds
            .is_none_or(|x| x.is_finite() && x >= 0.0),
        invalid(
            "run.max_time",
            "max_seconds must be finite and non-negative"
        )
    );
    ensure!(
        o.iterations >= 1,
        invalid("solver.stop.max_iterations", "iterations must be positive")
    );
    ensure!(
        o.alpha.is_finite() && o.beta.is_finite() && o.gamma.is_finite() && o.gamma >= 0.0,
        invalid("solver", "invalid DCFR exponents")
    );
    ensure!(
        o.target_nash_conv.is_none_or(|x| x.is_finite() && x >= 0.0),
        invalid("solver.stop.target", "invalid target NashConv")
    );
    ensure!(
        o.k4_samples != Some(0)
            && o.k4_min_samples
                .is_none_or(|min| min >= 1 && o.k4_samples.is_some_and(|n| min <= n)),
        invalid("solver", "invalid solver K4 budget")
    );
    ensure!(
        tree.game_fingerprint == model.game().game_fingerprint(),
        invalid("solver", "model/tree mismatch")
    );
    ensure!(
        tree.nodes.iter().all(|n| n.children.len() <= 254),
        invalid("tree.script", "preflop nodes may have at most 254 actions")
    );
    ensure!(
        options.l1_postflop_beta.is_finite(),
        invalid("solver", "invalid postflop DCFR beta")
    );
    ensure!(
        options.l1_boards > 0,
        invalid("solver.leaves.boards", "l1_boards must be positive")
    );
    ensure!(
        source.relative_prior().is_finite() && source.relative_prior() >= 0.0,
        invalid(
            "solver.leaves.prior",
            "relative prior must be finite and nonnegative"
        )
    );
    let (train_control, train_regression) = options.training_variates();
    let (eval_control, eval_regression) = options.evaluation_variates();
    #[cfg(any(test, feature = "research"))]
    {
        ensure!(
            !train_regression || train_control,
            "l1_train_regression needs l1_train_control"
        );
        ensure!(
            !eval_regression || eval_control,
            "l1_eval_regression needs l1_eval_control"
        );
    }
    ensure!(
        options.l1_eval_boards >= 2 && options.l1_eval_boards.is_multiple_of(2),
        invalid(
            "solver.leaves.eval_boards",
            "l1_eval_boards must be even and >= 2"
        )
    );
    super::spec::validate_counts(source)?;
    let start = Instant::now();
    let mut timings = Timings::default();
    let phase = Instant::now();
    let eval_boards = if o.eval_every > 0 {
        evaluation_boards(source, &options)
    } else {
        Vec::new()
    };
    timings.evaluation_board_preparation = phase.elapsed().as_secs_f64();
    let (
        mut profile,
        mut regrets,
        mut sums,
        mut postflop,
        mut reach,
        mut regression,
        mut checkpoints,
        mut action_values,
        mut iterations,
        elapsed,
        identity,
    ) = if let Some(mut state) = state {
        let identity = super::state::identity(tree, model, source, options, &state.postflop)?;
        ensure!(
            state.identity == identity,
            crate::checkpoint::CheckpointError::InvalidSnapshot(
                "L1 state options/source/layout identity mismatch"
            )
        );
        ensure!(
            state.iteration <= o.iterations,
            crate::checkpoint::CheckpointError::InvalidSnapshot(
                "L1 state iteration exceeds iterations upper bound"
            )
        );
        state.restore_flop_tables(tree)?;
        let preparation = timings.evaluation_board_preparation;
        timings = state.timings;
        timings.evaluation_board_preparation += preparation;
        (
            state.profile,
            state.regrets,
            state.sums,
            state.postflop,
            state.reach,
            state.regression,
            state.checkpoints,
            state.action_values.filter(|_| options.action_values),
            state.iteration,
            state.elapsed,
            identity,
        )
    } else {
        if let Some(solve) = tree.solve_values() {
            solve.reset();
        }
        let postflop = Strategies::try_new_for(tree, source, None)?;
        let identity = super::state::identity(tree, model, source, options, &postflop)?;
        let profile = Profile::uniform(tree);
        let mut regrets = profile.clone();
        let mut sums = profile.clone();
        for (z, n) in tree.nodes.iter().enumerate() {
            if n.actor.is_some() {
                for c in 0..169 {
                    regrets.row_mut(tree, z, c).fill(0.0);
                    sums.row_mut(tree, z, c).fill(0.0);
                }
            }
        }
        let phase = Instant::now();
        let reach = solver_reaches(tree, &profile, model);
        timings.trunk.reaches += phase.elapsed().as_secs_f64();
        let regression = vec![
            Moments {
                weight: 0.0,
                sums: [[0.0; 169]; 4]
            };
            postflop.leaves.len() * tree.seats
        ];
        (
            profile,
            regrets,
            sums,
            postflop,
            reach,
            regression,
            Vec::new(),
            None,
            0,
            0.0,
            identity,
        )
    };
    // The average carries no learning state: this pure, fixed-order function
    // of sums reconstructs exactly the same rows as a saved checkpoint.
    let mut average = if iterations == 0 {
        profile.clone()
    } else {
        average_profile(tree, &sums, model)
    };
    let mut average_iteration = iterations;
    let checkpoint = |iteration,
                      average: &Profile,
                      postflop: &Strategies,
                      timings: &mut Timings,
                      action_values: &mut Option<ActionValues>|
     -> Result<Checkpoint> {
        // Only the last evaluation's values are kept; free the earlier ones first.
        *action_values = None;
        let (e, values) = evaluate_with_action_values::<false>(
            tree,
            average,
            model,
            postflop,
            &eval_boards,
            eval_control,
            eval_regression,
            options.action_values,
        )?;
        timings.trunk.evaluation += e.seconds;
        *action_values = values;
        Ok(Checkpoint {
            iteration,
            evaluation: e,
            seconds: elapsed + start.elapsed().as_secs_f64(),
        })
    };
    let target_met = |c: &Checkpoint| {
        o.target_nash_conv
            .is_some_and(|x| c.evaluation.nash_conv <= x)
    };
    // A periodic v1 save can be newer than the last evaluation. A target
    // changed at resume applies only to the average at the saved iteration.
    let restored = checkpoints.last().filter(|c| c.iteration == iterations);
    let mut reached_target = restored.is_some_and(target_met);
    let restored_iteration = restored.map(|c| c.iteration);
    let cancel_requested = || {
        options
            .cancel
            .is_some_and(|c| c.load(std::sync::atomic::Ordering::Relaxed))
    };
    let mut finished = false;
    macro_rules! observe_boundary {
        ($event:ident, $take:expr, $average:expr, $finished:expr) => {{
            let seconds = elapsed + start.elapsed().as_secs_f64();
            observe(Observation::$event(&Progress {
                iteration: iterations,
                timings: &timings,
                checkpoint: if $take { checkpoints.last() } else { None },
                average: $average,
                postflop: &postflop,
                seconds,
                finished: $finished,
                state: super::state::StateRef {
                    iteration: iterations,
                    elapsed: seconds,
                    identity: &identity,
                    tree,
                    profile: &profile,
                    regrets: &regrets,
                    sums: &sums,
                    reach: &reach,
                    postflop: &postflop,
                    regression: &regression,
                    timings: &timings,
                    checkpoints: &checkpoints,
                    action_values: if $finished {
                        action_values.as_ref()
                    } else {
                        None
                    },
                },
            }))?;
        }};
    }
    if iterations == 0 && checkpoints.is_empty() && o.eval_every > 0 && !cancel_requested() {
        let evaluation = checkpoint(0, &profile, &postflop, &mut timings, &mut action_values)?;
        reached_target = target_met(&evaluation);
        checkpoints.push(evaluation);
        finished = reached_target || cancel_requested();
        observe_boundary!(Progress, true, Some(&average), finished);
    }
    let mut stopped_by_stop_file = options.stop_file_requested();
    let mut stopped_by_cancel = cancel_requested();
    let stopped_before_iteration = reached_target
        || iterations == o.iterations
        || options.max_seconds.is_some_and(|limit| elapsed >= limit)
        || stopped_by_stop_file
        || stopped_by_cancel;
    let stop_during_refresh = || {
        cancel_requested()
            || options
                .max_seconds
                .is_some_and(|limit| elapsed + start.elapsed().as_secs_f64() >= limit)
            || options.stop_file_requested()
    };
    let mut training_boards = Vec::new();
    let average_mapping =
        source.relative() && source.relative_reach() == super::RelativeReach::Average;
    let update_pool = UpdatePool::default();
    let solve_values = tree.solve_values();
    let mut covered = Vec::new();
    for t in iterations.saturating_add(1)..=o.iterations {
        if stopped_before_iteration {
            break;
        }
        if let Some(solve) = solve_values
            && let Some(refresh) =
                solve.refresh_if_due(tree, model, &sums, &reach, t, stop_during_refresh)?
        {
            observe(Observation::Refresh(refresh))?;
            covered.clear();
            if refresh.interrupted {
                stopped_by_cancel = cancel_requested();
                #[cfg(any(test, feature = "research"))]
                {
                    stopped_by_stop_file = options.stop_file_requested();
                }
                break;
            }
        }
        // Rebuild from the restored or newly installed tables, never from
        // the strategy currently being updated. The mask is not solver state.
        if let Some(solve) = solve_values
            && covered.is_empty()
        {
            solve.mark_complete(tree, &mut covered);
        }
        let dcfr = Discounts::new(t, o)?;
        let postflop_dcfr = Discounts::new(
            t,
            SolveOptions {
                beta: options.l1_postflop_beta,
                ..o
            },
        )?;
        let phase = Instant::now();
        if !postflop.leaves.is_empty() {
            prepare_boards(source, options, t, &mut training_boards);
        }
        timings.board_preparation += phase.elapsed().as_secs_f64();
        // Folded-seat expectations depend only on the two active reaches and
        // strategies. Reuse them until either active player is updated.
        let mut folded_cache = vec![None; postflop.leaves.len()];
        let evaluation = model.evaluation_options();
        if evaluation.fold_cards && !evaluation.ordered {
            // Native: the seats updated below see factors of the iteration's start.
            let phase = Instant::now();
            crate::trunk::l0::fold_cards::refresh(tree, model, &mut reach);
            timings.trunk.reaches += phase.elapsed().as_secs_f64();
        }
        for p in 0..tree.seats {
            if evaluation.ordered {
                // Ordered likelihoods must match the same current trunk rows
                // as the raw active reaches, including earlier seats' updates.
                let phase = Instant::now();
                crate::trunk::l0::fold_cards::refresh(tree, model, &mut reach);
                timings.trunk.reaches += phase.elapsed().as_secs_f64();
            }
            let mut leaves =
                training_leaves(tree, model, &reach, &[p], o.k4_plan(model, t), &covered)?;
            timings.trunk.t2 += leaves.t2;
            timings.trunk.t3 += leaves.t3;
            timings.trunk.k4 += leaves.k4;
            let phase = Instant::now();
            // Snapshot once per player turn, before any parallel leaf work.
            // Sums include earlier players' updates in this iteration.
            let average_reach = average_mapping
                .then(|| solver_reaches(tree, &average_profile(tree, &sums, model), model));
            let outputs: Vec<_> = postflop
                .leaves
                .par_iter_mut()
                .zip(folded_cache.par_iter_mut())
                .enumerate()
                .map(|(i, (storage, cached))| {
                    let z = storage.terminal;
                    let subtree = tree.nodes[z].terminal.as_ref().unwrap().joint().unwrap();
                    if !subtree.active.contains(&p) {
                        if model.game().is_chip_ev() {
                            return None;
                        }
                        let sums = cached.get_or_insert_with(|| {
                            let rows = storage.profile(subtree, true);
                            let boards = &training_boards;
                            let chunks: Vec<_> = boards
                                .par_chunks(CHUNK)
                                .map_init(scratch, |scratch, chunk| {
                                    let mut sums = FoldedSums::default();
                                    for board in chunk {
                                        let v = folded_expectations(
                                            tree, model, &reach[z], storage, &rows, board, scratch,
                                        );
                                        sums.add(&v, boards.len() as f64);
                                    }
                                    sums
                                })
                                .collect();
                            let mut sums = FoldedSums::default();
                            for chunk in chunks {
                                sums.add(&chunk, 1.0);
                            }
                            sums
                        });
                        let values = folded_seat_values(tree, model, &reach[z], z, p, sums);
                        return Some((i, z, values.to_vec(), None));
                    }
                    *cached = None;
                    let (values, moments) = train_leaf(
                        tree,
                        model,
                        storage,
                        &reach,
                        average_reach.as_deref(),
                        p,
                        &training_boards,
                        train_control && reach[z].ordered().is_none(),
                        train_regression && reach[z].ordered().is_none(),
                        &postflop_dcfr,
                        &update_pool,
                    )?;
                    Some((i, z, values, moments))
                })
                .collect();
            let n = f64::from(options.l1_boards);
            for (i, z, v, moments) in outputs.into_iter().flatten() {
                if !tree.nodes[z].terminal.as_ref().unwrap().active.contains(&p) {
                    leaves.values[p][z].copy_from_slice(&v);
                } else if train_control && reach[z].ordered().is_none() {
                    // With ordered folds, T2 is not the mean of the board
                    // control and would bias the value of this leaf.
                    let past = &mut regression[i * tree.seats + p];
                    for (c, (value, mut correction)) in
                        leaves.values[p][z].iter_mut().zip(v).enumerate()
                    {
                        let t2 = *value;
                        if let Some(m) = &moments
                            && past.weight > 0.0
                        {
                            let mean = past.sums[0][c] / past.weight;
                            let second = past.sums[1][c] / past.weight;
                            let variance = second - mean * mean;
                            if variance > 1e-12 * second {
                                // Cov(d, x) / Var(x) from earlier iterations.
                                let difference = past.sums[2][c] / past.weight;
                                let slope =
                                    (past.sums[3][c] / past.weight - difference * mean) / variance;
                                correction -= slope * (m[0][c] / n - t2);
                            }
                        }
                        *value = t2 + correction;
                    }
                    if let Some(m) = moments
                        && train_regression
                    {
                        past.weight = REGRESSION_DECAY * past.weight + n;
                        for (x, y) in past.sums.iter_mut().flatten().zip(m.iter().flatten()) {
                            *x = REGRESSION_DECAY * *x + y;
                        }
                    }
                } else {
                    leaves.values[p][z].copy_from_slice(&v);
                }
            }
            timings.postflop += phase.elapsed().as_secs_f64();
            let phase = Instant::now();
            if let Some(solve) = solve_values {
                solve.apply(tree, model, &reach, p, [&mut leaves.values[p]]);
            }
            let values = &mut leaves.values[p];
            backward_values(tree, &profile, &model.support[p], p, values);
            update_rows(
                tree,
                model,
                p,
                (&mut profile, &mut regrets, &mut sums),
                values,
                &reach,
                &dcfr,
            );
            timings.trunk.update += phase.elapsed().as_secs_f64();
            let phase = Instant::now();
            update_reach(tree, &profile, model, &mut reach, p);
            timings.trunk.reaches += phase.elapsed().as_secs_f64();
        }
        iterations = t;
        stopped_by_stop_file = options.stop_file_requested();
        stopped_by_cancel = cancel_requested();
        if stopped_by_cancel {
            break;
        }
        let time_limit = || {
            options
                .max_seconds
                .is_some_and(|limit| elapsed + start.elapsed().as_secs_f64() >= limit)
        };
        let mut last = t == o.iterations || time_limit() || stopped_by_stop_file;
        // L1's zero interval explicitly disables evaluation (B7 timing runs).
        let take = o.eval_every > 0 && (last || t.is_multiple_of(o.eval_every));
        if take || last {
            average = average_profile(tree, &sums, model);
            average_iteration = iterations;
        }
        if take {
            if cancel_requested() {
                stopped_by_cancel = true;
                break;
            }
            // A cancel during an evaluation uses that evaluation, not a second one.
            let evaluation = checkpoint(t, &average, &postflop, &mut timings, &mut action_values)?;
            reached_target = target_met(&evaluation);
            checkpoints.push(evaluation);
            stopped_by_stop_file |= options.stop_file_requested();
            last |= time_limit() || stopped_by_stop_file;
        }
        stopped_by_cancel |= cancel_requested();
        finished = last || reached_target || (take && stopped_by_cancel);
        observe_boundary!(Progress, take, (take || last).then_some(&average), finished);
        stopped_by_cancel |= cancel_requested();
        if finished || stopped_by_cancel {
            break;
        }
    }
    if !finished {
        stopped_by_cancel |= cancel_requested();
        let evaluated_here = checkpoints
            .last()
            .is_some_and(|c| c.iteration == iterations);
        let take = o.eval_every > 0 && !evaluated_here;
        if take && stopped_by_cancel {
            observe_boundary!(BeforeCancelEvaluation, false, None, false);
        }
        if average_iteration != iterations {
            average = average_profile(tree, &sums, model);
        }
        if take {
            let evaluation = checkpoint(
                iterations,
                &average,
                &postflop,
                &mut timings,
                &mut action_values,
            )?;
            reached_target = target_met(&evaluation);
            checkpoints.push(evaluation);
        } else if options.action_values
            && action_values.is_none()
            && restored_iteration == Some(iterations)
        {
            // Legacy checkpoints stored the evaluation but not its action values.
            checkpoint(
                iterations,
                &average,
                &postflop,
                &mut timings,
                &mut action_values,
            )?;
        }
        observe_boundary!(Progress, take, Some(&average), true);
        stopped_by_cancel |= cancel_requested();
    }
    let action_values = action_values.filter(|_| {
        checkpoints
            .last()
            .is_some_and(|c| c.iteration == iterations)
    });
    Ok(Solution {
        seconds: elapsed + start.elapsed().as_secs_f64(),
        iterations,
        reached_target,
        #[cfg(any(test, feature = "research"))]
        stopped_by_stop_file,
        stopped_by_cancel,
        average,
        postflop,
        checkpoints,
        action_values,
        timings,
    })
}

/// `train_leaf`'s per-class values and regression moments.
type LeafTraining = (Vec<f64>, Option<Vec<[f64; 169]>>);

/// One player's Postflop regret and average updates at one L1 leaf over the
/// training boards. `None` when `p` is not at the leaf. Otherwise the
/// per-class board-weighted sum of L1 minus the checkdown (plain L1 without
/// `control`) and, when the opponent reaches the leaf, the regression moments.
/// `mapping` (average-reach relative buckets) pairs these reaches with the
/// leaf's average Postflop rows.
#[allow(clippy::too_many_arguments)]
fn train_leaf(
    tree: &Tree,
    model: &Model<'_>,
    storage: &mut LeafStrategy,
    reach: &[Reach],
    mapping: Option<&[Reach]>,
    p: usize,
    boards: &[Board],
    control: bool,
    regression: bool,
    dcfr: &Discounts,
    update_pool: &UpdatePool,
) -> Option<LeafTraining> {
    let z = storage.terminal;
    let terminal = tree.nodes[z].terminal.as_ref().unwrap();
    let subtree = terminal.joint().unwrap();
    if !subtree.active.contains(&p) {
        return None;
    }
    let (opponent, own, scale) = inputs(tree, model, &reach[z], z, p);
    if opponent.iter().all(|&r| r == 0.0) {
        return Some((vec![0.0; 169], None));
    }
    let phase = Instant::now();
    let rows = storage.profile(subtree, false);
    let ordered = reach[z].ordered();
    let average_rows = mapping.map(|_| storage.profile(subtree, true));
    let map_reach = mapping.map(|r| &r[z]).or_else(|| {
        (ordered.is_some() && boards.first().is_some_and(|b| b.relative.is_some()))
            .then_some(&reach[z])
    });
    let mapping = map_reach.map(|r| mapping_inputs(model, r, &subtree.active, p));
    let profile_seconds = phase.elapsed().as_secs_f64();
    let phase = Instant::now();
    let weight = 1.0 / boards.len() as f64;
    let shared = &*storage;
    let (update_offsets, update_slots) = storage.update_offsets(subtree, p);
    let mut chunks = boards
        .par_chunks(CHUNK)
        .map_init(scratch, |scratch, chunk| {
            let mut increments = updates(update_pool, update_slots);
            let mut additions = updates(update_pool, update_slots);
            // On the heap like inputs().
            let mut values = vec![0.0; 169];
            let mut moments = vec![[0.0; 169]; 4];
            for board in chunk {
                scratch.pass_with_offsets(
                    &Pass {
                        tree: subtree,
                        storage: shared,
                        rows: &rows,
                        board,
                        hero: p,
                        opponent: &opponent,
                        own: &own,
                        scale: &scale,
                        auxiliary: false,
                        mapping: mapping.as_ref().map(|(opponent, own)| Mapping {
                            opponent,
                            own,
                            rows: average_rows.as_deref().unwrap_or(&rows),
                        }),
                        ordered,
                    },
                    Some((&mut increments, &mut additions, weight)),
                    &update_offsets,
                );
                let v = class_values(&scratch.values, &scale);
                let checkdown = if control {
                    scratch.checkdown(board, terminal, p, &opponent, &scale)
                } else {
                    [0.0; 169]
                };
                for c in 0..169 {
                    values[c] += weight * (v[c] - checkdown[c]);
                }
                if regression {
                    for c in 0..169 {
                        let (x, d) = (checkdown[c], v[c] - checkdown[c]);
                        moments[0][c] += x;
                        moments[1][c] += x * x;
                        moments[2][c] += d;
                        moments[3][c] += d * x;
                    }
                }
            }
            (increments, additions, values, moments)
        })
        .collect::<Vec<_>>()
        .into_iter();
    let pass_seconds = phase.elapsed().as_secs_f64();
    let phase = Instant::now();
    let (mut increments, mut additions, mut values, mut moments) = chunks.next().unwrap();
    let chunks: Vec<_> = chunks.collect();
    // Each slot is independent, but its chunk additions must retain board
    // order. Partition slots rather than chunks to preserve that order.
    increments
        .par_chunks_mut(4096)
        .zip(additions.par_chunks_mut(4096))
        .enumerate()
        .for_each(|(block, (inc, add))| {
            let start = block * 4096;
            for (other_inc, other_add, _, _) in &chunks {
                let end = start + inc.len();
                for (x, y) in inc.iter_mut().zip(&other_inc[start..end]) {
                    *x += y;
                }
                for (x, y) in add.iter_mut().zip(&other_add[start..end]) {
                    *x += y;
                }
            }
        });
    for (inc, add, v, m) in chunks {
        for (x, y) in moments.iter_mut().flatten().zip(m.iter().flatten()) {
            *x += y;
        }
        for (x, y) in values.iter_mut().zip(v) {
            *x += y;
        }
        update_pool.put(inc);
        update_pool.put(add);
    }
    let reduce_seconds = phase.elapsed().as_secs_f64();
    let phase = Instant::now();
    discount(
        storage,
        subtree,
        p,
        &update_offsets,
        &increments,
        &additions,
        dcfr,
    );
    update_pool.put(increments);
    update_pool.put(additions);
    if trace_phases() {
        eprintln!(
            "l1_phase terminal={z} player={p} profile={profile_seconds:.6} pass={pass_seconds:.6} reduce={reduce_seconds:.6} update={:.6}",
            phase.elapsed().as_secs_f64()
        );
    }
    Some((values, Some(moments)))
}

fn prepare_boards(
    source: &dyn BucketSource,
    options: Options,
    iteration: u64,
    output: &mut Vec<Board>,
) {
    boards_into(
        source,
        b"solvers.p2.trunk.l1.board.v1",
        options.l1_seed,
        Some(iteration),
        options.l1_boards,
        options.l1_sampling,
        output,
    );
}

#[cfg(any(test, feature = "research"))]
fn prepare_fixed_boards(
    source: &dyn BucketSource,
    options: Options,
    flops: Option<&FixedFlops>,
    iteration: u64,
    output: &mut Vec<Board>,
) {
    match flops {
        Some(FixedFlops::RoundRobin(flops)) => runouts_into(
            source,
            flops,
            options.l1_seed,
            iteration,
            options.l1_boards,
            output,
        ),
        Some(FixedFlops::Weighted(flops)) => weighted_runouts_into(
            source,
            flops,
            options.l1_seed,
            iteration,
            options.l1_boards,
            output,
        ),
        None => prepare_boards(source, options, iteration, output),
    }
}

/// Trains only the L1 Postflop strategies of `leaves` (trunk terminal ids;
/// `None` = every L1 leaf) while the trunk plays the fixed `profile`, with the
/// training boards, Postflop DCFR and relative-bucket settings of `solve`.
/// The fixed profile is both the current and the average trunk strategy.
/// Other leaves get no accumulators (`Strategies::new_for`): read the saved
/// average with `Strategies::read_average_leaf`. `flops` restricts training to
/// round-robin flops with seeded uniform runouts or weighted stratified flops
/// and runouts. `observer` runs after each iteration; `options.max_seconds`
/// and `options.stop_file` stop after a finished iteration.
#[allow(clippy::too_many_arguments)]
#[cfg(any(test, feature = "research"))]
pub fn solve_postflop_fixed(
    tree: &Tree,
    model: &Model<'_>,
    source: &dyn BucketSource,
    profile: &Profile,
    options: Options,
    leaves: Option<&[usize]>,
    flops: Option<&FixedFlops>,
    observer: impl FnMut(u64, &Strategies) -> Result<()>,
) -> Result<Strategies> {
    solve_postflop_fixed_with_state(
        tree, model, source, profile, options, leaves, flops, None, observer,
    )
}

/// Fixed-profile training with optional atomic, finished-iteration checkpoints.
/// Existing state must match all training inputs; the iteration/time bounds
/// may be extended. Board streams are seeded independently by iteration.
#[allow(clippy::too_many_arguments)]
#[cfg(any(test, feature = "research"))]
pub fn solve_postflop_fixed_with_state(
    tree: &Tree,
    model: &Model<'_>,
    source: &dyn BucketSource,
    profile: &Profile,
    options: Options,
    leaves: Option<&[usize]>,
    flops: Option<&FixedFlops>,
    state: Option<super::state::FixedState<'_>>,
    mut observer: impl FnMut(u64, &Strategies) -> Result<()>,
) -> Result<Strategies> {
    ensure!(
        tree.solve_values().is_none(),
        "flop Solve provider excludes fixed-profile solving"
    );
    let o = options.trunk;
    ensure!(o.iterations >= 1, "iterations must be positive");
    ensure!(
        options.max_seconds.is_none_or(|x| x.is_finite() && x > 0.0),
        "max_seconds must be finite and positive"
    );
    ensure!(
        options.l1_postflop_beta.is_finite(),
        "invalid postflop DCFR beta"
    );
    ensure!(options.l1_boards > 0, "l1_boards must be positive");
    ensure!(
        !matches!(flops, Some(FixedFlops::RoundRobin(f)) if f.is_empty()),
        "no flops"
    );
    ensure!(
        tree.game_fingerprint == model.game().game_fingerprint(),
        "model/tree mismatch"
    );
    profile.validate(tree)?;
    // Only the trained leaves get accumulators: the others are never touched.
    let mut postflop = Strategies::try_new_for(tree, source, leaves)?;
    if let Some(leaves) = leaves {
        for z in leaves {
            ensure!(
                postflop.leaves.iter().any(|s| s.terminal == *z),
                "node {z} is not an L1 leaf"
            );
        }
    }
    let identity = state
        .map(|state| {
            ensure!(
                state.every_seconds.is_finite() && state.every_seconds > 0.0,
                "state interval must be finite and positive"
            );
            Ok(super::state::fixed_identity(
                super::state::identity(tree, model, source, options, &postflop)?,
                profile,
                &postflop,
                leaves,
                flops,
            ))
        })
        .transpose()?;
    let (mut iteration, elapsed) = if let Some(state) = state.filter(|s| s.path.exists()) {
        super::state::read_fixed(state.path, identity.as_ref().unwrap(), &mut postflop)?
    } else {
        (0, 0.0)
    };
    let reach = solver_reaches(tree, profile, model);
    let start = Instant::now();
    let mapping = (source.relative_reach() == super::RelativeReach::Average).then_some(&reach[..]);
    let mut last_save = Instant::now();
    let train_leaves =
        !postflop.leaves.is_empty() && leaves.is_none_or(|leaves| !leaves.is_empty());
    let mut boards = Vec::new();
    let update_pool = UpdatePool::default();
    for t in iteration.saturating_add(1)..=o.iterations {
        let dcfr = Discounts::new(
            t,
            SolveOptions {
                beta: options.l1_postflop_beta,
                ..o
            },
        )?;
        let phase = Instant::now();
        if train_leaves {
            prepare_fixed_boards(source, options, flops, t, &mut boards);
        }
        if trace_phases() {
            eprintln!(
                "l1_board_prepare iteration={t} seconds={:.6}",
                phase.elapsed().as_secs_f64()
            );
        }
        for p in 0..tree.seats {
            postflop
                .leaves
                .par_iter_mut()
                .filter(|s| leaves.is_none_or(|l| l.contains(&s.terminal)))
                .for_each(|storage| {
                    train_leaf(
                        tree,
                        model,
                        storage,
                        &reach,
                        mapping,
                        p,
                        &boards,
                        false,
                        false,
                        &dcfr,
                        &update_pool,
                    );
                });
        }
        iteration = t;
        observer(t, &postflop)?;
        let finished = t == o.iterations
            || options
                .max_seconds
                .is_some_and(|limit| elapsed + start.elapsed().as_secs_f64() >= limit)
            || options.stop_file_requested();
        if let Some(state) = state
            && !finished
            && last_save.elapsed().as_secs_f64() >= state.every_seconds
        {
            super::state::write_fixed(
                state.path,
                identity.as_ref().unwrap(),
                iteration,
                elapsed + start.elapsed().as_secs_f64(),
                &postflop,
            )?;
            last_save = Instant::now();
        }
        if finished {
            break;
        }
    }
    if let Some(state) = state {
        super::state::write_fixed(
            state.path,
            identity.as_ref().unwrap(),
            iteration,
            elapsed + start.elapsed().as_secs_f64(),
            &postflop,
        )?;
    }
    Ok(postflop)
}
