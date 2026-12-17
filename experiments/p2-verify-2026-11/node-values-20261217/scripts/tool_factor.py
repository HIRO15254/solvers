"""usage: python factor.py EXE RUN TOOL_JSON -- ratio of the tool's value differences to the product's."""
import collections, json, subprocess, sys
exe, run, tool_path = sys.argv[1:4]
sol = run + "/solution.mwsol"
def j(*a):
    r = subprocess.run([exe, *a], capture_output=True, text=True)
    if r.returncode: raise SystemExit(r.stderr[-2000:])
    return json.loads(r.stdout)
tool = json.load(open(tool_path)); classes = tool["classes"]
by_path = {tuple(n["path"]): n for n in tool["nodes"]}
pairs = []; level = [("", ())]
while level:
    rows = {}
    for i in range(0, len(level), 100):
        a = ["export", sol, "tree"]
        for h, _ in level[i:i+100]: a += ["--node", h or "root"]
        for row in j(*a): rows[row["history"]] = row
    nxt = []
    for h, path in level:
        row = rows[h]
        if row["kind"] != "action": continue
        t = by_path.get(path)
        if t is None: continue
        pairs.append((h, row, t))
        for i, (child, kind) in enumerate(zip(row["children"], row["child_kinds"])):
            if kind == "action": nxt.append((child, path + (t["actions"][i],)))
    level = nxt
items = []  # (|ratio-1|, weight, ratio, history, class, action)
for i in range(0, len(pairs), 50):
    chunk = pairs[i:i+50]
    a = ["export", sol, "ev"]
    for h, _, _ in chunk: a += ["--node", h or "root"]
    ev = collections.defaultdict(dict)
    for r in j(*a):
        if r["action_ev"]: ev[r["history"]][r["class"]] = r["action_ev"]
    for h, row, t in chunk:
        base = t["baseline"]
        for c, name in enumerate(classes):
            v = ev[h].get(name); tv = t["ev"][c]
            if v is None or any(x is None for x in tv): continue
            for k in range(len(v)):
                d = v[k] - v[base]
                if abs(d) >= 0.05:
                    r = tv[k] / d
                    items.append((abs(r - 1), t["w"][c] * t["strategy"][c][k], r, h or "root", name, row["actions"][k]))
def wq(items, qs):
    items = sorted(items); tot = sum(w for _, w, *_ in items); out = []; acc = 0.0; it = iter(qs); q = next(it)
    for x in items:
        acc += x[1]
        while acc >= q * tot:
            out.append(x[0]); q = next(it, None)
            if q is None: return out
    return out
print("values with |difference from the baseline| >= 0.05:", len(items))
print("unweighted quantiles of |ratio-1| (50, 90, 99, max):", [sorted(x[0] for x in items)[int(len(items) * q) - 1] for q in (0.5, 0.9, 0.99, 1.0)])
print("weighted by the probability of taking the action (50, 90, 99, 99.9):", wq(items, [0.5, 0.9, 0.99, 0.999]))
ratios = [x[2] for x in items]
print("ratio range:", min(ratios), max(ratios))
top = sorted(items, key=lambda x: -x[1])[:8]
print("most played:", [(h, c, a, round(r, 4), f"{w:.3g}") for _, w, r, h, c, a in top])
