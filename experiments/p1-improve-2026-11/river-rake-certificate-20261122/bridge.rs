//! Experiment only; stock game construction, basis probes, average-policy replay and DCFR.
use std::io::{BufReader, BufWriter, Write};
use std::path::Path;
use std::time::Instant;

use anyhow::{Context, Result, bail, ensure};
use hu_engine::{CfrPrecision, F32Storage, NodeKind, Solver, Storage, StorageArraysMut, TerminalEvaluator};
use hu_postflop::{PostflopEvaluator, PostflopGame, input, prepare, run};
use nlh::{Player, combo_cards};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

const MAX_CELLS: u64 = 500_000; // Both seats; includes blocked cells.
const MAX_NODES: u64 = 128;
const TARGETS: [f64; 2] = [0.1, 0.001]; // Percentage points of gross root pot.
const PLAYERS: [Player; 2] = [Player::P0, Player::P1];
type Stock = Solver<PostflopEvaluator, F32Storage>;

fn seat(p: Player) -> usize {
    usize::from(p == Player::P1)
}

// The layout and restore boundary are the same as the earlier zero-rake bridge.
#[derive(Serialize, Deserialize)]
struct PolicyRow {
    node: u32,
    probabilities: Vec<f64>,
}

#[derive(Deserialize)]
struct SavedPolicy {
    compatibility_hash: String,
    policy: Vec<PolicyRow>,
}

fn policy(solver: &Stock) -> Vec<PolicyRow> {
    solver.game().tree.nodes.iter().enumerate().filter(|(_, n)| n.kind == NodeKind::Action)
        .map(|(id, _)| PolicyRow {
            node: id as u32,
            probabilities: solver.average_strategy_at(id as u32).into_iter().map(f64::from).collect(),
        }).collect()
}

fn install(solver: &mut Stock, rows: Vec<PolicyRow>) -> Result<()> {
    let tree = &solver.game().tree;
    ensure!(rows.len() == tree.storage_refs.len(), "incomplete profile");
    let mut chunks = Vec::with_capacity(rows.len());
    let ids = tree.nodes.iter().enumerate().filter(|(_, n)| n.kind == NodeKind::Action);
    for (row, (id, node)) in rows.into_iter().zip(ids) {
        ensure!(row.node as usize == id, "missing, duplicate or unsorted node");
        let r = tree.storage_ref(node);
        let hands = r.num_hands as usize;
        ensure!(row.probabilities.len() == r.len(), "wrong policy shape");
        ensure!(row.probabilities.iter().all(|p| (0.0..=1.0).contains(p)), "invalid probability");
        for h in 0..hands {
            let sum = row.probabilities[h..].iter().step_by(hands).sum::<f64>();
            ensure!((sum - 1.0).abs() <= 2e-7, "invalid policy column sum");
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
    // Explicit native traversal each way, even when the engine can exploit exact zero-sum.
    let raw_ev = PLAYERS.map(|p| solver.expected_value(p));
    let raw_br = PLAYERS.map(|p| solver.best_response_value(p));
    let ev = std::array::from_fn::<_, 2, _>(|p| raw_ev[p] + offset[p]);
    let br = std::array::from_fn::<_, 2, _>(|p| raw_br[p] + offset[p]);
    let gain = std::array::from_fn::<_, 2, _>(|p| raw_br[p] - raw_ev[p]);
    let half_pct = (gain[0] + gain[1]) * 50.0 / pot;
    (half_pct, json!({"ev_bb": ev, "br_bb": br, "gain_bb": gain, "half_nashconv_pct_pot": half_pct}))
}

fn export(p: &prepare::Prepared, g: &PostflopGame, pot: f64, offset: [f64; 2]) -> Result<Value> {
    let game = &g.game;
    let tree = &game.tree;
    let scale = p.config.scale.chips_per_bb() as f64;
    let cards = PLAYERS.map(|p| game.evaluator.hands.combos(p).iter()
        .map(|&id| combo_cards(id as usize)).collect::<Vec<_>>());
    let [m, n] = cards.each_ref().map(Vec::len);
    let masks = cards.each_ref().map(|hs| hs.iter().map(|&(a, b)| (1u64 << a.index()) | (1u64 << b.index())).collect::<Vec<_>>());
    let board_mask = p.config.board.iter().fold(0, |m, c| m | (1u64 << c.index()));
    ensure!(masks.iter().flatten().all(|m| m & board_mask == 0), "stock hand overlaps board");
    let weights = PLAYERS.map(|p| game.root_ranges[p].iter().map(|&w| f64::from(w)).collect::<Vec<_>>());
    let to_chips = |v: f32| -> Result<i64> {
        let scaled = f64::from(v) * scale;
        let rounded = scaled.round();
        // The probe casts a baked payoff to f32; require its chip preimage to be unique.
        ensure!(scaled.is_finite() && scaled.abs() * f64::from(f32::EPSILON) < 0.25
            && (rounded / scale) as f32 == v, "stock utility cannot be recovered on the chip grid: {v}");
        Ok(rounded as i64)
    };
    let (mut e0, mut e1, mut v0, mut v1) = (vec![0.0; m], vec![0.0; n], vec![0.0; m], vec![0.0; n]);
    let mut nodes = Vec::with_capacity(tree.nodes.len());
    for (id, node) in tree.nodes.iter().enumerate() {
        nodes.push(match node.kind {
            NodeKind::Action => {
                let info = &g.node_info[tree.tags[id] as usize];
                let r = tree.storage_ref(node);
                ensure!(r.num_hands as usize == cards[seat(node.player)].len()
                    && r.num_actions as usize == info.actions.len(), "action layout mismatch");
                json!({"actor": seat(node.player), "children": tree.children(id as u32).collect::<Vec<_>>(),
                    "history": info.history, "actions": info.actions, "contrib_chips": info.contrib.0.map(|c| c.0)})
            }
            NodeKind::Terminal => {
                let mut u = [vec![0; m * n], vec![0; m * n]];
                for j in 0..n {
                    e1[j] = 1.0;
                    v0.fill(0.0);
                    game.evaluator.eval(node.aux, Player::P0, &e1, &mut v0);
                    e1[j] = 0.0;
                    for i in 0..m {
                        u[0][i * n + j] = to_chips(v0[i])?;
                    }
                }
                for i in 0..m {
                    e0[i] = 1.0;
                    v1.fill(0.0);
                    game.evaluator.eval(node.aux, Player::P1, &e0, &mut v1);
                    e0[i] = 0.0;
                    for j in 0..n {
                        u[1][i * n + j] = to_chips(v1[j])?;
                        if masks[0][i] & masks[1][j] != 0 {
                            ensure!(u[0][i * n + j] == 0 && u[1][i * n + j] == 0, "nonzero blocked basis value at {id}");
                        }
                    }
                }
                json!({"raw_chips": u})
            }
            NodeKind::Chance => bail!("public chance is unsupported"),
        });
    }
    Ok(json!({"board": p.config.board.iter().map(ToString::to_string).collect::<Vec<_>>(),
        "chip_scale": p.config.scale.chips_per_bb(), "pot_chips": p.config.pot.0, "pot_bb": pot,
        "ev_offset_bb": offset, "engine_zero_sum": game.zero_sum, "normalizer": game.normalizer,
        "root_ranges": weights, "combos": cards.map(|hs| hs.into_iter().map(|(a,b)| format!("{a}{b}")).collect::<Vec<_>>()),
        "nodes": nodes, "stock_f32_arena_bytes": p.estimate.f32_bytes}))
}

fn run_mode(args: &[String], began: Instant) -> Result<Value> {
    let path = Path::new(&args[1]);
    let p = prepare::prepare(&std::fs::read_to_string(path)?, path)?;
    let spot = &p.document.spot;
    ensure!(p.config.board.len() == 5 && spot.profile.is_none()
        && matches!(spot.economics.utility, economics::UtilityConfig::ChipEv), "only unlocked cash chip-EV river");
    ensure!(p.limit <= 512 * 1024 * 1024, "stock input budget exceeds 512 MiB");
    prepare::check_memory_limit(&p)?;
    let settings = &p.settings.solver;
    let input::CheckEvery::Fixed(cadence) = settings.stop.check_every else { bail!("require fixed cadence"); };
    let cap = settings.stop.max_iterations;
    ensure!(cadence == 10 && cap == 40_000, "protocol requires 40,000 DCFR iterations max, check every 10");
    ensure!(matches!(settings.algorithm, input::Algorithm::Dcfr { .. }) && settings.storage == input::Storage::F32
        && settings.cfr_precision == CfrPrecision::F32 && p.estimate.threads == 1 && !p.config.iso_merging,
        "require one-thread unmerged f32 DCFR");
    let pot = f64::from(p.config.pot.0) / p.config.scale.chips_per_bb() as f64;
    ensure!(pot > 0.0 && p.target.is_none(), "positive gross pot and no configured stopping target required");
    let offset = p.payoff.ev_offset().0;
    let identity = prepare::compatibility_hash(&p.effective)?.iter().map(|b| format!("{b:02x}")).collect::<String>();
    ensure!(p.estimate.nodes <= MAX_NODES, "estimated public node limit exceeded");
    let prepared = Instant::now();
    let g = hu_postflop::try_build_postflop_game(&p.config, p.payoff.pipeline())?;
    let built = Instant::now();
    let tree = &g.game.tree;
    let terms = tree.nodes.iter().filter(|n| n.kind == NodeKind::Terminal).count() as u64;
    let dims = tree.root_dims.0.map(u64::from);
    let cells = 2 * terms * dims[0] * dims[1];
    ensure!(tree.nodes.len() as u64 <= MAX_NODES && cells <= MAX_CELLS, "actual tree size limit exceeded: {cells} scalar cells");
    let mut common = json!({"compatibility_hash": identity, "raw_scalar_cells": cells,
        "prepare_seconds": prepared.duration_since(began).as_secs_f64(), "tree_seconds": built.duration_since(prepared).as_secs_f64()});
    if args[0] == "export" {
        common["game"] = export(&p, &g, pot, offset)?;
        common["basis_seconds"] = json!(built.elapsed().as_secs_f64());
        return Ok(common);
    }
    let mut solver = Stock::new(g.game, run::schedule(&settings.algorithm), Some(cap));
    solver.set_cfr_precision(settings.cfr_precision);
    common["arena_seconds"] = json!(built.elapsed().as_secs_f64());
    if args[0] == "score" {
        let start = Instant::now();
        let saved: SavedPolicy = serde_json::from_reader(BufReader::new(std::fs::File::open(&args[2])?))?;
        ensure!(saved.compatibility_hash == identity, "saved policy game identity mismatch");
        install(&mut solver, saved.policy)?;
        ensure!(solver.iteration() == 0, "replay advanced CFR");
        common["inject_seconds"] = json!(start.elapsed().as_secs_f64());
        let start = Instant::now();
        common["metrics"] = metrics(&solver, pot, offset).1;
        common["full_native_eval_br_seconds"] = json!(start.elapsed().as_secs_f64());
        common["policy"] = json!(policy(&solver));
        common["iterations"] = json!(solver.iteration());
        return Ok(common);
    }
    let mut results = Vec::new();
    let (mut cfr_time, mut scoring_time) = (0.0, 0.0);
    while solver.iteration() < cap && results.len() < TARGETS.len() {
        let start = Instant::now();
        solver.run(cadence.min(cap - solver.iteration()));
        cfr_time += start.elapsed().as_secs_f64();
        let start = Instant::now();
        let (pct, current) = metrics(&solver, pot, offset);
        scoring_time += start.elapsed().as_secs_f64();
        while let Some(&target) = TARGETS.get(results.len()) {
            let hit = pct <= target;
            if !hit && solver.iteration() < cap { break; }
            results.push(json!({"target_pct_pot": target, "hit_native_stop": hit, "iterations": solver.iteration(),
                "cfr_seconds": cfr_time, "native_check_seconds": scoring_time, "metrics": current, "policy": policy(&solver)}));
        }
    }
    common["targets"] = json!(results);
    Ok(common)
}

fn main() -> Result<()> {
    let began = Instant::now();
    let args = std::env::args().skip(1).collect::<Vec<_>>();
    ensure!(matches!(args.as_slice(), [mode, _] if mode == "export" || mode == "cfr")
        || matches!(args.as_slice(), [mode, _, _] if mode == "score"), "usage: export|cfr CONFIG or score CONFIG POLICY");
    let pool = rayon::ThreadPoolBuilder::new().num_threads(1).build().context("single stock worker")?;
    let mut value = pool.install(|| run_mode(&args, began))?;
    value["internal_seconds"] = json!(began.elapsed().as_secs_f64());
    let mut out = BufWriter::new(std::io::stdout().lock());
    serde_json::to_writer(&mut out, &value)?;
    out.flush()?;
    Ok(())
}
