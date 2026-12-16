//! Experiment-only bridge: stock river tree, basis-payoff export, replay, DCFR.
use std::io::{BufReader, BufWriter, Write};
use std::path::Path;
use std::time::Instant;

use anyhow::{Context, Result, bail, ensure};
use hu_engine::{CfrPrecision, F32Storage, NodeKind, ParConfig, Solver, Storage, StorageArraysMut, TerminalEvaluator};
use hu_postflop::{PostflopEvaluator, PostflopGame, input, prepare, run};
use nlh::{PerPlayer, Player, combo_cards, rank_of};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

const P0: Player = Player::P0;
const P1: Player = Player::P1;
const TARGETS: [f64; 4] = [0.1, 0.001, 0.0001, 0.000001]; // percentage points of root pot
const MAX_CELLS: u64 = 500_000; // raw terminal cells before dropping blocked pairs / zeros
const MAX_NODES: u64 = 128;
type Stock = Solver<PostflopEvaluator, F32Storage>;

fn pair<T>(v: PerPlayer<T>) -> [T; 2] {
    v.0
}

fn seat(p: Player) -> usize {
    usize::from(p == P1)
}

#[derive(Serialize, Deserialize)]
struct PolicyRow<T> {
    node: u32,
    probabilities: Vec<T>, // action-major, stock compact hand order
}

fn policy(solver: &Stock) -> Vec<PolicyRow<f32>> {
    let tree = &solver.game().tree;
    tree.nodes.iter().enumerate().filter(|(_, n)| n.kind == NodeKind::Action).map(|(id, _)| PolicyRow {
        node: id as u32,
        probabilities: solver.average_strategy_at(id as u32),
    }).collect()
}

fn install(solver: &mut Stock, rows: Vec<PolicyRow<f64>>) -> Result<()> {
    let tree = &solver.game().tree;
    ensure!(rows.len() == tree.storage_refs.len(), "incomplete profile");
    let mut chunks = Vec::with_capacity(rows.len());
    let mut ids = tree.nodes.iter().enumerate().filter(|(_, n)| n.kind == NodeKind::Action);
    for (row, (id, node)) in rows.into_iter().zip(&mut ids) {
        ensure!(row.node as usize == id, "node ids must be complete in ascending order");
        let r = tree.storage_ref(node);
        let hands = r.num_hands as usize;
        ensure!(row.probabilities.len() == r.len(), "incorrect probability dimensions");
        ensure!(row.probabilities.iter().all(|p| (0.0..=1.0).contains(p)), "invalid probability");
        for h in 0..hands {
            let sum = row.probabilities[h..].iter().step_by(hands).sum::<f64>();
            ensure!((sum - 1.0).abs() <= 1e-8, "invalid hand probability sum");
        }
        chunks.push((r.offset, row.probabilities));
    }
    solver.restore_stream(0, |storage| {
        let StorageArraysMut::F32 { strategy_sum, .. } = storage.arrays_mut() else { unreachable!() };
        for (offset, values) in chunks {
            for (out, p) in strategy_sum[offset..offset + values.len()].iter_mut().zip(values) {
                *out = p as f32;
            }
        }
        Ok(())
    })
}

fn metrics(solver: &Stock, pot: f64, offset: [f64; 2]) -> (f64, Value) {
    let (ev, gain) = solver.evaluate();
    let br = [ev[P0] + gain[P0], if solver.game().zero_sum { -ev[P0] } else { ev[P1] } + gain[P1]];
    let ev = [ev[P0] + offset[0], ev[P1] + offset[1]];
    let br = [br[0] + offset[0], br[1] + offset[1]];
    let half = (gain[P0] + gain[P1]) / 2.0;
    (half, json!({"ev_bb": ev, "br_by_seat_bb": br, "p0_lower_bb": pot - br[1], "p0_upper_bb": br[0],
        "gain_bb": pair(gain), "half_nashconv_pct_pot": half / pot * 100.0}))
}

fn export(p: &prepare::Prepared, g: &PostflopGame, pot: f64, offset: [f64; 2]) -> Result<Value> {
    let game = &g.game;
    let tree = &game.tree;
    let chips_per_bb = p.config.scale.chips_per_bb() as f64;
    let raw_total = pot - offset.iter().sum::<f64>();
    let total_chips = (raw_total * chips_per_bb).round() as i64;
    ensure!((raw_total * chips_per_bb - total_chips as f64).abs() < 1e-7, "nonintegral constant chip sum");
    ensure!(!game.zero_sum || total_chips == 0, "unexpected stock zero-sum flag");
    let cards = |player| game.evaluator.hands.combos(player).iter().map(|&c| combo_cards(c as usize)).collect::<Vec<_>>();
    let cards = [cards(P0), cards(P1)];
    let masks = cards.each_ref().map(|hs| hs.iter().map(|&(a, b)| (1u64 << a.index()) | (1u64 << b.index())).collect::<Vec<_>>());
    let racks = cards.each_ref().map(|hs| hs.iter().map(|&(a, b)| rank_of(p.config.board.iter().copied().chain([a, b]))).collect::<Vec<_>>());
    let board_mask = p.config.board.iter().fold(0, |m, c| m | (1u64 << c.index()));
    ensure!(masks.iter().flatten().all(|m| m & board_mask == 0), "stock support conflicts with board");
    let [m, n] = cards.each_ref().map(Vec::len);
    let mut classes = [0u64; 4]; // blocked, P0 win, tie, P1 win
    let mut mass = 0.0;
    for i in 0..m {
        for j in 0..n {
            let class = if masks[0][i] & masks[1][j] != 0 { 0 } else {
                mass += f64::from(game.root_ranges[P0][i]) * f64::from(game.root_ranges[P1][j]);
                use std::cmp::Ordering::*;
                match racks[0][i].cmp(&racks[1][j]) { Greater => 1, Equal => 2, Less => 3 }
            };
            classes[class] += 1;
        }
    }
    ensure!(mass > 0.0 && (mass / game.normalizer - 1.0).abs() < 1e-10, "stock compatible mass mismatch");
    let to_chips = |v: f32| -> Result<i64> {
        let scaled = f64::from(v) * chips_per_bb;
        let rounded = scaled.round();
        // One basis probe casts the baked payoff to f32. Only recover chip-grid values when unique.
        ensure!(scaled.is_finite() && scaled.abs() * f64::from(f32::EPSILON) < 0.25
            && (rounded / chips_per_bb) as f32 == v, "payoff not uniquely recoverable on chip grid");
        Ok(rounded as i64)
    };
    let (mut e0, mut e1, mut v0, mut v1) = (vec![0.0; m], vec![0.0; n], vec![0.0; m], vec![0.0; n]);
    let mut nodes = Vec::new();
    for (id, node) in tree.nodes.iter().enumerate() {
        nodes.push(match node.kind {
            NodeKind::Action => {
                let info = &g.node_info[tree.tags[id] as usize];
                let r = tree.storage_ref(node);
                ensure!(r.num_hands as usize == cards[seat(node.player)].len() && r.num_actions as usize == info.actions.len(), "unexpected info-set dimensions");
                json!({"actor": seat(node.player), "children": tree.children(id as u32).collect::<Vec<_>>(),
                    "history": info.history, "actions": info.actions, "contrib_chips": pair(info.contrib).map(|c| c.0)})
            }
            NodeKind::Terminal => {
                let mut a = vec![0; m*n];
                for j in 0..n {
                    e1[j] = 1.0;
                    v0.fill(0.0);
                    game.evaluator.eval(node.aux, P0, &e1, &mut v0);
                    e1[j] = 0.0;
                    for i in 0..m { a[i*n+j] = to_chips(v0[i])?; }
                }
                for i in 0..m {
                    e0[i] = 1.0;
                    v1.fill(0.0);
                    game.evaluator.eval(node.aux, P1, &e0, &mut v1);
                    e0[i] = 0.0;
                    for j in 0..n {
                        let b = to_chips(v1[j])?;
                        if masks[0][i] & masks[1][j] == 0 {
                            ensure!(a[i*n+j] + b == total_chips, "non-constant-sum terminal {id}");
                        } else {
                            ensure!(a[i*n+j] == 0 && b == 0, "blocked payoff at terminal {id}");
                        }
                    }
                }
                json!({"p0_raw_chips": a})
            }
            NodeKind::Chance => bail!("public chance is unsupported"),
        });
    }
    Ok(json!({"board": p.config.board.iter().map(ToString::to_string).collect::<Vec<_>>(),
        "chip_scale": chips_per_bb, "pot_bb": pot, "ev_offset_bb": offset, "raw_payoff_sum_chips": total_chips,
        "engine_zero_sum": game.zero_sum, "normalizer": game.normalizer, "pair_counts_block_win_tie_loss": classes,
        "root_ranges": game.root_ranges.0, "combos": cards.map(|hs| hs.into_iter().map(|(a,b)| format!("{a}{b}")).collect::<Vec<_>>()),
        "nodes": nodes, "stock_arenas_bytes": p.estimate.f32_bytes, "max_raw_terminal_cells": MAX_CELLS, "max_public_nodes": MAX_NODES}))
}

fn run_mode(args: &[String], began: Instant) -> Result<Value> {
    let path = Path::new(&args[1]);
    let p = prepare::prepare(&std::fs::read_to_string(path)?, path)?;
    let spot = &p.document.spot;
    ensure!(p.config.board.len() == 5 && spot.profile.is_none() && p.payoff.pipeline().rake.is_free()
        && matches!(spot.economics.utility, economics::UtilityConfig::ChipEv), "only unlocked zero-rake chip-EV river");
    prepare::check_memory_limit(&p)?;
    let settings = &p.settings.solver;
    let input::CheckEvery::Fixed(cadence) = settings.stop.check_every else { bail!("require fixed DCFR check cadence"); };
    ensure!(matches!(settings.algorithm, input::Algorithm::Dcfr { .. }) && settings.storage == input::Storage::F32
        && settings.cfr_precision == CfrPrecision::F32 && p.estimate.threads == 1 && !p.config.iso_merging,
        "require one-thread unmerged f32 DCFR");
    let pot = f64::from(p.config.pot.0) / p.config.scale.chips_per_bb() as f64;
    ensure!(pot > 0.0 && p.target.is_none(), "positive pot required; targets are set by this protocol");
    let offset = pair(p.payoff.ev_offset());
    ensure!(p.estimate.nodes <= MAX_NODES, "public node limit exceeded");
    let prepared = Instant::now();
    let g = hu_postflop::try_build_postflop_game(&p.config, p.payoff.pipeline())?;
    let built = Instant::now();
    let dims = pair(g.game.tree.root_dims).map(u64::from);
    let cells = p.estimate.terminals * dims[0] * dims[1];
    ensure!(cells <= MAX_CELLS, "raw terminal cell limit exceeded: {cells}");
    let meta = json!({"prepare": prepared.duration_since(began).as_secs_f64(), "tree": built.duration_since(prepared).as_secs_f64()});
    if args[0] == "export" {
        let data = export(&p, &g, pot, offset)?;
        return Ok(json!({"game": data, "seconds": meta, "terminal_basis_seconds": built.elapsed().as_secs_f64()}));
    }
    let cap = settings.stop.max_iterations;
    let mut solver = Stock::new(g.game, run::schedule(&settings.algorithm), Some(cap));
    solver.set_cfr_precision(settings.cfr_precision);
    solver.set_par(ParConfig { chance_depth: settings.parallel.chance_depth, min_children: settings.parallel.min_children });
    let init = built.elapsed().as_secs_f64();
    if args[0] == "score" {
        let start = Instant::now();
        let rows = serde_json::from_reader(BufReader::new(std::fs::File::open(&args[2])?))?;
        install(&mut solver, rows)?;
        let injection = start.elapsed().as_secs_f64();
        let start = Instant::now();
        let (_, result) = metrics(&solver, pot, offset);
        let br = start.elapsed().as_secs_f64();
        return Ok(json!({"metrics": result, "policy": policy(&solver), "seconds": meta, "arena_seconds": init,
            "parse_and_inject_seconds": injection, "br_seconds": br, "cfr_iterations": solver.iteration()}));
    }
    let mut results = Vec::new();
    let mut goal = 0;
    let mut cfr_time = 0.0;
    let mut br_time = 0.0;
    let mut checks = 0;
    while solver.iteration() < cap && goal < TARGETS.len() {
        let start = Instant::now();
        solver.run(cadence.min(cap - solver.iteration()));
        cfr_time += start.elapsed().as_secs_f64();
        let start = Instant::now();
        let (half, result) = metrics(&solver, pot, offset);
        br_time += start.elapsed().as_secs_f64();
        checks += 1;
        let reached = |target| half <= pot * target / 100.0;
        while goal < TARGETS.len() && (reached(TARGETS[goal]) || solver.iteration() == cap) {
            results.push(json!({"target_pct_pot": TARGETS[goal], "hit": reached(TARGETS[goal]), "iterations": solver.iteration(),
                "cfr_seconds": cfr_time, "br_seconds": br_time, "checks": checks, "metrics": result, "policy": policy(&solver)}));
            goal += 1;
        }
    }
    Ok(json!({"targets": results, "cap": cap, "check_every": cadence, "seconds": meta, "arena_seconds": init}))
}

fn main() -> Result<()> {
    let began = Instant::now();
    let args = std::env::args().skip(1).collect::<Vec<_>>();
    ensure!(matches!(args.as_slice(), [mode, _] if mode == "export" || mode == "cfr")
        || matches!(args.as_slice(), [mode, _, _] if mode == "score"), "usage: export|cfr CONFIG or score CONFIG POLICY");
    let pool = rayon::ThreadPoolBuilder::new().num_threads(1).build().context("stock thread pool")?;
    let mut value = pool.install(|| run_mode(&args, began))?;
    value["internal_seconds"] = json!(began.elapsed().as_secs_f64());
    let mut out = BufWriter::new(std::io::stdout().lock());
    serde_json::to_writer(&mut out, &value)?;
    out.flush()?;
    Ok(())
}
