"""Sanity checks of stored action values on a solved guard game.
usage: python nvcheck.py EXE RUN_DIR"""
import json, subprocess, sys, collections
exe, run = sys.argv[1], sys.argv[2]
sol = run + "/solution.mwsol"
def j(*a):
    r = subprocess.run([exe, *a], capture_output=True, text=True)
    if r.returncode: raise SystemExit(r.stderr[-2000:])
    return json.loads(r.stdout)
summary = j("export", sol, "summary")
print("summary.action_ev", summary.get("action_ev"), "unit", summary.get("utility_unit"), "seats", [(s.get("seat"), s.get("profile_ev")) for s in summary.get("seats", [])])
# walk all action nodes
level, nodes = [""], []
while level:
    nxt = []
    for i in range(0, len(level), 100):
        args = ["export", sol, "tree"]
        for n in level[i:i+100]: args += ["--node", n or "root"]
        for row in j(*args):
            if row["kind"] != "action": continue
            nodes.append(row)
            for child, kind in zip(row["children"], row["child_kinds"]):
                if kind == "action": nxt.append(child)
    level = nxt
print("action nodes", len(nodes))
def combos(label):
    return 6 if label[0] == label[1] else (4 if label.endswith("s") else 12)
pairs = with_values = 0
fold_spread = 0.0
fold_values = collections.Counter()
maxdiff_ev = 0.0
root_num = root_den = 0.0
bad = []
for i in range(0, len(nodes), 60):
    chunk = nodes[i:i+60]
    args = ["export", sol, "ev"]
    for n in chunk: args += ["--node", n["history"] or "root"]
    rows = j(*args)
    by = collections.defaultdict(list)
    for r in rows: by[r["history"]].append(r)
    sargs = ["export", sol, "strategy"]
    for n in chunk: sargs += ["--node", n["history"] or "root"]
    strat = {(r["history"], r["class"]): r["probabilities"] for r in j(*sargs)}
    for n in chunk:
        rs = by[n["history"]]
        acts = n["actions"]
        fi = acts.index("fold") if "fold" in acts else None
        folds = []
        for r in rs:
            if r["seat"] != n["actor"]:
                if r["ev"] is not None or r["action_ev"] != []: bad.append(("non-actor has value", n["history"], r["seat"], r["class"]))
                continue
            key = (n["history"], r["class"])
            if key in strat: pairs += 1
            if not r["action_ev"]:
                if r["ev"] is not None: bad.append(("ev without action_ev", key))
                continue
            with_values += 1
            if key not in strat: bad.append(("values without strategy", key)); continue
            if len(r["action_ev"]) != len(acts): bad.append(("length", key)); continue
            ev = sum(p * v for p, v in zip(strat[key], r["action_ev"]))
            maxdiff_ev = max(maxdiff_ev, abs(ev - r["ev"]))
            if fi is not None: folds.append(r["action_ev"][fi])
            if n["history"] == "" and r["weight"] is not None:
                w = combos(r["class"]) * r["weight"]
                root_num += w * r["ev"]; root_den += w
        if folds:
            fold_spread = max(fold_spread, max(folds) - min(folds))
            fold_values[round(folds[0], 6)] += 1
print("stored (node, class) pairs", pairs, "with values", with_values)
print("max |ev - sum p*action_ev|", maxdiff_ev)
print("largest spread of the fold value across classes within a node", fold_spread)
print("fold values (value: nodes)", dict(sorted(fold_values.items())))
print("root actor weighted mean ev", root_num / root_den if root_den else None)
print("problems", bad[:10], len(bad))
