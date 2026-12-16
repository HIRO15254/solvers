#!/usr/bin/env python3
"""L0 of the cross-play: distance between two Preflop class profiles of the same tree.

usage: l0_distance.py A.profile.json B.profile.json [--seats BTN,SB,BB,UTG,HJ,CO] [--json OUT]

For every decision node n and class c the total variation is TV(n, c) = 0.5 * sum_a |A(a) - B(a)|.
The weight is w(n, c) = P(the actor is at n holding c) under A, per hand dealt, without card removal:
combos(c) / 1326 * A's own reach of c * the product over the other seats of their range-average reach.
Rows: seat x group, where the group is the number of raises before the decision (0: open, which
includes limped pots; 1: vs open; 2: vs 3bet; 3 or more: vs 4bet+). Columns: decisions per 100 hands
(100 * sum w), the w-weighted mean TV in percent, and 100 * sum w * TV (TV per 100 hands).
"""
import argparse
import json
from pathlib import Path

GROUPS = ["open", "vs open", "vs 3bet", "vs 4bet+"]
RANKS = "23456789TJQKA"


def class_combos(count=169):
    """Combos per class in the solver's class order (nlh::class_index): index = 13 * row + column of the
    standard matrix, pairs on the diagonal, suited above it (row < column), offsuit below."""
    combos = []
    for index in range(count):
        row, col = divmod(index, 13)
        combos.append(6 if row == col else 4 if row < col else 12)
    return combos


def load(path):
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    assert document["format"] == "p2-class-profile" and document["version"] == 1
    return document["nodes"]


def reaches(nodes, seats, combos):
    """Per node: own-reach vectors per seat (169 each), following the profile's own strategies."""
    index = {tuple(node["path"]): i for i, node in enumerate(nodes)}
    order = sorted(range(len(nodes)), key=lambda i: len(nodes[i]["path"]))
    reach = [None] * len(nodes)
    for i in order:
        path = nodes[i]["path"]
        if not path:
            reach[i] = [[1.0] * 169 for _ in range(seats)]
            continue
        parent = nodes[index[tuple(path[:-1])]]
        action = parent["actions"].index(path[-1])
        actor = parent["actor"]
        base = reach[index[tuple(path[:-1])]]
        mine = [base[actor][c] * parent["probabilities"][c][action] for c in range(169)]
        reach[i] = [mine if s == actor else base[s] for s in range(seats)]
    weights = []
    for i, node in enumerate(nodes):
        actor = node["actor"]
        others = 1.0
        for s in range(seats):
            if s != actor:
                others *= sum(combos[c] * reach[i][s][c] for c in range(169)) / 1326
        weights.append([combos[c] / 1326 * reach[i][actor][c] * others for c in range(169)])
    return weights


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("a")
    parser.add_argument("b")
    parser.add_argument("--seats", default="BTN,SB,BB,UTG,HJ,CO")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    seats = args.seats.split(",")
    a, b = load(args.a), load(args.b)
    assert len(a) == len(b)
    combos = class_combos()
    weights = reaches(a, len(seats), combos)
    cells = {}
    for node_a, node_b, w in zip(a, b, weights):
        assert node_a["path"] == node_b["path"] and node_a["actions"] == node_b["actions"]
        group = GROUPS[min(sum(label.startswith("raise-to:") for label in node_a["path"]), 3)]
        for key in ((seats[node_a["actor"]], group), ("all", group), (seats[node_a["actor"]], "all"), ("all", "all")):
            cell = cells.setdefault(key, [0.0, 0.0])
            for c in range(169):
                tv = 0.5 * sum(abs(x - y) for x, y in zip(node_a["probabilities"][c], node_b["probabilities"][c]))
                cell[0] += w[c]
                cell[1] += w[c] * tv
    rows = []
    print("|seat|group|decisions per 100 hands|mean TV (%)|TV per 100 hands|")
    print("|---|---|---:|---:|---:|")
    for seat in [s for s in ["UTG", "HJ", "CO", "BTN", "SB", "BB"] if s in seats] + ["all"]:
        for group in GROUPS + ["all"]:
            if (seat, group) not in cells:
                continue
            weight, tv = cells[(seat, group)]
            rows.append({"seat": seat, "group": group, "decisions_per_100": 100 * weight,
                         "mean_tv_percent": 100 * tv / weight if weight else None, "tv_per_100": 100 * tv})
            print(f"|{seat}|{group}|{100 * weight:.2f}|{100 * tv / weight if weight else float('nan'):.2f}|{100 * tv:.3f}|")
    if args.json:
        args.json.write_text(json.dumps({"a": args.a, "b": args.b, "rows": rows}, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
