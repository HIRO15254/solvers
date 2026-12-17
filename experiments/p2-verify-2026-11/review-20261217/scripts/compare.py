"""Compare two solves of one config: decision frequencies and per-class strategies.

usage: python compare.py SOLVERS BEFORE_RUN AFTER_RUN

Each decision is weighted by the probability that a hand reaches it under the AFTER
strategy (the product of the actors' overall action frequencies on the way; cards are not
removed). Inside a decision, a class is weighted by its combinations times the acting
seat's own reach weight in the AFTER solution.
"""
import json
import subprocess
import sys

exe, before, after = sys.argv[1:4]
COMBOS = lambda c: 6 if len(c) == 2 else (4 if c.endswith("s") else 12)


def run(args):
    r = subprocess.run([exe] + args, capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"FAILED {args}\n{r.stderr[-2000:]}")
    return json.loads(r.stdout)


def export(sol, view, nodes):
    rows = []
    for i in range(0, len(nodes), 150):
        args = ["export", sol, view]
        for n in nodes[i : i + 150]:
            args += ["--node", n or "root"]
        rows += run(args)
    return rows


def load(run_dir):
    sol = run_dir + "/solution.mwsol"
    tree, level = {}, [""]
    while level:
        nxt = []
        for row in export(sol, "tree", level):
            if row.get("kind") != "action":
                continue
            tree[row["history"]] = row
            nxt += [c for c, k in zip(row["children"], row["child_kinds"]) if k == "action"]
        level = nxt
    stored = [h for h, row in tree.items() if row.get("stored")]
    freq = {}
    for row in export(sol, "actions", stored):
        freq.setdefault(row["history"], []).append(row["frequency"])
    cells = {}
    for row in export(sol, "strategy", stored):
        cells[(row["history"], row["class"])] = (row["probabilities"], row["weight"])
    return tree, freq, cells


tree, fa, ca = load(after)
_, fb, cb = load(before)
reach = {"": 1.0}
order = sorted(tree, key=len)
for h in order:
    row = tree[h]
    for child, kind, f in zip(row["children"], row["child_kinds"], fa.get(h, [0.0] * len(row["children"]))):
        if kind == "action":
            reach[child] = reach.get(h, 0.0) * f

total, weight, worst = 0.0, 0.0, []
for h in order:
    if h not in fa or h not in fb:
        continue
    num = den = 0.0
    for (hist, combo), (p, w) in ca.items():
        if hist != h or (hist, combo) not in cb:
            continue
        q = cb[(hist, combo)][0]
        m = COMBOS(combo) * (w or 0.0)
        num += m * 0.5 * sum(abs(x - y) for x, y in zip(p, q))
        den += m
    if den == 0.0:
        continue
    tv = num / den
    shift = max(abs(x - y) for x, y in zip(fa[h], fb[h]))
    total += reach[h] * tv
    weight += reach[h]
    worst.append((reach[h], h, tree[h]["actor"], tv, shift, fb[h], fa[h]))

print(f"decisions compared: {len(worst)}")
print(f"reach-weighted mean per-class strategy distance: {total / weight:.4f}")
big = [x for x in worst if x[0] >= 0.01]
print(f"decisions reached by 1% of hands or more: {len(big)}")
print(f"  largest per-class distance among them: {max(x[3] for x in big):.4f}")
print(f"  largest shift of an overall action frequency among them: {max(x[4] for x in big):.4f}")
print("reach, history, actor, per-class distance, largest frequency shift, before, after")
for r, h, actor, tv, shift, b, a in sorted(big, reverse=True)[:12]:
    print(f"  {r:.3f} {h or 'root'!s:8} {actor:4} {tv:.4f} {shift:.4f} {[round(x, 3) for x in b]} {[round(x, 3) for x in a]}")
