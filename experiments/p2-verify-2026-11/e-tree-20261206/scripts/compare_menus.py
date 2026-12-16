#!/usr/bin/env python3
"""Compare the menus of the Preflop solver's flop approximation with the HU Postflop solver's tree of one line.

usage: python compare_menus.py P1_TREE.json P2_DUMP.txt [--bb-chips 1000]

P1_TREE.json is `solvers tree CONFIG --node all --format json` of the line's P1 config, P2_DUMP.txt the output of
`l1_leaf_diag ... --line LINE --dump strategy` on a training of the same line. The rules have no board
predicates, so a menu depends only on the betting so far: each P1 history is reduced to its betting (dealt cards
dropped) and every P2 decision node must find the same betting with the same actions. Amounts are compared in
chips (P1 prints BB to 0.001). Exit 1 on any P2 node that is missing in P1 or offers other actions.

HU Postflop solver builds the tree on the smaller stack, while the Preflop solver's all-in is the actor's own
stack. P2 amounts are therefore capped at the smaller stack's street total before the comparison: the cap is the
largest bet of the P1 root menu (every e-tree menu offers all-in) less what each player put in on earlier streets.
"""
import argparse
import json
import re


def p1_key(history, bb):
    steps = []
    for token in re.findall(r"\[[^\]]*\]|x|c|f|r[0-9.]+", history):
        if token.startswith("["):
            continue
        steps.append(("r", round(float(token[1:]) * bb)) if token.startswith("r") else (token, None))
    return tuple(steps)


def p1_action(label, bb):
    if label in ("check", "call", "fold"):
        return {"check": "x", "call": "c", "fold": "f"}[label], None
    return "r", round(float(label.split()[-1]) * bb)


def p2_step(label):
    name = label.split(":")[0]
    if name in ("check", "call", "fold"):
        return {"check": "x", "call": "c", "fold": "f"}[name], None
    if name in ("bet-to", "raise-to"):
        return "r", int(label.split(":")[1])
    raise ValueError(f"unknown P2 action {label!r}")


def p2_betting(steps, behind):
    """Cap each P2 target at the smaller stack: `behind` chips at the flop, less earlier streets."""
    capped, spent, bet, checks = [], 0, 0, 0
    for kind, amount in steps:
        cap = behind - spent
        if kind == "r":
            bet = min(amount, cap)
            capped.append(("r", bet))
            continue
        capped.append((kind, None))
        checks = checks + 1 if kind == "x" else 0
        if kind == "c" or checks == 2:
            spent, bet, checks = spent + bet, 0, 0
    return capped, behind - spent


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("p1")
    ap.add_argument("p2")
    ap.add_argument("--bb-chips", type=int, default=1000)
    a = ap.parse_args()
    menus = {}
    for row in json.load(open(a.p1, encoding="utf-8")):
        if row["kind"] != "action":
            continue
        key = p1_key(row["history"], a.bb_chips)
        menu = frozenset(p1_action(x, a.bb_chips) for x in row["actions"])
        if menus.setdefault(key, menu) != menu:
            raise SystemExit(f"P1 menus differ by board at {row['history']}")
    behind = max(amount for kind, amount in menus[()] if kind == "r")
    seen, bad = 0, []
    pattern = re.compile(r"^node \d+ path (.*) actions (\S+)$")
    for line in open(a.p2, encoding="utf-8"):
        m = pattern.match(line.strip())
        if not m:
            continue
        path = m.group(1)
        steps = [] if path == "" else [p2_step(x) for x in path.split("/")]
        key, cap = p2_betting(steps, behind)
        key = tuple(key)
        menu = frozenset((kind, None if amount is None else min(amount, cap))
                         for kind, amount in (p2_step(x) for x in m.group(2).split("|")))
        seen += 1
        if menus.get(key) != menu:
            bad.append((path, sorted(menu, key=str), sorted(menus.get(key, ()), key=str)))
    print(f"P2 decision nodes: {seen}; P1 bettings: {len(menus)}; differing: {len(bad)}")
    for row in bad[:20]:
        print(*row)
    raise SystemExit(1 if bad or not seen else 0)


if __name__ == "__main__":
    main()
