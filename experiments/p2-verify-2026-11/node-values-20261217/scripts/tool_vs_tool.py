"""usage: python tool_vs_tool.py A.json B.json -- difference of the tool's values between two dumps."""
import json, sys
a = json.load(open(sys.argv[1])); b = json.load(open(sys.argv[2]))
bn = {tuple(n["path"]): n for n in b["nodes"]}
n = 0; s = 0.0; m = 0.0; ws = 0.0; wt = 0.0
for x in a["nodes"]:
    y = bn[tuple(x["path"])]
    for c in range(169):
        if any(v is None for v in x["ev"][c]) or any(v is None for v in y["ev"][c]):
            continue
        for k, (u, v) in enumerate(zip(x["ev"][c], y["ev"][c])):
            if k == x["baseline"]:
                continue  # zero in both dumps by construction
            d = abs(u - v); n += 1; s += d; m = max(m, d); ws += x["w"][c] * d; wt += x["w"][c]
print("values (baseline action excluded)", n, "max", m, "mean", s / n, "reach-weighted mean", ws / wt)
