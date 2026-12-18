"""Class-level gap between two solves of the same tree, as bracket.py measures it between two trees.

usage: python class_gap.py OUT_A OUT_B --task NAME --pot POT [--flops "4c Td Qc" ...]

OUT_A and OUT_B are p1_run.py output folders that hold NAME/FLOP.json for the same task (for example the
0.1% and the 0.05% solve of the (1,1) tree). Per flop and seat: the mean of |ev_B(class) - ev_A(class)| with the
weights of the range mean of solve A, in % of the pot, next to both solves' NashConv and the difference of the
range means. Without --flops: every flop that OUT_B has.
"""
import argparse
from pathlib import Path

from bracket import class_gap, kind, load


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("a", type=Path)
    ap.add_argument("b", type=Path)
    ap.add_argument("--task", required=True)
    ap.add_argument("--pot", type=float, required=True)
    ap.add_argument("--flops", nargs="*")
    args = ap.parse_args()
    flops = args.flops or sorted(" ".join(p.stem[i:i + 2] for i in (0, 2, 4)) for p in (args.b / args.task).glob("*.json"))
    pct = 100 / args.pot
    print("| flop | kind | NashConv A | NashConv B | iterations A | iterations B | range mean B - A (OOP) | class gap OOP | class gap IP |")
    print("|---|---|---:|---:|---:|---:|---:|---:|---:|")
    rows = []
    for flop in flops:
        a, b = load(args.a, args.task, flop, args.pot), load(args.b, args.task, flop, args.pot)
        if a is None or b is None:
            raise SystemExit(f"missing result for {flop}")
        gaps = {side: class_gap(a["sides"][side], b["sides"][side]) * pct for side in ("oop", "ip")}
        rows.append(gaps)
        print(f"| {flop} | {kind(flop)} | {a['conv'] * pct:.3f} | {b['conv'] * pct:.3f} | {a['iterations']} | {b['iterations']} | "
              f"{(b['ev'] - a['ev']) * pct:+.3f} | {gaps['oop']:.2f} | {gaps['ip']:.2f} |")
    if len(rows) > 1:
        print(f"| mean | | | | | | | {sum(r['oop'] for r in rows) / len(rows):.2f} | {sum(r['ip'] for r in rows) / len(rows):.2f} |")
    positions = {side: a["sides"][side]["position"] for side in ("oop", "ip")}
    print(f"\nOOP = {positions['oop']}, IP = {positions['ip']}; all values in % of the pot ({args.pot} BB).")


if __name__ == "__main__":
    main()
