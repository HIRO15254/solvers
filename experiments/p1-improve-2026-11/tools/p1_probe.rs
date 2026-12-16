//! Experiment-only probe for `experiments/p1-improve-2026-11` (M1-M5). It is
//! not a product example: `tools/build_probe.sh` copies it into
//! `crates/hu-postflop/examples/` for the build and removes the copy again.
//! Everything goes through the public API of `hu-engine` and `hu-postflop`;
//! no product code is changed.
//!
//! ```text
//! p1_probe storage CONFIG...
//! p1_probe run CONFIG [--threads N] [--every K] [--beyond F] [--max-iters N]
//!     [--hybrid] [--brsplit] [--threshold] [--reach-at I,J,...] [--json PATH]
//! p1_probe snap CONFIG --iters N [--threads N] [--every K] [--ks 1,2,5]
//!     [--weights a,b,c] [--json PATH]
//! p1_probe pdcfr CONFIG [--lambda W] [--alpha A] [--gamma G] [--threads N]
//!     [--every K] [--max-iters N] [--json PATH]
//! p1_probe resolve CONFIG [--threads N] [--every K] [--sub-every K] [--nodes M]
//!     [--parent] [--second F] [--max-sub-iters N] [--max-sub-secs S] [--json PATH]
//! ```
//!
//! `storage` (M1) builds each tree and counts storage elements by street.
//! `run` solves with f32 storage and the config's algorithm, evaluating the
//! average profile every K iterations until it is at or below 0.1% pot and
//! then until `beyond` times that iteration:
//! - `--hybrid` (M2): also evaluates the profile with the current strategy at
//!   river nodes, and the current strategy everywhere.
//! - `--brsplit` (M3): at the first checkpoints at or below 0.3% and 0.1% pot,
//!   splits each seat's best-response gain into per-node local gains.
//! - `--reach-at` (M4): opponent-reach census of terminal evaluations at the
//!   listed iterations and at the first checkpoint at or below 0.1% pot.
//! - `--threshold` (M5): at the same two checkpoints, zeroes small action
//!   probabilities of the average strategy and evaluates the result.
//!
//! `snap` (M2b) solves the same way for a fixed number of iterations while
//! keeping, outside the solver, river strategy sums built from the current
//! strategy sampled every K iterations, and evaluates the profile "average at
//! flop and turn, sampled sum at the river" for each K and weighting
//! (a: own reach times the schedule's average discount, b: that discount
//! only, c: uniform).
//!
//! `pdcfr` (M6) solves with PDCFR+ discounts and an experiment-only storage
//! backend defined here, whose current strategy adds `lambda` times the last
//! instantaneous regret to the discounted cumulative regret, until the average
//! profile is at or below 0.1% pot.
//!
//! `resolve` (N4) solves to 0.1% pot, picks decision nodes one or two actions
//! below the root by the reach of their line, and for each solves the subgame
//! "the action into the node is taken" from scratch with the engine's
//! fixed-reach subtree traversal (the ranges are both seats' reach at the
//! parent under the solved average strategy). It reports the exploitability
//! in that subgame of the stored and of the re-solved subtree strategy, their
//! distance and the per-hand EV differences at the node. `--parent` iterates
//! the parent's subtree with the parent locked to the action, as a lock plus
//! `freeze_upstream` does. `--second F` repeats everything on a second
//! solution run for F times the iterations and compares the two.

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU32, AtomicU64, Ordering};
use std::time::Instant;

use anyhow::{Context, Result, bail};
use hu_engine::{
    CfrPrecision, CompiledGame, DiscountSchedule, Discounts, F32Storage, I16Storage, MixedStorage,
    NodeId, NodeKind, ParConfig, PublicTree, Solver, StateMismatch, Storage, StorageArrays,
    StorageArraysMut, StorageOps, StorageRef, StorageSpan, StorageState, StorageView,
    TerminalEvaluator,
};
use hu_postflop::index::{GameIndex, TreeView};
use hu_postflop::input::Storage as StorageKind;
use hu_postflop::{Player, PostflopEvaluator, prepare};
use nlh::{PerPlayer, Street};
use rayon::prelude::*;

type Game = CompiledGame<PostflopEvaluator>;
type P1Solver = Solver<PostflopEvaluator, F32Storage>;

fn main() -> Result<()> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match args.first().map(String::as_str) {
        Some("storage") => storage_cmd(&args[1..]),
        Some("run") => run_cmd(&args[1..]),
        Some("snap") => snap_cmd(&args[1..]),
        Some("pdcfr") => pdcfr_cmd(&args[1..]),
        Some("resolve") => resolve_cmd(&args[1..]),
        _ => bail!("usage: p1_probe storage CONFIG... | p1_probe run|snap|pdcfr|resolve CONFIG [flags]"),
    }
}

struct Built {
    p: prepare::Prepared,
    game: Game,
    index: GameIndex,
    pot_bb: f64,
}

fn build(config: &Path, storage: Option<StorageKind>) -> Result<Built> {
    let raw = std::fs::read_to_string(config)?;
    let raw = match storage {
        Some(storage) => {
            // Same override as p1_bench: before normalization fills defaults.
            let mut document = spot::Document::parse(&raw, config)?;
            document
                .solver
                .insert("storage".into(), toml::Value::try_from(storage)?);
            document.normalize(&hu_postflop::input::P1Sections)?
        }
        None => raw,
    };
    let p = prepare::prepare(&raw, config)?;
    if p.document.spot.profile.is_some() {
        bail!("the probe does not support [profile]");
    }
    let built = hu_postflop::try_build_postflop_game(&p.config, p.payoff.pipeline())?;
    let index = GameIndex::from_game(
        &built.game,
        &built.node_info,
        p.document.spot.context.street,
        p.config.scale,
        p.config.chip_rounding,
    );
    let pot_bb = hu_postflop::input::resolve_target(&p.document.spot, "100%pot")?;
    Ok(Built {
        game: built.game,
        index,
        pot_bb,
        p,
    })
}

fn street_name(street: Street) -> &'static str {
    match street {
        Street::Preflop => "preflop",
        Street::Flop => "flop",
        Street::Turn => "turn",
        Street::River => "river",
    }
}

// ---------------------------------------------------------------- M1

fn storage_cmd(configs: &[String]) -> Result<()> {
    if configs.is_empty() {
        bail!("storage needs at least one CONFIG");
    }
    let mut reports = Vec::new();
    for config in configs {
        let t = Instant::now();
        let built = build(Path::new(config), None)?;
        let tree = &built.game.tree;
        let refs = tree.storage_refs.len();
        let len = tree.storage_len;
        // Per-element and per-node bytes of each backend, from its own sizing.
        let per = |total: u64, per_elem: u64| -> Result<u64> {
            let rest = total - per_elem * len as u64;
            if refs == 0 || rest % refs as u64 != 0 {
                bail!("unexpected backend sizing");
            }
            Ok(rest / refs as u64)
        };
        let f32_total = F32Storage::bytes_for(len, refs);
        let mixed_total = MixedStorage::bytes_for(len, refs);
        let i16_total = I16Storage::bytes_for(len, refs);
        let (f32_node, mixed_node, i16_node) =
            (per(f32_total, 8)?, per(mixed_total, 6)?, per(i16_total, 4)?);
        #[derive(Default, Clone)]
        struct Row {
            nodes: u64,
            elements: u64,
            hands: u64,
            actions: u64,
        }
        let mut rows: BTreeMap<usize, (Street, Row)> = BTreeMap::new();
        let mut chance = BTreeMap::<usize, u64>::new();
        let mut terminals = 0u64;
        for (id, node) in tree.nodes.iter().enumerate() {
            let street = built.index.streets[id];
            match node.kind {
                NodeKind::Action => {
                    let r = tree.storage_ref(node);
                    let row = &mut rows
                        .entry(street.index())
                        .or_insert((street, Row::default()))
                        .1;
                    row.nodes += 1;
                    row.elements += r.len() as u64;
                    row.hands += r.num_hands as u64;
                    row.actions += r.num_actions as u64;
                }
                NodeKind::Chance => *chance.entry(street.index()).or_default() += 1,
                NodeKind::Terminal => terminals += 1,
            }
        }
        let sum: u64 = rows.values().map(|(_, r)| r.elements).sum();
        if sum != len as u64 {
            bail!("street elements {sum} do not add up to storage_len {len}");
        }
        let streets: Vec<_> = rows
            .values()
            .map(|(street, r)| {
                serde_json::json!({
                    "street": street_name(*street),
                    "actionNodes": r.nodes,
                    "elements": r.elements,
                    "elementShare": r.elements as f64 / len as f64,
                    "meanHands": r.hands as f64 / r.nodes as f64,
                    "meanActions": r.actions as f64 / r.nodes as f64,
                    "f32Bytes": r.elements * 8 + r.nodes * f32_node,
                    "i16F32avgBytes": r.elements * 6 + r.nodes * mixed_node,
                    "i16Bytes": r.elements * 4 + r.nodes * i16_node,
                })
            })
            .collect();
        let river = rows
            .get(&Street::River.index())
            .map_or(Row::default(), |r| r.1.clone());
        let other = len as u64 - river.elements;
        let report = serde_json::json!({
            "config": config,
            "nodes": tree.nodes.len(),
            "actionNodes": refs,
            "terminalNodes": terminals,
            "chanceNodesByStreetIndex": chance,
            "rootHands": [tree.root_dims[Player::P0], tree.root_dims[Player::P1]],
            "storageElements": len,
            "f32Bytes": f32_total,
            "i16F32avgBytes": mixed_total,
            "i16Bytes": i16_total,
            "perNodeBytes": {"f32": f32_node, "i16-f32avg": mixed_node, "i16": i16_node},
            "estimateF32Bytes": built.p.estimate.f32_bytes,
            "streets": streets,
            // What B1/B3 would store: no river average strategy.
            "projection": {
                "f32NoRiverAvg": other * 8 + river.elements * 4,
                "i16F32avgNoRiverAvg": other * 6 + river.elements * 2 + refs as u64 * mixed_node,
                "f32UpperI16RiverNoAvg": other * 8 + river.elements * 2 + river.nodes * mixed_node,
            },
            "buildSecs": t.elapsed().as_secs_f64(),
        });
        println!("{}", serde_json::to_string(&report)?);
        reports.push(report);
    }
    Ok(())
}

// ---------------------------------------------------------------- run

struct RunArgs {
    config: PathBuf,
    threads: usize,
    every: u64,
    beyond: f64,
    max_iters: Option<u64>,
    hybrid: bool,
    brsplit: bool,
    threshold: bool,
    reach_at: Vec<u64>,
    json: Option<PathBuf>,
}

fn parse_run(args: &[String]) -> Result<RunArgs> {
    let mut parsed = RunArgs {
        config: PathBuf::new(),
        threads: std::thread::available_parallelism()?.get(),
        every: 10,
        beyond: 1.5,
        max_iters: None,
        hybrid: false,
        brsplit: false,
        threshold: false,
        reach_at: Vec::new(),
        json: None,
    };
    let mut config = None;
    let mut it = args.iter();
    while let Some(arg) = it.next() {
        let mut value = || it.next().with_context(|| format!("{arg} needs a value"));
        match arg.as_str() {
            "--threads" => parsed.threads = value()?.parse()?,
            "--every" => parsed.every = value()?.parse()?,
            "--beyond" => parsed.beyond = value()?.parse()?,
            "--max-iters" => parsed.max_iters = Some(value()?.parse()?),
            "--hybrid" => parsed.hybrid = true,
            "--brsplit" => parsed.brsplit = true,
            "--threshold" => parsed.threshold = true,
            "--reach-at" => {
                parsed.reach_at = value()?
                    .split(',')
                    .map(|s| s.parse())
                    .collect::<Result<_, _>>()?
            }
            "--json" => parsed.json = Some(value()?.into()),
            other if other.starts_with("--") => bail!("unknown flag {other}"),
            other => config = Some(PathBuf::from(other)),
        }
    }
    parsed.config = config.context("missing CONFIG")?;
    if parsed.every == 0 {
        bail!("--every must be positive");
    }
    Ok(parsed)
}

fn run_cmd(args: &[String]) -> Result<()> {
    let args = parse_run(args)?;
    let pool = rayon::ThreadPoolBuilder::new()
        .num_threads(args.threads)
        .build()?;
    pool.install(|| run(&args))
}

fn strategy_sum(solver: &P1Solver) -> &[f32] {
    match solver.storage().arrays() {
        StorageArrays::F32 { strategy_sum, .. } => strategy_sum,
        _ => unreachable!("f32 storage"),
    }
}

fn restore_sum(solver: &mut P1Solver, saved: &[f32]) {
    let iteration = solver.iteration();
    solver
        .restore_stream(iteration, |storage| {
            let StorageArraysMut::F32 { strategy_sum, .. } = storage.arrays_mut() else {
                unreachable!("f32 storage");
            };
            strategy_sum.copy_from_slice(saved);
            Ok::<(), anyhow::Error>(())
        })
        .expect("restore");
}

#[derive(Clone, Copy)]
enum Fill {
    /// Regret matching on the current regrets.
    Current,
    /// Average strategy with probabilities below the threshold zeroed.
    Threshold(f32),
}

/// Zeroes probabilities below `t` and renormalizes each hand. A hand whose
/// actions all fall below `t` keeps its most likely action.
fn apply_threshold(sigma: &mut [f32], r: StorageRef, t: f32) -> u64 {
    let (actions, hands) = (r.num_actions as usize, r.num_hands as usize);
    let mut zeroed = 0;
    for h in 0..hands {
        let mut total = 0.0f64;
        let mut best = 0;
        for a in 0..actions {
            let v = sigma[a * hands + h];
            if v > sigma[best * hands + h] {
                best = a;
            }
            if v >= t {
                total += v as f64;
            }
        }
        for a in 0..actions {
            let v = &mut sigma[a * hands + h];
            if total > 0.0 {
                if *v >= t {
                    *v = (*v as f64 / total) as f32;
                } else {
                    zeroed += u64::from(*v > 0.0);
                    *v = 0.0;
                }
            } else {
                *v = if a == best { 1.0 } else { 0.0 };
            }
        }
    }
    zeroed
}

/// Replaces the stored strategy sums of `refs` by a derived strategy, so the
/// product's exact evaluator scores that profile. Returns zeroed entries.
fn overwrite(solver: &mut P1Solver, refs: &[StorageRef], fill: Fill) -> u64 {
    let iteration = solver.iteration();
    solver
        .restore_stream(iteration, |storage| {
            let mut buf = Vec::new();
            let mut zeroed = 0;
            for &r in refs {
                buf.clear();
                buf.resize(r.len(), 0.0);
                match fill {
                    Fill::Current => storage.regret_matching(r, r.index, &mut buf),
                    Fill::Threshold(t) => {
                        storage.average_strategy(r, r.index, &mut buf);
                        zeroed += apply_threshold(&mut buf, r, t);
                    }
                }
                storage.seed_strategy(r, r.index, &buf);
            }
            Ok::<u64, anyhow::Error>(zeroed)
        })
        .expect("overwrite")
}

struct Eval {
    half: f64,
    expl: PerPlayer<f64>,
    ev: PerPlayer<f64>,
    secs: f64,
}

fn evaluate(solver: &P1Solver) -> Eval {
    let t = Instant::now();
    let (ev, expl) = solver.evaluate();
    Eval {
        half: (expl[Player::P0] + expl[Player::P1]) / 2.0,
        expl,
        ev,
        secs: t.elapsed().as_secs_f64(),
    }
}

fn eval_json(e: &Eval, pot_bb: f64) -> serde_json::Value {
    serde_json::json!({
        "exploitabilityBb": e.half,
        "pctPot": e.half / pot_bb * 100.0,
        "gainBb": [e.expl[Player::P0], e.expl[Player::P1]],
        "evBb": [e.ev[Player::P0], e.ev[Player::P1]],
        "evalSecs": e.secs,
    })
}

fn run(args: &RunArgs) -> Result<()> {
    let t0 = Instant::now();
    let built = build(&args.config, Some(StorageKind::F32))?;
    let Built {
        p,
        game,
        index,
        pot_bb,
    } = built;
    let build_secs = t0.elapsed().as_secs_f64();
    let max_iters = args.max_iters.unwrap_or(p.settings.solver.stop.max_iterations);
    let mut solver = P1Solver::new(
        game,
        hu_postflop::run::schedule(&p.settings.solver.algorithm),
        Some(p.settings.solver.stop.max_iterations),
    );
    solver.set_cfr_precision(p.settings.solver.cfr_precision);
    solver.set_par(ParConfig {
        chance_depth: p.settings.solver.parallel.chance_depth,
        min_children: p.settings.solver.parallel.min_children,
    });
    let (all_refs, river_refs) = {
        let tree = &solver.game().tree;
        let mut all = Vec::with_capacity(tree.storage_refs.len());
        let mut river = Vec::new();
        for (id, node) in tree.nodes.iter().enumerate() {
            if node.kind == NodeKind::Action {
                let r = tree.storage_ref(node);
                all.push(r);
                if index.streets[id] == Street::River {
                    river.push(r);
                }
            }
        }
        (all, river)
    };
    let upper_refs: Vec<StorageRef> = {
        let river: std::collections::HashSet<u32> = river_refs.iter().map(|r| r.index).collect();
        all_refs
            .iter()
            .copied()
            .filter(|r| !river.contains(&r.index))
            .collect()
    };
    let lines = Lines::new(&solver.game().tree, &index);
    let mut saved: Vec<f32> = Vec::new();
    let mut checkpoints = Vec::new();
    let mut details = Vec::new();
    let mut reach_at = args.reach_at.clone();
    reach_at.sort_unstable();
    let mut hit03 = None;
    let mut hit01: Option<u64> = None;
    let mut step_secs = 0.0;
    let mut stop_at: Option<u64> = None;
    loop {
        let iteration = solver.iteration();
        let last_wanted = stop_at
            .into_iter()
            .chain(reach_at.last().copied())
            .max();
        if iteration >= max_iters || (stop_at.is_some() && Some(iteration) >= last_wanted) {
            break;
        }
        let t = Instant::now();
        solver.step();
        step_secs += t.elapsed().as_secs_f64();
        let iteration = solver.iteration();
        let census_due = reach_at.contains(&iteration);
        if !iteration.is_multiple_of(args.every) && !census_due {
            continue;
        }
        let a = evaluate(&solver);
        let pct = a.half / pot_bb * 100.0;
        let mut row = serde_json::json!({
            "iteration": iteration,
            "average": eval_json(&a, pot_bb),
        });
        if args.hybrid {
            saved.clear();
            saved.extend_from_slice(strategy_sum(&solver));
            let t = Instant::now();
            overwrite(&mut solver, &river_refs, Fill::Current);
            let swap_secs = t.elapsed().as_secs_f64();
            let b = evaluate(&solver);
            overwrite(&mut solver, &upper_refs, Fill::Current);
            let c = evaluate(&solver);
            restore_sum(&mut solver, &saved);
            row["riverCurrent"] = eval_json(&b, pot_bb);
            row["allCurrent"] = eval_json(&c, pot_bb);
            row["riverSwapSecs"] = serde_json::json!(swap_secs);
            eprintln!(
                "iter {iteration:5}  avg {pct:8.4}%  river-current {:8.4}%  all-current {:8.4}%",
                b.half / pot_bb * 100.0,
                c.half / pot_bb * 100.0
            );
        } else {
            eprintln!("iter {iteration:5}  avg {pct:8.4}%");
        }
        checkpoints.push(row);
        let mut stops = Vec::new();
        if hit03.is_none() && pct <= 0.3 {
            hit03 = Some(iteration);
            stops.push("0.3%");
        }
        if hit01.is_none() && pct <= 0.1 {
            hit01 = Some(iteration);
            stops.push("0.1%");
            let beyond = (iteration as f64 * args.beyond).ceil() as u64;
            stop_at = Some(beyond.div_ceil(args.every) * args.every);
        }
        for stop in stops {
            let mut detail = serde_json::json!({
                "stop": stop, "iteration": iteration, "averagePctPot": pct,
                "averageGainBb": [a.expl[Player::P0], a.expl[Player::P1]],
            });
            if args.brsplit {
                detail["brSplit"] = br_split(&solver, &index, &lines, &a, pot_bb);
            }
            if args.threshold {
                saved.clear();
                saved.extend_from_slice(strategy_sum(&solver));
                let mut rows = Vec::new();
                for t in [0.005f32, 0.01, 0.02, 0.05] {
                    let zeroed = overwrite(&mut solver, &all_refs, Fill::Threshold(t));
                    let e = evaluate(&solver);
                    restore_sum(&mut solver, &saved);
                    eprintln!(
                        "  threshold {:4.1}%: {:8.4}% pot ({zeroed} entries zeroed)",
                        t * 100.0,
                        e.half / pot_bb * 100.0
                    );
                    let mut row = eval_json(&e, pot_bb);
                    row["threshold"] = serde_json::json!(t);
                    row["zeroedEntries"] = serde_json::json!(zeroed);
                    rows.push(row);
                }
                detail["threshold"] = serde_json::json!(rows);
            }
            details.push(detail);
        }
        if !args.reach_at.is_empty() && (census_due || hit01 == Some(iteration)) {
            let census = reach_census(&solver, &index);
            details.push(serde_json::json!({
                "census": census, "iteration": iteration, "averagePctPot": pct,
            }));
        }
    }
    let report = serde_json::json!({
        "config": args.config.display().to_string(),
        "threads": args.threads,
        "storage": "f32",
        "cfrPrecision": p.settings.solver.cfr_precision.name(),
        "algorithm": format!("{:?}", p.settings.solver.algorithm),
        "potBb": pot_bb,
        "storageElements": solver.game().tree.storage_len,
        "riverElements": river_refs.iter().map(|r| r.len() as u64).sum::<u64>(),
        "every": args.every,
        "beyond": args.beyond,
        "iterations": solver.iteration(),
        "reached03": hit03,
        "reached01": hit01,
        "buildSecs": build_secs,
        "stepSecs": step_secs,
        "wallSecs": t0.elapsed().as_secs_f64(),
        "checkpoints": checkpoints,
        "details": details,
    });
    if let Some(path) = &args.json {
        std::fs::write(path, serde_json::to_string_pretty(&report)?)?;
    }
    println!(
        "{}",
        serde_json::json!({
            "config": report["config"], "iterations": report["iterations"],
            "reached03": hit03, "reached01": hit01,
            "stepSecs": step_secs, "wallSecs": report["wallSecs"],
        })
    );
    Ok(())
}

// ---------------------------------------------------------------- lines

/// The start-street betting line each action node belongs to: a node of the
/// start street maps to its own history, every later node to the history of
/// the first chance node above it.
struct Lines {
    names: Vec<String>,
    by_sref: Vec<u32>,
}

impl Lines {
    fn new(tree: &PublicTree, index: &GameIndex) -> Self {
        let view = TreeView { tree, index };
        let mut lines = Lines {
            names: Vec::new(),
            by_sref: vec![u32::MAX; tree.storage_refs.len()],
        };
        let mut stack = vec![0 as NodeId];
        while let Some(id) = stack.pop() {
            let node = tree.node(id);
            match node.kind {
                NodeKind::Action => {
                    let line = lines.names.len() as u32;
                    lines.names.push(format!("@{}", view.history(id)));
                    lines.by_sref[node.aux as usize] = line;
                    stack.extend(tree.children(id));
                }
                NodeKind::Chance => {
                    let span = tree.storage_spans[id as usize];
                    if span.sref_start < span.sref_end {
                        let line = lines.names.len() as u32;
                        lines.names.push(view.history(id));
                        for sref in span.sref_start..span.sref_end {
                            lines.by_sref[sref as usize] = line;
                        }
                    }
                }
                NodeKind::Terminal => {}
            }
        }
        lines
    }
}

// ---------------------------------------------------------------- M3

struct SplitCtx<'a> {
    game: &'a Game,
    storage: &'a F32Storage,
    p: Player,
    par: ParConfig,
    /// Local gain of each action node, by storage ref (f64 bits).
    gains: &'a [AtomicU64],
}

/// EV and best-response values of `ctx.p` at `id` against the average
/// strategy, recording at each of its nodes the local gain
/// `chance weight * sum_h own_reach[h] * (max_a BR_a[h] - sum_a sigma[a,h] BR_a[h])`.
/// These telescope to `BR(root) - EV(root)` before normalization.
fn split_pass(
    ctx: &SplitCtx<'_>,
    id: NodeId,
    own: &[f32],
    opp: &[f32],
    weight: f64,
    budget: u32,
) -> (Vec<f32>, Vec<f32>) {
    let tree = &ctx.game.tree;
    let dim = own.len();
    if opp.iter().all(|&x| x == 0.0) {
        return (vec![0.0; dim], vec![0.0; dim]);
    }
    let node = *tree.node(id);
    match node.kind {
        NodeKind::Terminal => {
            let mut out = vec![0.0; dim];
            ctx.game.evaluator.eval(node.aux, ctx.p, opp, &mut out);
            (out.clone(), out)
        }
        NodeKind::Chance => {
            let visit = |pos: usize| {
                let deal = *tree.deal(&node, pos);
                let mut own_next =
                    vec![0.0; tree.mapped_dim(deal.maps[ctx.p], dim as u32) as usize];
                let mut opp_next = vec![
                    0.0;
                    tree.mapped_dim(deal.maps[ctx.p.opponent()], opp.len() as u32)
                        as usize
                ];
                tree.map_reach_into(deal.maps[ctx.p], own, &mut own_next);
                tree.map_reach_into(deal.maps[ctx.p.opponent()], opp, &mut opp_next);
                split_pass(
                    ctx,
                    node.first_child + pos as u32,
                    &own_next,
                    &opp_next,
                    weight * deal.weight as f64,
                    budget.saturating_sub(1),
                )
            };
            let children: Vec<_> =
                if budget > 0 && node.num_children as usize >= ctx.par.min_children {
                    (0..node.num_children as usize)
                        .into_par_iter()
                        .map(visit)
                        .collect()
                } else {
                    (0..node.num_children as usize).map(visit).collect()
                };
            let mut ev = vec![0.0; dim];
            let mut br = vec![0.0; dim];
            for (pos, (child_ev, child_br)) in children.iter().enumerate() {
                let deal = *tree.deal(&node, pos);
                tree.accumulate_values(deal.maps[ctx.p], deal.weight, child_ev, &mut ev);
                tree.accumulate_values(deal.maps[ctx.p], deal.weight, child_br, &mut br);
            }
            (ev, br)
        }
        NodeKind::Action => {
            let sref = tree.storage_ref(&node);
            let hands = sref.num_hands as usize;
            let actions = sref.num_actions as usize;
            let mut sigma = vec![0.0; sref.len()];
            ctx.storage.average_strategy(sref, sref.index, &mut sigma);
            if node.player == ctx.p {
                assert_eq!(hands, dim);
                let mut ev = vec![0.0f32; dim];
                let mut br = vec![f32::NEG_INFINITY; dim];
                let mut followed = vec![0.0f64; dim];
                let mut next = vec![0.0; dim];
                for a in 0..actions {
                    let row = &sigma[a * hands..(a + 1) * hands];
                    for ((n, &o), &s) in next.iter_mut().zip(own).zip(row) {
                        *n = o * s;
                    }
                    let (child_ev, child_br) = split_pass(
                        ctx,
                        node.first_child + a as u32,
                        &next,
                        opp,
                        weight,
                        budget,
                    );
                    for h in 0..dim {
                        ev[h] += row[h] * child_ev[h];
                        br[h] = br[h].max(child_br[h]);
                        followed[h] += row[h] as f64 * child_br[h] as f64;
                    }
                }
                let local: f64 = (0..dim)
                    .map(|h| own[h] as f64 * (br[h] as f64 - followed[h]))
                    .sum();
                ctx.gains[sref.index as usize].store((weight * local).to_bits(), Ordering::Relaxed);
                (ev, br)
            } else {
                assert_eq!(hands, opp.len());
                let mut ev = vec![0.0f32; dim];
                let mut br = vec![0.0f32; dim];
                let mut next = vec![0.0; hands];
                for a in 0..actions {
                    let row = &sigma[a * hands..(a + 1) * hands];
                    for ((n, &o), &s) in next.iter_mut().zip(opp).zip(row) {
                        *n = o * s;
                    }
                    let (child_ev, child_br) = split_pass(
                        ctx,
                        node.first_child + a as u32,
                        own,
                        &next,
                        weight,
                        budget,
                    );
                    for h in 0..dim {
                        ev[h] += child_ev[h];
                        br[h] += child_br[h];
                    }
                }
                (ev, br)
            }
        }
    }
}

fn br_split(
    solver: &P1Solver,
    index: &GameIndex,
    lines: &Lines,
    reported: &Eval,
    pot_bb: f64,
) -> serde_json::Value {
    let t = Instant::now();
    let game = solver.game();
    let tree = &game.tree;
    let gains: Vec<AtomicU64> = (0..tree.storage_refs.len())
        .map(|_| AtomicU64::new(0f64.to_bits()))
        .collect();
    let mut root_gain = PerPlayer::new(0.0, 0.0);
    for p in Player::BOTH {
        let ctx = SplitCtx {
            game,
            storage: solver.storage(),
            p,
            par: ParConfig::default(),
            gains: &gains,
        };
        let (ev, br) = split_pass(
            &ctx,
            0,
            &game.root_ranges[p],
            &game.root_ranges[p.opponent()],
            1.0,
            2,
        );
        root_gain[p] = game.root_ranges[p]
            .iter()
            .zip(ev.iter().zip(&br))
            .map(|(&r, (&e, &b))| r as f64 * (b as f64 - e as f64))
            .sum::<f64>()
            / game.normalizer;
    }
    // Aggregate in BB by seat, street and start-street line.
    let mut by_street: BTreeMap<(usize, usize), f64> = BTreeMap::new();
    let mut by_line: BTreeMap<(usize, u32), [f64; 4]> = BTreeMap::new();
    let mut street_names = BTreeMap::new();
    let mut total = PerPlayer::new(0.0, 0.0);
    for (id, node) in tree.nodes.iter().enumerate() {
        if node.kind != NodeKind::Action {
            continue;
        }
        let gain = f64::from_bits(gains[node.aux as usize].load(Ordering::Relaxed))
            / game.normalizer;
        let seat = usize::from(node.player == Player::P1);
        let street = index.streets[id];
        street_names.insert(street.index(), street_name(street));
        *by_street.entry((seat, street.index())).or_default() += gain;
        let entry = by_line
            .entry((seat, lines.by_sref[node.aux as usize]))
            .or_default();
        entry[street.index()] += gain;
        total[node.player] += gain;
    }
    let sum = total[Player::P0] + total[Player::P1];
    let streets: Vec<_> = by_street
        .iter()
        .map(|(&(seat, street), &gain)| {
            serde_json::json!({
                "seat": seat, "street": street_names[&street], "gainBb": gain,
                "pctPot": gain / pot_bb * 100.0, "shareOfNashConv": gain / sum,
            })
        })
        .collect();
    let mut line_rows: Vec<_> = by_line
        .iter()
        .map(|(&(seat, line), by)| (seat, line, by.iter().sum::<f64>(), *by))
        .collect();
    line_rows.sort_by(|a, b| b.2.total_cmp(&a.2));
    let line_count = line_rows.len();
    let top: Vec<_> = line_rows
        .iter()
        .take(40)
        .map(|&(seat, line, gain, by)| {
            serde_json::json!({
                "seat": seat, "line": lines.names[line as usize], "gainBb": gain,
                "shareOfNashConv": gain / sum,
                "byStreetBb": {"flop": by[Street::Flop.index()], "turn": by[Street::Turn.index()],
                    "river": by[Street::River.index()]},
            })
        })
        .collect();
    let reported_gain = [reported.expl[Player::P0], reported.expl[Player::P1]];
    let split = [total[Player::P0], total[Player::P1]];
    eprintln!(
        "  br split: parts {:.9} / {:.9} BB, reported {:.9} / {:.9} BB ({:.1}s)",
        split[0],
        split[1],
        reported_gain[0],
        reported_gain[1],
        t.elapsed().as_secs_f64()
    );
    serde_json::json!({
        "sumOfPartsBb": split,
        "probeRootGainBb": [root_gain[Player::P0], root_gain[Player::P1]],
        "reportedGainBb": reported_gain,
        "sumMinusReportedBb": [split[0] - reported_gain[0], split[1] - reported_gain[1]],
        "byStreet": streets,
        "lineCount": line_count,
        "topLines": top,
        "secs": t.elapsed().as_secs_f64(),
    })
}

// ---------------------------------------------------------------- M4

const BINS: [f64; 4] = [1e-6, 1e-4, 1e-3, 1e-2];

/// Terminal evaluations of one update pass: `[all, exactly 0, < BINS...]`,
/// as counts and weighted by `own hands + opponent hands`.
#[derive(Clone, Copy, Default)]
struct Census {
    count: [u64; 6],
    cost: [f64; 6],
}

impl Census {
    fn merge(mut self, other: Census) -> Census {
        for i in 0..6 {
            self.count[i] += other.count[i];
            self.cost[i] += other.cost[i];
        }
        self
    }
}

struct CensusCtx<'a> {
    game: &'a Game,
    storage: &'a F32Storage,
    p: Player,
    par: ParConfig,
    root_mass: f64,
}

/// Walks the tree as the update pass for `ctx.p` does: the opponent's reach
/// follows its current (regret-matching) strategy.
fn census_pass(ctx: &CensusCtx<'_>, id: NodeId, own_dim: usize, opp: &[f32], budget: u32) -> Census {
    let tree = &ctx.game.tree;
    let node = *tree.node(id);
    match node.kind {
        NodeKind::Terminal => {
            let mass: f64 = opp.iter().map(|&x| x as f64).sum::<f64>() / ctx.root_mass;
            let cost = (own_dim + opp.len()) as f64;
            let mut census = Census::default();
            let mut add = |i: usize| {
                census.count[i] += 1;
                census.cost[i] += cost;
            };
            add(0);
            if opp.iter().all(|&x| x == 0.0) {
                add(1);
            }
            for (i, &bin) in BINS.iter().enumerate() {
                if mass < bin {
                    add(2 + i);
                }
            }
            census
        }
        NodeKind::Chance => {
            let visit = |pos: usize| {
                let deal = *tree.deal(&node, pos);
                let mut opp_next = vec![
                    0.0;
                    tree.mapped_dim(deal.maps[ctx.p.opponent()], opp.len() as u32)
                        as usize
                ];
                tree.map_reach_into(deal.maps[ctx.p.opponent()], opp, &mut opp_next);
                census_pass(
                    ctx,
                    node.first_child + pos as u32,
                    tree.mapped_dim(deal.maps[ctx.p], own_dim as u32) as usize,
                    &opp_next,
                    budget.saturating_sub(1),
                )
            };
            if budget > 0 && node.num_children as usize >= ctx.par.min_children {
                (0..node.num_children as usize)
                    .into_par_iter()
                    .map(visit)
                    .reduce(Census::default, Census::merge)
            } else {
                (0..node.num_children as usize)
                    .map(visit)
                    .fold(Census::default(), Census::merge)
            }
        }
        NodeKind::Action => {
            if node.player == ctx.p {
                tree.children(id)
                    .map(|child| census_pass(ctx, child, own_dim, opp, budget))
                    .fold(Census::default(), Census::merge)
            } else {
                let sref = tree.storage_ref(&node);
                let hands = sref.num_hands as usize;
                let mut sigma = vec![0.0; sref.len()];
                ctx.storage.regret_matching(sref, sref.index, &mut sigma);
                let mut next = vec![0.0; hands];
                let mut census = Census::default();
                for (a, child) in tree.children(id).enumerate() {
                    for ((n, &o), &s) in next.iter_mut().zip(opp).zip(&sigma[a * hands..]) {
                        *n = o * s;
                    }
                    census = census.merge(census_pass(ctx, child, own_dim, &next, budget));
                }
                census
            }
        }
    }
}

fn reach_census(solver: &P1Solver, _index: &GameIndex) -> serde_json::Value {
    let t = Instant::now();
    let game = solver.game();
    let mut total = Census::default();
    let mut seats = Vec::new();
    for p in Player::BOTH {
        let opp = &game.root_ranges[p.opponent()];
        let ctx = CensusCtx {
            game,
            storage: solver.storage(),
            p,
            par: ParConfig::default(),
            root_mass: opp.iter().map(|&x| x as f64).sum(),
        };
        let census = census_pass(&ctx, 0, game.tree.root_dims[p] as usize, opp, 2);
        seats.push(census_json(&census));
        total = total.merge(census);
    }
    let json = census_json(&total);
    eprintln!(
        "  census: {} terminal evaluations, exactly 0: {:.2}% (cost-weighted {:.2}%) ({:.1}s)",
        total.count[0],
        total.count[1] as f64 / total.count[0] as f64 * 100.0,
        total.cost[1] / total.cost[0] * 100.0,
        t.elapsed().as_secs_f64()
    );
    serde_json::json!({"bothPasses": json, "updatingSeat": seats})
}

fn census_json(c: &Census) -> serde_json::Value {
    let labels = ["all", "zero", "lt1e-6", "lt1e-4", "lt1e-3", "lt1e-2"];
    let mut map = serde_json::Map::new();
    for (i, label) in labels.iter().enumerate() {
        map.insert(
            label.to_string(),
            serde_json::json!({
                "count": c.count[i],
                "countShare": c.count[i] as f64 / c.count[0] as f64,
                "costShare": c.cost[i] / c.cost[0],
            }),
        );
    }
    serde_json::Value::Object(map)
}

// ---------------------------------------------------------------- M2b

/// Weight of a river sample taken for iteration `t`.
#[derive(Clone, Copy, PartialEq)]
enum Weighting {
    /// Own reach times the schedule's average discount: with K = 1 this is
    /// the product's strategy sum.
    ReachDcfr,
    /// The schedule's average discount only.
    Dcfr,
    /// Every sample counts the same.
    Uniform,
}

impl Weighting {
    fn name(self) -> &'static str {
        match self {
            Weighting::ReachDcfr => "a",
            Weighting::Dcfr => "b",
            Weighting::Uniform => "c",
        }
    }
}

struct Variant {
    k: u64,
    weighting: Weighting,
    /// Indexed like the solver's arenas; only river nodes are written.
    acc: Vec<f32>,
    /// Iteration of the last sample (0: none yet).
    last: u64,
}

/// Mutable slices of the sampled variants' sums over `[base, base + len)`.
struct AccView<'a> {
    base: usize,
    accs: Vec<&'a mut [f32]>,
}

impl<'a> AccView<'a> {
    /// One view per span (ascending, disjoint, inside this view). Leaves
    /// `self` empty, like `StorageView::split`.
    fn split(&mut self, spans: &[StorageSpan]) -> Vec<AccView<'a>> {
        let mut out: Vec<AccView<'a>> = spans
            .iter()
            .map(|s| AccView {
                base: s.start,
                accs: Vec::with_capacity(self.accs.len()),
            })
            .collect();
        for acc in self.accs.drain(..) {
            let mut rest = acc;
            let mut at = self.base;
            for (span, view) in spans.iter().zip(&mut out) {
                if span.end == span.start {
                    view.accs.push(Default::default());
                    continue;
                }
                let (_, tail) = rest.split_at_mut(span.start - at);
                let (mine, tail) = tail.split_at_mut(span.end - span.start);
                view.accs.push(mine);
                rest = tail;
                at = span.end;
            }
        }
        out
    }
}

struct SampleCtx<'a> {
    tree: &'a PublicTree,
    storage: &'a F32Storage,
    streets: &'a [Street],
    precision: CfrPrecision,
    par: ParConfig,
    /// Weighting and pre-add factor of each sampled variant, in view order.
    plan: &'a [(Weighting, f32)],
}

/// Adds the current strategy of every river node to the sampled sums, with
/// both seats' own reaches carried from the root exactly as the update pass
/// of that seat carries them (current strategy at own nodes, deal maps at
/// chance nodes). Run before `Solver::step`, this sees the strategies that
/// step uses for both seats: neither seat's regrets change before its pass.
fn sample_pass(
    ctx: &SampleCtx<'_>,
    view: &mut AccView<'_>,
    id: NodeId,
    reach: PerPlayer<&[f32]>,
    budget: u32,
) {
    let tree = ctx.tree;
    let span = tree.storage_spans[id as usize];
    if span.sref_start == span.sref_end {
        return;
    }
    let node = *tree.node(id);
    match node.kind {
        NodeKind::Terminal => {}
        NodeKind::Chance => {
            let spans: Vec<StorageSpan> = tree
                .children(id)
                .map(|c| tree.storage_spans[c as usize])
                .collect();
            let views = view.split(&spans);
            let visit = |(pos, mut child_view): (usize, AccView<'_>)| {
                let deal = *tree.deal(&node, pos);
                let map = |p: Player| {
                    let mut out =
                        vec![0.0; tree.mapped_dim(deal.maps[p], reach[p].len() as u32) as usize];
                    tree.map_reach_into(deal.maps[p], reach[p], &mut out);
                    out
                };
                let (r0, r1) = (map(Player::P0), map(Player::P1));
                sample_pass(
                    ctx,
                    &mut child_view,
                    node.first_child + pos as u32,
                    PerPlayer::new(&r0[..], &r1[..]),
                    budget.saturating_sub(1),
                );
            };
            if budget > 0 && node.num_children as usize >= ctx.par.min_children {
                views.into_par_iter().enumerate().for_each(visit);
            } else {
                views.into_iter().enumerate().for_each(visit);
            }
        }
        NodeKind::Action => {
            let sref = tree.storage_ref(&node);
            let hands = sref.num_hands as usize;
            let p = node.player;
            let own = reach[p];
            let mut sigma = vec![0.0; sref.len()];
            ctx.storage
                .regret_matching_cfr(sref, sref.index, &mut sigma, ctx.precision);
            if ctx.streets[id as usize] == Street::River {
                let local = sref.offset - view.base;
                for (acc, &(weighting, factor)) in view.accs.iter_mut().zip(ctx.plan) {
                    let acc = &mut acc[local..local + sref.len()];
                    match weighting {
                        Weighting::ReachDcfr => {
                            for (row, s) in
                                acc.chunks_exact_mut(hands).zip(sigma.chunks_exact(hands))
                            {
                                for ((sum, &o), &s) in row.iter_mut().zip(own).zip(s) {
                                    *sum = *sum * factor + o * s;
                                }
                            }
                        }
                        Weighting::Dcfr | Weighting::Uniform => {
                            for (sum, &s) in acc.iter_mut().zip(&sigma) {
                                *sum = *sum * factor + s;
                            }
                        }
                    }
                }
            }
            let mut next = vec![0.0; hands];
            let split = tree.subtree_has_chance[id as usize];
            let mut child_views = if split {
                let spans: Vec<StorageSpan> = tree
                    .children(id)
                    .map(|c| tree.storage_spans[c as usize])
                    .collect();
                view.split(&spans)
            } else {
                Vec::new()
            };
            for (a, child) in tree.children(id).enumerate() {
                let child_span = tree.storage_spans[child as usize];
                if child_span.sref_start == child_span.sref_end {
                    continue;
                }
                for ((n, &o), &s) in next.iter_mut().zip(own).zip(&sigma[a * hands..]) {
                    *n = o * s;
                }
                let child_reach = match p {
                    Player::P0 => PerPlayer::new(&next[..], reach[Player::P1]),
                    Player::P1 => PerPlayer::new(reach[Player::P0], &next[..]),
                };
                let child_view = if split {
                    &mut child_views[a]
                } else {
                    &mut *view
                };
                sample_pass(ctx, child_view, child, child_reach, budget);
            }
        }
    }
}

/// Swaps the river part of the solver's strategy sum with a sampled sum.
/// Called twice around an evaluation, so nothing is copied or lost.
fn swap_river(solver: &mut P1Solver, river: &[StorageRef], acc: &mut [f32]) {
    let iteration = solver.iteration();
    solver
        .restore_stream(iteration, |storage| {
            let StorageArraysMut::F32 { strategy_sum, .. } = storage.arrays_mut() else {
                unreachable!("f32 storage");
            };
            for r in river {
                strategy_sum[r.offset..r.offset + r.len()]
                    .swap_with_slice(&mut acc[r.offset..r.offset + r.len()]);
            }
            Ok::<(), anyhow::Error>(())
        })
        .expect("swap");
}

struct SnapArgs {
    config: PathBuf,
    threads: usize,
    every: u64,
    iters: u64,
    ks: Vec<u64>,
    weightings: Vec<Weighting>,
    json: Option<PathBuf>,
}

fn snap_cmd(args: &[String]) -> Result<()> {
    let mut config = None;
    let (mut threads, mut every, mut iters) = (8usize, 10u64, None::<u64>);
    let mut ks = vec![1u64, 2, 5, 10, 20, 50];
    let mut weightings = vec![Weighting::ReachDcfr, Weighting::Dcfr, Weighting::Uniform];
    let mut json: Option<PathBuf> = None;
    let mut it = args.iter();
    while let Some(arg) = it.next() {
        let mut value = || it.next().with_context(|| format!("{arg} needs a value"));
        match arg.as_str() {
            "--threads" => threads = value()?.parse()?,
            "--every" => every = value()?.parse()?,
            "--iters" => iters = Some(value()?.parse()?),
            "--ks" => {
                ks = value()?
                    .split(',')
                    .map(|s| s.parse())
                    .collect::<Result<_, _>>()?
            }
            "--weights" => {
                weightings = value()?
                    .split(',')
                    .map(|s| match s {
                        "a" => Ok(Weighting::ReachDcfr),
                        "b" => Ok(Weighting::Dcfr),
                        "c" => Ok(Weighting::Uniform),
                        other => Err(anyhow::anyhow!("unknown weighting {other}")),
                    })
                    .collect::<Result<_>>()?
            }
            "--json" => json = Some(value()?.into()),
            other if other.starts_with("--") => bail!("unknown flag {other}"),
            other => config = Some(PathBuf::from(other)),
        }
    }
    let args = SnapArgs {
        config: config.context("missing CONFIG")?,
        threads,
        every,
        iters: iters.context("--iters is required")?,
        ks,
        weightings,
        json,
    };
    if args.every == 0 || args.ks.contains(&0) {
        bail!("--every and --ks must be positive");
    }
    let pool = rayon::ThreadPoolBuilder::new()
        .num_threads(args.threads)
        .build()?;
    pool.install(|| snap(&args))
}

fn snap(args: &SnapArgs) -> Result<()> {
    let t0 = Instant::now();
    let Built {
        p,
        game,
        index,
        pot_bb,
    } = build(&args.config, Some(StorageKind::F32))?;
    let planned = Some(p.settings.solver.stop.max_iterations);
    let schedule: Box<dyn DiscountSchedule> =
        hu_postflop::run::schedule(&p.settings.solver.algorithm);
    let mut solver = P1Solver::new(
        game,
        hu_postflop::run::schedule(&p.settings.solver.algorithm),
        planned,
    );
    let precision = p.settings.solver.cfr_precision;
    solver.set_cfr_precision(precision);
    let par = ParConfig {
        chance_depth: p.settings.solver.parallel.chance_depth,
        min_children: p.settings.solver.parallel.min_children,
    };
    solver.set_par(par);
    let river_refs: Vec<StorageRef> = {
        let tree = &solver.game().tree;
        tree.nodes
            .iter()
            .enumerate()
            .filter(|(id, node)| {
                node.kind == NodeKind::Action && index.streets[*id] == Street::River
            })
            .map(|(_, node)| tree.storage_ref(node))
            .collect()
    };
    let river_elements: u64 = river_refs.iter().map(|r| r.len() as u64).sum();
    let storage_len = solver.game().tree.storage_len;
    let mut variants: Vec<Variant> = Vec::new();
    for &weighting in &args.weightings {
        for &k in &args.ks {
            variants.push(Variant {
                k,
                weighting,
                acc: vec![0.0; storage_len],
                last: 0,
            });
        }
    }
    let mut checkpoints = Vec::new();
    let (mut step_secs, mut sample_secs, mut eval_secs) = (0.0, 0.0, 0.0);
    let mut samples = 0u64;
    while solver.iteration() < args.iters {
        let t = solver.iteration() + 1;
        // Sample the strategies iteration t is about to use.
        let due: Vec<usize> = (0..variants.len())
            .filter(|&v| t.is_multiple_of(variants[v].k))
            .collect();
        if !due.is_empty() {
            let started = Instant::now();
            let plan: Vec<(Weighting, f32)> = due
                .iter()
                .map(|&v| {
                    let variant = &variants[v];
                    let factor = match variant.weighting {
                        Weighting::Uniform => 1.0,
                        // The product multiplies by `avg` once per iteration;
                        // a sparse sum multiplies by the product of the
                        // factors it skipped. With K = 1 this is `avg` itself.
                        _ => (variant.last + 1..=t)
                            .map(|s| {
                                let d = schedule.at(s, planned);
                                assert!(!d.reset_avg, "average resets are not supported");
                                d.avg
                            })
                            .product::<f64>() as f32,
                    };
                    (variant.weighting, factor)
                })
                .collect();
            let mut accs: Vec<&mut [f32]> = Vec::with_capacity(due.len());
            let mut rest = &mut variants[..];
            let mut at = 0;
            for &v in &due {
                let (_, tail) = rest.split_at_mut(v - at);
                let (variant, tail) = tail.split_first_mut().expect("variant");
                variant.last = t;
                accs.push(&mut variant.acc[..]);
                rest = tail;
                at = v + 1;
            }
            let game = solver.game();
            let ctx = SampleCtx {
                tree: &game.tree,
                storage: solver.storage(),
                streets: &index.streets,
                precision,
                par,
                plan: &plan,
            };
            let mut view = AccView { base: 0, accs };
            sample_pass(
                &ctx,
                &mut view,
                0,
                PerPlayer::new(
                    &game.root_ranges[Player::P0][..],
                    &game.root_ranges[Player::P1][..],
                ),
                par.chance_depth,
            );
            sample_secs += started.elapsed().as_secs_f64();
            samples += 1;
        }
        let started = Instant::now();
        solver.step();
        step_secs += started.elapsed().as_secs_f64();
        let iteration = solver.iteration();
        if !iteration.is_multiple_of(args.every) && iteration != args.iters {
            continue;
        }
        let started = Instant::now();
        let a = evaluate(&solver);
        let pct = a.half / pot_bb * 100.0;
        let mut rows = Vec::new();
        let mut line = format!("iter {iteration:5}  avg {pct:8.4}%");
        for variant in &mut variants {
            swap_river(&mut solver, &river_refs, &mut variant.acc);
            let e = evaluate(&solver);
            swap_river(&mut solver, &river_refs, &mut variant.acc);
            let v = e.half / pot_bb * 100.0;
            line += &format!("  {}{}:{v:.4}", variant.weighting.name(), variant.k);
            rows.push(serde_json::json!({
                "k": variant.k, "weighting": variant.weighting.name(),
                "pctPot": v, "exploitabilityBb": e.half,
                "gainBb": [e.expl[Player::P0], e.expl[Player::P1]],
            }));
        }
        eval_secs += started.elapsed().as_secs_f64();
        eprintln!("{line}");
        checkpoints.push(serde_json::json!({
            "iteration": iteration, "averagePctPot": pct,
            "averageGainBb": [a.expl[Player::P0], a.expl[Player::P1]],
            "variants": rows,
        }));
    }
    // K = 1 with own reach and the schedule's discount is the product's sum.
    let product = strategy_sum(&solver);
    let sanity: Vec<_> = variants
        .iter()
        .filter(|v| v.k == 1 && v.weighting == Weighting::ReachDcfr)
        .map(|v| {
            let (mut differing, mut max_abs, mut max_rel) = (0u64, 0.0f64, 0.0f64);
            for r in &river_refs {
                for (&x, &y) in v.acc[r.offset..r.offset + r.len()]
                    .iter()
                    .zip(&product[r.offset..r.offset + r.len()])
                {
                    if x.to_bits() != y.to_bits() {
                        differing += 1;
                        let d = (x as f64 - y as f64).abs();
                        max_abs = max_abs.max(d);
                        max_rel = max_rel.max(d / (y as f64).abs().max(f64::MIN_POSITIVE));
                    }
                }
            }
            serde_json::json!({
                "riverElements": river_elements, "differingElements": differing,
                "maxAbsDiff": max_abs, "maxRelDiff": max_rel,
            })
        })
        .collect();
    let report = serde_json::json!({
        "config": args.config.display().to_string(),
        "threads": args.threads,
        "storage": "f32",
        "cfrPrecision": precision.name(),
        "algorithm": format!("{:?}", p.settings.solver.algorithm),
        "potBb": pot_bb,
        "storageElements": storage_len,
        "riverElements": river_elements,
        "riverAverageBytesF32": river_elements * 4,
        "every": args.every,
        "iterations": solver.iteration(),
        "ks": args.ks,
        "weightings": args.weightings.iter().map(|w| w.name()).collect::<Vec<_>>(),
        "samplePasses": samples,
        "stepSecs": step_secs,
        "sampleSecs": sample_secs,
        "evalSecs": eval_secs,
        "wallSecs": t0.elapsed().as_secs_f64(),
        "productSumCheck": sanity,
        "checkpoints": checkpoints,
    });
    if let Some(path) = &args.json {
        std::fs::write(path, serde_json::to_string_pretty(&report)?)?;
    }
    println!(
        "{}",
        serde_json::json!({
            "config": report["config"], "iterations": report["iterations"],
            "stepSecs": step_secs, "sampleSecs": sample_secs, "evalSecs": eval_secs,
            "wallSecs": report["wallSecs"], "productSumCheck": report["productSumCheck"],
        })
    );
    Ok(())
}

// ---------------------------------------------------------------- M6

/// Prediction weight of the storages created next (f32 bits). `Storage::new`
/// takes no parameters, so the probe sets this before building a solver.
static PRED_LAMBDA: AtomicU32 = AtomicU32::new(0);

/// PDCFR+ discounts (Xu et al. 2024) as in the 2026-10-07 prototype: one
/// factor for all cumulative regrets, regret-matching+ floor, and
/// `(s / (s + 1))^gamma` for the average.
struct PdcfrPlus {
    alpha: f64,
    gamma: f64,
}

impl DiscountSchedule for PdcfrPlus {
    fn at(&self, t: u64, _planned: Option<u64>) -> Discounts {
        let s = (t - 1) as f64;
        let w = if s <= 0.0 {
            1.0
        } else {
            let p = s.powf(self.alpha);
            if p.is_infinite() { 1.0 } else { p / (p + 1.0) }
        };
        Discounts {
            pos: w,
            neg: w,
            avg: if t > 1 {
                (s / (s + 1.0)).powf(self.gamma)
            } else {
                0.0
            },
            floor_neg: true,
            reset_avg: false,
        }
    }

    fn name(&self) -> &'static str {
        "pdcfr+"
    }
}

/// Experiment-only f32 backend with a third arena for the last instantaneous
/// regret `m`: the current strategy is proportional to
/// `max(0, weight * R + lambda * m)`, the update is `R = max(0, d.pos * R + r)`
/// and `m = r`. `weight` is the regret discount of the iteration in progress
/// and is set by the probe before each `Solver::step`. With `lambda = 1` this
/// is the 2026-10-07 prototype; with `lambda = 0` the prediction is unused.
struct PredStorage {
    regrets: Vec<f32>,
    pred: Vec<f32>,
    strategy_sum: Vec<f32>,
    weight: f32,
    lambda: f32,
    released: bool,
}

struct PredView<'a> {
    regrets: &'a mut [f32],
    pred: &'a mut [f32],
    strategy_sum: &'a mut [f32],
    base: usize,
    weight: f32,
    lambda: f32,
}

/// Normalizes each hand's column of `out` (action-major); a hand whose
/// entries sum to zero gets the uniform strategy.
fn normalize_in_place(out: &mut [f32], r: StorageRef) {
    let hands = r.num_hands as usize;
    let actions = r.num_actions as usize;
    let uniform = 1.0 / actions as f32;
    const BLOCK: usize = 256;
    for first in (0..hands).step_by(BLOCK) {
        let len = BLOCK.min(hands - first);
        let mut totals = [0.0f32; BLOCK];
        for a in 0..actions {
            for (total, &v) in totals[..len]
                .iter_mut()
                .zip(&out[a * hands + first..a * hands + first + len])
            {
                *total += v;
            }
        }
        for a in 0..actions {
            for (v, &total) in out[a * hands + first..a * hands + first + len]
                .iter_mut()
                .zip(&totals[..len])
            {
                *v = if total > 0.0 { *v / total } else { uniform };
            }
        }
    }
}

fn pred_matching(regrets: &[f32], pred: &[f32], weight: f32, lambda: f32, r: StorageRef, out: &mut [f32]) {
    for ((dst, &regret), &m) in out.iter_mut().zip(regrets).zip(pred) {
        *dst = (weight * regret + lambda * m).max(0.0);
    }
    normalize_in_place(out, r);
}

fn pred_update(regrets: &mut [f32], pred: &mut [f32], inst: &[f32], d: &Discounts) {
    assert!(d.floor_neg && d.pos == d.neg, "the predictive backend needs a PDCFR+ schedule");
    let weight = d.pos as f32;
    for ((regret, m), &delta) in regrets.iter_mut().zip(pred).zip(inst) {
        *regret = (*regret * weight + delta).max(0.0);
        *m = delta;
    }
}

fn pred_accumulate(sum: &mut [f32], weighted: &[f32], d: &Discounts) {
    if d.reset_avg {
        sum.copy_from_slice(weighted);
    } else {
        let avg = d.avg as f32;
        for (s, &w) in sum.iter_mut().zip(weighted) {
            *s = *s * avg + w;
        }
    }
}

impl StorageOps for PredStorage {
    fn regret_matching(&self, r: StorageRef, _idx: u32, out: &mut [f32]) {
        let range = r.offset..r.offset + r.len();
        pred_matching(
            &self.regrets[range.clone()],
            &self.pred[range],
            self.weight,
            self.lambda,
            r,
            out,
        );
    }
    fn update_regrets(&mut self, r: StorageRef, _idx: u32, inst: &[f32], d: &Discounts) {
        let range = r.offset..r.offset + r.len();
        pred_update(&mut self.regrets[range.clone()], &mut self.pred[range], inst, d);
    }
    fn accumulate_strategy(&mut self, r: StorageRef, _idx: u32, weighted: &[f32], d: &Discounts) {
        pred_accumulate(&mut self.strategy_sum[r.offset..r.offset + r.len()], weighted, d);
    }
    fn average_strategy(&self, r: StorageRef, _idx: u32, out: &mut [f32]) {
        out.copy_from_slice(&self.strategy_sum[r.offset..r.offset + r.len()]);
        normalize_in_place(out, r);
    }
}

impl Storage for PredStorage {
    type View<'a> = PredView<'a>;

    fn new(len: usize, _num_refs: usize) -> Self {
        PredStorage {
            regrets: vec![0.0; len],
            pred: vec![0.0; len],
            strategy_sum: vec![0.0; len],
            weight: 1.0,
            lambda: f32::from_bits(PRED_LAMBDA.load(Ordering::Relaxed)),
            released: false,
        }
    }
    fn release_regrets(&mut self) {
        self.regrets = Vec::new();
        self.pred = Vec::new();
        self.released = true;
    }
    fn regrets_released(&self) -> bool {
        self.released
    }
    fn view_mut(&mut self) -> PredView<'_> {
        PredView {
            regrets: &mut self.regrets,
            pred: &mut self.pred,
            strategy_sum: &mut self.strategy_sum,
            base: 0,
            weight: self.weight,
            lambda: self.lambda,
        }
    }
    fn bytes_for(len: usize, _num_refs: usize) -> u64 {
        12 * len as u64
    }
    fn state(&self) -> StorageState {
        StorageState::F32 {
            regrets: self.regrets.clone(),
            strategy_sum: self.strategy_sum.clone(),
        }
    }
    fn restore_state(&mut self, _state: StorageState) -> Result<(), StateMismatch> {
        unimplemented!("the predictive backend is never restored")
    }
    fn arrays(&self) -> StorageArrays<'_> {
        StorageArrays::F32 {
            regrets: &self.regrets,
            strategy_sum: &self.strategy_sum,
        }
    }
    fn arrays_mut(&mut self) -> StorageArraysMut<'_> {
        StorageArraysMut::F32 {
            regrets: &mut self.regrets,
            strategy_sum: &mut self.strategy_sum,
        }
    }
}

impl PredView<'_> {
    fn range(&self, r: StorageRef) -> std::ops::Range<usize> {
        let local = r.offset - self.base;
        local..local + r.len()
    }
}

impl StorageOps for PredView<'_> {
    fn regret_matching(&self, r: StorageRef, _idx: u32, out: &mut [f32]) {
        let range = self.range(r);
        pred_matching(
            &self.regrets[range.clone()],
            &self.pred[range],
            self.weight,
            self.lambda,
            r,
            out,
        );
    }
    fn update_regrets(&mut self, r: StorageRef, _idx: u32, inst: &[f32], d: &Discounts) {
        let range = self.range(r);
        pred_update(&mut self.regrets[range.clone()], &mut self.pred[range], inst, d);
    }
    fn accumulate_strategy(&mut self, r: StorageRef, _idx: u32, weighted: &[f32], d: &Discounts) {
        let range = self.range(r);
        pred_accumulate(&mut self.strategy_sum[range], weighted, d);
    }
    fn average_strategy(&self, r: StorageRef, _idx: u32, out: &mut [f32]) {
        out.copy_from_slice(&self.strategy_sum[self.range(r)]);
        normalize_in_place(out, r);
    }
}

impl StorageView for PredView<'_> {
    fn split(&mut self, spans: &[StorageSpan]) -> Vec<Self> {
        let mut regrets = std::mem::take(&mut self.regrets);
        let mut pred = std::mem::take(&mut self.pred);
        let mut sum = std::mem::take(&mut self.strategy_sum);
        let mut at = self.base;
        let mut out = Vec::with_capacity(spans.len());
        for span in spans {
            let (gap, len) = (span.start - at, span.end - span.start);
            let (r, r_rest) = regrets.split_at_mut(gap).1.split_at_mut(len);
            let (p, p_rest) = pred.split_at_mut(gap).1.split_at_mut(len);
            let (s, s_rest) = sum.split_at_mut(gap).1.split_at_mut(len);
            out.push(PredView {
                regrets: r,
                pred: p,
                strategy_sum: s,
                base: span.start,
                weight: self.weight,
                lambda: self.lambda,
            });
            (regrets, pred, sum) = (r_rest, p_rest, s_rest);
            at = span.end;
        }
        out
    }
}

fn pdcfr_cmd(args: &[String]) -> Result<()> {
    let mut config = None;
    let (mut threads, mut every, mut max_iters) = (8usize, 10u64, None::<u64>);
    let (mut lambda, mut alpha, mut gamma) = (1.0f32, 2.3f64, 5.0f64);
    let mut json: Option<PathBuf> = None;
    let mut it = args.iter();
    while let Some(arg) = it.next() {
        let mut value = || it.next().with_context(|| format!("{arg} needs a value"));
        match arg.as_str() {
            "--threads" => threads = value()?.parse()?,
            "--every" => every = value()?.parse()?,
            "--max-iters" => max_iters = Some(value()?.parse()?),
            "--lambda" => lambda = value()?.parse()?,
            "--alpha" => alpha = value()?.parse()?,
            "--gamma" => gamma = value()?.parse()?,
            "--json" => json = Some(value()?.into()),
            other if other.starts_with("--") => bail!("unknown flag {other}"),
            other => config = Some(PathBuf::from(other)),
        }
    }
    let config = config.context("missing CONFIG")?;
    if every == 0 {
        bail!("--every must be positive");
    }
    let pool = rayon::ThreadPoolBuilder::new()
        .num_threads(threads)
        .build()?;
    pool.install(|| {
        let t0 = Instant::now();
        let Built { p, game, pot_bb, .. } = build(&config, Some(StorageKind::F32))?;
        let max_iters = max_iters.unwrap_or(p.settings.solver.stop.max_iterations);
        let schedule = PdcfrPlus { alpha, gamma };
        PRED_LAMBDA.store(lambda.to_bits(), Ordering::Relaxed);
        let mut solver: Solver<PostflopEvaluator, PredStorage> =
            Solver::new(game, Box::new(PdcfrPlus { alpha, gamma }), Some(max_iters));
        solver.set_cfr_precision(p.settings.solver.cfr_precision);
        solver.set_par(ParConfig {
            chance_depth: p.settings.solver.parallel.chance_depth,
            min_children: p.settings.solver.parallel.min_children,
        });
        let mut checkpoints = Vec::new();
        let (mut hit03, mut hit01) = (None, None);
        let mut step_secs = 0.0;
        while solver.iteration() < max_iters && hit01.is_none() {
            let t = solver.iteration() + 1;
            let weight = schedule.at(t, None).pos as f32;
            solver
                .restore_stream(t - 1, |storage| {
                    storage.weight = weight;
                    Ok::<(), anyhow::Error>(())
                })
                .expect("weight");
            let started = Instant::now();
            solver.step();
            step_secs += started.elapsed().as_secs_f64();
            if !t.is_multiple_of(every) {
                continue;
            }
            let (_, expl) = solver.evaluate();
            let pct = (expl[Player::P0] + expl[Player::P1]) / 2.0 / pot_bb * 100.0;
            eprintln!("iter {t:5}  avg {pct:8.4}%");
            checkpoints.push(serde_json::json!({"iteration": t, "pctPot": pct}));
            if hit03.is_none() && pct <= 0.3 {
                hit03 = Some(t);
            }
            if pct <= 0.1 {
                hit01 = Some(t);
            }
        }
        let report = serde_json::json!({
            "config": config.display().to_string(),
            "algorithm": format!("pdcfr+ alpha {alpha} gamma {gamma} prediction weight {lambda}"),
            "lambda": lambda, "alpha": alpha, "gamma": gamma,
            "threads": threads,
            "cfrPrecision": p.settings.solver.cfr_precision.name(),
            "potBb": pot_bb,
            "storageElements": solver.game().tree.storage_len,
            "bytesPerElement": 12,
            "every": every,
            "iterations": solver.iteration(),
            "reached03": hit03,
            "reached01": hit01,
            "stepSecs": step_secs,
            "wallSecs": t0.elapsed().as_secs_f64(),
            "checkpoints": checkpoints,
        });
        if let Some(path) = &json {
            std::fs::write(path, serde_json::to_string_pretty(&report)?)?;
        }
        println!(
            "{}",
            serde_json::json!({
                "config": report["config"], "lambda": lambda, "iterations": report["iterations"],
                "reached03": hit03, "reached01": hit01, "stepSecs": step_secs,
            })
        );
        Ok(())
    })
}

// ---------------------------------------------------------------- N4

type SubSolver = Solver<PostflopEvaluator, hu_engine::CompactStorage<F32Storage>>;
/// Average strategy of an action node, action-major, by storage ref.
type Strat<'a> = &'a (dyn Fn(StorageRef, &mut [f32]) + Sync);

struct ResolveArgs {
    config: PathBuf,
    threads: usize,
    every: u64,
    sub_every: u64,
    nodes: usize,
    parent: bool,
    second: Option<f64>,
    max_sub_iters: u64,
    max_sub_secs: f64,
    json: Option<PathBuf>,
}

fn resolve_cmd(args: &[String]) -> Result<()> {
    let mut parsed = ResolveArgs {
        config: PathBuf::new(),
        threads: std::thread::available_parallelism()?.get(),
        every: 10,
        sub_every: 5,
        nodes: 5,
        parent: false,
        second: None,
        max_sub_iters: 3000,
        max_sub_secs: 240.0,
        json: None,
    };
    let mut config = None;
    let mut it = args.iter();
    while let Some(arg) = it.next() {
        let mut value = || it.next().with_context(|| format!("{arg} needs a value"));
        match arg.as_str() {
            "--threads" => parsed.threads = value()?.parse()?,
            "--every" => parsed.every = value()?.parse()?,
            "--sub-every" => parsed.sub_every = value()?.parse()?,
            "--nodes" => parsed.nodes = value()?.parse()?,
            "--parent" => parsed.parent = true,
            "--second" => parsed.second = Some(value()?.parse()?),
            "--max-sub-iters" => parsed.max_sub_iters = value()?.parse()?,
            "--max-sub-secs" => parsed.max_sub_secs = value()?.parse()?,
            "--json" => parsed.json = Some(PathBuf::from(value()?)),
            other if config.is_none() && !other.starts_with("--") => config = Some(other),
            other => bail!("unknown argument {other}"),
        }
    }
    parsed.config = PathBuf::from(config.context("resolve needs a config")?);
    if parsed.every == 0 || parsed.sub_every == 0 || parsed.nodes < 2 {
        bail!("--every and --sub-every must be positive and --nodes at least 2");
    }
    let pool = rayon::ThreadPoolBuilder::new()
        .num_threads(parsed.threads)
        .build()?;
    pool.install(|| resolve(&parsed))
}

/// Per-hand counterfactual EV of `p` at `id` when both seats follow `strat`,
/// given the opponent's reach at `id`.
fn ev_pass(
    game: &Game,
    strat: Strat<'_>,
    p: Player,
    id: NodeId,
    dim: usize,
    opp: &[f32],
    budget: u32,
) -> Vec<f32> {
    let tree = &game.tree;
    if opp.iter().all(|&x| x == 0.0) {
        return vec![0.0; dim];
    }
    let node = *tree.node(id);
    match node.kind {
        NodeKind::Terminal => {
            let mut out = vec![0.0; dim];
            game.evaluator.eval(node.aux, p, opp, &mut out);
            out
        }
        NodeKind::Chance => {
            let visit = |pos: usize| {
                let deal = *tree.deal(&node, pos);
                let mut opp_next =
                    vec![0.0; tree.mapped_dim(deal.maps[p.opponent()], opp.len() as u32) as usize];
                tree.map_reach_into(deal.maps[p.opponent()], opp, &mut opp_next);
                let child_dim = tree.mapped_dim(deal.maps[p], dim as u32) as usize;
                ev_pass(
                    game,
                    strat,
                    p,
                    node.first_child + pos as u32,
                    child_dim,
                    &opp_next,
                    budget.saturating_sub(1),
                )
            };
            let children: Vec<Vec<f32>> = if budget > 0 {
                (0..node.num_children as usize)
                    .into_par_iter()
                    .map(visit)
                    .collect()
            } else {
                (0..node.num_children as usize).map(visit).collect()
            };
            let mut ev = vec![0.0; dim];
            for (pos, child) in children.iter().enumerate() {
                let deal = *tree.deal(&node, pos);
                tree.accumulate_values(deal.maps[p], deal.weight, child, &mut ev);
            }
            ev
        }
        NodeKind::Action => {
            let sref = tree.storage_ref(&node);
            let hands = sref.num_hands as usize;
            let mut sigma = vec![0.0; sref.len()];
            strat(sref, &mut sigma);
            let mut ev = vec![0.0f32; dim];
            if node.player == p {
                assert_eq!(hands, dim);
                for a in 0..sref.num_actions as usize {
                    let child = ev_pass(game, strat, p, node.first_child + a as u32, dim, opp, budget);
                    for h in 0..dim {
                        ev[h] += sigma[a * hands + h] * child[h];
                    }
                }
            } else {
                assert_eq!(hands, opp.len());
                let mut next = vec![0.0; hands];
                for a in 0..sref.num_actions as usize {
                    for ((n, &o), &s) in next.iter_mut().zip(opp).zip(&sigma[a * hands..]) {
                        *n = o * s;
                    }
                    let child =
                        ev_pass(game, strat, p, node.first_child + a as u32, dim, &next, budget);
                    for h in 0..dim {
                        ev[h] += child[h];
                    }
                }
            }
            ev
        }
    }
}

/// Reach-weighted L1 distance between the strategies `x` and `y` over the
/// subtree of `id`: returns (sum of weight * L1, sum of weight), where the
/// weight of a hand at a node is chance weight * its own reach * the
/// opponent's total reach, both reaches following `walk` below `id`.
#[allow(clippy::too_many_arguments)]
fn l1_pass(
    game: &Game,
    walk: Strat<'_>,
    x: Strat<'_>,
    y: Strat<'_>,
    id: NodeId,
    r0: &[f32],
    r1: &[f32],
    weight: f64,
    budget: u32,
) -> (f64, f64) {
    let tree = &game.tree;
    if r0.iter().all(|&v| v == 0.0) || r1.iter().all(|&v| v == 0.0) {
        return (0.0, 0.0);
    }
    let node = *tree.node(id);
    match node.kind {
        NodeKind::Terminal => (0.0, 0.0),
        NodeKind::Chance => {
            let visit = |pos: usize| {
                let deal = *tree.deal(&node, pos);
                let mut n0 =
                    vec![0.0; tree.mapped_dim(deal.maps[Player::P0], r0.len() as u32) as usize];
                let mut n1 =
                    vec![0.0; tree.mapped_dim(deal.maps[Player::P1], r1.len() as u32) as usize];
                tree.map_reach_into(deal.maps[Player::P0], r0, &mut n0);
                tree.map_reach_into(deal.maps[Player::P1], r1, &mut n1);
                l1_pass(
                    game,
                    walk,
                    x,
                    y,
                    node.first_child + pos as u32,
                    &n0,
                    &n1,
                    weight * deal.weight as f64,
                    budget.saturating_sub(1),
                )
            };
            let add = |a: (f64, f64), b: (f64, f64)| (a.0 + b.0, a.1 + b.1);
            if budget > 0 {
                (0..node.num_children as usize)
                    .into_par_iter()
                    .map(visit)
                    .reduce(|| (0.0, 0.0), add)
            } else {
                (0..node.num_children as usize)
                    .map(visit)
                    .fold((0.0, 0.0), add)
            }
        }
        NodeKind::Action => {
            let sref = tree.storage_ref(&node);
            let hands = sref.num_hands as usize;
            let actions = sref.num_actions as usize;
            let mut sw = vec![0.0; sref.len()];
            let mut sx = vec![0.0; sref.len()];
            let mut sy = vec![0.0; sref.len()];
            walk(sref, &mut sw);
            x(sref, &mut sx);
            y(sref, &mut sy);
            let (own, opp) = if node.player == Player::P0 {
                (r0, r1)
            } else {
                (r1, r0)
            };
            let opp_mass: f64 = opp.iter().map(|&v| v as f64).sum();
            let mut num = 0.0;
            let mut den = 0.0;
            for h in 0..hands {
                let w = weight * own[h] as f64 * opp_mass;
                if w == 0.0 {
                    continue;
                }
                let d: f64 = (0..actions)
                    .map(|a| (sx[a * hands + h] - sy[a * hands + h]).abs() as f64)
                    .sum();
                num += w * d;
                den += w;
            }
            let mut next = vec![0.0; hands];
            for a in 0..actions {
                for ((n, &o), &s) in next.iter_mut().zip(own).zip(&sw[a * hands..]) {
                    *n = o * s;
                }
                let child = node.first_child + a as u32;
                let (n, d) = if node.player == Player::P0 {
                    l1_pass(game, walk, x, y, child, &next, r1, weight, budget)
                } else {
                    l1_pass(game, walk, x, y, child, r0, &next, weight, budget)
                };
                num += n;
                den += d;
            }
            (num, den)
        }
    }
}

/// Both seats' reach at `node` when every action node above it follows `strat`.
fn reach_with(game: &Game, node: NodeId, strat: Strat<'_>) -> PerPlayer<Vec<f32>> {
    hu_engine::reach_at(
        &game.tree,
        PerPlayer::new(
            game.root_ranges[Player::P0].as_slice(),
            game.root_ranges[Player::P1].as_slice(),
        ),
        node,
        |_, sref, out| strat(sref, out),
    )
}

/// Joint weight of each hand: own reach times the compatible opponent reach.
fn joint_weights(game: &Game, space: u32, reach: &PerPlayer<Vec<f32>>) -> PerPlayer<Vec<f64>> {
    let one = |p: Player| {
        let mut mass = vec![0.0f32; reach[p].len()];
        game.evaluator
            .compat_mass(space, p, &reach[p.opponent()], &mut mass);
        reach[p]
            .iter()
            .zip(&mass)
            .map(|(&r, &m)| r as f64 * m as f64)
            .collect()
    };
    PerPlayer::new(one(Player::P0), one(Player::P1))
}

/// Per-hand EV in BB of both seats at `node` under `strat` for the ranges
/// `reach`; NaN for a hand no opponent hand is compatible with.
fn hand_evs(
    game: &Game,
    space: u32,
    node: NodeId,
    reach: &PerPlayer<Vec<f32>>,
    strat: Strat<'_>,
) -> PerPlayer<Vec<f64>> {
    let one = |p: Player| {
        let opp = &reach[p.opponent()];
        let dim = reach[p].len();
        let cfv = ev_pass(game, strat, p, node, dim, opp, 2);
        let mut mass = vec![0.0f32; dim];
        game.evaluator.compat_mass(space, p, opp, &mut mass);
        cfv.iter()
            .zip(&mass)
            .map(|(&v, &m)| {
                if m > 0.0 {
                    v as f64 / m as f64
                } else {
                    f64::NAN
                }
            })
            .collect()
    };
    PerPlayer::new(one(Player::P0), one(Player::P1))
}

/// Largest and weighted mean absolute per-hand EV difference, per seat.
fn ev_diff(
    a: &PerPlayer<Vec<f64>>,
    b: &PerPlayer<Vec<f64>>,
    w: &PerPlayer<Vec<f64>>,
) -> serde_json::Value {
    let one = |p: Player| {
        let mut max = 0.0f64;
        let mut max_in_range = 0.0f64;
        let mut num = 0.0;
        let mut den = 0.0;
        for h in 0..a[p].len() {
            let d = (a[p][h] - b[p][h]).abs();
            if !d.is_finite() {
                continue;
            }
            max = max.max(d);
            if w[p][h] > 0.0 {
                max_in_range = max_in_range.max(d);
            }
            num += w[p][h] * d;
            den += w[p][h];
        }
        let mean = if den > 0.0 { num / den } else { 0.0 };
        serde_json::json!({"maxBb": max, "maxInRangeBb": max_in_range, "meanBb": mean})
    };
    serde_json::json!([one(Player::P0), one(Player::P1)])
}

/// Weighted mean L1 distance between `x` and `y` at the single node `node`.
fn l1_node(game: &Game, node: NodeId, w: &PerPlayer<Vec<f64>>, x: Strat<'_>, y: Strat<'_>) -> f64 {
    let n = game.tree.node(node);
    let sref = game.tree.storage_ref(n);
    let hands = sref.num_hands as usize;
    let mut sx = vec![0.0; sref.len()];
    let mut sy = vec![0.0; sref.len()];
    x(sref, &mut sx);
    y(sref, &mut sy);
    let mut num = 0.0;
    let mut den = 0.0;
    for h in 0..hands {
        let d: f64 = (0..sref.num_actions as usize)
            .map(|a| (sx[a * hands + h] - sy[a * hands + h]).abs() as f64)
            .sum();
        num += w[n.player][h] * d;
        den += w[n.player][h];
    }
    if den > 0.0 { num / den } else { 0.0 }
}

fn subtree_root(node: NodeId, reach: &PerPlayer<Vec<f32>>) -> hu_engine::SubtreeRoot {
    hu_engine::SubtreeRoot {
        node,
        reach: reach.clone(),
        chance_weight: 1.0,
        chance_depth: 0,
    }
}

fn new_full(game: Game, p: &prepare::Prepared) -> P1Solver {
    let mut solver = P1Solver::new(
        game,
        hu_postflop::run::schedule(&p.settings.solver.algorithm),
        Some(p.settings.solver.stop.max_iterations),
    );
    solver.set_cfr_precision(p.settings.solver.cfr_precision);
    solver.set_par(ParConfig {
        chance_depth: p.settings.solver.parallel.chance_depth,
        min_children: p.settings.solver.parallel.min_children,
    });
    solver
}

/// Solves the whole tree until the first check at or below 0.1% pot, or for
/// exactly `until` iterations. Returns the last evaluation and step seconds.
fn solve_full(solver: &mut P1Solver, pot_bb: f64, every: u64, until: Option<u64>, label: &str) -> (Eval, f64) {
    let mut step_secs = 0.0;
    loop {
        let t = Instant::now();
        solver.step();
        step_secs += t.elapsed().as_secs_f64();
        let iteration = solver.iteration();
        match until {
            Some(n) if iteration < n => continue,
            None if !iteration.is_multiple_of(every) => continue,
            _ => {}
        }
        let e = evaluate(solver);
        let pct = e.half / pot_bb * 100.0;
        eprintln!("{label} iter {iteration:5}  avg {pct:8.4}%");
        if until.is_some() || pct <= 0.1 {
            return (e, step_secs);
        }
    }
}

struct Candidate {
    node: NodeId,
    parent: NodeId,
    action: usize,
    depth: u32,
    frac: PerPlayer<f64>,
}

struct SubSolve {
    solver: SubSolver,
    reached: Option<u64>,
    step_secs: f64,
    wall_secs: f64,
    pct: f64,
    curve: Vec<(u64, f64)>,
    elements: usize,
}

/// Solves the subgame "the action into `cand.node` is taken" from scratch:
/// the ranges are `reach` (both seats' reach at the parent), and the CFR
/// storage covers the node's subtree, or with `parent` the parent's subtree
/// with the parent locked to the action (what a lock plus `freeze_upstream`
/// iterates). Stops at the first check at or below 0.1% of the pot at the node.
fn solve_sub(
    game: Game,
    p: &prepare::Prepared,
    args: &ResolveArgs,
    cand: &Candidate,
    reach: &PerPlayer<Vec<f32>>,
    norm_pct: f64,
) -> Result<SubSolve> {
    let t0 = Instant::now();
    let scope = if args.parent { cand.parent } else { cand.node };
    let span = game.tree.storage_spans[scope as usize];
    let lock = args.parent.then(|| {
        let tree = &game.tree;
        let sref = tree.storage_ref(tree.node(cand.parent));
        let hands = sref.num_hands as usize;
        let mut fixed = vec![0.0f32; sref.len()];
        fixed[cand.action * hands..(cand.action + 1) * hands].fill(1.0);
        let mut locks = vec![None; tree.storage_refs.len()];
        locks[sref.index as usize] = Some(hu_engine::NodeLock {
            fixed,
            confidence: vec![1.0; hands],
        });
        hu_engine::Profile {
            locks,
            incentives: vec![None; tree.storage_refs.len()],
        }
    });
    let mut solver = SubSolver::new_subtrees(
        game,
        hu_postflop::run::schedule(&p.settings.solver.algorithm),
        Some(p.settings.solver.stop.max_iterations),
        &[scope],
    );
    solver.set_cfr_precision(p.settings.solver.cfr_precision);
    solver.set_par(ParConfig {
        chance_depth: p.settings.solver.parallel.chance_depth,
        min_children: p.settings.solver.parallel.min_children,
    });
    if let Some(profile) = lock {
        solver
            .set_profile(profile)
            .map_err(|e| anyhow::anyhow!("{e}"))?;
    }
    let step_root = subtree_root(scope, reach);
    let eval_root = subtree_root(cand.node, reach);
    let mut step_secs = 0.0;
    let mut curve = Vec::new();
    let mut reached = None;
    let pct;
    loop {
        let t = Instant::now();
        solver.step_subtrees(std::slice::from_ref(&step_root));
        step_secs += t.elapsed().as_secs_f64();
        let iteration = solver.iteration();
        if !iteration.is_multiple_of(args.sub_every) && iteration < args.max_sub_iters {
            continue;
        }
        let gains = solver.evaluate_subtrees(std::slice::from_ref(&eval_root));
        let now = (gains[Player::P0] + gains[Player::P1]) / 2.0 * norm_pct;
        curve.push((iteration, now));
        if now <= 0.1 {
            reached = Some(iteration);
        }
        if reached.is_some()
            || iteration >= args.max_sub_iters
            || t0.elapsed().as_secs_f64() > args.max_sub_secs
        {
            pct = now;
            break;
        }
    }
    Ok(SubSolve {
        solver,
        reached,
        step_secs,
        wall_secs: t0.elapsed().as_secs_f64(),
        pct,
        curve,
        elements: span.end - span.start,
    })
}

fn sub_json(s: &SubSolve, parent: bool) -> serde_json::Value {
    serde_json::json!({
        "scope": if parent { "parent subtree with the parent locked" } else { "node subtree" },
        "iterations": s.solver.iteration(),
        "reached01": s.reached,
        "pctPotAtNode": s.pct,
        "stepSecs": s.step_secs,
        "wallSecs": s.wall_secs,
        "storageElements": s.elements,
        "f32Bytes": s.elements * 8,
        "curve": s.curve,
    })
}

fn resolve(args: &ResolveArgs) -> Result<()> {
    let t0 = Instant::now();
    let Built {
        p,
        mut game,
        index,
        pot_bb,
    } = build(&args.config, Some(StorageKind::F32))?;
    let space = game.evaluator.register_profile_board(&p.config.board);
    let chips_per_bb = p.config.scale.chips_per_bb() as f64;
    let mut base = new_full(game, &p);
    let (base_eval, base_step_secs) = solve_full(&mut base, pot_bb, args.every, None, "base");
    let base_iters = base.iteration();
    let game_ref = base.game();
    let tree = &game_ref.tree;
    let view = TreeView { tree, index: &index };
    let base_storage = base.storage();
    let base_strat =
        |sref: StorageRef, out: &mut [f32]| base_storage.average_strategy(sref, sref.index, out);

    // Sanity: the probe's own value pass and joint weights against the engine.
    {
        let root = reach_with(game_ref, 0, &base_strat);
        let w = joint_weights(game_ref, space, &root);
        let mass: f64 = w[Player::P0].iter().sum();
        let evs = hand_evs(game_ref, space, 0, &root, &base_strat);
        let ev0: f64 = evs[Player::P0]
            .iter()
            .zip(&w[Player::P0])
            .filter(|(e, _)| e.is_finite())
            .map(|(e, w)| e * w)
            .sum::<f64>()
            / mass;
        eprintln!(
            "check: root joint mass / normalizer = {:.6}, root EV P0 probe {:.6} engine {:.6}, root pot {:.3} BB (config {:.3})",
            mass / game_ref.normalizer,
            ev0,
            base_eval.ev[Player::P0],
            view.pot(0) as f64 / chips_per_bb,
            pot_bb
        );
    }

    // Decision nodes one or two actions below the root, with the share of
    // each seat's root range that arrives under the solved average strategy.
    let root_mass = PerPlayer::new(
        game_ref.root_ranges[Player::P0].iter().map(|&x| x as f64).sum::<f64>(),
        game_ref.root_ranges[Player::P1].iter().map(|&x| x as f64).sum::<f64>(),
    );
    let mut cands: Vec<Candidate> = Vec::new();
    let mut frontier = vec![(0 as NodeId, 0u32)];
    while let Some((parent, depth)) = frontier.pop() {
        let node = *tree.node(parent);
        if node.kind != NodeKind::Action {
            continue;
        }
        let reach = reach_with(game_ref, parent, &base_strat);
        let sref = tree.storage_ref(&node);
        let hands = sref.num_hands as usize;
        let mut sigma = vec![0.0; sref.len()];
        base_strat(sref, &mut sigma);
        let actor = node.player;
        for (a, child) in tree.children(parent).enumerate() {
            if tree.node(child).kind != NodeKind::Action {
                continue;
            }
            let mut frac = PerPlayer::new(0.0, 0.0);
            frac[actor] = (0..hands)
                .map(|h| reach[actor][h] as f64 * sigma[a * hands + h] as f64)
                .sum::<f64>()
                / root_mass[actor];
            frac[actor.opponent()] = reach[actor.opponent()].iter().map(|&x| x as f64).sum::<f64>()
                / root_mass[actor.opponent()];
            cands.push(Candidate {
                node: child,
                parent,
                action: a,
                depth: depth + 1,
                frac,
            });
            if depth + 1 < 2 {
                frontier.push((child, depth + 1));
            }
        }
    }
    let line_reach = |c: &Candidate| c.frac[Player::P0] * c.frac[Player::P1];
    cands.sort_by(|a, b| line_reach(a).total_cmp(&line_reach(b)).then(a.node.cmp(&b.node)));
    let mut chosen: Vec<usize> = (0..cands.len().min(args.nodes - 1)).collect();
    for (i, c) in cands.iter().enumerate() {
        if (c.frac[Player::P0] == 0.0 || c.frac[Player::P1] == 0.0) && !chosen.contains(&i) {
            chosen.push(i);
        }
    }
    if !cands.is_empty() && !chosen.contains(&(cands.len() - 1)) {
        chosen.push(cands.len() - 1);
    }
    let cand_json = |c: &Candidate| {
        serde_json::json!({
            "history": view.history(c.node),
            "parentHistory": view.history(c.parent),
            "action": view.actions(c.parent)[c.action],
            "depth": c.depth,
            "actorOfAction": if tree.node(c.parent).player == Player::P0 { 0 } else { 1 },
            "toAct": if tree.node(c.node).player == Player::P0 { 0 } else { 1 },
            "rangeShare": [c.frac[Player::P0], c.frac[Player::P1]],
            "lineReach": line_reach(c),
            "potBb": view.pot(c.node) as f64 / chips_per_bb,
            "subtreeElements": tree.storage_spans[c.node as usize].end - tree.storage_spans[c.node as usize].start,
            "parentSubtreeElements": tree.storage_spans[c.parent as usize].end - tree.storage_spans[c.parent as usize].start,
        })
    };
    for c in &cands {
        eprintln!(
            "candidate {:>12} (depth {}): range share {:.3e} / {:.3e}, line reach {:.3e}",
            view.history(c.node),
            c.depth,
            c.frac[Player::P0],
            c.frac[Player::P1],
            line_reach(c)
        );
    }

    // The second whole-tree solution of the stability check.
    let second = match args.second {
        Some(factor) => {
            let until = (base_iters as f64 * factor).ceil() as u64;
            let mut other = new_full(build(&args.config, Some(StorageKind::F32))?.game, &p);
            let (e, secs) = solve_full(&mut other, pot_bb, args.every, Some(until), "second");
            Some((other, e, secs))
        }
        None => None,
    };

    let mut spare = Some(build(&args.config, Some(StorageKind::F32))?.game);
    let mut spare2 = if second.is_some() {
        Some(build(&args.config, Some(StorageKind::F32))?.game)
    } else {
        None
    };
    let mut rows = Vec::new();
    for &i in &chosen {
        let c = &cands[i];
        let mut row = cand_json(c);
        let reach = reach_with(game_ref, c.parent, &base_strat);
        let w = joint_weights(game_ref, space, &reach);
        let mass: f64 = w[Player::P0].iter().sum();
        if mass <= 0.0 {
            row["degenerate"] = serde_json::json!("no compatible mass at the parent under the stored strategy");
            eprintln!("node {}: degenerate, skipped", view.history(c.node));
            rows.push(row);
            continue;
        }
        let pot_node = view.pot(c.node) as f64 / chips_per_bb;
        let norm_pct = game_ref.normalizer / mass / pot_node * 100.0;
        let eval_root = subtree_root(c.node, &reach);
        let stored = base.evaluate_subtrees(std::slice::from_ref(&eval_root));
        let stored_pct = (stored[Player::P0] + stored[Player::P1]) / 2.0 * norm_pct;
        let sub = solve_sub(spare.take().unwrap(), &p, args, c, &reach, norm_pct)?;
        let sub_storage = sub.solver.storage();
        let sub_strat =
            |sref: StorageRef, out: &mut [f32]| sub_storage.average_strategy(sref, sref.index, out);
        let ev_stored = hand_evs(game_ref, space, c.node, &reach, &base_strat);
        let ev_new = hand_evs(game_ref, space, c.node, &reach, &sub_strat);
        let (num, den) = l1_pass(
            game_ref,
            &sub_strat,
            &sub_strat,
            &base_strat,
            c.node,
            &reach[Player::P0],
            &reach[Player::P1],
            1.0,
            2,
        );
        // The stored strategy on its own terms: the same subtree with the
        // ranges the stored strategy itself brings to the node.
        let reach_own = reach_with(game_ref, c.node, &base_strat);
        let mass_own: f64 = joint_weights(game_ref, space, &reach_own)[Player::P0].iter().sum();
        let stored_own_pct = (mass_own > 0.0).then(|| {
            let root = subtree_root(c.node, &reach_own);
            let g = base.evaluate_subtrees(std::slice::from_ref(&root));
            (g[Player::P0] + g[Player::P1]) / 2.0 * game_ref.normalizer / mass_own / pot_node * 100.0
        });
        row["storedOwnRangePctPotAtNode"] = serde_json::json!(stored_own_pct);
        row["storedPctPotAtNode"] = serde_json::json!(stored_pct);
        row["storedGainBbFullGame"] = serde_json::json!([stored[Player::P0], stored[Player::P1]]);
        row["jointMassShare"] = serde_json::json!(mass / game_ref.normalizer);
        row["resolve"] = sub_json(&sub, args.parent);
        row["l1AtNode"] = serde_json::json!(l1_node(game_ref, c.node, &w, &sub_strat, &base_strat));
        row["l1Subtree"] = serde_json::json!(if den > 0.0 { num / den } else { 0.0 });
        row["evDiff"] = ev_diff(&ev_new, &ev_stored, &w);
        eprintln!(
            "node {:>12}: stored {:9.4}% of node pot, re-solved {:.4}% in {} iterations ({:.2}s, {:.1} MB), L1 node {:.3} subtree {:.3}",
            view.history(c.node),
            stored_pct,
            sub.pct,
            sub.solver.iteration(),
            sub.wall_secs,
            sub.elements as f64 * 8.0 / 1e6,
            row["l1AtNode"].as_f64().unwrap(),
            row["l1Subtree"].as_f64().unwrap()
        );
        if let Some((other, _, _)) = &second {
            let other_storage = other.storage();
            let other_strat = |sref: StorageRef, out: &mut [f32]| {
                other_storage.average_strategy(sref, sref.index, out)
            };
            let reach_b = reach_with(game_ref, c.parent, &other_strat);
            let w_b = joint_weights(game_ref, space, &reach_b);
            let mass_b: f64 = w_b[Player::P0].iter().sum();
            if mass_b <= 0.0 {
                row["second"] = serde_json::json!({"degenerate": true});
            } else {
                let norm_b = game_ref.normalizer / mass_b / pot_node * 100.0;
                let root_b = subtree_root(c.node, &reach_b);
                let stored_b = other.evaluate_subtrees(std::slice::from_ref(&root_b));
                let sub_b = solve_sub(spare2.take().unwrap(), &p, args, c, &reach_b, norm_b)?;
                let sub_b_storage = sub_b.solver.storage();
                let sub_b_strat = |sref: StorageRef, out: &mut [f32]| {
                    sub_b_storage.average_strategy(sref, sref.index, out)
                };
                let ev_b_stored = hand_evs(game_ref, space, c.node, &reach_b, &other_strat);
                // Stored values on each solution's own terms: its own reach at the node.
                let own_b = reach_with(game_ref, c.node, &other_strat);
                let ev_own_a = hand_evs(game_ref, space, c.node, &reach_own, &base_strat);
                let ev_own_b = hand_evs(game_ref, space, c.node, &own_b, &other_strat);
                let ev_b_new = hand_evs(game_ref, space, c.node, &reach_b, &sub_b_strat);
                let l1 = |x: Strat<'_>, y: Strat<'_>| {
                    let (num, den) = l1_pass(
                        game_ref,
                        &sub_strat,
                        x,
                        y,
                        c.node,
                        &reach[Player::P0],
                        &reach[Player::P1],
                        1.0,
                        2,
                    );
                    if den > 0.0 { num / den } else { 0.0 }
                };
                row["second"] = serde_json::json!({
                    "storedPctPotAtNode": (stored_b[Player::P0] + stored_b[Player::P1]) / 2.0 * norm_b,
                    "rangeShare": [
                        reach_b[Player::P0].iter().map(|&x| x as f64).sum::<f64>() / root_mass[Player::P0],
                        reach_b[Player::P1].iter().map(|&x| x as f64).sum::<f64>() / root_mass[Player::P1],
                    ],
                    "resolve": sub_json(&sub_b, args.parent),
                    "before": {
                        "ownRangeEvDiff": ev_diff(&ev_own_a, &ev_own_b, &w),
                        "evDiff": ev_diff(&ev_stored, &ev_b_stored, &w),
                        "l1AtNode": l1_node(game_ref, c.node, &w, &base_strat, &other_strat),
                        "l1Subtree": l1(&base_strat, &other_strat),
                    },
                    "after": {
                        "evDiff": ev_diff(&ev_new, &ev_b_new, &w),
                        "l1AtNode": l1_node(game_ref, c.node, &w, &sub_strat, &sub_b_strat),
                        "l1Subtree": l1(&sub_strat, &sub_b_strat),
                    },
                });
                eprintln!(
                    "  second: before {} | after {}",
                    row["second"]["before"], row["second"]["after"]
                );
                spare2 = Some(sub_b.solver.into_game());
            }
        }
        spare = Some(sub.solver.into_game());
        rows.push(row);
    }
    let report = serde_json::json!({
        "config": args.config.display().to_string(),
        "threads": args.threads,
        "algorithm": format!("{:?}", p.settings.solver.algorithm),
        "cfrPrecision": p.settings.solver.cfr_precision.name(),
        "potBb": pot_bb,
        "storageElements": tree.storage_len,
        "every": args.every,
        "subEvery": args.sub_every,
        "base": {
            "iterations": base_iters,
            "average": eval_json(&base_eval, pot_bb),
            "stepSecs": base_step_secs,
        },
        "second": second.as_ref().map(|(other, e, secs)| serde_json::json!({
            "iterations": other.iteration(),
            "average": eval_json(e, pot_bb),
            "stepSecs": secs,
        })),
        "candidates": cands.iter().map(cand_json).collect::<Vec<_>>(),
        "nodes": rows,
        "wallSecs": t0.elapsed().as_secs_f64(),
    });
    if let Some(path) = &args.json {
        std::fs::write(path, serde_json::to_string_pretty(&report)?)?;
    }
    println!(
        "{}",
        serde_json::json!({"config": report["config"], "nodes": chosen.len(), "wallSecs": report["wallSecs"]})
    );
    Ok(())
}
