"""Heads-up preflop accuracy audit: product solves vs an exact LP equilibrium of the same game.

python -B audit_duel.py --binary target/release/solvers.exe --t2 T2_FILE
                        --scratch runs/large/study201/duel-oracle --out .../large/audit-duel.json

Two small trees, both 10 BB cash without rake and with no postflop decision:
  pushfold  examples/bench/hu_pushfold_10bb.toml (BTN fold/all-in, BB fold/call)
  limpjam   BTN fold/limp/all-in, BB check/all-in after a limp, flop-river check down
Each tree is solved by the product to 16 iterations and forked with `resume --out` to
64, 256, 1024 and 4096 (f32 strategies). Profiles and stored action EVs are exported and
scored by audit_duel_core, which also solves the class-level game exactly by LP.
"""
from argparse import ArgumentParser
import hashlib
import json
import math
from pathlib import Path
import subprocess
import time

import numpy as np
import psutil

import audit_duel_core as core

ITERATIONS = [16, 64, 256, 1024, 4096]
THRESHOLDS = [0.01, 0.001]
MIN_OWN = 1e-6  # own reach below this: an information set the class (almost) never enters
STACK = 10

LIMPJAM = """schema = "solvers.nlh/v1"

[table]
players = 2

[table.stacks]
BTN = 10.0
BB = 10.0

[economics]
kind = "cash"

[ranges]
BTN = "random"
BB = "random"

[tree]
script = '''
preflop { replace raise [a] }
flop, turn, river { checkdown }
'''
"""

TAIL = """
[solver.stop]
max_iterations = {iterations}
check_every = 16

[run]
threads = 1
memory = "1GiB"

[output]
probability_encoding = "f32"
"""


NOTES = {
    "比べたもの": "製品（target/release/solvers.exe）の2人10bb Preflopの解と、同じclass単位のgame（169 class、"
                "手札の重なりを数えた配り、cash・rakeなし、Flop以降は賭けなし）をscipyのHiGHSで解いた厳密な均衡（線形計画）。"
                "勝率は製品のT2 cache（t2-v1.bin）の整数を使う。T2は全28,561組で合計が独立に数えたcombo組数×48C5と一致し、"
                "抜き取った組は独立のhand評価器で全boardを数え直して整数が一致した（audit-duel-equity.json）。",
    "EV差": "混合する行動間のEV差。product側はexportしたf32の確率から独立に計算した値（mixing_independent）と、"
           "製品が保存したaction_ev（mixing_stored）の両方。混合はその手の確率が閾値（0.01または0.001）以上の行動が2つ以上ある所。"
           "自分の到達確率が1e-6未満の所（dormant）は別に数える。重み付き平均の重みは1配りあたりその(node, class)に来る確率。",
    "逸脱": "independent.gain_btn / gain_bbは、相手を固定して最善応答に替えたときの利得（bb/配り）を独立に計算した値。"
           "product.*は製品のrun.jsonの評価。",
    "再現": [
        "python -B experiments/p2-efficiency-2026-12/large/scripts/audit_duel_test.py",
        "python -B experiments/p2-efficiency-2026-12/large/scripts/audit_duel_equity.py "
        "%LOCALAPPDATA%/solvers/p2-trunk/t2-v1.bin experiments/p2-efficiency-2026-12/large/audit-duel-equity.json "
        "--random 120 --partial runs/large/study201/duel-oracle/equity-pairs.jsonl",
        "python -B experiments/p2-efficiency-2026-12/large/scripts/audit_duel.py --binary target/release/solvers.exe "
        "--t2 %LOCALAPPDATA%/solvers/p2-trunk/t2-v1.bin --bench examples/bench/hu_pushfold_10bb.toml "
        "--scratch runs/large/study201/duel-oracle/audit --out experiments/p2-efficiency-2026-12/large/audit-duel.json",
    ],
    "限界": [
        "Flop以降の判断がある2人の木（例えばh2.toml）は厳密解を作れないので対象外。ここでの一致は、Postflopの学習、"
        "評価boardの抜き取り、bunching（2人では効かない）を含まない。",
        "厳密解は同じclass単位のgameの解で、comboごとに戦略を分ける本来のNLHの解ではない。外部のNash表とは比べていない。",
        "勝率は全28,561組のうち抜き取った組だけを独立に数え直した。残りは合計とwin/lose対称性の検査のみ。",
        "製品のbinaryは版c057ea66と表示され、更新時刻が作業木の未commitの変更（12月19〜20日）より古いので、この変更は含まないと見られる（時刻からの推測）。",
        "1 seed・1 CPUの短い実行で、時間は他の実験と同じ機械での参考値。",
    ],
}


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run(cmd, log):
    """Run one product command on the inherited CPU-0 affinity; record peak working set."""
    started = time.time()
    with open(log, "w", encoding="utf8") as out:
        proc = subprocess.Popen([str(c) for c in cmd], stdout=out, stderr=subprocess.STDOUT)
        ps = psutil.Process(proc.pid)
        peak, affinity = 0, None
        while proc.poll() is None:
            try:
                peak = max(peak, ps.memory_info().peak_wset)
                affinity = affinity or ps.cpu_affinity()
            except psutil.Error:
                pass
            time.sleep(0.05)
    if proc.returncode:
        raise RuntimeError(f"{cmd} failed, see {log}")
    return {"seconds": round(time.time() - started, 2), "peak_working_set_mib": round(peak / 2 ** 20, 1),
            "cpu_affinity": affinity}


def export(binary, run_dir):
    path = run_dir / "decision.json"
    subprocess.run([str(binary), "export", str(run_dir / "solution.mwsol"), "decision", "--node", "all",
                    "--output", str(path)], check=True, capture_output=True)
    return json.loads(path.read_text(encoding="utf8"))


def product_profile(game, decision):
    """Profile and stored action EVs from `export decision`."""
    profile = {h: np.full((core.NUM_CLASSES, len(edges)), np.nan) for h, (_, edges) in game.nodes.items()}
    stored = {h: np.full_like(p, np.nan) for h, p in profile.items()}
    for row in decision["strategy"]:
        profile[row["history"]][core.INDEX[row["class"]]] = row["probabilities"]
    for node in decision["tree"]:
        actor = game.SEATS[game.nodes[node["history"]][0]]
        assert node["actor"] == actor and len(node["actions"]) == len(game.nodes[node["history"]][1]), node
    for row in decision["ev"]:
        if row["seat"] == game.SEATS[game.nodes[row["history"]][0]] and row["action_ev"]:
            stored[row["history"]][core.INDEX[row["class"]]] = row["action_ev"]
    sums = max(float(np.abs(p.sum(1) - 1).max()) for p in profile.values())
    return {h: p / p.sum(1, keepdims=True) for h, p in profile.items()}, stored, sums


def node_weights(game, profile, h):
    """Per-deal probability that the actor holds each class at history h."""
    seat = game.nodes[h][0]
    own = game.reach(profile, seat)[h]
    opp = game.reach(profile, 1 - seat)[h]
    return own * ((game.pairs if seat == 0 else game.pairs.T) @ opp) / core.DEALS


def mixed_set(game, profile, threshold):
    return {(h, c) for h, (seat, _) in game.nodes.items() for c in range(core.NUM_CLASSES)
            if game.reach(profile, seat)[h][c] >= MIN_OWN and (profile[h][c] >= threshold).sum() >= 2}


def mixing(game, profile, evs, threshold):
    """EV spread between actions that a class plays with probability >= threshold.

    Active rows: own reach >= MIN_OWN. Dormant rows (own reach below) are reported apart;
    their average strategy barely moves and does not change any value.
    """
    gaps, weights, dormant, regret = [], [], [], [0.0, 0.0]
    for h, (seat, _) in game.nodes.items():
        p, ev, w = profile[h], evs[h], node_weights(game, profile, h)
        own = game.reach(profile, seat)[h]
        for c in range(core.NUM_CLASSES):
            if w[c] <= 0 or np.isnan(ev[c]).any():
                continue
            regret[seat] += w[c] * (ev[c].max() - p[c] @ ev[c])
            used = p[c] >= threshold
            if used.sum() >= 2:
                gap = ev[c][used].max() - ev[c][used].min()
                if own[c] >= MIN_OWN:
                    gaps.append(gap)
                    weights.append(w[c])
                else:
                    dormant.append(gap)
    gaps, weights = np.array(gaps), np.array(weights)
    out = {"mixed": int(len(gaps)), "dormant_mixed": len(dormant),
           "dormant_gap_max": float(max(dormant)) if dormant else None, "local_regret": regret}
    if len(gaps):
        out.update({"gap_max": float(gaps.max()), "gap_mean": float(gaps.mean()),
                    "gap_median": float(np.median(gaps)), "gap_p90": float(np.quantile(gaps, 0.9)),
                    "gap_reach_weighted_mean": float(gaps @ weights / weights.sum()),
                    "mixed_reach": float(weights.sum())})
    return out


def mixed_rows(game, profile, evs, threshold, limit):
    rows = []
    for h, (seat, edges) in game.nodes.items():
        w = node_weights(game, profile, h)
        for c in range(core.NUM_CLASSES):
            used = profile[h][c] >= threshold
            if w[c] > 0 and used.sum() >= 2:
                ev = evs[h][c]
                rows.append({"history": h, "seat": game.SEATS[seat], "class": core.LABELS[c],
                             "actions": [e[0] for e in edges], "probabilities": profile[h][c].round(6).tolist(),
                             "ev": ev.round(9).tolist(), "gap": float(ev[used].max() - ev[used].min()),
                             "reach": float(w[c])})
    rows.sort(key=lambda r: -r["reach"])
    return rows[:limit]


def distance(game, profile, reference):
    """Reach-weighted total-variation distance to the reference profile (reference reach)."""
    out = {}
    for h in game.nodes:
        w = node_weights(game, reference, h)
        tv = 0.5 * np.abs(profile[h] - reference[h]).sum(1)
        out[h] = float(tv @ w / w.sum()) if w.sum() > 0 else None
    return out


def score(game, profile, stored, star, value_star):
    ind = game.evaluation(profile)
    evs = {}
    for seat in (0, 1):
        evs.update(game.action_ev(profile, seat))
    diff = [np.nanmax(np.abs(evs[h] - stored[h])) for h in game.nodes if not np.isnan(stored[h]).all()]
    return {
        "independent": {"btn_value": ind["seats"][0]["value"], "gain_btn": ind["seats"][0]["gain"],
                        "gain_bb": ind["seats"][1]["gain"], "nash_conv": ind["nash_conv"]},
        "btn_value_minus_exact": ind["seats"][0]["value"] - value_star,
        "stored_action_ev_max_abs_diff": float(max(diff)) if diff else None,
        "mixing_independent": {str(t): mixing(game, profile, evs, t) for t in THRESHOLDS},
        "mixing_stored": {str(t): mixing(game, profile, stored, t) for t in THRESHOLDS},
        "distance_to_lp": distance(game, profile, star),
    }, evs


def product_evaluation(run_dir):
    r = json.loads((run_dir / "run.json").read_text(encoding="utf8"))
    e = r["evaluation"]
    seats = {s["position"]: s for s in e["seats"]}
    return {"iterations": r["iterations"], "status": r["status"], "btn_value": seats["BTN"]["value"],
            "gain_btn": seats["BTN"]["gain"], "gain_bb": seats["BB"]["gain"], "nash_conv": e["nash_conv"]}


def progress(run_dir):
    out = []
    for line in (run_dir / "progress.jsonl").read_text(encoding="utf8").splitlines():
        row = json.loads(line)
        it = row.get("iteration")
        if it and it & (it - 1) == 0:
            out.append([it, row.get("nash_conv")])
    return out


def slope(xs, ys):
    xs, ys = np.log(xs), np.log(ys)
    return float(np.polyfit(xs, ys, 1)[0])


def main():
    p = ArgumentParser()
    p.add_argument("--binary", type=Path, required=True)
    p.add_argument("--t2", type=Path, required=True)
    p.add_argument("--bench", type=Path, default=Path("examples/bench/hu_pushfold_10bb.toml"))
    p.add_argument("--scratch", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    me = psutil.Process()
    me.cpu_affinity([0])  # children inherit
    started = time.time()
    binary = a.binary.resolve()
    a.scratch.mkdir(parents=True, exist_ok=True)
    version = subprocess.run([str(binary), "--version"], capture_output=True, text=True, check=True).stdout.strip()

    t2 = core.load_t2(a.t2)
    pairs = core.pair_counts()
    if not (t2.sum(2) == pairs * core.BOARDS_48).all():
        raise ValueError("T2 totals disagree with independent combo counts")
    equity = core.equity_from_counts(t2)
    bench = a.bench.read_text(encoding="utf8")
    configs = {"pushfold": bench.split("[run]")[0].rstrip() + "\n", "limpjam": LIMPJAM}

    result = {"binary": {"path": str(a.binary), "sha256": sha256(binary), "version": version},
              "t2_sha256": sha256(a.t2), "bench_config": {"path": str(a.bench), "sha256": sha256(a.bench)},
              "iterations": ITERATIONS, "thresholds": THRESHOLDS, "trees": {}}
    for kind, head in configs.items():
        game = core.build_game(kind, STACK, equity, pairs)
        t = time.time()
        value, star = game.equilibrium()
        star_eval = game.evaluation(star)
        star_evs = {}
        for seat in (0, 1):
            star_evs.update(game.action_ev(star, seat))
        tree = {"lp": {"btn_value": value["btn_value"], "bb_value": value["bb_value"],
                       "seconds": round(time.time() - t, 2),
                       "independent_nash_conv": star_eval["nash_conv"],
                       "gains": [s["gain"] for s in star_eval["seats"]],
                       "mixing": {str(x): mixing(game, star, star_evs, x) for x in THRESHOLDS},
                       "mixed_rows": mixed_rows(game, star, star_evs, 1e-6, 20),
                       "strategy": {h: {core.LABELS[c]: star[h][c].round(6).tolist() for c in range(core.NUM_CLASSES)
                                        if node_weights(game, star, h)[c] > 0} for h in game.nodes}},
                "snapshots": [], "checks": {}}
        root = a.scratch / kind
        root.mkdir(exist_ok=True)
        previous = None
        for n in ITERATIONS:
            run_dir = root / f"i{n}"
            if not (run_dir / "solution.mwsol").exists():
                if previous is None:
                    cfg = root / "config.toml"
                    cfg.write_text(head + TAIL.format(iterations=n), encoding="utf8")
                    cost = run([binary, "solve", cfg, "--out", run_dir], root / f"i{n}.log")
                else:
                    cost = run([binary, "resume", previous, "--max-iterations", n, "--out", run_dir], root / f"i{n}.log")
                (run_dir / "cost.json").write_text(json.dumps(cost), encoding="utf8")
            cost = json.loads((run_dir / "cost.json").read_text(encoding="utf8"))
            profile, stored, sums = product_profile(game, export(binary, run_dir))
            metrics, evs = score(game, profile, stored, star, value["btn_value"])
            prod = product_evaluation(run_dir)
            metrics.update({"iterations": n, "product": prod, "cost": cost, "probability_sum_error": sums,
                            "nash_conv_diff": metrics["independent"]["nash_conv"] - prod["nash_conv"],
                            "btn_value_diff": metrics["independent"]["btn_value"] - prod["btn_value"]})
            if n == ITERATIONS[-1]:
                metrics["mixed_rows"] = mixed_rows(game, profile, evs, THRESHOLDS[0], 20)
                mine, lp = mixed_set(game, profile, THRESHOLDS[0]), mixed_set(game, star, 1e-6)
                metrics["mixed_vs_lp"] = {"product": len(mine), "lp": len(lp), "both": len(mine & lp),
                                          "product_only": sorted(f"{h}:{core.LABELS[c]}" for h, c in mine - lp),
                                          "lp_only": sorted(f"{h}:{core.LABELS[c]}" for h, c in lp - mine)}
                metrics["progress"] = progress(run_dir)
            tree["snapshots"].append(metrics)
            previous = run_dir
            print(kind, n, prod["nash_conv"], metrics["mixing_independent"]["0.01"].get("gap_max"), flush=True)
        snaps = tree["snapshots"]
        tree["slopes"] = {
            "nash_conv": slope(ITERATIONS, [s["product"]["nash_conv"] for s in snaps]),
            "gap_reach_weighted_mean_0.01": slope(
                ITERATIONS, [s["mixing_independent"]["0.01"]["gap_reach_weighted_mean"] for s in snaps]),
        }
        # one straight solve to 256 must match the forked trajectory
        direct = root / "direct256"
        if not (direct / "solution.mwsol").exists():
            cfg = root / "config256.toml"
            cfg.write_text(head + TAIL.format(iterations=256), encoding="utf8")
            run([binary, "solve", cfg, "--out", direct], root / "direct256.log")
        forked, _, _ = product_profile(game, export(binary, root / "i256"))
        straight, _, _ = product_profile(game, export(binary, direct))
        tree["checks"]["direct256_vs_forked_max_abs_probability_diff"] = max(
            float(np.abs(forked[h] - straight[h]).max()) for h in game.nodes)
        tree["checks"]["direct256_vs_forked_nash_conv"] = [product_evaluation(direct)["nash_conv"],
                                                           product_evaluation(root / "i256")["nash_conv"]]
        result["trees"][kind] = tree

    # The bench file itself, product defaults (u16 strategies, 6000 iterations), one CPU.
    game = core.build_game("pushfold", STACK, equity, pairs)
    value, star = game.equilibrium()
    bench_dir = a.scratch / "pushfold-bench"
    if not (bench_dir / "solution.mwsol").exists():
        cost = run([binary, "solve", a.bench, "--out", bench_dir, "--threads", 1, "--memory", "1GiB"],
                   a.scratch / "pushfold-bench.log")
        (bench_dir / "cost.json").write_text(json.dumps(cost), encoding="utf8")
    profile, stored, sums = product_profile(game, export(binary, bench_dir))
    metrics, evs = score(game, profile, stored, star, value["btn_value"])
    prod = product_evaluation(bench_dir)
    metrics.update({"product": prod, "cost": json.loads((bench_dir / "cost.json").read_text(encoding="utf8")),
                    "probability_sum_error": sums,
                    "nash_conv_diff": metrics["independent"]["nash_conv"] - prod["nash_conv"],
                            "btn_value_diff": metrics["independent"]["btn_value"] - prod["btn_value"],
                    "mixed_rows": mixed_rows(game, profile, evs, THRESHOLDS[0], 20)})
    mine, lp = mixed_set(game, profile, THRESHOLDS[0]), mixed_set(game, star, 1e-6)
    metrics["mixed_vs_lp"] = {"product": len(mine), "lp": len(lp), "both": len(mine & lp)}
    result["trees"]["pushfold"]["bench_default_u16"] = metrics
    result["notes_ja"] = NOTES
    result["seconds"] = round(time.time() - started, 1)
    result["driver_peak_working_set_mib"] = round(me.memory_info().peak_wset / 2 ** 20, 1)
    result["driver_cpu_affinity"] = me.cpu_affinity()
    a.out.write_text(json.dumps(result, indent=1, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
