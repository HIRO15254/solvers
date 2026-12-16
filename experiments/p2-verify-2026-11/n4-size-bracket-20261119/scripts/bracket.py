#!/usr/bin/env python3
"""Aggregate Stage B of the N4 size bracket: intervals, validity, the bound B, the truth G, the class-level gap.

usage: python bracket.py OUT_DIR --line L06 --pot 23 [--one n4-11] [--m1 n42-m1] [--1m n42-1m] [--mm n42-mm]
       [--flops FILE] [--json PATH]

OUT_DIR is the output of bench/aws/p1_run.py: OUT_DIR/LINE-MENU/FLOP.json and FLOP.log. Values are those of the
out-of-position player at the flop root, in big blinds; the report gives differences in % of the flop pot.

Interval of a solved tree: [ev_oop - gain_ip, ev_oop + gain_oop], with the two best-response gains of the last
`iter=` line of the solver log (expl_p0 is OOP, expl_p1 is IP; their sum is the NashConv of the summary). If the
log line is missing or does not match the summary, the wider [ev_oop - NashConv, ev_oop + NashConv] is used and
the flop is marked.

Per flop: validity (four lines), B from the intervals and from the point values, G = ev(m,m) - ev(1,1) with its
interval, B against |G| (against the half-width of G's interval where that interval contains zero), and for each
seat the class-level gap: the mean of |ev_mm(class) - ev_11(class)| with the weights of the range mean of the
result files. A flop with a missing solve is listed and left out. Means give every flop the same weight (the band
sample is a draw with probability proportional to the raw flop count, so each drawn flop weighs 1/n); a subset
of the sample is not such a draw, and its mean is only the mean of the flops listed.
"""
import argparse
import json
from pathlib import Path
import re

RANKS = "23456789TJQKA"
SUITS = "cdhs"
ITER = re.compile(r"iter=\s*(\d+)\s.*?expl_p0=\s*(\S+)\s+expl_p1=\s*(\S+)\s+nash_conv=\s*(\S+)")


def kind(flop):
    cards = flop.split()
    if len({c[0] for c in cards}) < 3:
        return "paired"
    return {1: "monotone", 2: "two-tone", 3: "rainbow"}[len({c[1] for c in cards})]


def combos(cls, board):
    """Number of combos of a class that do not use a board card."""
    hi, lo = cls[0], cls[1]
    if hi == lo:
        pairs = [(hi + a, lo + b) for i, a in enumerate(SUITS) for b in SUITS[i + 1:]]
    elif cls[2] == "s":
        pairs = [(hi + a, lo + a) for a in SUITS]
    else:
        pairs = [(hi + a, lo + b) for a in SUITS for b in SUITS if a != b]
    return sum(1 for a, b in pairs if a not in board and b not in board)


def load(out, name, flop, pot):
    key = flop.replace(" ", "")
    path = out / name / (key + ".json")
    if not path.exists():
        return None
    result = json.loads(path.read_text(encoding="utf-8"))
    summary = result["summary"]
    if abs(summary["ev_oop"] + summary["ev_ip"] - pot) > 1e-3:
        raise SystemExit(f"{name} {flop}: ev_oop + ev_ip = {summary['ev_oop'] + summary['ev_ip']:.6f}, not the pot {pot}")
    ev, conv = summary["ev_oop"], summary["nash_conv"]
    lo, hi, exact = ev - conv, ev + conv, False
    log = path.with_suffix(".log")
    rows = ITER.findall(log.read_text(encoding="utf-8", errors="replace")) if log.exists() else []
    if rows:
        iteration, p0, p1, total = rows[-1]
        p0, p1, total = float(p0), float(p1), float(total)
        if int(iteration) == summary["iterations"] and abs(total - conv) <= 1e-4 + 1e-3 * conv and abs(p0 + p1 - total) <= 1e-4:
            lo, hi, exact = ev - p1, ev + p0, True
    sides = {}
    board = set(flop.split())
    for seat in result["seats"].values():
        weights = {c: v[1] * v[2] / combos(c, board) for c, v in seat["classes"].items()}
        total = sum(weights.values())
        mean = sum(weights[c] * v[0] for c, v in seat["classes"].items()) / total
        if abs(mean - seat["mean"]) > 2e-3:
            raise SystemExit(f"{name} {flop}: class weights do not reproduce the range mean of {seat['position']}")
        sides[seat["side"]] = {"position": seat["position"], "weights": weights,
                               "ev": {c: v[0] for c, v in seat["classes"].items()}}
    return {"ev": ev, "lo": lo, "hi": hi, "exact": exact, "conv": conv, "cap": result["cap_hit"],
            "iterations": summary["iterations"], "seconds": summary["wall_secs"], "sides": sides}


def class_gap(small, large):
    weights = small["weights"]
    shared = [c for c in weights if c in large["ev"]]
    if len(shared) != len(weights) or len(shared) != len(large["ev"]):
        raise SystemExit("the two trees do not have the same classes")
    return sum(weights[c] * abs(large["ev"][c] - small["ev"][c]) for c in shared) / sum(weights[c] for c in shared)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("out", type=Path)
    ap.add_argument("--line", required=True)
    ap.add_argument("--pot", type=float, required=True)
    ap.add_argument("--one", default="n4-11")
    ap.add_argument("--m1", default="n42-m1")
    ap.add_argument("--1m", dest="im", default="n42-1m")
    ap.add_argument("--mm", default="n42-mm")
    ap.add_argument("--flops", type=Path, help="flop file; default: every flop the (1,1) tree has a result for")
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()
    names = {k: f"{args.line}-{m}" for k, m in (("11", args.one), ("m1", args.m1), ("1m", args.im), ("mm", args.mm))}
    if args.flops:
        flops = [" ".join(r.split()[:3]) for r in args.flops.read_text(encoding="utf-8").splitlines() if r.strip()]
    else:
        flops = sorted(" ".join(re.findall("..", p.stem)) for p in (args.out / names["11"]).glob("*.json"))
    pct = 100 / args.pot
    rows, missing = [], []
    for flop in flops:
        t = {k: load(args.out, n, flop, args.pot) for k, n in names.items()}
        if any(v is None for v in t.values()):
            missing.append((flop, [names[k] for k, v in t.items() if v is None]))
            continue
        valid = {"lo(1,m)<=hi(m,m)": t["1m"]["lo"] <= t["mm"]["hi"], "lo(m,m)<=hi(m,1)": t["mm"]["lo"] <= t["m1"]["hi"],
                 "lo(1,m)<=hi(1,1)": t["1m"]["lo"] <= t["11"]["hi"], "lo(1,1)<=hi(m,1)": t["11"]["lo"] <= t["m1"]["hi"]}
        bound = max(t["m1"]["hi"] - t["11"]["lo"], t["11"]["hi"] - t["1m"]["lo"]) * pct
        point = max(t["m1"]["ev"] - t["11"]["ev"], t["11"]["ev"] - t["1m"]["ev"]) * pct
        g = (t["mm"]["ev"] - t["11"]["ev"]) * pct
        g_lo, g_hi = (t["mm"]["lo"] - t["11"]["hi"]) * pct, (t["mm"]["hi"] - t["11"]["lo"]) * pct
        zero = g_lo <= 0 <= g_hi
        scale = (g_hi - g_lo) / 2 if zero else abs(g)
        gaps = {side: class_gap(t["11"]["sides"][side], t["mm"]["sides"][side]) * pct for side in ("oop", "ip")}
        rows.append({"flop": flop, "kind": kind(flop), "valid": valid, "B": bound, "B_point": point, "G": g,
                     "G_lo": g_lo, "G_hi": g_hi, "G_contains_zero": zero, "scale": scale,
                     "ratio": bound / scale, "ratio_point": point / scale, "class_gap": gaps,
                     "trees": {k: {x: v[x] for x in ("ev", "lo", "hi", "exact", "conv", "cap", "iterations", "seconds")}
                               for k, v in t.items()}})
    positions = {}
    if rows:
        first = load(args.out, names["11"], rows[0]["flop"], args.pot)
        positions = {side: first["sides"][side]["position"] for side in ("oop", "ip")}

    print(f"# N4 bracket, {args.line}: {len(rows)} flops, pot {args.pot:g} BB\n")
    print("Values of the OOP player at the flop root. Intervals in BB; B, G and gaps in % of pot.\n")
    print("| flop | kind | (1,1) | (m,1) | (1,m) | (m,m) | caps |")
    print("|---|---|---|---|---|---|---|")
    for r in rows:
        cells = []
        for k in ("11", "m1", "1m", "mm"):
            v = r["trees"][k]
            cells.append(f"{v['ev']:.4f} [{v['lo']:.4f}, {v['hi']:.4f}]" + ("" if v["exact"] else " (wide)"))
        caps = ", ".join(f"{k} {r['trees'][k]['conv'] * pct:.2f}%" for k in ("11", "m1", "1m", "mm") if r["trees"][k]["cap"])
        print(f"| {r['flop']} | {r['kind']} | " + " | ".join(cells) + f" | {caps or '-'} |")
    print("\ncaps: trees that stopped at the time cap, with their NashConv in % of pot.\n")
    print("| flop | kind | valid | B | B point | G [interval] | against | B / that | B point / that | class gap "
          f"{positions.get('oop', 'OOP')} | class gap {positions.get('ip', 'IP')} |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        bad = [k for k, ok in r["valid"].items() if not ok]
        against = f"half-width {r['scale']:.2f}" if r["G_contains_zero"] else f"|G| {r['scale']:.2f}"
        print(f"| {r['flop']} | {r['kind']} | {'yes' if not bad else 'NO: ' + ', '.join(bad)} | {r['B']:.2f} | {r['B_point']:.2f} | "
              f"{r['G']:+.2f} [{r['G_lo']:+.2f}, {r['G_hi']:+.2f}] | {against} | {r['ratio']:.1f} | {r['ratio_point']:.1f} | "
              f"{r['class_gap']['oop']:.2f} | {r['class_gap']['ip']:.2f} |")

    def mean(items, key):
        return sum(key(r) for r in items) / len(items)

    summary = {}
    if rows:
        print("\n| flops | n | B | B point | \\|G\\| | G half-interval | class gap "
              f"{positions['oop']} | class gap {positions['ip']} | B > 5 x scale | invalid |")
        print("|---|---|---|---|---|---|---|---|---|---|")
        for label in ["all"] + sorted({r["kind"] for r in rows}):
            items = [r for r in rows if label in ("all", r["kind"])]
            row = {"n": len(items), "B": mean(items, lambda r: r["B"]), "B_point": mean(items, lambda r: r["B_point"]),
                   "absG": mean(items, lambda r: abs(r["G"])), "G_half": mean(items, lambda r: (r["G_hi"] - r["G_lo"]) / 2),
                   "gap_oop": mean(items, lambda r: r["class_gap"]["oop"]), "gap_ip": mean(items, lambda r: r["class_gap"]["ip"]),
                   "loose": sum(r["ratio"] > 5 for r in items), "invalid": sum(not all(r["valid"].values()) for r in items)}
            summary[label] = row
            print(f"| {label} | {row['n']} | {row['B']:.2f} | {row['B_point']:.2f} | {row['absG']:.2f} | {row['G_half']:.2f} | "
                  f"{row['gap_oop']:.2f} | {row['gap_ip']:.2f} | {row['loose']} | {row['invalid']} |")
        print("\nMeans give each listed flop the same weight.")
    for flop, names_missing in missing:
        print(f"\nmissing: {flop}: {', '.join(names_missing)}")
    if args.json:
        args.json.write_text(json.dumps({"line": args.line, "pot": args.pot, "flops": rows, "summary": summary,
                                         "missing": missing}, indent=1) + "\n", encoding="utf-8", newline="\n")
    if any(not all(r["valid"].values()) for r in rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
