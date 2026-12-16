#!/usr/bin/env python3
"""Tables of the cross-play from `trunk_solve --evaluate-profile` outputs.

usage: crossplay_table.py EVAL_DIR --a A2000 --b B2000 --prefix L1-storeA-2000- [--none NAME] [--noise A2000-es1]
           [--noise-label TEXT] [--seats BTN,SB,BB,UTG,HJ,CO] [--json OUT]

EVAL_DIR holds NAME.json files. `--prefix` selects the mixed profiles: PREFIX<SET>.json, where SET is
`all`, a seat list joined by `-` (`UTG`, `UTG-CO-SB`) or `not-<seat list>`: the seats in SET play B's
Preflop strategy and the others A's, all under one Postflop store. `--none` names the evaluation of
A's Preflop under the same store (default: `--a`, right when the store is A's own).

All values are bb/100 (the outputs are bb/hand). Printed:
1. u_i(A), u_i(B) with their own stores, the difference, and the evaluation noise (second board seed).
2. One row per mixed profile: every seat's value minus its value in the pure profile that seat plays
   under the same store (sigma_none for a seat outside SET, sigma_all for a seat inside), the mean and
   the worst (most negative) of the six, and the profile's NashConv (m-main, upper-biased).
3. Single-seat swaps: dev(i) = u_i(sigma_{i}) - u_i(sigma_none) and ext(i -> j) = u_j(sigma_{i}) - u_j(sigma_none).
"""
import argparse
import json
from pathlib import Path

ORDER = ["UTG", "HJ", "CO", "BTN", "SB", "BB"]


def load(directory, name):
    document = json.loads((directory / f"{name}.json").read_text(encoding="utf-8"))
    evaluation = document.get("evaluation") or document["checkpoints"][-1]
    values = {seat["seat"]: 100 * seat["value"] for seat in evaluation["seats"]}
    return {"values": [values[i] for i in range(len(values))], "nash_conv": 100 * evaluation["nash_conv"],
            "held_nash_conv": 100 * evaluation["held_nash_conv"]}


def members(text, seats):
    if text == "all":
        return set(seats)
    if text == "none":
        return set()
    if text.startswith("not-"):
        return set(seats) - set(text[4:].split("-"))
    return set(text.split("-"))


def row(cells):
    return "|" + "|".join(cells) + "|"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--a", required=True)
    parser.add_argument("--b", required=True)
    parser.add_argument("--prefix", required=True)
    parser.add_argument("--none")
    parser.add_argument("--noise")
    parser.add_argument("--noise-label", default="評価の雑音")
    parser.add_argument("--seats", default="BTN,SB,BB,UTG,HJ,CO")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    seats = args.seats.split(",")
    shown = [s for s in ORDER if s in seats] + [s for s in seats if s not in ORDER]
    at = {name: i for i, name in enumerate(seats)}
    a, b = load(args.directory, args.a), load(args.directory, args.b)
    none = load(args.directory, args.none or args.a)
    mixed = {}
    for path in sorted(args.directory.glob(f"{args.prefix}*.json")):
        name = path.stem[len(args.prefix):]
        if name != "none":
            mixed[name] = load(args.directory, path.stem)
    result = {"unit": "bb/100", "a": a, "b": b, "none": none, "mixed": {}}

    print(row(["値（bb/100）"] + shown + ["NashConv", "held"]))
    print(row(["---"] + ["---:"] * (len(shown) + 2)))
    for label, item in ((f"A（{args.a}）", a), (f"B（{args.b}）", b)):
        print(row([label] + [f"{item['values'][at[s]]:+.3f}" for s in shown]
                  + [f"{item['nash_conv']:.3f}", f"{item['held_nash_conv']:.3f}"]))
    print(row(["B − A"] + [f"{b['values'][at[s]] - a['values'][at[s]]:+.3f}" for s in shown]
              + [f"{b['nash_conv'] - a['nash_conv']:+.3f}", f"{b['held_nash_conv'] - a['held_nash_conv']:+.3f}"]))
    if args.noise:
        noise = load(args.directory, args.noise)
        result["noise"] = noise
        print(row([f"{args.noise_label}（{args.noise} − A）"] + [f"{noise['values'][at[s]] - a['values'][at[s]]:+.3f}" for s in shown]
                  + [f"{noise['nash_conv'] - a['nash_conv']:+.3f}", f"{noise['held_nash_conv'] - a['held_nash_conv']:+.3f}"]))
    if args.none and args.none != args.a:
        print(row([f"storeだけの入れ替え（{args.none} − A）"] + [f"{none['values'][at[s]] - a['values'][at[s]]:+.3f}" for s in shown]
                  + [f"{none['nash_conv'] - a['nash_conv']:+.3f}", f"{none['held_nash_conv'] - a['held_nash_conv']:+.3f}"]))
    if not mixed:
        return
    if "all" not in mixed:
        print("\n(no PREFIXall.json: the pure reference of a swapped seat is B with its own store)")
    full = mixed.get("all", b)
    if "all" in mixed:
        print(row([f"storeだけの入れ替え（{args.prefix}all − B）"] + [f"{full['values'][at[s]] - b['values'][at[s]]:+.3f}" for s in shown]
                  + [f"{full['nash_conv'] - b['nash_conv']:+.3f}", f"{full['held_nash_conv'] - b['held_nash_conv']:+.3f}"]))

    print()
    print(row(["BのPreflopを使う席"] + shown + ["平均", "最悪", "NashConv", "held"]))
    print(row(["---"] + ["---:"] * (len(shown) + 4)))
    for name, item in mixed.items():
        swapped = members(name, seats)
        change = {s: item["values"][at[s]] - (full if s in swapped else none)["values"][at[s]] for s in seats}
        result["mixed"][name] = {**item, "change": change}
        print(row([name] + [f"{change[s]:+.3f}{'*' if s in swapped else ''}" for s in shown]
                  + [f"{sum(change.values()) / len(change):+.3f}", f"{min(change.values()):+.3f}",
                     f"{item['nash_conv']:.3f}", f"{item['held_nash_conv']:.3f}"]))
    print("\n`*` は B の Preflop を使う席（基準は sigma_all）。ほかの席の基準は sigma_none。")

    singles = [s for s in shown if s in mixed]
    if singles:
        print()
        print(row(["1席だけ B（行）→ 各席の値の変化（列）"] + shown))
        print(row(["---"] + ["---:"] * len(shown)))
        for s in singles:
            print(row([s] + [("**%+.3f**" if t == s else "%+.3f") % (mixed[s]["values"][at[t]] - none["values"][at[t]])
                             for t in shown]))
        print("\n対角（太字）が dev(i)、それ以外が ext(i → j)。")
    if args.json:
        args.json.write_text(json.dumps(result, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
