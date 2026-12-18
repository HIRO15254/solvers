#!/usr/bin/env python3
"""Decision-reaching error of a Preflop solution, from `node_ev_all` dumps.

usage: decision_error.py A.json [--other B.json] [--leaf-error srp=2.09,3bet=4.27,4bet=3.83,5bet=1.63]
           [--min-reach 1e-3] [--lines FILE] [--top 20] [--json OUT]

A.json and B.json are outputs of the example `node_ev_all` for two solutions of the same tree (two
seeds). Everything is about solution A; B is only used for the seed error and the calibration.

Per decision node n and class c (w(n, c) > 0, at least two actions):
- q_a: EV of action a minus the baseline action (bb per combo); a1, a2: A's best and second action;
- g = q_a1 - q_a2 (the gap);
- delta = g - (q_a1 - q_a2 in B): the seed difference of the gap. s_seed is the w-weighted RMS of delta
  over the group of the node (the number of raises before it), a lower bound of the total error.
  s_seed_bin is 1.4826 * the w-weighted median of |delta| over the rows of the same group and gap bin
  (GAP_EDGES): the RMS is dominated by actions far from the best one, whose EV differs widely between
  seeds, so it overstates the error of close decisions (see the calibration tables);
- leaf error of one action: e_a = sum over bands of A_band / 100 * flop_pot[c][a][band], where A_band
  is the class-level L1 - P1 error in percent of the flop pot given by --leaf-error and flop_pot is
  the expected flop pot reached through an L1 leaf after the action (0 for fold). For the gap:
  s_leaf_ind = sqrt(e_a1^2 + e_a2^2) (independent), s_leaf_cor = |e_a1 - e_a2| (fully correlated);
- for each s: P(flip) = Phi(-g / s), expected loss = s * phi(g / s) - g * Phi(-g / s) (bb per combo).
Sums use w, the probability per hand dealt that the actor is at n holding c, so `loss` is bb/100.

--min-reach keeps the nodes whose reach (sum of w) is at least that; --lines FILE instead keeps the
nodes on the `;`-separated lines of FILE (labels joined by `/`) and their prefixes.
"""
import argparse
import json
import math
from pathlib import Path

GROUPS = ["open", "vs open", "vs 3bet", "vs 4bet+"]
KINDS = ["seed", "seed_bin", "leaf_ind", "leaf_cor"]
GAP_EDGES = [0.02, 0.05, 0.1, 0.2, 0.5, 1, 3]  # bb; the bins of s_seed_bin


def cdf(x):
    return 0.5 * math.erfc(-x / math.sqrt(2))


def flip(g, s):
    if s <= 0:
        return (0.5 if g == 0 else 0.0), 0.0
    z = g / s
    p = cdf(-z)
    return p, s * math.exp(-0.5 * z * z) / math.sqrt(2 * math.pi) - g * p


def quantiles(pairs, points):
    """Weighted quantiles of (value, weight) pairs."""
    pairs = sorted(pairs)
    total = sum(w for _, w in pairs)
    out, acc, i = [], 0.0, 0
    for point in points:
        while i < len(pairs) - 1 and acc + pairs[i][1] < point * total:
            acc += pairs[i][1]
            i += 1
        out.append(pairs[i][0] if pairs else float("nan"))
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("a", type=Path)
    parser.add_argument("--other", type=Path)
    parser.add_argument("--leaf-error", default="srp=2.09,3bet=4.27,4bet=3.83,5bet=1.63")
    parser.add_argument("--min-reach", type=float, default=1e-3)
    parser.add_argument("--lines", type=Path)
    parser.add_argument("--top", type=int, default=20)
    parser.add_argument("--json", type=Path)
    parser.add_argument("--hide-sizes", action="store_true",
                        help="print action labels without amounts (`raise-to:N` becomes `raise`), for trees whose sizes are local-only")
    args = parser.parse_args()

    def shown(label):
        return label.split(":")[0].replace("raise-to", "raise") + (":all-in" if label.endswith(":all-in") else "") \
            if args.hide_sizes else label

    a = json.loads(args.a.read_text(encoding="utf-8"))
    assert a["format"] == "p2-node-ev-all"
    other = {}
    if args.other:
        b = json.loads(args.other.read_text(encoding="utf-8"))
        assert b["classes"] == a["classes"]
        other = {tuple(node["path"]): node for node in b["nodes"]}
    errors = dict(item.split("=") for item in args.leaf_error.split(","))
    band_error = [float(errors[band]) / 100 for band in a["bands"]]
    keep = None
    if args.lines:
        keep = set()
        for line in args.lines.read_text(encoding="utf-8").replace("\n", ";").split(";"):
            labels = [label for label in line.strip().split("/") if label]
            keep.update(tuple(labels[:i]) for i in range(len(labels) + 1))

    all_mass = sum(node["reach"] for node in a["nodes"])
    rows = []  # one per (node, class)
    for node in a["nodes"]:
        path = tuple(node["path"])
        if (keep is not None and path not in keep) or (keep is None and node["reach"] < args.min_reach):
            continue
        if len(node["actions"]) < 2:
            continue
        group = GROUPS[min(sum(label.startswith("raise-to:") for label in path), 3)]
        twin = other.get(path)
        for c, w in enumerate(node["w"]):
            q = node["ev"][c]
            if w <= 0 or q[0] is None:
                continue
            ranked = sorted(range(len(q)), key=lambda i: -q[i])
            a1, a2 = ranked[0], ranked[1]
            gap = q[a1] - q[a2]
            leaf = [sum(e * pot for e, pot in zip(band_error, node["flop_pot"][c][i])) for i in (a1, a2)]
            item = {"node": node["node"], "path": "/".join(map(shown, path)), "class": a["classes"][c], "group": group,
                    "w": w, "best": shown(node["actions"][a1]), "second": shown(node["actions"][a2]), "gap": gap,
                    "s_leaf_ind": math.hypot(*leaf), "s_leaf_cor": abs(leaf[0] - leaf[1])}
            if twin is not None and twin["ev"][c][0] is not None:
                qb = twin["ev"][c]
                item["delta"] = gap - (qb[a1] - qb[a2])
                item["flipped_pair"] = qb[a1] < qb[a2]
                item["regret_in_other"] = max(qb) - qb[a1]
                item["flipped_argmax"] = max(range(len(qb)), key=lambda i: qb[i]) != a1
            rows.append(item)

    covered = sum(r["w"] for r in rows)
    s_seed = {}
    for group in GROUPS + ["all"]:
        chosen = [r for r in rows if "delta" in r and group in (r["group"], "all")]
        weight = sum(r["w"] for r in chosen)
        s_seed[group] = math.sqrt(sum(r["w"] * r["delta"] ** 2 for r in chosen) / weight) if weight else None
    # s_seed_bin: 1.4826 * weighted median of |delta| among the rows of the same group and gap bin.
    s_bin = {}
    for r in rows:
        if "delta" in r:
            r["bin"] = sum(r["gap"] >= edge for edge in GAP_EDGES)
            s_bin.setdefault((r["group"], r["bin"]), []).append((abs(r["delta"]), r["w"]))
    s_bin = {key: 1.4826 * quantiles(pairs, [0.5])[0] for key, pairs in s_bin.items()}
    for r in rows:
        r["s_seed"] = s_seed[r["group"]] if "delta" in r else None
        r["s_seed_bin"] = s_bin[(r["group"], r["bin"])] if "delta" in r else None
        for kind in KINDS:
            s = r["s_" + kind]
            if s is not None:
                r["p_" + kind], r["loss_" + kind] = flip(r["gap"], s)

    print(f"decision nodes: {len({r['node'] for r in rows})}, (node, class) rows: {len(rows)}, "
          f"coverage: {100 * covered / all_mass:.2f}% of the decisions in the dump "
          f"({100 * covered:.1f} of {100 * all_mass:.1f} decisions per 100 hands; dump min_reach {a['min_reach']})")
    print(f"leaf error (% of the flop pot): {dict(zip(a['bands'], [100 * e for e in band_error]))}\n")
    summary = {}
    print("|group|decisions /100 hands|gap p10|p25|p50|p75|p90|share gap<0.01|<0.05|<0.2 bb|s_seed (bb)|")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for group in GROUPS + ["all"]:
        chosen = [r for r in rows if group in (r["group"], "all")]
        weight = sum(r["w"] for r in chosen)
        if not weight:
            continue
        q = quantiles([(r["gap"], r["w"]) for r in chosen], [0.1, 0.25, 0.5, 0.75, 0.9])
        small = [sum(r["w"] for r in chosen if r["gap"] < limit) / weight for limit in (0.01, 0.05, 0.2)]
        summary[group] = {"decisions_per_100": 100 * weight, "gap_quantiles": q, "share_gap_below": small,
                          "s_seed": s_seed[group]}
        print(f"|{group}|{100 * weight:.1f}|" + "|".join(f"{x:.4f}" for x in q) + "|"
              + "|".join(f"{100 * x:.1f}%" for x in small) + "|"
              + (f"{s_seed[group]:.4f}" if s_seed[group] is not None else "—") + "|")
    if any("delta" in r for r in rows):
        print("\n### observed between the two solutions\n")
        print("|group|A's two best swap in B|B's argmax differs|regret of A's best action by B's EVs (bb/100)|")
        print("|---|---:|---:|---:|")
        for group in GROUPS + ["all"]:
            chosen = [r for r in rows if group in (r["group"], "all") and "delta" in r]
            weight = sum(r["w"] for r in chosen)
            if not weight:
                continue
            cells = [sum(r["w"] * r[key] for r in chosen) for key in ("flipped_pair", "flipped_argmax", "regret_in_other")]
            summary[group]["observed"] = {"flipped_pair": cells[0] / weight, "flipped_argmax": cells[1] / weight,
                                          "regret_in_other_bb_per_100": 100 * cells[2]}
            print(f"|{group}|{100 * cells[0] / weight:.2f}%|{100 * cells[1] / weight:.2f}%|{100 * cells[2]:.4f}|")
    for kind in KINDS:
        if not any("p_" + kind in r for r in rows):
            continue
        print(f"\n### s = s_{kind}\n")
        print("|group|share P(flip)>0.1|share P(flip)>0.3|mean s (bb)|expected loss (bb/100)|")
        print("|---|---:|---:|---:|---:|")
        for group in GROUPS + ["all"]:
            chosen = [r for r in rows if group in (r["group"], "all") and "p_" + kind in r]
            weight = sum(r["w"] for r in chosen)
            if not weight:
                continue
            shares = [sum(r["w"] for r in chosen if r["p_" + kind] > limit) / weight for limit in (0.1, 0.3)]
            loss = 100 * sum(r["w"] * r["loss_" + kind] for r in chosen)
            mean_s = sum(r["w"] * r["s_" + kind] for r in chosen) / weight
            summary[group][kind] = {"share_p_above_0.1": shares[0], "share_p_above_0.3": shares[1],
                                    "mean_s": mean_s, "loss_bb_per_100": loss}
            print(f"|{group}|{100 * shares[0]:.1f}%|{100 * shares[1]:.1f}%|{mean_s:.4f}|{loss:.4f}|")
        print(f"\n上位{args.top}（w × loss）\n")
        print("|line|class|best / second|w (/100 hands)|gap (bb)|s (bb)|P(flip)|loss (bb/100)|")
        print("|---|---|---|---:|---:|---:|---:|---:|")
        top = sorted((r for r in rows if "p_" + kind in r), key=lambda r: -r["w"] * r["loss_" + kind])[:args.top]
        for r in top:
            print(f"|{r['path'] or '(root)'}|{r['class']}|{r['best']} / {r['second']}|{100 * r['w']:.4f}|{r['gap']:.4f}|"
                  f"{r['s_' + kind]:.4f}|{r['p_' + kind]:.3f}|{100 * r['w'] * r['loss_' + kind]:.5f}|")
        summary.setdefault("top", {})[kind] = top
    print("\n### expected loss (bb/100) by gap bin, all groups\n")
    kinds = [kind for kind in KINDS if any("p_" + kind in r for r in rows)]
    print("|gap (bb)|decisions /100 hands|" + "|".join("s_" + kind for kind in kinds) + "|")
    print("|---|---:|" + "---:|" * len(kinds))
    by_gap = []
    for i, (low, high) in enumerate(zip([0] + GAP_EDGES, GAP_EDGES + [math.inf])):
        chosen = [r for r in rows if low <= r["gap"] < high]
        losses = [100 * sum(r["w"] * r.get("loss_" + kind, 0.0) for r in chosen) for kind in kinds]
        by_gap.append({"gap": [low, None if high == math.inf else high],
                       "decisions_per_100": 100 * sum(r["w"] for r in chosen), "loss": dict(zip(kinds, losses))})
        print(f"|{low}–{'' if high == math.inf else high}|{100 * sum(r['w'] for r in chosen):.1f}|"
              + "|".join(f"{x:.4f}" for x in losses) + "|")
    summary["loss_by_gap"] = by_gap
    for kind in ("seed", "seed_bin"):
        if not any("delta" in r for r in rows):
            break
        print(f"\n### calibration of s_{kind} (A against B)\n")
        print("|predicted P(flip) bin|decisions /100 hands|mean predicted|A's two best swap in B|B's argmax differs|")
        print("|---|---:|---:|---:|---:|")
        edges = [0, 0.02, 0.05, 0.1, 0.2, 0.3, 0.4, 0.5000001]
        calibration = []
        for low, high in list(zip(edges, edges[1:])) + [(0, 0.5000001)]:
            chosen = [r for r in rows if "delta" in r and low <= r["p_" + kind] < high]
            weight = sum(r["w"] for r in chosen)
            if not weight:
                continue
            cells = [sum(r["w"] * r[key] for r in chosen) / weight for key in ("p_" + kind, "flipped_pair", "flipped_argmax")]
            calibration.append({"bin": [low, min(high, 0.5)], "decisions_per_100": 100 * weight, "predicted": cells[0],
                                "flipped_pair": cells[1], "flipped_argmax": cells[2]})
            print(f"|{low:.2f}–{min(high, 0.5):.2f}|{100 * weight:.1f}|{100 * cells[0]:.1f}%|{100 * cells[1]:.1f}%|{100 * cells[2]:.1f}%|")
        summary["calibration_" + kind] = calibration
    if s_bin:
        print("\n### s_seed_bin (bb) by group and gap bin\n")
        print("|group|" + "|".join(f"gap < {edge}" for edge in GAP_EDGES) + f"|gap ≥ {GAP_EDGES[-1]}|")
        print("|---|" + "---:|" * (len(GAP_EDGES) + 1))
        for group in GROUPS:
            print(f"|{group}|" + "|".join(f"{s_bin[(group, i)]:.4f}" if (group, i) in s_bin else "—"
                                          for i in range(len(GAP_EDGES) + 1)) + "|")
        summary["s_seed_bin"] = {f"{group}|{i}": value for (group, i), value in s_bin.items()}
    if args.json:
        args.json.write_text(json.dumps({"a": str(args.a), "other": str(args.other), "leaf_error": args.leaf_error,
                                         "min_reach": args.min_reach, "coverage": covered / all_mass,
                                         "summary": summary}, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
