"""Experiment only. See README.md for commands, domains, and evidence format."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
from time import perf_counter

THREAD_ENV = ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS",
              "BLIS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS", "NUMEXPR_NUM_THREADS")
for key in THREAD_ENV:
    os.environ[key] = "1"

TARGETS = (0.1, 0.001, 0.0001, 0.000001)
MAX_CELLS = 500_000
STOCK_AGREEMENT_BB = 2e-6  # full-tree stock f32 versus f64 traversal; not the LP tolerance


def check(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def emit(path, value):
    with path.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(value, out, separators=(",", ":"), allow_nan=False)
        out.write("\n")


def windows_peak_working_set():
    if sys.platform != "win32":
        return None
    ulong = ctypes.c_uint32
    size = ctypes.c_size_t

    class Counters(ctypes.Structure):
        _fields_ = [("cb", ulong), ("faults", ulong), ("peak", size), ("current", size),
                    ("peak_paged", size), ("paged", size), ("peak_nonpaged", size),
                    ("nonpaged", size), ("pagefile", size), ("peak_pagefile", size)]

    get_process = ctypes.windll.kernel32.GetCurrentProcess
    get_process.restype = ctypes.c_void_p
    get_memory = ctypes.windll.psapi.GetProcessMemoryInfo
    get_memory.argtypes = (ctypes.c_void_p, ctypes.POINTER(Counters), ulong)
    out = Counters()
    out.cb = ctypes.sizeof(out)
    check(get_memory(get_process(), ctypes.byref(out), out.cb), "GetProcessMemoryInfo failed")
    return out.peak


def numeric():
    import numpy as np
    import scipy
    from scipy import sparse
    from scipy.optimize import OptimizeWarning, linprog
    return np, scipy, sparse, linprog, OptimizeWarning


def csr_bytes(matrix):
    return matrix.data.nbytes + matrix.indices.nbytes + matrix.indptr.nbytes


class SequenceForm:
    def __init__(self, game, np, sp):
        self.np = np
        self.game = game
        self.nodes = nodes = game["nodes"]
        self.hands = hands = list(map(len, game["combos"]))
        self.groups = [[], []]  # each group: (node, predecessor ids by hand, action-major ids)
        self.nseq = [1, 1]  # seat-wide empty sequence; chance hand weight belongs to A
        terminal_entries = sum("p0_raw_chips" in node for node in nodes) * hands[0] * hands[1]
        check(len(nodes) <= 128 and terminal_entries <= MAX_CELLS, "size cap exceeded")
        check(len(game["board"]) == 5 and all(hands), "river with two nonempty ranges required")
        weights_0, weights_1 = map(lambda a: np.asarray(a, dtype=np.float64), game["root_ranges"])
        if any(not np.all(np.isfinite(w) & (w > 0)) for w in (weights_0, weights_1)):
            raise ValueError("ranges must be finite and positive on support")
        h0, h1 = ([{s[:2], s[2:]} for s in hs] for hs in game["combos"])
        compat = np.array([[not a & b for b in h1] for a in h0])
        weight = np.where(compat, weights_0[:, None] * weights_1[None, :], 0.0)
        self.mass_error = abs(weight.sum() / game["normalizer"] - 1)
        check(self.mass_error < 1e-10, "compatible chance mass mismatch")
        weight /= game["normalizer"] * game["chip_scale"]
        row_blocks, col_blocks, values = [], [], []
        seen = set()

        def walk(node_id, prev):
            check(node_id not in seen, "expected a tree, not a DAG or cycle")
            seen.add(node_id)
            node = nodes[node_id]
            if "p0_raw_chips" in node:
                chips = np.asarray(node["p0_raw_chips"], dtype=np.int64).reshape(hands)
                check(not np.any(chips[~compat]), "nonzero blocked payoff")
                i, j = np.nonzero(chips)
                row_blocks.append(prev[0][i])
                col_blocks.append(prev[1][j])
                values.append(chips[i, j] * weight[i, j])
                return
            p, children = node["actor"], node["children"]
            check(p in (0, 1) and len(children) == len(node["actions"]) and children, "invalid public action")
            start = self.nseq[p]
            self.nseq[p] += len(children) * hands[p]
            idx = np.arange(start, self.nseq[p], dtype=np.int32).reshape(len(children), hands[p])
            self.groups[p].append((node_id, prev[p], idx))
            for child, seq in zip(children, idx, strict=True):
                walk(child, (seq, prev[1]) if p == 0 else (prev[0], seq))

        walk(0, tuple(np.zeros(h, dtype=np.int32) for h in hands))
        check(len(seen) == len(nodes), "disconnected public tree")
        row, col, val = map(np.concatenate, (row_blocks, col_blocks, values))
        self.entries = len(val)
        self.raw_cells = terminal_entries
        self.a = sp.coo_matrix((val, (row, col)), shape=self.nseq).tocsr()
        self.a.eliminate_zeros()
        self.flow, self.rhs = [], []
        for nseq, groups in zip(self.nseq, self.groups, strict=True):
            flow_rows, flow_cols, flow_val = [[0]], [[0]], [[1.0]]
            r = 1
            for _, pred, seq in groups:
                a, h = seq.shape
                ids = np.arange(r, r + h, dtype=np.int32)
                r += h
                flow_rows.extend((ids, np.tile(ids, a)))
                flow_cols.extend((pred, seq.ravel()))
                flow_val.extend((-np.ones(h), np.ones(a * h)))
            self.flow.append(sp.coo_matrix((np.concatenate(flow_val),
                (np.concatenate(flow_rows), np.concatenate(flow_cols))), shape=(r, nseq)).tocsr())
            rhs = np.zeros(r)
            rhs[0] = 1
            self.rhs.append(rhs)

    def programs(self, sp):
        np = self.np
        e, f = self.flow
        er, fr = self.rhs
        m, n = self.nseq
        return [
            (np.r_[np.zeros(m), -fr], sp.hstack((-self.a.T, f.T), format="csr"),
             sp.hstack((e, sp.csr_matrix((e.shape[0], f.shape[0]))), format="csr"), er, m),
            (np.r_[np.zeros(n), er], sp.hstack((self.a, -e.T), format="csr"),
             sp.hstack((f, sp.csr_matrix((f.shape[0], e.shape[0]))), format="csr"), fr, n),
        ]

    def decode(self, plans):
        np = self.np
        rows = []
        zero = [0, 0]
        for p, (groups, plan) in enumerate(zip(self.groups, plans, strict=True)):
            for node, pred, seq in groups:
                mass = plan[pred]
                probs = np.maximum(plan[seq], 0.0)
                sums = probs.sum(axis=0)
                live = mass > 0
                check(np.all(sums[live] > 0), "positive own reach with no outgoing mass")
                probs[:, live] /= sums[live]  # p(a)=r(a)/r(parent), normalized against residual
                probs[:, ~live] = 1 / len(seq)
                zero[p] += int((~live).sum())
                rows.append({"node": node, "probabilities": probs.ravel().tolist()})
        return sorted(rows, key=lambda row: row["node"]), zero

    def realize(self, rows):
        np = self.np
        entries = {row["node"]: row["probabilities"] for row in rows}
        check(len(entries) == len(rows) == sum(map(len, self.groups)), "incomplete or duplicate profile")
        plans = []
        max_drift = 0.0
        mixed = [0, 0]
        for p, groups in enumerate(self.groups):
            realization = np.zeros(self.nseq[p])
            realization[0] = 1.0
            for node, pred, seq in groups:
                probs = np.asarray(entries[node]).reshape(seq.shape)
                check(np.all(np.isfinite(probs) & (0 <= probs) & (probs <= 1)), "invalid strategy")
                sums = probs.sum(axis=0)
                drift = float(np.max(np.abs(sums - 1)))
                check(drift < 2e-7, "behavior columns do not sum to 1")
                max_drift = max(max_drift, drift)
                probs = probs / sums
                realization[seq] = probs * realization[pred]
                mixed[p] += int(np.count_nonzero(((probs > 1e-8).sum(axis=0) > 1) & (realization[pred] > 1e-8)))
            plans.append(realization)
        return plans, max_drift, mixed

    def br(self, seat, scores):
        # Each group belongs to one hand/public infoset. Max within that group,
        # sum contributions from every group sharing the same own predecessor
        # (distinct opponent paths or private observations). Never max over villain hands.
        for _, pred, seq in reversed(self.groups[seat]):
            self.np.add.at(scores, pred, scores[seq].max(axis=0))
        return float(scores[0])

    def certify(self, rows):
        plans, drift, mixed = self.realize(rows)
        x, y = plans
        ay, atx = self.a @ y, self.a.T @ x
        offset, pot = self.game["ev_offset_bb"][0], self.game["pot_bb"]
        ev = float(x @ ay) + offset
        upper = self.br(0, ay) + offset
        lower = -self.br(1, -atx) + offset
        check(lower - 1e-10 <= ev <= upper + 1e-10, "EV outside BR interval")
        return {"ev_p0_bb": ev, "p0_upper_bb": upper, "p0_lower_bb": lower,
                "half_nashconv_pct_pot": (upper - lower) / (2 * pot) * 100,
                "max_pre_normalization_column_drift": drift, "own_positive_reach_mixed_columns": mixed}, plans


def crosscheck(seq, rows, stock):
    known, _ = seq.certify(rows)
    note = {k: abs(known[k] - stock[k]) for k in ("p0_lower_bb", "p0_upper_bb")}
    note["ev_p0_bb"] = abs(known["ev_p0_bb"] - stock["ev_bb"][0])
    check(max(note.values()) <= STOCK_AGREEMENT_BB, f"full-tree verifier disagreement: {note}")
    return known, note


def run_json(args, **kwargs):
    began = perf_counter()
    child = subprocess.run(args, stdout=subprocess.PIPE, check=True, timeout=120, **kwargs)
    wall = perf_counter() - began
    result = json.loads(child.stdout)
    overhead = wall - result.get("internal_seconds", wall)
    return result, {"wall": wall, "outside_internal": overhead}


def lp_trial(bridge, config, out):
    began = perf_counter()
    np, scipy, sp, linprog, option_warning = numeric()
    imported = perf_counter()
    from warnings import catch_warnings, filterwarnings
    exported, export_wall = run_json([bridge, "export", config])
    game = exported.pop("game")
    start = perf_counter()
    seq = SequenceForm(game, np, sp)
    programs = seq.programs(sp)
    matrix_seconds = perf_counter() - start
    plans, opt, counts = [], [], []
    for objective, lhs, eq, rhs, n in programs:
        start = perf_counter()
        with catch_warnings():
            # SciPy forwards this documented HiGHS option rather than listing it in its wrapper.
            filterwarnings("ignore", message=r"Unrecognized options detected: .*threads.*", category=option_warning)
            sol = linprog(objective, lhs, np.zeros(lhs.shape[0]), eq, rhs, method="highs-ds",
                bounds=[(0, None)] * n + [(None, None)] * (len(objective) - n),
                options={"threads": 1, "time_limit": 30.0,
                         "primal_feasibility_tolerance": 1e-10, "dual_feasibility_tolerance": 1e-10})
        elapsed = perf_counter() - start
        check(sol.success, f"HiGHS status {sol.status}: {sol.message}")
        equal_error = float(np.max(np.abs(eq @ sol.x - rhs)))
        ineq_error = max(0.0, float(np.max(lhs @ sol.x)))
        minimum = float(sol.x[:n].min())
        check(max(equal_error, ineq_error, -minimum) <= 2e-9, "infeasible HiGHS result")
        plans.append(sol.x[:n])
        opt.append({"status": sol.status, "min_objective_raw_bb": sol.fun, "nit": sol.nit, "seconds": elapsed,
                    "max_eq_residual": equal_error, "max_ineq_violation_bb": ineq_error, "min_realization": minimum})
        counts.append({"variables": len(objective), "ineq_shape": list(lhs.shape), "ineq_nnz": lhs.nnz,
            "eq_shape": list(eq.shape), "eq_nnz": eq.nnz, "csr_bytes": csr_bytes(lhs) + csr_bytes(eq)})
    start = perf_counter()
    profile, zero = seq.decode(plans)
    cert, realized = seq.certify(profile)
    saddle_gap = opt[0]["min_objective_raw_bb"] + opt[1]["min_objective_raw_bb"]
    change = [float(np.max(np.abs(a - b))) for a, b in zip(plans, realized, strict=True)]
    pot = game["pot_bb"]
    lp_ev = float(plans[0] @ (seq.a @ plans[1])) + game["ev_offset_bb"][0]
    lp_values = [game["ev_offset_bb"][0] - opt[0]["min_objective_raw_bb"],
                 game["ev_offset_bb"][0] + opt[1]["min_objective_raw_bb"]]
    check(max(abs(saddle_gap), abs(lp_ev - cert["ev_p0_bb"]), *(abs(v - lp_ev) for v in lp_values)) <= 2e-8,
          "LP objectives and decoded EV disagree")
    check(max(change) < 2e-8, "decoding changed realization")
    check((cert["p0_upper_bb"] - cert["p0_lower_bb"]) <= 2e-8, "decoded BR gap too large")
    decode_check = perf_counter() - start
    policy_path = out / "inject.json"
    emit(policy_path, profile)
    scored, score_wall = run_json([bridge, "score", config, str(policy_path)])
    check(scored["cfr_iterations"] == 0, "LP replay accidentally used CFR")
    stock_profile = scored.pop("policy")
    anchor, error = crosscheck(seq, stock_profile, scored["metrics"])
    check(max(abs(anchor[k] - cert[k]) for k in ("p0_lower_bb", "p0_upper_bb", "ev_p0_bb")) < 1e-6,
          "f32 strategy injection changed the solution excessively")
    check(scored["metrics"]["half_nashconv_pct_pot"] < TARGETS[-1] and anchor["half_nashconv_pct_pot"] < TARGETS[-1],
          "stock LP profile missed tightest common quality")
    emit(out / "game.json", game)
    geometry = {"raw_terminal_cells": seq.raw_cells, "a_pre_coalesce_nnz": seq.entries,
        "a_shape": list(seq.a.shape), "a_nnz": seq.a.nnz, "a_csr_bytes": csr_bytes(seq.a),
        "flows": [{"shape": list(f.shape), "nnz": f.nnz, "csr_bytes": csr_bytes(f)} for f in seq.flow],
        "programs": counts}
    return {"internal_seconds": perf_counter() - began, "scipy": scipy.__version__, "numpy": np.__version__,
        "peak_working_set_bytes": windows_peak_working_set(), "limits": {"blas_threads": 1, "highs_threads": 1, "highs_time_limit_seconds_per_lp": 30},
        "geometry": geometry, "compatible_mass_relative_error": seq.mass_error, "objectives": opt,
        "saddle_gap_bb": saddle_gap, "lp_value_p0_bb": lp_ev, "max_lp_vs_rebuilt_realization_error": change,
        "zero_own_reach_columns": zero, "decoded_f64": cert, "stock_f32_policy_f64_certification": anchor,
        "stock_vs_f64_abs_error_bb": error, "stock": scored, "export": exported,
        "seconds": {"numeric_import": imported - began, "export_wall": export_wall, "build_all_matrices": matrix_seconds,
                    "decode_and_f64_certify": decode_check, "stock_replay_wall": score_wall},
        "policy": profile, "stock_policy": stock_profile, "realization": [a.tolist() for a in plans]}


def policy_activity(game, seq, rows, np):
    """Probability of encountering each action label under both LP seats and compatible chance."""
    weights = game["root_ranges"]
    hands = [[{s[:2], s[2:]} for s in hs] for hs in game["combos"]]
    joint = np.outer(*weights) / game["normalizer"]
    joint *= [[not a & b for b in hands[1]] for a in hands[0]]
    sigma = {r["node"]: r["probabilities"] for r in rows}
    sums = dict.fromkeys(("bet_or_raise", "fold", "call", "check"), 0.0)

    def walk(node_id, live):
        node = game["nodes"][node_id]
        if "actor" not in node:
            return
        p = node["actor"]
        probs = np.asarray(sigma[node_id]).reshape(len(node["actions"]), seq.hands[p])
        probs /= probs.sum(axis=0)
        for action, child, prob in zip(node["actions"], node["children"], probs, strict=True):
            reached = live * (prob[:, None] if p == 0 else prob[None, :])
            sums[action if action in sums else "bet_or_raise"] += float(reached.sum())
            walk(child, reached)

    walk(0, joint)
    return sums


def median_tree(values):
    first = values[0]
    if isinstance(first, dict):
        return {k: median_tree([v[k] for v in values]) for k in first}
    if isinstance(first, list):
        return [median_tree([v[i] for v in values]) for i in range(len(first))]
    return statistics.median(values)


def bench(bridge, cases, out, retained, repeats):
    check(repeats > 0, "positive repeat count required")
    out.mkdir(parents=True, exist_ok=False)
    retained.mkdir(parents=True, exist_ok=False)
    results = {}
    for config in cases:
        label = config.stem
        lps, cfrs = [], []
        for i in range(repeats):
            temp = out / f"{label}-{i + 1}"
            temp.mkdir()
            methods = ("lp", "cfr") if i % 2 == 0 else ("cfr", "lp")
            for method in methods:
                if method == "lp":
                    lp, wall = run_json([sys.executable, __file__, "_lp", bridge, str(config), str(temp)])
                    lps.append((lp, wall))
                else:
                    cfr, wall = run_json([bridge, "cfr", str(config)])
                    cfrs.append((cfr, wall))
            print(f"{label} {i + 1}/{repeats} " + str([(row["target_pct_pot"], row["iterations"], row["hit"])
                for row in cfrs[-1][0]["targets"]]), flush=True)
        np, _, sp, _, _ = numeric()
        game_path = out / f"{label}-1" / "game.json"
        game = json.loads(game_path.read_text(encoding="utf-8"))
        seq = SequenceForm(game, np, sp)
        lp = lps[0][0]
        cfr = cfrs[0][0]
        check(tuple(r["target_pct_pot"] for r in cfr["targets"]) == TARGETS, "inconsistent experiment targets")
        check(min(game["pair_counts_block_win_tie_loss"]) > 0, "expected blockers, both winner classes and ties")
        activity = policy_activity(game, seq, lp["stock_policy"], np)
        check(min(activity.values()) > 1e-6, f"expected strategy with actual bets, calls, folds and checks: {activity}")
        for other, _ in lps:
            check(other["policy"] == lp["policy"] and other["stock"]["metrics"] == lp["stock"]["metrics"], "nondeterministic LP/replay")
        for other, _ in cfrs:
            check([(r["iterations"], r["policy"], r["metrics"]) for r in other["targets"]] ==
                  [(r["iterations"], r["policy"], r["metrics"]) for r in cfr["targets"]], "nondeterministic DCFR")
        for row in cfr["targets"]:
            check(row["hit"] or row["iterations"] == cfr["cap"], "missing explicit cap")
            row["f64_certification"], row["stock_vs_f64_abs_error_bb"] = crosscheck(seq, row["policy"], row["metrics"])
            check(row["hit"] == (row["f64_certification"]["half_nashconv_pct_pot"] <= row["target_pct_pot"]),
                  "stock and f64 disagree on target classification")
        lp_timing_trials = [{"process": wall, "phase": r["seconds"], "solve": [o["seconds"] for o in r["objectives"]],
            "export": {**r["export"]["seconds"], "terminal_basis": r["export"]["terminal_basis_seconds"]},
            "score": {**r["stock"]["seconds"], "arena": r["stock"]["arena_seconds"],
                      "injection": r["stock"]["parse_and_inject_seconds"], "br": r["stock"]["br_seconds"]}}
            for r, wall in lps]
        cfr_timing_trials = [{"process": wall, "phase": {**r["seconds"], "arena": r["arena_seconds"]},
            "goals": [{"cfr": t["cfr_seconds"], "br": t["br_seconds"]} for t in r["targets"]]}
            for r, wall in cfrs]
        mapping = {**game, "nodes": [node if "actor" in node else {"kind": "terminal"} for node in game["nodes"]]}
        emit(retained / f"{label}-profiles.json", {"map": mapping, "lp_decode_f64": lp.pop("policy"),
            "lp_stock_f32": lp.pop("stock_policy"), "lp_raw_realization": lp.pop("realization"),
            "sequence_groups": [[{"node": node, "parent_sequence_by_hand": pred.tolist(),
                                  "action_sequences": idx.tolist()} for node, pred, idx in groups] for groups in seq.groups],
            "dcfr_stock_f32": [{"target_pct_pot": r["target_pct_pot"], "hit": r["hit"],
                                 "iterations": r["iterations"], "policy": r.pop("policy")} for r in cfr["targets"]]})
        results[label] = {"config_sha256": digest(config), "exported_game_sha256": digest(game_path),
            "profile_sha256": digest(retained / f"{label}-profiles.json"), "lp_first": lp, "cfr_first": cfr,
            "lp_expected_action_counts": activity, "lp_timing_trials": lp_timing_trials,
            "cfr_timing_trials": cfr_timing_trials, "lp_median_seconds": median_tree(lp_timing_trials),
            "cfr_median_seconds": median_tree(cfr_timing_trials)}
    report = {"repeats": repeats, "source_revision": "ae15da1613fb7c99191861bad8ae573e9a00cfd7",
        "binary_sha256": digest(Path(bridge)), "experiment_sha256": {p.name: digest(p) for p in
            (Path(__file__), Path(__file__).with_name("river_lp_bridge.rs"), Path(__file__).with_name("run.sh"))},
        "python": sys.version, "cases": results}
    emit(retained / "results.json", report)


def replay(bridge, config, profiles):
    np, _, sp, _, _ = numeric()
    exported, _ = run_json([bridge, "export", config])
    game = exported["game"]
    seq = SequenceForm(game, np, sp)
    saved = json.loads(Path(profiles).read_text(encoding="utf-8"))
    mapping = {**game, "nodes": [node if "actor" in node else {"kind": "terminal"} for node in game["nodes"]]}
    check(mapping == saved["map"], "stock game does not match saved policy map")
    # Rust accepts a JSON file, so use stdin's file-descriptor equivalent via a Windows-safe temp path.
    from tempfile import TemporaryDirectory
    with TemporaryDirectory(prefix="p1-river-lp-") as scratch:
        inject = Path(scratch) / "profile.json"
        emit(inject, saved["lp_decode_f64"])
        scored, _ = run_json([bridge, "score", config, str(inject)])
        rows = scored.pop("policy")
        check(rows == saved["lp_stock_f32"], "replayed f32 probabilities differ")
        cert, error = crosscheck(seq, rows, scored["metrics"])
        print(json.dumps({"stock": scored["metrics"], "f64": cert, "abs_error_bb": error}, allow_nan=False))


if __name__ == "__main__":
    mode, *args = sys.argv[1:]
    if mode == "_lp" and len(args) == 3:
        print(json.dumps(lp_trial(args[0], args[1], Path(args[2])), allow_nan=False))
    elif mode == "bench" and len(args) == 6:
        bench(args[0], [Path(a) for a in args[4:]], Path(args[1]), Path(args[2]), int(args[3]))
    elif mode == "replay" and len(args) == 3:
        replay(*args)
    else:
        raise SystemExit("bench BRIDGE SCRATCH RETAIN REPEATS CONFIG1 CONFIG2 | replay BRIDGE CONFIG PROFILES")
