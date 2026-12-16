#!/usr/bin/env python3
"""Check a P1 tree of the e tree node by node: 50% is offered exactly where `e` is above 100% of the pot.

usage: solvers tree CONFIG --node all --format json > TREE.json
       python check_menus.py TREE.json

For a bet, `e` is the bet that is neither 50% of the pot nor all-in (all-in itself when `e` reached the stack).
For a raise, the node faces one bet b with no own wager on the street (a street holds two aggressions), so the
pot after calling is pot + b, the 50% raise is to b + (pot + b) / 2 and `e` is measured as (to - b) / (pot + b).
The raise rules use facing_pct buckets (e_tree.WIDTH), so a raise within NEAR of 100% may fall on either side;
those are counted apart. Any other disagreement is an error (exit 1).
"""
import json
import re
import sys
from collections import Counter

TOL = 0.0015  # amounts are printed to 0.001 BB
NEAR = 0.03


def amount(action):
    return float(action.split()[-1])


def main():
    rows = json.load(open(sys.argv[1], encoding="utf-8"))
    tally, near, bad = Counter(), [], []
    for r in rows:
        if r["kind"] != "action":
            continue
        pot = r["pot"]
        bets = [amount(a) for a in r["actions"] if a.startswith("bet ")]
        raises = [amount(a) for a in r["actions"] if a.startswith("raise ")]
        if bets:
            kind, sizes, faced, base = "bet", bets, 0.0, pot
        elif raises:
            m = re.search(r"r([0-9.]+)$", r["history"].rsplit("]", 1)[-1])
            kind, sizes, faced = "raise", raises, float(m.group(1))
            base = pot + faced
        else:
            continue
        allin = max(sizes)
        half = round(faced + 0.5 * base, 3)
        has_half = any(abs(x - half) <= TOL for x in sizes if x != allin)
        e = [x for x in sizes if x != allin and abs(x - half) > TOL]
        frac = ((e[0] if e else allin) - faced) / base
        want = frac > 1
        tally[(kind, r["street"], "50% offered" if has_half else "no 50%")] += 1
        if want != has_half:
            (near if kind == "raise" and abs(frac - 1) <= NEAR else bad).append(
                (r["history"], r["street"], pot, r["actions"], round(frac, 4)))
    for key, count in sorted(tally.items()):
        print(*key, count)
    print(f"raises within {NEAR:.0%} of the line on the other side: {len(near)}")
    print(f"errors: {len(bad)}")
    for row in bad[:20]:
        print(*row)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
