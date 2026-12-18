#!/usr/bin/env python3
"""Compare two P1 answers of the same line: the pre-check solve against the recorded answer, or (later) the
old answer against the new one on any line.

usage: python b0_check.py OLD_DIR NEW_DIR --task NAME [--flops "4c Td Qc" ...] [--pot POT] [--json FILE]

OLD_DIR and NEW_DIR hold NAME/FLOP.json and NAME/FLOP.log as written by p1_run.py (the recorded answer's folder, and
for example the `out-check` or `out-K1` folder of a B0 run). Without --flops: every flop that NEW_DIR has.
Per flop and seat (OOP, IP): the mean of |ev_new(class) - ev_old(class)| over the classes, weighted with the weights
of the range mean of the OLD answer (reach x opponent-compatible weight / unblocked combos of the class, the weights
of bracket.py / class_gap.py), and the largest class difference (with its class). Next to them: the difference of the
range means, both NashConv values (the solver's, summed over both players) and both iteration counts.
Values are in the answer's unit (big blinds; K6: prize units) and, with --pot, in percent of POT (K6: --pot 100 gives
percent of the prizes). Without --pot the unit is raw. Over several flops a summary line per seat gives the mean over
flops, its standard error over flops (sd / sqrt(n), n-1 degrees; none for one flop) and the largest class difference.
No verdict is printed: the two answers differ by solve noise of the two precisions; compare the numbers with
the NashConv columns (a mean class gap far below both NashConv values is the expected picture).
Exit status 2 when a flop is missing in OLD_DIR or the class sets of the two answers differ.
"""
import argparse
import json
import math
from pathlib import Path
import re
import sys

SUITS = "cdhs"
ITER = re.compile(r"iter=\s*(\d+)\s.*?nash_conv=\s*(\S+)")


def combos(cls, board):
    hi, lo = cls[0], cls[1]
    if hi == lo:
        pairs = [(hi + a, lo + b) for i, a in enumerate(SUITS) for b in SUITS[i + 1:]]
    elif cls[2] == "s":
        pairs = [(hi + a, lo + a) for a in SUITS]
    else:
        pairs = [(hi + a, lo + b) for a in SUITS for b in SUITS if a != b]
    return sum(1 for a, b in pairs if a not in board and b not in board)


def load(folder, name, flop):
    path = Path(folder) / name / (flop.replace(" ", "") + ".json")
    if not path.exists():
        return None
    result = json.loads(path.read_text(encoding="utf-8"))
    board = set(flop.split())
    sides = {}
    for seat in result["seats"].values():
        classes = seat["classes"]
        sides[seat["side"]] = {
            "position": seat["position"], "mean": seat["mean"],
            "ev": {c: v[0] for c, v in classes.items()},
            "weights": {c: v[1] * v[2] / combos(c, board) for c, v in classes.items()}}
    s = result["summary"]
    return {"sides": sides, "iterations": s["iterations"], "nash_conv": s["nash_conv"], "wall": s["wall_secs"],
            "target": result.get("target"), "cap_hit": result.get("cap_hit"), "max_time": result.get("max_time")}


def gap(old, new):
    """(weighted mean |new - old|, largest |new - old|, class of the largest, range mean new - old)."""
    if set(old["ev"]) != set(new["ev"]):
        raise ValueError("the two answers do not have the same classes")
    w = old["weights"]
    total = sum(w.values())
    mad = sum(w[c] * abs(new["ev"][c] - old["ev"][c]) for c in w) / total
    worst = max(old["ev"], key=lambda c: abs(new["ev"][c] - old["ev"][c]))
    return mad, abs(new["ev"][worst] - old["ev"][worst]), worst, new["mean"] - old["mean"]


def mean_se(values):
    n = len(values)
    mean = sum(values) / n
    if n < 2:
        return mean, None
    sd = math.sqrt(sum((v - mean) ** 2 for v in values) / (n - 1))
    return mean, sd / math.sqrt(n)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("old", type=Path)
    ap.add_argument("new", type=Path)
    ap.add_argument("--task", required=True)
    ap.add_argument("--flops", nargs="*")
    ap.add_argument("--pot", type=float, help="pot of the flop in the answer's unit (K6: 100)")
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()
    flops = args.flops or sorted(" ".join(p.stem[i:i + 2] for i in (0, 2, 4)) for p in (args.new / args.task).glob("*.json"))
    if not flops:
        raise SystemExit(f"no result of {args.task} in {args.new}")
    pct = 100 / args.pot if args.pot else 1.0
    unit = f"% of {args.pot:g}" if args.pot else "raw units"
    print(f"task {args.task}: old {args.old} / new {args.new}; values in {unit}; class weights of the OLD answer")
    print()
    print("| flop | seat | class gap (weighted mean) | largest class gap (class) | range mean new - old | "
          "NashConv old | NashConv new | iterations old | iterations new | new target reached |")
    print("|---|---|---:|---:|---:|---:|---:|---:|---:|---|")
    rows = {"oop": [], "ip": []}
    worst = {"oop": (0.0, ""), "ip": (0.0, "")}
    status = 0
    out = []
    for flop in flops:
        a, b = load(args.old, args.task, flop), load(args.new, args.task, flop)
        if a is None or b is None:
            print(f"| {flop} | missing result in {'OLD' if a is None else 'NEW'} | | | | | | | | |")
            status = 2
            continue
        for side in ("oop", "ip"):
            try:
                mad, top, cls, diff = gap(a["sides"][side], b["sides"][side])
            except ValueError as exc:
                print(f"| {flop} | {side} | {exc} | | | | | | | |")
                status = 2
                continue
            rows[side].append(mad * pct)
            if top * pct > worst[side][0]:
                worst[side] = (top * pct, f"{flop} {cls}")
            reached = "no (cap)" if b["cap_hit"] else "yes"
            print(f"| {flop} | {side.upper()} {a['sides'][side]['position']} | {mad * pct:.4f} | {top * pct:.4f} ({cls}) | "
                  f"{diff * pct:+.4f} | {a['nash_conv'] * pct:.4f} | {b['nash_conv'] * pct:.4f} | "
                  f"{a['iterations']} | {b['iterations']} | {reached} |")
            out.append({"flop": flop, "side": side, "gap": mad * pct, "largest": top * pct, "class": cls,
                        "range_mean_diff": diff * pct, "nash_conv_old": a["nash_conv"] * pct,
                        "nash_conv_new": b["nash_conv"] * pct, "iterations_old": a["iterations"],
                        "iterations_new": b["iterations"]})
    print()
    summary = {}
    for side in ("oop", "ip"):
        if not rows[side]:
            continue
        mean, se = mean_se(rows[side])
        summary[side] = {"flops": len(rows[side]), "mean_gap": mean, "se": se, "largest": worst[side][0]}
        se_text = "n/a (one flop)" if se is None else f"{se:.4f}"
        print(f"{side.upper()}: mean class gap over {len(rows[side])} flop(s) {mean:.4f}, SE over flops {se_text}; "
              f"largest class gap {worst[side][0]:.4f} ({worst[side][1]})")
    if args.json:
        args.json.write_text(json.dumps({"rows": out, "summary": summary}, indent=1) + "\n", encoding="utf-8", newline="\n")
    sys.exit(status)


if __name__ == "__main__":
    main()
