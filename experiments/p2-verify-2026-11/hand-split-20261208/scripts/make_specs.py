#!/usr/bin/env python3
"""Write the retraining specs of the finer hand groupings (matrix_run.py specs, one per table and tree).

usage: python make_specs.py --out DIR [--e DIR] [--e100-threads 16] [--stage hands|boards|sampling]

For K in K1, K6 and each TREE of the stage, writes DIR/spec-K-TREE.json (stage hands) or DIR/spec-K-TREE-STAGE.json
(the other stages): the lines of the e-tree comparison's E/spec-K.json and the forms of the tree. Each form appends its
flags after the recorded runner's, so they replace them (the runner trains with --l1-boards 32, --l1-seed 1, --seed 1
and --iterations 2000), and gives the diagnosis the same card flags.
  stage hands (2026-12-08; r50: boards, draw, fine; e100: draw, fine)
    boards  --l1-boards 64                                          (training only)
    draw    --l1-hand draws,pairs,backdoor,gutshot,flop-draws
    fine    --l1-relative 32x4 and --l1-boards 64                   (the diagnosis gets --l1-relative 32x4)
  stage boards (2026-12-08, after hands; r50 only: b128, iters, seed; training only)
    b128    --l1-boards 128
    iters   --iterations 4000                                       (32 boards, as many samples as boards)
    seed    --l1-seed 2 --seed 2                                    (the current grouping with another seed)
  stage sampling (2026-12-09, board-sampling-20261209; r50 only; training only)
    random  --l1-sampling random                                    (each board drawn on its own)
The 50% tree retrains with 8 threads per line; the e tree with --e100-threads (16 on this PC, where one finer e-tree
retraining needs about 13 GB, so one runs at a time; 8 on the cloud machine). matrix_run.py fingerprints the spec's
bytes, so a spec rewritten with the same content keeps the finished steps.
"""
import argparse
import json
from pathlib import Path

TABLE = "{INPUT}/v2-f128-t128-r128.postcard"
FLAGS = {
    "boards": (["--l1-boards", "64"], []),
    "draw": (["--l1-hand", "draws,pairs,backdoor,gutshot,flop-draws"], ["--l1-hand", "draws,pairs,backdoor,gutshot,flop-draws"]),
    "fine": (["--l1-relative", "32x4:" + TABLE, "--l1-boards", "64"], ["--l1-relative", "32x4:" + TABLE]),
    "b128": (["--l1-boards", "128"], []),
    "iters": (["--iterations", "4000"], []),
    "seed": (["--l1-seed", "2", "--seed", "2"], []),
    "random": (["--l1-sampling", "random"], []),
}
STAGES = {
    "hands": ("", {"r50": ("draw", "fine", "boards"), "e100": ("draw", "fine")}),
    "boards": ("-boards", {"r50": ("b128", "iters", "seed")}),
    "sampling": ("-sampling", {"r50": ("random",)}),
}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--e", type=Path, default=Path("E:/solvers-data/p2-verify/e-tree"))
    ap.add_argument("--e100-threads", type=int, default=16)
    ap.add_argument("--stage", choices=sorted(STAGES), default="hands")
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    suffix, trees = STAGES[a.stage]
    for k in ("K1", "K6"):
        lines = json.loads((a.e / f"spec-{k}.json").read_text(encoding="utf-8"))["lines"]
        for tree, forms in trees.items():
            threads = 8 if tree == "r50" else a.e100_threads
            variants = [{"name": f, "threads": threads, "train_flags": FLAGS[f][0], "diag_flags": FLAGS[f][1]}
                        for f in forms]
            with (a.out / f"spec-{k}-{tree}{suffix}.json").open("w", encoding="utf-8", newline="\n") as fh:
                json.dump({"lines": lines, "variants": variants}, fh, indent=1)


if __name__ == "__main__":
    main()
