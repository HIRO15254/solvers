//! Experiment only; uses stock training and in-memory snapshot/stream restore.
use std::path::Path;
use std::time::Instant;

use anyhow::{Context, Result, ensure};
use hu_engine::{
    CfrPrecision, CompiledGame, F32Storage, MixedStorage, ParConfig, Solver, Storage, StorageArrays,
    StorageArraysMut, StorageOps, StorageState,
};
use hu_postflop::input::{Algorithm, Storage as Backend};
use hu_postflop::{Player, PostflopEvaluator, prepare, run};
use serde::Serialize;
use serde_json::json;

const EVERY: u64 = 25;
const PROMOTE_AT_PCT: f64 = 0.2;
const TARGETS: [f64; 3] = [0.1, 0.02, 0.005];
const POLICY_TOL: f32 = 1e-6;
const VALUE_TOL_BB: f64 = 1e-10;
type Game = CompiledGame<PostflopEvaluator>;
type Engine<S> = Solver<PostflopEvaluator, S>;

#[derive(Clone, Copy, Serialize)]
struct Values {
    ev_bb: [f64; 2],
    br_bb: [f64; 2],
    gain_bb: [f64; 2],
    pct_pot: f64,
}

fn score<S: Storage>(solver: &Engine<S>, pot: f64) -> Values {
    let (ev, gain) = solver.evaluate();
    let ev_bb = [ev[Player::P0], ev[Player::P1]];
    let gain_bb = [gain[Player::P0], gain[Player::P1]];
    // Solver::evaluate computes both BRs. Its zero-sum gain accounting uses
    // -EV[P0], not EV[P1], as the second seat's reference value.
    let second = if solver.game().zero_sum { -ev_bb[0] } else { ev_bb[1] };
    Values {
        ev_bb,
        br_bb: [ev_bb[0] + gain_bb[0], second + gain_bb[1]],
        gain_bb,
        pct_pot: (gain_bb[0] + gain_bb[1]) * 50.0 / pot,
    }
}

#[derive(Clone, Copy, Serialize)]
struct Memory {
    resident: u64,
    peak_resident: u64,
}

#[cfg(windows)]
fn memory() -> Option<Memory> {
    use windows_sys::Win32::System::ProcessStatus::{GetProcessMemoryInfo, PROCESS_MEMORY_COUNTERS};
    use windows_sys::Win32::System::Threading::GetCurrentProcess;
    let mut counters = PROCESS_MEMORY_COUNTERS {
        cb: std::mem::size_of::<PROCESS_MEMORY_COUNTERS>() as u32,
        ..Default::default()
    };
    // SAFETY: valid pseudo handle and writable output struct with its size.
    let ok = unsafe { GetProcessMemoryInfo(GetCurrentProcess(), &mut counters, counters.cb) };
    (ok != 0).then_some(Memory {
        resident: counters.WorkingSetSize as u64,
        peak_resident: counters.PeakWorkingSetSize as u64,
    })
}

#[cfg(target_os = "linux")]
fn memory() -> Option<Memory> {
    let status = std::fs::read_to_string("/proc/self/status").ok()?;
    let read = |key: &str| -> Option<u64> {
        let line = status.lines().find(|line| line.starts_with(key))?;
        Some(line.split_whitespace().nth(1)?.parse::<u64>().ok()? * 1024)
    };
    Some(Memory { resident: read("VmRSS:")?, peak_resident: read("VmHWM:")? })
}

#[cfg(not(any(windows, target_os = "linux")))]
fn memory() -> Option<Memory> {
    None
}

fn solver<S: Storage>(game: Game, p: &prepare::Prepared, cap: u64) -> Engine<S> {
    let mut solver = Engine::new(game, run::schedule(&p.settings.solver.algorithm), Some(cap));
    solver.set_cfr_precision(p.settings.solver.cfr_precision);
    solver.set_par(ParConfig {
        chance_depth: p.settings.solver.parallel.chance_depth,
        min_children: p.settings.solver.parallel.min_children,
    });
    solver
}

fn hash_f32(values: &[f32]) -> blake3::Hash {
    let mut hasher = blake3::Hasher::new();
    for &x in values {
        hasher.update(&x.to_bits().to_le_bytes());
    }
    hasher.finalize()
}

fn game_memory_identity(game: &Game) -> (usize, [usize; 2], [blake3::Hash; 2], u64, bool) {
    let oop = &game.root_ranges[Player::P0];
    let ip = &game.root_ranges[Player::P1];
    (
        game.tree.nodes.as_ptr() as usize,
        [oop.as_ptr() as usize, ip.as_ptr() as usize],
        [hash_f32(oop), hash_f32(ip)],
        game.normalizer.to_bits(),
        game.zero_sum,
    )
}

fn promote(
    mixed: Engine<MixedStorage>,
    p: &prepare::Prepared,
    cap: u64,
    pot: f64,
    before: Values,
) -> Result<(Engine<F32Storage>, f64, serde_json::Value)> {
    let iteration = mixed.iteration();
    let game_id = game_memory_identity(mixed.game());
    let start_memory = memory();
    let t = Instant::now();
    let state = mixed.state();
    let snapshot_s = t.elapsed().as_secs_f64();
    ensure!(state.iteration == iteration);
    let StorageState::Mixed { regrets, strategy_sum, regret_scales } = state.storage else {
        unreachable!("stock MixedStorage snapshot")
    };
    let snapshot_memory = memory();

    let t = Instant::now();
    let game = mixed.into_game(); // drops old solver/arenas; moves the exact compiled game
    let mut f32_solver = solver::<F32Storage>(game, p, cap);
    let rebind_s = t.elapsed().as_secs_f64();
    let both_memory = memory();
    // Need the same immutable StorageRefs inside restore_stream; take no tree clone.
    // Extract actual flattened spans up front from the moved compiled game.
    let t = Instant::now();
    let refs = f32_solver.game().tree.storage_refs.clone();
    f32_solver.restore_stream(iteration, |storage| -> Result<()> {
        let StorageArraysMut::F32 { regrets: dst, strategy_sum: dst_sum } = storage.arrays_mut() else {
            unreachable!("stock F32Storage arrays")
        };
        ensure!(dst.len() == regrets.len() && dst_sum.len() == strategy_sum.len());
        ensure!(refs.len() == regret_scales.len());
        let mut cursor = 0;
        for (idx, (r, &scale)) in refs.iter().zip(&regret_scales).enumerate() {
            ensure!(r.index as usize == idx && r.offset == cursor);
            ensure!(scale.is_finite() && scale > 0.0);
            let end = cursor + r.len();
            for (out, &raw) in dst[cursor..end].iter_mut().zip(&regrets[cursor..end]) {
                // EXACT engine decode, i16.rs::update_regrets_i16_impl.
                *out = f32::from(raw) * scale;
            }
            cursor = end;
        }
        ensure!(cursor == dst.len());
        dst_sum.copy_from_slice(&strategy_sum); // no renormalization/scaling/reweighting
        Ok(())
    })?;
    let transfer_s = t.elapsed().as_secs_f64();
    let transfer_memory = memory();

    let t = Instant::now();
    ensure!(game_id == game_memory_identity(f32_solver.game()));
    ensure!(f32_solver.iteration() == iteration && f32_solver.profile().is_none());
    let StorageArrays::F32 { regrets: restored, strategy_sum: new_sum } = f32_solver.storage().arrays() else {
        unreachable!("stock F32Storage arrays")
    };
    let last = refs.iter().map(|r| r.len()).max().unwrap_or(0);
    let mut scratch = MixedStorage::new(last, 1);
    let (mut left, mut right) = (vec![0.0f32; last], vec![0.0f32; last]);
    let mut max_policy_diff = [0.0f32; 2];
    for r in refs {
        let len = r.len();
        let span = r.offset..r.offset + len;
        let scale = regret_scales[r.index as usize];
        ensure!(restored[span.clone()].iter().zip(&regrets[span.clone()]).all(|(&x, &q)| {
            x.is_finite() && x.to_bits() == (f32::from(q) * scale).to_bits()
        }));
        let StorageArraysMut::Mixed { regrets: q, strategy_sum: sum, regret_scales: scales } =
            scratch.arrays_mut() else { unreachable!("stock MixedStorage arrays") };
        q[..len].copy_from_slice(&regrets[span.clone()]);
        sum[..len].copy_from_slice(&strategy_sum[span.clone()]);
        scales[0] = scale;
        let local = hu_engine::StorageRef { offset: 0, index: 0, ..r };
        let (a, b) = (&mut left[..len], &mut right[..len]);
        scratch.average_strategy(local, 0, a);
        f32_solver.storage().average_strategy(r, r.index, b);
        ensure!(new_sum[span.clone()].iter().zip(&strategy_sum[span]).all(|(&x, &y)| {
            x.is_finite() && x.to_bits() == y.to_bits()
        }));
        ensure!(a.iter().zip(b.iter()).all(|(&x, &y)| x.to_bits() == y.to_bits()));
        for (i, precision) in [CfrPrecision::F32, CfrPrecision::F64].into_iter().enumerate() {
            scratch.regret_matching_cfr(local, 0, a, precision);
            f32_solver.storage().regret_matching_cfr(r, r.index, b, precision);
            for (&x, &y) in a.iter().zip(b.iter()) {
                let diff = (x - y).abs();
                ensure!(diff <= POLICY_TOL, "current policy differs at ref {}: {diff}", r.index);
                max_policy_diff[i] = max_policy_diff[i].max(diff);
            }
        }
    }
    let sum_hash = hash_f32(new_sum).to_hex().to_string();
    let after = score(&f32_solver, pot);
    let value_diff = [before.ev_bb, before.br_bb, before.gain_bb]
        .into_iter()
        .flatten()
        .zip([after.ev_bb, after.br_bb, after.gain_bb].into_iter().flatten())
        .map(|(a, b)| if a.is_finite() && b.is_finite() { (a - b).abs() } else { f64::INFINITY })
        .fold(0.0, f64::max);
    ensure!(value_diff <= VALUE_TOL_BB, "instantaneous EV/BR delta {value_diff} BB");
    let verify_s = t.elapsed().as_secs_f64();
    let t = Instant::now();
    drop((regrets, strategy_sum, regret_scales));
    let snapshot_drop_s = t.elapsed().as_secs_f64();
    let conversion_s = snapshot_s + rebind_s + transfer_s + snapshot_drop_s;
    Ok((f32_solver, conversion_s, json!({
        "iteration": iteration,
        "before": before, "after": after,
        "same_game_and_root_weight_bits": true,
        "average_sum_and_policy_bits_equal": true,
        "average_sum_blake3_le": sum_hash,
        "decode_bits_checked": true,
        "policy_tolerance": POLICY_TOL,
        "max_current_policy_error_f32": max_policy_diff[0],
        "max_current_policy_error_f64": max_policy_diff[1],
        "max_ev_br_gain_error_bb": value_diff,
        "snapshot_s": snapshot_s, "drop_and_allocate_s": rebind_s,
        "decode_and_restore_s": transfer_s, "snapshot_drop_s": snapshot_drop_s,
        "conversion_s": conversion_s, "verification_s": verify_s,
        "rebuild_s": 0,
        "memory_before": start_memory, "memory_after_snapshot": snapshot_memory,
        "memory_f32_plus_snapshot": both_memory, "memory_after_transfer": transfer_memory,
        "memory_after_release": memory(),
    })))
}

#[derive(Clone, Copy, Serialize)]
struct Hit {
    iteration: u64,
    pct_pot: f64,
    algorithm_s: f64,
    elapsed_s: f64,
}

fn main() -> Result<()> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    let [config, mode, threads, cap, memory_mib] = args.as_slice() else {
        anyhow::bail!("usage: p1_precision_promotion_1122 CONFIG f32|mixed|promotion THREADS CAP MEMORY_MIB");
    };
    ensure!(matches!(mode.as_str(), "f32" | "mixed" | "promotion"));
    let threads: usize = threads.parse()?;
    let cap: u64 = cap.parse()?;
    let limit = memory_mib.parse::<u64>()?.checked_mul(1024 * 1024).context("memory overflow")?;
    ensure!(threads > 0 && cap >= EVERY && cap.is_multiple_of(EVERY));
    let pool = rayon::ThreadPoolBuilder::new().num_threads(threads).build()?;
    pool.install(|| experiment(Path::new(config), mode, threads, cap, limit))
}

fn experiment(path: &Path, mode: &str, threads: usize, cap: u64, limit: u64) -> Result<()> {
    let start = Instant::now();
    let raw = std::fs::read_to_string(path)?;
    let mut p = prepare::prepare(&raw, path)?;
    ensure!(p.document.spot.profile.is_none(), "same base game only, no locking");
    ensure!(p.settings.solver.algorithm == (Algorithm::Dcfr {
        alpha: 1.25, beta: 0.5, gamma: 4.0, pow4_reset: false,
    }));
    ensure!(p.settings.solver.cfr_precision == CfrPrecision::F32);
    p.estimate.threads = threads as u64;
    let pot = hu_postflop::input::resolve_target(&p.document.spot, "100%pot")?;
    ensure!(pot.is_finite() && pot > 0.0);
    let estimate = &p.estimate;
    let f32_bytes = estimate.f32_bytes;
    let mixed_bytes = estimate.i16_f32avg_bytes;
    let resident = estimate.resident_bytes();
    let f32_required = prepare::required_bytes_for(&p, Backend::F32);
    let mixed_required = prepare::required_bytes_for(&p, Backend::I16F32Avg);
    let promotion_arena_peak = (2 * mixed_bytes).max(mixed_bytes + f32_bytes);
    let ref_and_policy_bytes = estimate.action_nodes * std::mem::size_of::<hu_engine::StorageRef>() as u64
        + 14 * estimate.max_strategy_elements + 4;
    let promotion_required = f32_required.max(resident + promotion_arena_peak + ref_and_policy_bytes);
    let required = match mode {
        "f32" => f32_required,
        "mixed" => mixed_required,
        _ => promotion_required,
    };
    ensure!(required <= limit, "preflight {mode}: {required} bytes > {limit} bytes");
    let count_s = start.elapsed().as_secs_f64();
    let t = Instant::now();
    let (game, _index, profile) = run::build_profiled(&p)?;
    ensure!(profile.is_none());
    let zero_sum = game.zero_sum;
    let build_s = t.elapsed().as_secs_f64();
    let build_memory = memory();
    let t = Instant::now();
    let mut mixed = None;
    let mut f32_solver = None;
    if mode == "f32" {
        f32_solver = Some(solver::<F32Storage>(game, &p, cap));
    } else {
        mixed = Some(solver::<MixedStorage>(game, &p, cap));
    }
    let arena_s = t.elapsed().as_secs_f64();
    let arena_memory = memory();
    let mut checks = Vec::new();
    let mut hits = [None; TARGETS.len()];
    let mut cfr_s = [0.0; 2];
    let mut iters = [0; 2];
    let mut scheduled_eval_s = 0.0;
    let mut conversion_s = 0.0;
    let mut evidence = None;
    for iteration in (EVERY..=cap).step_by(EVERY as usize) {
        let t = Instant::now();
        let phase = usize::from(f32_solver.is_some());
        if let Some(s) = &mut f32_solver {
            for _ in 0..EVERY { s.step(); }
            ensure!(s.iteration() == iteration);
        } else if let Some(s) = &mut mixed {
            for _ in 0..EVERY { s.step(); }
            ensure!(s.iteration() == iteration);
        }
        cfr_s[phase] += t.elapsed().as_secs_f64();
        iters[phase] += EVERY;
        let t = Instant::now();
        let values = match &f32_solver {
            Some(s) => score(s, pot),
            None => score(mixed.as_ref().unwrap(), pot),
        };
        scheduled_eval_s += t.elapsed().as_secs_f64();
        ensure!(values.pct_pot.is_finite());
        if mode == "promotion" && evidence.is_none() && values.pct_pot <= PROMOTE_AT_PCT {
            let (next, secs, report) = promote(mixed.take().unwrap(), &p, cap, pot, values)?;
            f32_solver = Some(next);
            conversion_s = secs;
            evidence = Some(report);
        }
        let algorithm_s = count_s + build_s + arena_s + cfr_s.iter().sum::<f64>()
            + scheduled_eval_s + conversion_s;
        let elapsed_s = start.elapsed().as_secs_f64();
        checks.push((iteration, values.pct_pot, algorithm_s, elapsed_s));
        for (target, hit) in TARGETS.iter().zip(&mut hits) {
            if hit.is_none() && values.pct_pot <= *target {
                *hit = Some(Hit { iteration, pct_pot: values.pct_pot, algorithm_s, elapsed_s });
            }
        }
    }
    println!("{}", json!({
        "config": path.display().to_string(), "config_blake3": blake3::hash(raw.as_bytes()).to_hex().to_string(),
        "mode": mode, "threads": threads, "cap": cap, "check_every": EVERY,
        "metric": if zero_sum { "exploitability" } else { "half_NashConv" }, "pot_bb": pot,
        "promotion_threshold_pct": PROMOTE_AT_PCT, "target_pct": TARGETS, "targets": hits,
        "stop_reason": "iteration_cap_all_curves", "check_columns": ["iteration", "pct_pot", "algorithm_s", "elapsed_s"],
        "checks": checks, "count_s": count_s, "build_s": build_s, "initial_arena_s": arena_s,
        "cfr_seconds_mixed_f32": cfr_s, "iterations_mixed_f32": iters, "scheduled_eval_s": scheduled_eval_s,
        "promotion": evidence, "max_memory_bytes": limit, "required_bytes": required,
        "arena_bytes_mixed_f32_promotion_peak": [mixed_bytes, f32_bytes, promotion_arena_peak],
        "promotion_verify_ref_and_scratch_bytes": ref_and_policy_bytes,
        "estimate_resident_excluding_arenas_bytes": resident,
        "memory_after_build": build_memory, "memory_after_initial_arena": arena_memory, "final_memory": memory(),
    }));
    Ok(())
}
