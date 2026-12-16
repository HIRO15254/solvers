#!/usr/bin/env python3
"""Build the local-only inputs of the e-tree comparison from the recorded inputs (read only).

usage: python make_inputs.py [--out DIR] [--p5 DIR] [--srp DIR]

--p5   the recorded Phase 5 folder of the earlier campaign (runs/abs2/p5): menu/r100-K{1,6}/input are the P1
       inputs of the product ranges (3bet and 4bet lines), own-K{1,6}/input and own50-K{1,6}/input the fixed-line
       training inputs of the condition tree and of the 50% tree on the same ranges.
--srp  the SRP input of the 2026-11-21 direct solve (input-raise: the BTN open, BB call line L01 of K1 on 16 flops).

Outputs (local-only, the ranges and the answers are the product solutions of the earlier campaign):
  p1-K1, p1-K6     P1 tasks of the e tree for the 3bet and 4bet lines (as recorded: 3 minutes a flop)
  p1-K1-srp        P1 task of the e tree for L01 (as the direct solve: target 0.1%pot, 30 minutes a flop)
  p2-K{1,6}-cond, p2-K{1,6}-r50, p2-K{1,6}-e100
                   fixed-line training inputs; e100 is the 50% input with the e tree after the preflop
  spec-K1.json, spec-K6.json
                   the matrix_run.py spec: the lines that have multi-size answers, 2,000 iterations, 4 threads
"""
import argparse
import csv
import filecmp
import json
import os
from pathlib import Path
import shutil
import tomllib

import e_tree

LINES = {
    "K1": ["srp:1", "3bet:1", "3bet:4", "3bet:8", "3bet:12", "4bet:1", "4bet:5", "4bet:9", "4bet:13"],
    "K6": ["3bet:1", "3bet:4", "3bet:8", "3bet:11", "4bet:1", "4bet:4", "4bet:8", "4bet:12"],
}
BIG = (".postcard",)


def copy_dir(src, dst):
    """Copy a folder; the large card tables are hard links (same drive)."""
    dst.mkdir(parents=True, exist_ok=False)
    for item in src.iterdir():
        target = dst / item.name
        if item.is_dir():
            shutil.copytree(item, target)
        elif item.suffix in BIG:
            os.link(item, target)
        else:
            shutil.copy2(item, target)


def replace_script(path, postflop):
    """Rewrite the [tree] script of a config: its preflop rules, then `postflop`."""
    text = path.read_text(encoding="utf-8")
    old = tomllib.loads(text)["tree"]["script"]
    preflop = [line for line in old.splitlines() if line.startswith("preflop")]
    new = "".join(line + "\n" for line in preflop) + postflop
    lines = text.splitlines(keepends=True)
    hits = [i for i, line in enumerate(lines) if line.startswith("script = ")]
    if len(hits) != 1 or tomllib.loads(lines[hits[0]])["script"] != old:
        raise SystemExit(f"{path}: expected the script on one line")
    lines[hits[0]] = "script = " + json.dumps(new, ensure_ascii=False) + "\n"
    path.write_text("".join(lines), encoding="utf-8")
    if tomllib.loads(path.read_text(encoding="utf-8"))["tree"]["script"] != new:
        raise SystemExit(f"{path}: rewrite did not round-trip")


def p1_tasks(src, dst, keep=None):
    copy_dir(src, dst)
    rows = list(csv.reader((dst / "tasks.tsv").open(encoding="utf-8"), delimiter="\t"))
    head, body = rows[0], [r for r in rows[1:] if keep is None or r[0] in keep]
    for name in {r[0] for r in rows[1:]} - {r[0] for r in body}:
        (dst / "configs" / f"{name}.toml").unlink()
    for r in body:
        r[head.index("MENU")] = "e100"
        replace_script(dst / "configs" / f"{r[0]}.toml", e_tree.script())
    with (dst / "tasks.tsv").open("w", encoding="utf-8", newline="") as f:
        csv.writer(f, delimiter="\t", lineterminator="\n").writerows([head, *body])
    if (dst / "eval-tree.toml").exists():
        replace_script(dst / "eval-tree.toml", e_tree.script())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=Path("E:/solvers-data/p2-verify/e-tree"))
    ap.add_argument("--p5", type=Path, default=Path("E:/solvers-data/hind/runs/abs2/p5"))
    ap.add_argument("--srp", type=Path, default=Path("E:/solvers-data/p2-verify/n4/stage-c/input-raise"))
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    for k in ("K1", "K6"):
        p1_tasks(a.p5 / "menu" / f"r100-{k}" / "input", a.out / f"p1-{k}")
        cond, r50 = a.p5 / f"own-{k}" / "input", a.p5 / f"own50-{k}" / "input"
        for name in ("profile.json", "flops-3bet.txt", "flops-4bet.txt", "flops-srp.txt", "lines-3bet.txt",
                     "lines-4bet.txt", "lines-srp.txt"):
            if not filecmp.cmp(cond / name, r50 / name, shallow=False):
                raise SystemExit(f"{k}: {name} differs between the condition and the 50% inputs")
        copy_dir(cond, a.out / f"p2-{k}-cond")
        copy_dir(r50, a.out / f"p2-{k}-r50")
        copy_dir(r50, a.out / f"p2-{k}-e100")
        replace_script(a.out / f"p2-{k}-e100" / "eval-tree.toml", e_tree.script())
        spec = {"lines": LINES[k], "variants": [{"name": "s0", "threads": 4, "train_flags": [], "diag_flags": []}]}
        (a.out / f"spec-{k}.json").write_text(json.dumps(spec, indent=1) + "\n", encoding="utf-8")
    p1_tasks(a.srp, a.out / "p1-K1-srp", keep={"L01-raise"})
    if not filecmp.cmp(a.srp / "flops-srp.txt", a.p5 / "own50-K1" / "input" / "flops-srp.txt", shallow=False):
        raise SystemExit("the SRP flops of the direct solve differ from the training input")


if __name__ == "__main__":
    main()
