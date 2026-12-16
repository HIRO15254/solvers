#!/usr/bin/env python3
"""Mix two class profiles of the same tree seat by seat.

usage: swap_profile.py A.profile.json B.profile.json OUT_DIR SET [SET ...]

SET is a comma-separated list of seat names (for example `UTG` or `UTG,CO,SB`), `none`, `all`, or
`not:` followed by a list (the complement). The seats in SET take their Preflop strategy from B and
the others from A. The output is OUT_DIR/<SET with `,` and `:` replaced by `-`>.profile.json.
Seat indices follow the profile's `actor` field (0 = BTN, 1 = SB, 2 = BB, then the other positions in
Preflop order), read from --seats (default: the six-max names).
"""
import argparse
import json
from pathlib import Path


def parse_set(text, seats):
    if text == "none":
        return set()
    if text == "all":
        return set(range(len(seats)))
    complement = text.startswith("not:")
    names = text[4:].split(",") if complement else text.split(",")
    chosen = {seats.index(name) for name in names}
    return set(range(len(seats))) - chosen if complement else chosen


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("a", type=Path)
    parser.add_argument("b", type=Path)
    parser.add_argument("out_dir", type=Path)
    parser.add_argument("sets", nargs="+")
    parser.add_argument("--seats", default="BTN,SB,BB,UTG,HJ,CO")
    args = parser.parse_args()
    seats = args.seats.split(",")
    a = json.loads(args.a.read_text(encoding="utf-8"))
    b = json.loads(args.b.read_text(encoding="utf-8"))
    if (a["format"], a["version"]) != (b["format"], b["version"]) or len(a["nodes"]) != len(b["nodes"]):
        raise SystemExit("profiles differ in format or node count")
    for x, y in zip(a["nodes"], b["nodes"]):
        if (x["path"], x["actor"], x["actions"]) != (y["path"], y["actor"], y["actions"]):
            raise SystemExit(f"profiles differ at node {x['path']}")
    args.out_dir.mkdir(parents=True, exist_ok=True)
    for text in args.sets:
        chosen = parse_set(text, seats)
        nodes = [y if int(x["actor"]) in chosen else x for x, y in zip(a["nodes"], b["nodes"])]
        out = args.out_dir / (text.replace(",", "-").replace(":", "-") + ".profile.json")
        out.write_text(json.dumps({"format": a["format"], "version": a["version"], "nodes": nodes}), encoding="utf-8")
        taken = sum(1 for x in a["nodes"] if int(x["actor"]) in chosen)
        print(f"{out.name}: {taken} of {len(nodes)} nodes from B")


if __name__ == "__main__":
    main()
