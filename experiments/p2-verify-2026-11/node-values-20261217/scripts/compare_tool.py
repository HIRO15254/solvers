"""Compare the action values stored in a product solution with the experimental tool node_ev_cards.

usage: python compare_tool.py SOLVERS_EXE RUN_DIR TOOL_JSON

The tool reports, per class and action, the action value minus the baseline action's value (fold when
available, else action 0), each divided by the opponents' mass at the node. The product stores each action's
value divided by that action's own mass. Both are compared as differences from the baseline action.
"""
import collections
import json
import math
import subprocess
import sys

exe, run, tool_path = sys.argv[1:4]
sol = run + "/solution.mwsol"


def j(*args):
    r = subprocess.run([exe, *args], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(r.stderr[-2000:])
    return json.loads(r.stdout)


tool = json.load(open(tool_path))
classes = tool["classes"]
by_path = {tuple(n["path"]): n for n in tool["nodes"]}

# Walk the product tree and pair every action node with the tool's node of the same action path.
pairs = []  # (history, tool node)
level = [("", ())]
while level:
    rows = {}
    for i in range(0, len(level), 100):
        args = ["export", sol, "tree"]
        for h, _ in level[i : i + 100]:
            args += ["--node", h or "root"]
        for row in j(*args):
            rows[row["history"]] = row
    nxt = []
    for h, path in level:
        row = rows[h]
        if row["kind"] != "action":
            continue
        t = by_path.get(path)
        if t is None:
            continue  # the tool skips nodes nobody reaches
        assert len(t["actions"]) == len(row["actions"]), (h, t["actions"], row["actions"])
        pairs.append((h, row, t))
        for i, (child, kind) in enumerate(zip(row["children"], row["child_kinds"])):
            if kind == "action":
                nxt.append((child, path + (t["actions"][i],)))
    level = nxt

n_nodes = n_classes = n_values = 0
max_d = sum_d = 0.0
max_rel = 0.0
weighted = weight_total = 0.0
worst = None
max_strategy = 0.0
hist = collections.Counter()
for i in range(0, len(pairs), 50):
    chunk = pairs[i : i + 50]
    args = ["export", sol, "ev"]
    sargs = ["export", sol, "strategy"]
    for h, _, _ in chunk:
        args += ["--node", h or "root"]
        sargs += ["--node", h or "root"]
    ev = collections.defaultdict(dict)
    for r in j(*args):
        if r["action_ev"]:
            ev[r["history"]][r["class"]] = r["action_ev"]
    strat = {(r["history"], r["class"]): r["probabilities"] for r in j(*sargs)}
    for h, row, t in chunk:
        base = t["baseline"]
        n_nodes += 1
        for c, name in enumerate(classes):
            values = ev[h].get(name)
            tv = t["ev"][c]
            if values is None or any(v is None for v in tv):
                continue
            n_classes += 1
            if (h, name) in strat:
                max_strategy = max(max_strategy, max(abs(p - q) for p, q in zip(strat[(h, name)], t["strategy"][c])))
            for a, v in enumerate(values):
                if a == base:
                    continue  # zero on both sides by construction
                d = abs((v - values[base]) - tv[a])
                n_values += 1
                sum_d += d
                weighted += t["w"][c] * d
                weight_total += t["w"][c]
                hist[min(int(-math.log10(d)), 99) if d > 0 else 99] += 1
                if d > max_d:
                    max_d = d
                    worst = (h or "root", name, row["actions"][a], v - values[base], tv[a], t["w"][c])
print("action nodes paired with the tool:", n_nodes, "of", len(tool["nodes"]), "tool nodes")
print("classes compared:", n_classes, "values compared (baseline action excluded):", n_values)
print("largest strategy difference (stored u16 against the tool's profile):", max_strategy)
print("difference of (action value - baseline value), product against tool:")
print("  max", max_d, " mean", sum_d / max(n_values, 1), " reach-weighted mean", weighted / max(weight_total, 1e-300))
print("  worst:", worst)
print("  count by size (key k: 10^-(k+1) < d <= 10^-k; 99: no difference):", {k: hist[k] for k in sorted(hist)})
