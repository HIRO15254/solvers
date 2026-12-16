#!/usr/bin/env python3
"""Evaluate the finer hand groupings of one table (local-only outputs).

usage: python evaluate_hands.py K1|K6 [--e DIR] [--h DIR] [--out DIR]

Reads the retraining diagnoses of run_hands.sh and cloud_hands.sh (H/results/p2-K-TREE/out/BAND/own-FORM; the stage
boards adds b128, iters and seed on the 50% tree, the stage sampling adds random) next to the current grouping of the
e-tree comparison (E/results/p2-K-TREE/out/BAND/own-s0, named s0) and the e-tree comparison's answers, and writes to
OUT (default H/eval/K), for each tree with the forms whose diagnoses are complete:
  kpi-TREE.{md,json}    bench/eval_p1.py on s0 and the forms, base s0, with the tree's own one-size answer: A is the
                        hand-grouping error; KPI is against the multi-size answers; paired flop-jackknife differences.
  sc-TREE.md            suited connectors (54s-JTs): signed means per band and over the bands, with paired differences
                        (each form − s0; b128 and iters − boards; boards − seed; random − seed), of the hand-grouping
                        part on its own mask (the primary measure) and of the total, hand-grouping and size parts on
                        their common mask.
  kpi-TREE-seed.{md,json}  with random and seed complete: bench/eval_p1.py on those two, base seed.
and for each form complete in both trees:
  cross-FORM.{md,json}  bench/eval_p1.py on the 50% and e trees of that form, base r50: the e tree's KPI paired
                        against the 50% tree (A against the 50% tree's one-size answer).
The multi-size answers come from menus derived from GTO Wizard, so every output stays local. Only the numbers against
a tree's own one-size answer (A and the own-mask part) may be recorded.
"""
import argparse
import contextlib
import io
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "e-tree-20261206/scripts"))
from evaluate import (BENCH, PARTS, REPO, answers, capture_eval_p1, copy_answers, copy_diags,  # noqa: E402
                      error_parts, parts_table)
from make_inputs import LINES  # noqa: E402

FORMS = {"r50": ("draw", "fine", "boards", "b128", "iters", "seed", "random"), "e100": ("draw", "fine")}
COLUMNS = (("own", "手のまとめ方の分（1 sizeの正解がある所）"), *PARTS)


def complete(root, form, specs):
    return all((root / band / f"own-{form}" / f"diag{index}.txt").is_file()
               for band, index in (spec.split(":") for spec in specs))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("k", choices=sorted(LINES))
    ap.add_argument("--e", type=Path, default=Path("E:/solvers-data/p2-verify/e-tree"))
    ap.add_argument("--h", type=Path, default=Path("E:/solvers-data/p2-verify/hand-split"))
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    out = a.out or a.h / "eval" / a.k
    out.mkdir(parents=True, exist_ok=True)
    truth = {}
    for name, sources in answers(a.k, a.e).items():
        if name in (*FORMS, "multi"):
            truth[name] = out / f"truth-{name}"
            copy_answers(sources, truth[name])
    inp = a.e / f"p2-{a.k}-r50"
    common = ["--bands", str(inp / "bands.txt"), "--reach", str(inp / "reach.json"), "--tree", str(inp / "eval-tree.toml"),
              *[x for spec in LINES[a.k] for x in ("--lines", spec)], "--multi", str(truth["multi"])]
    listed = [row.split()[0] for row in (inp / "bands.txt").read_text(encoding="utf-8").splitlines() if row.strip()]
    bands = [band for band in listed if any(spec.startswith(band + ":") for spec in LINES[a.k])]
    classes = json.loads((inp / "reach.json").read_text(encoding="utf-8"))["classes"]
    results = {tree: a.h / f"results/p2-{a.k}-{tree}/out" for tree in FORMS}
    done = {tree: [f for f in forms if complete(results[tree], f, LINES[a.k])] for tree, forms in FORMS.items()}
    for tree, forms in done.items():
        if not forms:
            print(f"== {tree}: no complete form")
            continue
        names = ["s0", *forms]
        copy_diags(out / f"retrain-{tree}", [(a.e / f"results/p2-{a.k}-{tree}/out", "own-s0", "s0"),
                                             *[(results[tree], f"own-{f}", f) for f in forms]])
        with contextlib.redirect_stdout(io.StringIO()):
            calls = capture_eval_p1([*names, "--root", str(out / f"retrain-{tree}"), "--base", "s0",
                                     "--p1", str(truth[tree]), *common, "--json", str(out / f"kpi-{tree}.json"),
                                     "--markdown", str(out / f"kpi-{tree}.md")])
        pairs = [(f, "s0") for f in forms]
        if "boards" in forms:
            pairs += [(f, "boards") for f in ("b128", "iters") if f in forms]
            pairs += [("boards", "seed")] if "seed" in forms else []
        if {"random", "seed"} <= set(forms):
            pairs.append(("random", "seed"))
        table = parts_table(error_parts(calls, names, bands), names, bands, classes, pairs, COLUMNS)
        (out / f"sc-{tree}.md").write_text(table, encoding="utf-8", newline="\n")
        print(f"== kpi-{tree}")
        print("\n".join((out / f"kpi-{tree}.md").read_text(encoding="utf-8").splitlines()[:4 + 3 * len(names)]))
        print(f"== sc-{tree}")
        print(table)
        if {"random", "seed"} <= set(forms):
            subprocess.run([sys.executable, str(BENCH / "eval_p1.py"), "seed", "random", "--root",
                            str(out / f"retrain-{tree}"), "--base", "seed", "--p1", str(truth[tree]), *common,
                            "--json", str(out / f"kpi-{tree}-seed.json"), "--markdown",
                            str(out / f"kpi-{tree}-seed.md")], check=True, cwd=REPO, stdout=subprocess.DEVNULL)
            print(f"== kpi-{tree}-seed")
            print("\n".join((out / f"kpi-{tree}-seed.md").read_text(encoding="utf-8").splitlines()[:10]))
    for form in FORMS["e100"]:
        if not all(form in forms for forms in done.values()):
            continue
        copy_diags(out / f"retrain-{form}", [(results[tree], f"own-{form}", tree) for tree in FORMS])
        subprocess.run([sys.executable, str(BENCH / "eval_p1.py"), *FORMS, "--root", str(out / f"retrain-{form}"),
                        "--base", "r50", "--p1", str(truth["r50"]), *common, "--json", str(out / f"cross-{form}.json"),
                        "--markdown", str(out / f"cross-{form}.md")], check=True, cwd=REPO, stdout=subprocess.DEVNULL)
        print(f"== cross-{form}")
        print("\n".join((out / f"cross-{form}.md").read_text(encoding="utf-8").splitlines()[:12]))


if __name__ == "__main__":
    main()
