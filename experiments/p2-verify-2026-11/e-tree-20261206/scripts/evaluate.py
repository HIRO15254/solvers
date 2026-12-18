#!/usr/bin/env python3
"""Evaluate the e-tree comparison of one table with the recorded tools (local-only outputs).

usage: python evaluate.py K1|K6 [--e DIR] [--out DIR]

Reads the retraining diagnoses of run_local.sh (E/results/p2-K-{r50,cond,e100}) and the answers, and writes to
OUT (default E/eval/K):
  kpi.{md,json}       bench/eval_p1.py on the three retrained trees, base r50 (the 50% tree): KPI against the
                      multi-size answers with paired flop-jackknife differences; A against the 50% one-size answer.
  kpi-cond.{md,json}  the same tool on the condition and e trees, base cond: the e tree's KPI paired against the
                      condition tree.
  own-TREE.{md,json}  the same tool on one tree with its own one-size answer: A is its hand-grouping error.
  sizegap.{md,json}   bench/eval_sizegap.py: each tree's one-size answer scored against the multi-size answers with
                      the product solve's reach mass, base r50.
  sc.md               suited connectors (54s-JTs): the signed mean of (flop approximation - multi-size answer) in the
                      KPI's units and weights, per band and over the bands, with paired differences to r50 and cond.
  sc-parts.md         the same suited-connector gap split in two with each tree's own run: the hand-grouping part
                      (flop approximation - the tree's one-size answer) and the size part (one-size answer -
                      multi-size answer), on the flops and classes where both answers exist, so the parts add up.
The multi-size answers come from menus derived from GTO Wizard, so every output stays local.

Answer folders (copied into OUT/truth-*, tasks L<index>-raise for one size and L<index>-gt* for multi-size):
  50%        E:/solvers-runs/abs2/p1r-K/out, and for K1 the SRP direct solve's out-raise (it replaces the recorded L01)
  condition  E:/solvers-runs/abs2/p1o-K/aws/results/out, and for K1 out-same
  e tree     E/results/p1-K, and for K1 E/results/p1-K1-srp
  multi-size E:/solvers-runs/abs2/p1g-K/aws/results/out, and for K1 out-gtow
"""
import argparse
import contextlib
import io
import json
import runpy
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

from make_inputs import LINES

REPO = Path(__file__).resolve().parents[4]
BENCH = REPO / "experiments/p2-abstraction-2026-11/bench"
RUNS = Path("E:/solvers-runs/abs2")
SRP = Path("E:/solvers-data/p2-verify/n4/stage-c/results-merged")
TREES = ("r50", "cond", "e100")
SC = ("54s", "65s", "76s", "87s", "98s", "T9s", "JTs")


def answers(k, e):
    srp = k == "K1"
    return {
        "r50": [RUNS / f"p1r-{k}/out", *([SRP / "out-raise"] if srp else [])],
        "cond": [RUNS / f"p1o-{k}/aws/results/out", *([SRP / "out-same"] if srp else [])],
        "e100": [e / f"results/p1-{k}", *([e / "results/p1-K1-srp"] if srp else [])],
        "multi": [RUNS / f"p1g-{k}/aws/results/out", *([SRP / "out-gtow"] if srp else [])],
    }


def copy_answers(sources, dst):
    """One folder of answer tasks from several (JSON only). A task in a later source replaces the same task of an
    earlier one: the recorded K1 answer folders also hold L01, which the SRP direct solve (target 0.1%pot) replaces."""
    shutil.rmtree(dst, ignore_errors=True)
    for src in sources:
        for task in src.iterdir():
            if not task.is_dir() or not task.name.startswith("L"):
                continue
            shutil.rmtree(dst / task.name, ignore_errors=True)
            (dst / task.name).mkdir(parents=True)
            for f in task.glob("*.json"):
                shutil.copy2(f, dst / task.name / f.name)


def copy_diags(dst, sources):
    """dst/BAND/NAME/diag*.txt from (root, variant folder, NAME)."""
    shutil.rmtree(dst, ignore_errors=True)
    for root, variant, name in sources:
        for band in root.iterdir():
            if (band / variant).is_dir():
                (dst / band.name / name).mkdir(parents=True, exist_ok=True)
                for diag in (band / variant).glob("diag*.txt"):
                    shutil.copy2(diag, dst / band.name / name / diag.name)


def capture_eval_p1(argv):
    """Run eval_p1.py in this process and return every bench_metric.error_part call (e, m, w, present).
    The recorded bench modules keep state between runs, so every run imports them afresh."""
    for name, module in list(sys.modules.items()):
        path = getattr(module, "__file__", None)
        if path and Path(path).resolve().is_relative_to(REPO / "experiments") and name != __name__:
            del sys.modules[name]
    sys.path.insert(0, str(REPO / "experiments/p2-method-2026-10/gtow-fixed"))
    sys.path.insert(0, str(BENCH))
    import bench_metric as bm
    calls, original = [], bm.error_part

    def error_part(e, m, w, present):
        calls.append((e.copy(), m.copy(), w.copy(), present.copy()))
        return original(e, m, w, present)

    bm.error_part = error_part
    saved = sys.argv
    sys.argv = [str(BENCH / "eval_p1.py"), *argv]
    try:
        runpy.run_path(str(BENCH / "eval_p1.py"), run_name="__main__")
    finally:
        sys.argv, bm.error_part = saved, original
    return calls


def signed_mean(cells):
    """Weighted signed mean of the SC cells and its leave-one-out values over the (band, flop) units."""
    num, den = [], []
    for e, m, w, sc in cells:
        mm = np.where(np.isnan(e), 0.0, m)
        ee = np.where(mm > 0, np.nan_to_num(e), 0.0)
        total = mm.sum(-1, keepdims=True)
        weight = (w[..., None] * mm / np.where(total > 0, total, 1))[:, sc, :]
        num.append((weight * ee[:, sc, :]).sum((0, 1)))
        den.append(weight.sum((0, 1)))
    num, den = np.concatenate(num), np.concatenate(den)
    theta = num.sum() / den.sum()
    loo = (num.sum() - num) / (den.sum() - den)
    return theta, loo


def jack(loo):
    n = len(loo)
    return float(np.sqrt((n - 1) / n * ((loo - loo.mean()) ** 2).sum()))


def sc_table(calls, bands, classes):
    """The KPI calls of eval_level (per band: A then KPI for each tree in TREES order)."""
    sc = np.array([classes.index(c) for c in SC])
    if len(calls) != 2 * len(TREES) * len(bands):
        raise SystemExit(f"expected {2 * len(TREES) * len(bands)} error parts, got {len(calls)}")
    kpi = {(band, tree): calls[(b * len(TREES) + t) * 2 + 1][:3]
           for b, band in enumerate(bands) for t, tree in enumerate(TREES)}
    rows = ["|帯|木|SCの符号つきの差|r50との差（±SE）|condとの差（±SE）|", "|---|---|---:|---:|---:|"]
    for group in [*[[band] for band in bands], bands]:
        label = group[0] if len(group) == 1 else "全帯"
        stats = {tree: signed_mean([(*kpi[(band, tree)], sc) for band in group]) for tree in TREES}
        for tree in TREES:
            theta, loo = stats[tree]
            cells = [f"{theta:+.2f}（±{jack(loo):.2f}）"]
            for base in ("r50", "cond"):
                if tree == base:
                    cells.append("基準")
                else:
                    d = theta - stats[base][0]
                    cells.append(f"{d:+.2f}（±{jack(loo - stats[base][1]):.2f}）")
            rows.append(f"|{label}|{tree}|" + "|".join(cells) + "|")
    return "\n".join(rows) + "\n"


PAIRS = (("e100", "r50"), ("e100", "cond"), ("r50", "cond"))
PARTS = (("total", "全体"), ("grouping", "手のまとめ方の分"), ("size", "bet sizeの分"))


def error_parts(calls, names, bands):
    """eval_p1 calls (per band: A against the one-size answer, then KPI against the multi-size answer, for each of
    names in order) as (band, name) -> parts: total = KPI error, grouping = A error and size = their difference on
    their common mask, and own = A error on its own mask (every flop and class with a one-size answer)."""
    if len(calls) != 2 * len(names) * len(bands):
        raise SystemExit(f"{names}: expected {2 * len(names) * len(bands)} error parts, got {len(calls)}")
    parts = {}
    for b, band in enumerate(bands):
        for n, name in enumerate(names):
            (ea, m, w, _), (ek, mk, wk, _) = calls[(b * len(names) + n) * 2], calls[(b * len(names) + n) * 2 + 1]
            if ea.shape != ek.shape or not np.allclose(m, mk) or not np.allclose(w, wk):
                raise SystemExit(f"{name} {band}: the A and KPI error parts do not share mass and weights")
            missing = np.isnan(ea) | np.isnan(ek)
            common_a, common_k = np.where(missing, np.nan, ea), np.where(missing, np.nan, ek)
            parts[(band, name)] = {"total": common_k, "grouping": common_a, "size": common_k - common_a, "own": ea,
                                   "m": m, "w": w}
    return parts


def parts_table(parts, names, bands, classes, pairs, columns=PARTS):
    """The suited-connector signed means of the columns per name and their paired differences, per band and over
    the bands."""
    sc = np.array([classes.index(c) for c in SC])
    head = "|".join(f"{label}（±SE）" for _, label in columns)
    rule = "|---|---|" + "---:|" * len(columns)
    rows, diffs = [f"|帯|木|{head}|", rule], [f"|帯|比べ|{head}|", rule]
    for group in [*[[band] for band in bands], bands]:
        label = group[0] if len(group) == 1 else "全帯"
        stats = {(name, part): signed_mean([(parts[(band, name)][part], parts[(band, name)]["m"],
                                             parts[(band, name)]["w"], sc) for band in group])
                 for name in names for part, _ in columns}
        for name in names:
            cells = [f"{stats[(name, p)][0]:+.2f}（±{jack(stats[(name, p)][1]):.2f}）" for p, _ in columns]
            rows.append(f"|{label}|{name}|" + "|".join(cells) + "|")
        for a, b in pairs:
            cells = [f"{stats[(a, p)][0] - stats[(b, p)][0]:+.2f}（±{jack(stats[(a, p)][1] - stats[(b, p)][1]):.2f}）"
                     for p, _ in columns]
            diffs.append(f"|{label}|{a} − {b}|" + "|".join(cells) + "|")
    return "\n".join(rows) + "\n\n" + "\n".join(diffs) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("k", choices=sorted(LINES))
    ap.add_argument("--e", type=Path, default=Path("E:/solvers-data/p2-verify/e-tree"))
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    out = a.out or a.e / "eval" / a.k
    out.mkdir(parents=True, exist_ok=True)
    truth = {}
    for name, sources in answers(a.k, a.e).items():
        truth[name] = out / f"truth-{name}"
        copy_answers(sources, truth[name])
    copy_diags(out / "retrain", [(a.e / f"results/p2-{a.k}-{t}/out", "own-s0", t) for t in TREES])
    prod = RUNS / f"p4-{a.k}/aws/results/{a.k}/diag"
    copy_diags(out / "prod", [(prod, "own-prod", f"m-{t}") for t in TREES])
    inp = a.e / f"p2-{a.k}-r50"
    common = ["--bands", str(inp / "bands.txt"), "--reach", str(inp / "reach.json"), "--tree", str(inp / "eval-tree.toml"),
              *[x for spec in LINES[a.k] for x in ("--lines", spec)], "--multi", str(truth["multi"])]
    calls = capture_eval_p1([*TREES, "--root", str(out / "retrain"), "--base", "r50", "--p1", str(truth["r50"]),
                             *common, "--json", str(out / "kpi.json"), "--markdown", str(out / "kpi.md")])
    listed = [row.split()[0] for row in (inp / "bands.txt").read_text(encoding="utf-8").splitlines() if row.strip()]
    bands = [band for band in listed if any(spec.startswith(band + ":") for spec in LINES[a.k])]
    classes = json.loads((inp / "reach.json").read_text(encoding="utf-8"))["classes"]
    (out / "sc.md").write_text(sc_table(calls, bands, classes), encoding="utf-8", newline="\n")
    own = {}
    for tree in TREES:
        with contextlib.redirect_stdout(io.StringIO()):
            own[tree] = capture_eval_p1([tree, "--root", str(out / "retrain"), "--base", tree, "--p1", str(truth[tree]),
                                         *common, "--json", str(out / f"own-{tree}.json"),
                                         "--markdown", str(out / f"own-{tree}.md")])
    parts = {}
    for tree in TREES:
        parts.update(error_parts(own[tree], [tree], bands))
    (out / "sc-parts.md").write_text(parts_table(parts, TREES, bands, classes, PAIRS), encoding="utf-8", newline="\n")
    # The KPI of the e tree paired against the condition tree (A is against the condition tree's one-size answer).
    subprocess.run([sys.executable, str(BENCH / "eval_p1.py"), "cond", "e100", "--root", str(out / "retrain"),
                    "--base", "cond", "--p1", str(truth["cond"]), *common, "--json", str(out / "kpi-cond.json"),
                    "--markdown", str(out / "kpi-cond.md")], check=True, cwd=REPO, stdout=subprocess.DEVNULL)
    subprocess.run([sys.executable, str(BENCH / "eval_sizegap.py"), *[f"m-{t}" for t in TREES], "--root", str(out / "prod"),
                    "--base", "m-r50", "--p1", str(truth["r50"]),
                    *[x for t in TREES for x in ("--menu-truth", f"m-{t}={truth[t]}")], *common,
                    "--json", str(out / "sizegap.json"), "--markdown", str(out / "sizegap.md")],
                   check=True, cwd=REPO, stdout=subprocess.DEVNULL)
    for name in ("kpi", "kpi-cond", "sizegap", "own-r50", "own-cond", "own-e100"):
        print(f"== {name}")
        print("\n".join((out / f"{name}.md").read_text(encoding="utf-8").splitlines()[:12]))
    print("== sc")
    print((out / "sc.md").read_text(encoding="utf-8"))
    print("== sc-parts")
    print((out / "sc-parts.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
