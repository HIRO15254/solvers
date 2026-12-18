"""Localized river experiment; stock game/export/replay and f64 BR come from round one."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter
from warnings import catch_warnings, filterwarnings

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.with_name("river-sequence-lp-20261122")
sys.path.insert(0, str(PRIOR))
import solve as prior

MODES = ("two", "one", "quotient")
CASES = (PRIOR / "flush.toml", PRIOR / "paired.toml", HERE / "medium.toml", HERE / "asymmetric.toml")
FEAS = 2e-9
CERT = 2e-8
LP_SECONDS = 30.0


def encoding(value):
    return json.dumps(value, separators=(",", ":"), allow_nan=False).encode()


def content_sha(value):
    return hashlib.sha256(encoding(value)).hexdigest()


def maxabs(np, a):
    return float(np.max(np.abs(a)))


def plans_feasible(seq, plans):
    out = []
    for value, f, rhs in zip(plans, seq.flow, seq.rhs, strict=True):
        row = {"empty": float(value[0]), "min": float(value.min()),
               "max_flow_residual": maxabs(seq.np, f @ value - rhs)}
        prior.check(max(-row["min"], row["max_flow_residual"]) <= FEAS, "invalid realization sign or flow")
        out.append(row)
    return out


def original_signatures(game, np):
    """Full support mask and signed integer terminal utilities from the verified stock bridge."""
    hands = [[(c[:2], c[2:]) for c in seat] for seat in game["combos"]]
    m, n = map(len, hands)
    raw = [node["p0_raw_chips"] for node in game["nodes"] if "p0_raw_chips" in node]
    prior.check(len(game["nodes"]) <= 128 and len(raw) * m * n <= prior.MAX_CELLS, "original cell cap exceeded")
    masks = [[sum(1 << (4 * "23456789TJQKA".index(r) + "cdhs".index(s)) for r, s in h)
              for h in seat] for seat in hands]
    a, b = (np.asarray(seat, dtype=np.uint64) for seat in masks)
    compat = a[:, None] & b == 0
    signed = np.asarray(raw, dtype=np.int64).reshape(-1, m, n)
    prior.check(not np.any(signed[:, ~compat]), "blocked payoffs must be zero")
    # The bridge checked both utility seats at each terminal. For a compatible cell
    # u1 = verified_constant - u0; for a blocked cell u1 = 0. Thus the key is exact.
    return compat, signed


def classify(compat, signed):
    maps, classes = [], []
    for masks, rows in ((compat, signed.transpose(1, 0, 2)), (compat.T, signed.transpose(2, 0, 1))):
        lookup, groups, ids = {}, [], []
        for h, (m, r) in enumerate(zip(masks, rows, strict=True)):
            key = (m.tobytes(), r.tobytes())
            g = lookup.setdefault(key, len(groups))
            if g == len(groups):
                groups.append([])
            groups[g].append(h)
            ids.append(g)
        maps.append(ids)
        classes.append(groups)
    return maps, classes


def quotient(game, np):
    compat, signed = original_signatures(game, np)
    maps, classes = classify(compat, signed)
    reps = [[g[0] for g in seat] for seat in classes]
    witness = [[{"hands": [names[i] for i in g], "weight": sum(weights[i] for i in g)}
                for g in groups if len(g) > 1]
               for names, weights, groups in zip(game["combos"], game["root_ranges"], classes, strict=True)]
    if not any(witness):
        return game, maps, witness
    smaller = dict(game)
    smaller["combos"] = [[names[i] for i in rep] for names, rep in zip(game["combos"], reps, strict=True)]
    smaller["root_ranges"] = [np.bincount(id_by_hand, weights=weights).tolist() for id_by_hand, weights in
                             zip(maps, game["root_ranges"], strict=True)]
    idx = iter(signed[:, reps[0]][:, :, reps[1]])
    smaller["nodes"] = [node if "actor" in node else {"p0_raw_chips": next(idx).ravel().tolist()}
                        for node in game["nodes"]]
    return smaller, maps, witness


def first_program(seq, sp):
    # Same CSR system as prior.SequenceForm.programs()[0], without forming the other LP.
    e, f = seq.flow
    m, _ = seq.nseq
    objective = seq.np.zeros(m + f.shape[0])
    objective[m:] = -seq.rhs[1]
    return (objective, sp.bmat([[-seq.a.T, f.T]], format="csr"),
            sp.hstack((e, sp.csr_matrix((e.shape[0], f.shape[0]))), format="csr"), seq.rhs[0], m)


def solve_program(program, numeric):
    np, _, _, linprog, warning = numeric
    objective, lhs, eq, rhs, n = program
    began = perf_counter()
    with catch_warnings():
        filterwarnings("ignore", message=r"Unrecognized options detected: .*threads.*", category=warning)
        sol = linprog(objective, lhs, np.zeros(lhs.shape[0]), eq, rhs, method="highs-ds",
                      bounds=[(0, None)] * n + [(None, None)] * (len(objective) - n),
                      options={"threads": 1, "time_limit": LP_SECONDS,
                               "primal_feasibility_tolerance": 1e-10, "dual_feasibility_tolerance": 1e-10})
    seconds = perf_counter() - began
    prior.check(sol.success, f"HiGHS status {sol.status}: {sol.message}")
    row = {"status": sol.status, "iterations": sol.nit, "objective_min_raw_bb": sol.fun,
           "max_eq_residual": maxabs(np, eq @ sol.x - rhs), "min_rhs_minus_lhs_bb": float((-lhs @ sol.x).min()),
           "min_realization": float(sol.x[:n].min())}
    prior.check(max(row["max_eq_residual"], -row["min_rhs_minus_lhs_bb"], -row["min_realization"]) <= FEAS,
                "infeasible primal LP")
    counts = {"vars": objective.size, "ineq_shape": list(lhs.shape), "ineq_nnz": lhs.nnz,
              "eq_shape": list(eq.shape), "eq_nnz": eq.nnz, "csr_bytes": prior.csr_bytes(lhs) + prior.csr_bytes(eq)}
    return sol, row, counts, seconds


def from_dual(seq, sol, *, wrong_sign=False):
    # Minimization <= RHS sensitivities are nonpositive. y = -lambda, u = -mu.
    y = sol.ineqlin.marginals if wrong_sign else -sol.ineqlin.marginals
    x = sol.x[:seq.nseq[0]]
    plans = x, y
    flow = plans_feasible(seq, plans)
    u, v = -sol.eqlin.marginals, sol.x[seq.nseq[0]:]
    e, f = seq.flow
    atx, ay = seq.a.T @ x, seq.a @ y
    primal_slack, dual_slack = atx - f.T @ v, e.T @ u - ay
    np = seq.np
    stats = {"min_lambda_rhs": float(sol.ineqlin.marginals.min()),
             "max_lambda_rhs": float(sol.ineqlin.marginals.max()),
             "dual_raw_bb": float(seq.rhs[0] @ u),
             "primal_raw_bb": float(seq.rhs[1] @ v),
             "bilinear_raw_bb": float(x @ ay),
             "min_dual_slack_bb": float(dual_slack.min()),
             "min_primal_slack_bb": float(primal_slack.min()),
             "max_x_dual_slack_bb": maxabs(np, x * dual_slack),
             "max_y_primal_slack_bb": maxabs(np, y * primal_slack),
             "max_reduced_cost_error_bb": maxabs(np, sol.lower.marginals[:len(x)] - dual_slack)}
    stats["primal_minus_dual_bb"] = stats["primal_raw_bb"] - stats["dual_raw_bb"]
    stats["primal_minus_bilinear_bb"] = stats["primal_raw_bb"] - stats["bilinear_raw_bb"]
    prior.check(max(-stats["min_dual_slack_bb"], -stats["min_primal_slack_bb"], stats["max_lambda_rhs"],
                    stats["max_reduced_cost_error_bb"]) <= FEAS, "dual sign or stationarity mismatch")
    prior.check(max(abs(stats["primal_minus_dual_bb"]), abs(stats["primal_minus_bilinear_bb"]),
                    stats["max_x_dual_slack_bb"], stats["max_y_primal_slack_bb"]) <= CERT, "duality gap or KKT mismatch")
    return plans, flow, stats


def lift(rows, game, sizes, maps, np):
    result = []
    for row in rows:
        node, values = row["node"], row["probabilities"]
        actor = game["nodes"][node]["actor"]
        probs = np.asarray(values).reshape(-1, sizes[actor])
        result.append({"node": node, "probabilities": probs[:, maps[actor]].ravel().tolist()})
    return result


def metrics_f64(value, pot):
    ev, lower, upper = (value[k] for k in ("ev_p0_bb", "p0_lower_bb", "p0_upper_bb"))
    return {**value, "ev_bb": [ev, pot - ev], "gain_bb": [upper - ev, ev - lower],
            "br_by_seat_bb": [upper, pot - lower]}


def report_game(game, np):
    compat, signed = original_signatures(game, np)
    live = signed[:, compat]
    nodes = game["nodes"]
    tree = [[n["actor"], n["children"], n["actions"]] if "actor" in n else None for n in nodes]
    return {"public_nodes": len(nodes), "action_nodes": len(nodes) - len(signed), "terminals": len(signed),
            "action_tree_sha256": content_sha(tree), "board": game["board"], "pot_bb": game["pot_bb"],
            "original_hands": list(map(len, game["combos"])), "stock_arenas_bytes": game["stock_arenas_bytes"],
            "pair_counts_block_win_tie_loss": game["pair_counts_block_win_tie_loss"],
            "verified_constant_sum_chips": game["raw_payoff_sum_chips"], "chip_scale": game["chip_scale"],
            "p0_raw_compatible_cells_neg_zero_pos": [int((live < 0).sum()), int((live == 0).sum()), int((live > 0).sum())],
            "raw_terminal_cells": signed.size, "game_canonical_sha256": content_sha(game)}


def export(bridge, config):
    value, timing = prior.run_json([bridge, "export", config])
    phases = {**value["seconds"], "wall": timing["wall"], "stock_basis": value["terminal_basis_seconds"]}
    return value["game"], phases


def trial(mode, bridge, config, scratch, numeric, game):
    began = perf_counter()
    np, _, sp, _, _ = numeric
    candidate, maps, twins = game, None, [[], []]
    if mode == "quotient":
        candidate, maps, twins = quotient(game, np)
    made_quotient = perf_counter()
    seq = prior.SequenceForm(candidate, np, sp)
    programs = seq.programs(sp) if mode == "two" else [first_program(seq, sp)]
    formulated = perf_counter()
    solutions, steps, counts, solves = zip(*(solve_program(p, numeric) for p in programs), strict=True)
    verified_dual = None
    if mode == "two":
        plans = tuple(s.x[:n] for s, n in zip(solutions, seq.nseq, strict=True))
        flow = plans_feasible(seq, plans)
        other_objective = float(solutions[1].fun)
    else:
        plans, flow, verified_dual = from_dual(seq, solutions[0])
        other_objective = verified_dual["dual_raw_bb"]
    decoded, own_zero = seq.decode(plans)
    if candidate is not game:
        original = prior.SequenceForm(game, np, sp)
        decoded = lift(decoded, game, seq.hands, maps, np)
    else:
        original, maps = seq, None
    cert, rebuilt = original.certify(decoded)
    # Compare original realization against the LP plans lifted before behavioral decoding.
    drift = []
    for p in range(2):
        plan = plans[p]
        expect, actual = [plan[:1]], [rebuilt[p][:1]]
        for (_, _, compact), (_, _, full) in zip(seq.groups[p], original.groups[p], strict=True):
            expect.append(plan[compact if maps is None else compact[:, maps[p]]].ravel())
            actual.append(rebuilt[p][full].ravel())
        drift.append(maxabs(np, np.concatenate(expect) - np.concatenate(actual)))
    raw_score = float(plans[0] @ (seq.a @ plans[1]))
    display_score = raw_score + game["ev_offset_bb"][0]
    raw_primary = -float(solutions[0].fun)
    obj_delta = {"primary_minus_other_bb": raw_primary - other_objective,
                 "primary_minus_bilinear_bb": raw_primary - raw_score,
                 "bilinear_minus_lifted_ev_bb": display_score - cert["ev_p0_bb"]}
    prior.check(max(*map(abs, obj_delta.values()), *drift, cert["p0_upper_bb"] - cert["p0_lower_bb"]) <= CERT,
                "LP objectives, lift, or full-game f64 BR mismatch")
    certified = perf_counter()
    path = scratch / "inject.json"
    prior.emit(path, decoded)
    stock, stock_timing = prior.run_json([bridge, "score", config, str(path)])
    prior.check(stock["cfr_iterations"] == 0, "not a fresh iteration-zero stock replay")
    stock_policy = stock.pop("policy")
    replay, error = prior.crosscheck(original, stock_policy, stock["metrics"])
    prior.check(max(abs(replay[k] - cert[k]) for k in ("ev_p0_bb", "p0_lower_bb", "p0_upper_bb")) <= 1e-6,
                "stock-roundtripped profile differs excessively from original profile")
    done = perf_counter()
    stats = {"solver_hands": seq.hands, "solver_raw_cells": seq.raw_cells, "twin_classes": twins,
             "a_shape": list(seq.a.shape), "a_nnz": seq.a.nnz, "a_pre_coalesce_nnz": seq.entries,
             "a_csr_bytes": prior.csr_bytes(seq.a),
             "flows": [{"shape": list(f.shape), "nnz": f.nnz, "csr_bytes": prior.csr_bytes(f)} for f in seq.flow],
             "raw_compatible_mass_rel_error": [original.mass_error, seq.mass_error], "programs": counts,
             "raw_opt": steps, "flow": flow, "dual": verified_dual, "objectives": obj_delta,
             "lp_lift_max_plan_error": drift, "zero_own_reach_original_columns": [
                 sum(int((rebuilt[p][parent] == 0).sum()) for _, parent, _ in original.groups[p]) for p in range(2)],
             "zero_own_reach_solved_columns": own_zero, "decode_f64": metrics_f64(cert, game["pot_bb"]),
             "stock_f32": stock["metrics"], "stock_iterations": stock["cfr_iterations"],
             "stock_readback_f64": metrics_f64(replay, game["pot_bb"]), "stock_vs_f64_abs_error_bb": error,
             "injection_sha256": prior.digest(path), "stock_readback_policy_canonical_sha256": content_sha(stock_policy)}
    timing = {"trial_wall": done - began, "quotient": made_quotient - began if maps is not None or mode == "quotient" else 0.0,
              "matrix_setup": formulated - made_quotient, "lp": list(solves), "lp_total": sum(solves),
              "validate_decode_lift_original_br": certified - formulated - sum(solves),
              "replay_and_f64_check": done - certified, "replay_child_wall": stock_timing["wall"],
              "replay_child": {**stock["seconds"], "arena": stock["arena_seconds"],
                               "inject": stock["parse_and_inject_seconds"], "stock_br": stock["br_seconds"]}}
    return stats, timing


def rejected(operation, expected):
    try:
        operation()
    except ValueError as err:
        prior.check(expected in str(err), f"wrong rejection: {err}")
        return str(err)
    raise ValueError(f"missing rejection: {expected}")


def bad_cases(bridge, config, scratch, numeric, game):
    np, _, sp, _, _ = numeric
    seq = prior.SequenceForm(game, np, sp)
    fast = first_program(seq, sp)
    old = seq.programs(sp)[0]
    for i, (a, b) in enumerate(zip(fast, old, strict=True)):
        same = (a != b).nnz == 0 if i in (1, 2) else np.array_equal(a, b)
        prior.check(same, "single-program formulation differs from two-program primal")
    sol, _, _, _ = solve_program(fast, numeric)
    wrong = rejected(lambda: from_dual(seq, sol, wrong_sign=True), "invalid realization sign or flow")
    compat, signed = original_signatures(game, np)
    support = game["combos"]
    _, classes = classify(compat, signed)
    # Require the preregistered true twin family and same-rank false twin.
    named = [[frozenset((c[:2], c[2:])) for c in seat] for seat in support]
    qh = named[0].index(frozenset(("Ks", "Qh")))
    group = next(g for g in classes[0] if qh in g)
    found = {named[0][i] for i in group}
    prior.check(all(frozenset(("Ks", "Q" + suit)) in found for suit in "cdhs"), "missing preregistered KsQ* class")
    j0, j1 = (named[1].index(frozenset(("Kd", card))) for card in ("Jc", "Jh"))
    prior.check(not any(j0 in g and j1 in g for g in classes[1]), "same-rank different blockers merged")
    # Original support is also used for each adversarial attempted false merge.
    def witness(payoff_only):
        for p, (masks, vals) in enumerate(((compat, signed.transpose(1, 0, 2)), (compat.T, signed.transpose(2, 0, 1)))):
            for i in range(len(masks)):
                for j in range(i):
                    same_collision = np.array_equal(masks[i], masks[j])
                    same_payoff = np.array_equal(vals[i], vals[j])
                    if (same_payoff, same_collision) == (payoff_only, not payoff_only):
                        prior.check(not any(i in g and j in g for g in classes[p]), "inexact hand merge passed")
                        return {"seat": p, "hands": [support[p][i], support[p][j]],
                                "same_unweighted_utility": same_payoff, "same_collision_mask": same_collision}
        return None
    collision_only = witness(False)
    prior.check(collision_only is not None, "no real collision-only false twin")
    # Some actual games include a nonzero fold on every compatible pair, making matching
    # payoff signatures imply matching masks. Unit-control an all-zero-utility board tensor
    # while retaining exactly the original asymmetric collision masks to isolate that guard.
    payoff_only = witness(True)
    if payoff_only is None:
        _, zero_classes = classify(compat, np.zeros_like(signed))
        prior.check(not any(j0 in g and j1 in g for g in zero_classes[1]), "payoff-only synthetic false twin merged")
        payoff_only = {"seat": 1, "hands": [support[1][j0], support[1][j1]],
                       "source": "synthetic zero utilities on real original collision mask",
                       "same_unweighted_utility": True, "same_collision_mask": False}
    oversize = rejected(lambda: original_signatures({**game, "combos": [support[0] * 40, support[1] * 40]}, np),
                        "original cell cap exceeded")
    for label, replacement, expected in (("rake", None, "only unlocked zero-rake chip-EV river"),
                                          ("large", "BB = \"22+,A2s+,K2s+,Q2s+,J2s+,T2s+,92s+,82s+,72s+,62s+,52s+,42s+,32s,A2o+,K2o+,Q2o+,J2o+\"",
                                           "raw terminal cell limit exceeded")):
        bad = scratch / f"{label}.toml"
        config_text = config.read_text(encoding="utf-8")
        if replacement is None:
            config_text = config_text.replace("[spot]", "[economics.rake]\nrate = 0.05\n\n[spot]", 1)
        else:
            lines = config_text.splitlines()
            lines = [replacement if line.startswith("BB = ") else ("BTN" + replacement[2:] if line.startswith("BTN = ") else line)
                     for line in lines]
            config_text = "\n".join(lines) + "\n"
        bad.write_text(config_text, encoding="utf-8", newline="\n")
        proc = subprocess.run([bridge, "export", str(bad)], capture_output=True, text=True, timeout=120)
        prior.check(proc.returncode != 0 and expected in proc.stderr, f"stock {label} rejection missing: {proc.stderr}")
        if label == "rake":
            rake = proc.stderr.strip()
        else:
            size = proc.stderr.strip()
    uniform = [{"node": node, "probabilities": np.full(ids.size, 1 / len(ids)).tolist()}
               for groups in seq.groups for node, _, ids in groups]
    uniform.sort(key=lambda row: row["node"])
    path = scratch / "uniform.json"
    prior.emit(path, uniform)
    stock, _ = prior.run_json([bridge, "score", config, str(path)])
    prior.check(stock["cfr_iterations"] == 0, "control unexpectedly ran CFR")
    cert, _ = prior.crosscheck(seq, stock["policy"], stock["metrics"])
    exploitable = rejected(lambda: prior.check(cert["p0_upper_bb"] - cert["p0_lower_bb"] <= CERT, "full-game f64 BR gap too large"),
                           "full-game f64 BR gap too large")
    return {"first_program_matches_old": True, "wrong_dual_sign_rejected": wrong,
            "collision_only_rejected": collision_only, "payoff_only_rejected": payoff_only,
            "original_oversize_rejected": oversize, "bridge_oversize_rejected": size, "rake_rejected": rake,
            "uniform_policy_rejected": exploitable, "uniform_f64": metrics_f64(cert, game["pot_bb"]),
            "uniform_stock_f32": stock["metrics"]}


def platform_peak():
    if os.name == "nt":
        return prior.windows_peak_working_set()
    import resource
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1024 if sys.platform == "linux" else 1)
