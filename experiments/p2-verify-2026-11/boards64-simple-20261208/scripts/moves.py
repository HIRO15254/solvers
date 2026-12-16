#!/usr/bin/env python3
"""Preflop movement between class profiles of the Simple tree (boards64-simple-20261208).

usage: python moves.py BASE.profile.json OTHER.profile.json [OTHER.profile.json...] [--seats BTN,SB,BB,UTG,HJ,CO]
                       [--json OUT]

The weights are those of n6-crossplay-20261119/scripts/l0_distance.py under BASE: P(the actor is at the decision
holding the class), per hand dealt, without card removal. For each OTHER, per group (the number of raises before the
decision: open, vs open, vs 3bet, vs 4bet+, and all) and for two class sets (all 169 classes; the suited connectors
54s-JTs), it prints
  TV        the weighted mean total variation between BASE and OTHER (percent)
  continue  the weighted mean change OTHER - BASE of the probability of not folding (points)
  raise     the weighted mean change OTHER - BASE of the probability of any raise-to action, all-in included (points)
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "n6-crossplay-20261119/scripts"))
from l0_distance import GROUPS, class_combos, load, reaches  # noqa: E402

# nlh::class_index: rank r (0 = deuce .. 12 = ace) is row 12 - r; a suited class sits at row(high) * 13 + row(low).
SC = {name: (12 - high) * 13 + (12 - high + 1) for name, high in
      (("54s", 3), ("65s", 4), ("76s", 5), ("87s", 6), ("98s", 7), ("T9s", 8), ("JTs", 9))}
SETS = {"all": range(169), "suited connectors": sorted(SC.values())}


def moves(base, other, weights):
    """(group, set) -> [weight, weighted TV, weighted continue change, weighted raise change]."""
    cells = {}
    for node_a, node_b, w in zip(base, other, weights):
        if node_a["path"] != node_b["path"] or node_a["actions"] != node_b["actions"]:
            raise SystemExit(f"the profiles differ at {node_a['path']} / {node_b['path']}")
        group = GROUPS[min(sum(label.startswith("raise-to:") for label in node_a["path"]), 3)]
        fold = node_a["actions"].index("fold")
        raises = [i for i, label in enumerate(node_a["actions"]) if label.startswith("raise-to:")]
        for name, classes in SETS.items():
            for key in ((group, name), ("all", name)):
                cell = cells.setdefault(key, [0.0, 0.0, 0.0, 0.0])
                for c in classes:
                    pa, pb = node_a["probabilities"][c], node_b["probabilities"][c]
                    cell[0] += w[c]
                    cell[1] += w[c] * 0.5 * sum(abs(x - y) for x, y in zip(pa, pb))
                    cell[2] += w[c] * (pa[fold] - pb[fold])
                    cell[3] += w[c] * sum(pb[i] - pa[i] for i in raises)
    return cells


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("base")
    ap.add_argument("others", nargs="+")
    ap.add_argument("--seats", default="BTN,SB,BB,UTG,HJ,CO")
    ap.add_argument("--json", type=Path)
    a = ap.parse_args()
    base = load(a.base)
    weights = reaches(base, len(a.seats.split(",")), class_combos())
    rows = []
    print("|other|classes|group|decisions per 100 hands|TV (%)|continue (points)|raise (points)|")
    print("|---|---|---|---:|---:|---:|---:|")
    for path in a.others:
        other = load(path)
        if len(other) != len(base):
            raise SystemExit(f"{path}: {len(other)} decisions, the base has {len(base)}")
        cells = moves(base, other, weights)
        for name in SETS:
            for group in [*GROUPS, "all"]:
                if (group, name) not in cells or not cells[(group, name)][0]:
                    continue
                w, tv, cont, rais = cells[(group, name)]
                row = {"other": path, "classes": name, "group": group, "decisions_per_100": 100 * w,
                       "tv_percent": 100 * tv / w, "continue_points": 100 * cont / w, "raise_points": 100 * rais / w}
                rows.append(row)
                print(f"|{Path(path).name}|{name}|{group}|{row['decisions_per_100']:.3f}|{row['tv_percent']:.2f}|"
                      f"{row['continue_points']:+.2f}|{row['raise_points']:+.2f}|")
    if a.json:
        a.json.write_text(json.dumps({"base": a.base, "rows": rows}, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
