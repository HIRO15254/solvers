"""Compare class profiles of our solve with the captured Preflop nodes of an outside reference solution.

A changed copy of `experiments/p2-method-2026-10/b4s-8h/compare.py` for the reference schema
`gtowizard-icm-preflop-nodes/v1` (see w_ref.py) and the node map that w_tree.py writes.

usage: python w_compare.py --map NODES.json --ends ENDS.json --reference REF.json [REF.json ...]
           [--yardstick EARLIER:LATER] [--values LABEL=NODE_EV.json]... [--nodes N] [--json OUT.json]
           LABEL=PROFILE.json [LABEL=PROFILE.json ...]

Every LABEL names one point of our solve (for example pass1, pass2-1000, final); the same comparison is made for
each. PROFILE.json is a `p2-class-profile`. Nodes are matched by the action sequence through NODES.json; the
reference's actions are mapped to our labels by kind: fold, check, call (with or without all-in), an all-in raise
by its flag, any other raise by its raise-to amount. Where the solver's tree has another raise-to amount than the
reference at a node (its rules could not tell the node from one with another menu), the one raise that is left on
each side is matched and the node is listed as resized. Where the reference's largest raise is not flagged as an
all-in and the one label left on our side is the all-in (a covering stack's raise to the largest live opponent's
stack, which w_tree.py builds as the actor's all-in), the two are matched. Nodes of the map that the solver's tree
lacks are not matched.

Strategy, on the reference's range of the actor (class weight = combos x `range`):
- the overall frequency of each action, ours and the reference's;
- distance: the total variation per class, 0.5 * sum_a |ours - reference|, averaged with those weights;
- by group, weighted by the reference's `line_probability` and as a plain mean. Groups, first match wins:
  after a limp (a call before any raise is in the history), after a cold call (a call of a raise is in the
  history, so three or more players can see the flop), vs all-in (the actor faces an all-in), then by the number
  of raises before the node: open, vs open, vs 3-bet+;
- `--yardstick EARLIER:LATER`: the same distance between two of our own points, on the same ranges and nodes.

Our own line probabilities (per LABEL): the product of the overall action frequencies along a line, each on the
actor's range at its node, ranges of different seats taken as independent (the definition of the reference's
`line_probability`). Reported: the total over the ends of the Preflop betting by kind, over the two-player flops
that the tree plays as a checkdown (ENDS.json `checkdown`), and over the lines that pass a decision of each
source of menu (NODES.json `source`); per reference node, the share of our lines from it that end in such a flop.

EVs (`--values`, the output of the example `node_ev_cards` for the same LABEL; only reference nodes that have EVs,
only actions whose EV is not null, fold = 0 on both sides):
- factor test, decided before any data was seen: fit reference EV = k x our action value over all (node, class,
  non-fold action) points, weight = line probability x class weight share. "One factor fits" when the weighted
  correlation of the two is at least 0.9 and the per-node factors of nodes holding 90% of the weight are within
  15% of the pooled k. The per-node factors and correlations are printed either way.
- loss, only reported as meaningful when the factor fits: what our action choice costs by the reference's own
  per-class EVs, sum_a ours(a) * (max_b EV(b) - EV(a)) over the priced actions, per hand reaching the node, in
  the reference's EV unit; the sum over nodes of line probability x loss; the reference's own strategy scored
  the same way as a check; and our probability on actions the reference gives no EV for.

Python standard library only. The reference and every number measured against it are local-only.
"""
import argparse
import json
import math
from pathlib import Path

RANKS = "AKQJT98765432"
GROUPS = ["open", "vs open", "vs 3-bet+", "vs all-in", "after a cold call", "after a limp"]
UNCAPTURED = ["fold-call", "over-all-in", "nearest", "nearest-twin"]


def our_index(name):
    """Class index of a 169-class name in the profiles' order (pairs on the diagonal, suited above)."""
    a, b = RANKS.index(name[0]), RANKS.index(name[1])
    if len(name) == 2:
        return a * 13 + a
    hi, lo = min(a, b), max(a, b)
    return hi * 13 + lo if name[2] == "s" else lo * 13 + hi


def combos(name):
    return 6 if len(name) == 2 else 4 if name[2] == "s" else 12


COMBOS_BY_INDEX = [6 if i == j else 4 if i < j else 12 for i in range(13) for j in range(13)]


def our_label(action, labels):
    """Our action label for a reference action at a node with these labels, or None."""
    code = action["code"]
    if code == "F":
        return "fold" if "fold" in labels else None
    if code == "X":
        return "check" if "check" in labels else None
    if code == "C":
        return next((x for x in labels if x.startswith("call:")), None)
    if action["all_in"]:
        return next((x for x in labels if x.startswith("raise-to:") and x.endswith(":all-in")), None)
    wanted = f"raise-to:{round(float(code[1:]) * 1000)}"
    return wanted if wanted in labels else None


def group(entry):
    raises, limp, cold = 0, False, False
    for token in entry["tokens"]:
        if token[0] == "R":
            raises += 1
        elif token == "C":
            limp, cold = limp or raises == 0, cold or raises > 0
    if limp:
        return "after a limp"
    if cold:
        return "after a cold call"
    if entry["facing_all_in"]:
        return "vs all-in"
    return GROUPS[min(raises, 2)]


def load_profile(path):
    return {tuple(n["path"]): n for n in json.loads(Path(path).read_text(encoding="utf-8"))["nodes"]}


def load_reference(files):
    """Reference nodes by history; a later file wins. Returns (classes, nodes)."""
    classes, nodes = None, {}
    for name in files:
        document = json.loads(Path(name).read_text(encoding="utf-8"))
        classes = classes or document["classes"]
        assert classes == document["classes"]
        for n in document["nodes"]:
            nodes[tuple(n["history"])] = n
    return classes, nodes


def matched_nodes(classes, reference, entries):
    """One record per reference node that the map knows: labels in the reference's action order, weights."""
    index = [our_index(c) for c in classes]
    base = [combos(c) for c in classes]
    by_history = {tuple(e["reference_history"]): e for e in entries.values()
                  if e["reference_history"] is not None and e["path"] is not None}
    out, missing = [], []
    for history, node in reference.items():
        entry = by_history.get(history)
        labels = [our_label(a, entry["labels"]) for a in node["actions"]] if entry and entry["labels"] else []
        resized = None
        if labels and labels.count(None) == 1:
            j = labels.index(None)
            left = [x for x in entry["labels"] if x not in labels]
            code = node["actions"][j]["code"]
            raises = [float(a["code"][1:]) for a in node["actions"] if a["code"][0] == "R"]
            if (code[0] == "R" and not node["actions"][j]["all_in"] and len(left) == 1
                    and left[0].startswith("raise-to:")):
                if not left[0].endswith(":all-in"):
                    labels[j], resized = left[0], f"{code} as {left[0]}"
                elif float(code[1:]) == max(raises):
                    # A covering stack's raise to the largest live opponent's stack: the reference does not
                    # flag it as an all-in, our tree plays it as the actor's all-in (see w_tree.reference_menu).
                    labels[j] = left[0]
        if not labels or None in labels or sorted(labels) != sorted(entry["labels"]):
            missing.append("-".join(history) or "root")
            continue
        weights = [b * r for b, r in zip(base, node["range"])]
        out.append({
            "history": history, "entry": entry, "node": node, "labels": labels, "index": index,
            "weights": weights, "total": sum(weights), "lp": node["line_probability"], "group": group(entry),
            "theirs": [[a["strategy"][k] for a in node["actions"]] for k in range(len(classes))], "resized": resized,
        })
    return out, missing


def strategy_of(profile, record):
    node = profile[tuple(record["entry"]["path"])]
    columns = [node["actions"].index(x) for x in record["labels"]]
    return [[node["probabilities"][i][col] for col in columns] for i in record["index"]]


def distance(a, b, record):
    total = sum(w * sum(abs(x - y) for x, y in zip(a[k], b[k])) / 2 for k, w in enumerate(record["weights"]) if w)
    return total / record["total"]


def frequencies(a, record):
    return [sum(w * a[k][j] for k, w in enumerate(record["weights"])) / record["total"]
            for j in range(len(record["labels"]))]


def summary(records, key):
    rows = {}
    for g in GROUPS + ["all"]:
        sel = [r for r in records if g in ("all", r["group"])]
        p = sum(r["lp"] for r in sel)
        rows[g] = {"nodes": len(sel), "lp": p,
                   "weighted": sum(r["lp"] * r[key] for r in sel) / p if p else None,
                   "mean": sum(r[key] for r in sel) / len(sel) if sel else None}
    return rows


def own_lines(profile, entries):
    """Our line probability of every decision (by tokens) and of every end of the Preflop betting. A child that
    the map does not hold (a part of the solver's tree that the intended tree lacks) counts as an end."""
    reach = {(): (1.0, {})}
    node_lp, end_lp = {}, {}
    for key in sorted(entries, key=len):
        entry = entries[key]
        if entry["path"] is None:
            continue
        lp, ranges = reach.pop(key)
        node_lp[key] = lp
        node = profile[tuple(entry["path"])]
        assert node["actions"] == entry["labels"], key
        mine = ranges.get(entry["actor"], [1.0] * 169)
        mass = sum(n * r for n, r in zip(COMBOS_BY_INDEX, mine))
        for j, token in enumerate(entry["label_tokens"]):
            after = [r * row[j] for r, row in zip(mine, node["probabilities"])]
            share = sum(n * r for n, r in zip(COMBOS_BY_INDEX, after)) / mass if mass > 0 else 0.0
            child = key + (token,)
            if child in entries and entries[child]["path"] is not None:
                reach[child] = (lp * share, {**ranges, entry["actor"]: after})
            else:
                end_lp[child] = lp * share
    return node_lp, end_lp


def line_report(profile, entries, ends):
    node_lp, end_lp = own_lines(profile, entries)
    kinds = {}
    known = set()
    for end in ends:
        key = tuple(end["tokens"])
        if key in end_lp:
            known.add(key)
            name = end["kind"] + (", checkdown by rule" if end["checkdown"] else "")
            kinds[name] = kinds.get(name, 0.0) + end_lp[key]
    extra = [k for k in end_lp if k not in known]
    if extra:
        kinds["into a part of the solver's tree that the intended tree lacks"] = sum(end_lp[k] for k in extra)
    assert abs(sum(end_lp.values()) - 1) < 1e-6
    through = {}
    for source in UNCAPTURED + ["any uncaptured"]:
        def hit(e):
            return e["source"] in UNCAPTURED if source == "any uncaptured" else e["source"] == source
        through[source] = sum(node_lp[k] for k, e in entries.items()
                              if k in node_lp and hit(e) and not any(hit(entries[k[:i]]) for i in range(len(k))))
    below = dict.fromkeys(node_lp, 0.0)
    for end in ends:
        key = tuple(end["tokens"])
        if end["checkdown"] and key in end_lp:
            for i in range(len(key)):
                below[key[:i]] += end_lp[key]
    share = {k: below[k] / node_lp[k] if node_lp[k] > 0 else 0.0 for k in node_lp}
    return {"ends": kinds, "through": through, "checkdown": sum(v for k, v in kinds.items() if "checkdown" in k),
            "node_lp": node_lp, "checkdown_share": share}


def priced(node):
    """Indices of the reference's actions that carry EVs, or [] when the node has none beyond fold."""
    out = [j for j, a in enumerate(node["actions"])
           if a.get("ev") is not None and any(v is not None for v in a["ev"])]
    return out if any(node["actions"][j]["code"] != "F" for j in out) else []


def correlation(points):
    w = sum(p[0] for p in points)
    mx = sum(p[0] * p[1] for p in points) / w
    my = sum(p[0] * p[2] for p in points) / w
    sxy = sum(p[0] * (p[1] - mx) * (p[2] - my) for p in points)
    sxx = sum(p[0] * (p[1] - mx) ** 2 for p in points)
    syy = sum(p[0] * (p[2] - my) ** 2 for p in points)
    return sxy / math.sqrt(sxx * syy) if sxx > 0 and syy > 0 else float("nan")


def factor(points):
    den = sum(p[0] * p[1] * p[1] for p in points)
    return sum(p[0] * p[1] * p[2] for p in points) / den if den > 0 else float("nan")


def ev_report(records, values, strategy, say):
    """Factor test and loss under the reference's EVs. `values`: node_ev_cards nodes by path."""
    rows, pooled = [], []
    for r in records:
        columns = priced(r["node"])
        if not columns:
            continue
        ours = values.get(tuple(r["entry"]["path"]))
        if ours is None or ours["actions"][ours["baseline"]] != "fold":
            say(f"- {'-'.join(r['history']) or 'root'}: no value dump with a fold baseline, skipped")
            continue
        acts = r["node"]["actions"]
        points = []
        loss = loss_reference = unpriced = 0.0
        for k, w in enumerate(r["weights"]):
            if w == 0:
                continue
            evs = {j: acts[j]["ev"][k] for j in columns if acts[j]["ev"][k] is not None}
            if not evs:
                continue
            best = max(evs.values())
            mine, theirs = strategy[id(r)][k], r["theirs"][k]
            loss += w * sum(mine[j] * (best - e) for j, e in evs.items())
            loss_reference += w * sum(theirs[j] * (best - e) for j, e in evs.items())
            unpriced += w * sum(mine[j] for j in range(len(acts)) if j not in evs)
            row = ours["ev"][r["index"][k]]
            for j, e in evs.items():
                x = row[ours["actions"].index(r["labels"][j])]
                if acts[j]["code"] != "F" and x is not None:
                    points.append((r["lp"] * w / r["total"], x, e))
        if not points:
            continue
        pooled += points
        rows.append({"history": "-".join(r["history"]) or "root", "actor": r["node"]["actor"], "lp": r["lp"],
                     "weight": sum(p[0] for p in points), "k": factor(points), "r": correlation(points),
                     "loss": loss / r["total"], "loss_reference": loss_reference / r["total"],
                     "unpriced": unpriced / r["total"]})
    if not rows:
        say("no node with EVs on both sides")
        return None
    k, corr = factor(pooled), correlation(pooled)
    total = sum(x["weight"] for x in rows)
    inside = sum(x["weight"] for x in rows if abs(x["k"] / k - 1) <= 0.15) / total
    fits = corr >= 0.9 and inside >= 0.9
    say(f"- nodes with EVs on both sides: {len(rows)}; points (class x non-fold action): {len(pooled)}")
    say(f"- pooled factor k (reference EV per unit of our action value): {k:.4f}; weighted correlation {corr:.4f}; "
        f"weight of nodes whose own factor is within 15% of k: {inside:.3f}")
    say(f"- one factor fits (correlation >= 0.9 and that weight >= 0.9): {'yes' if fits else 'no'}")
    say("")
    say("| line p | actor | history | own factor | correlation | loss (reference EV units per hand at the node) | "
        "the reference's own loss | our probability on unpriced actions |")
    say("|---|---|---|---|---|---|---|---|")
    for x in sorted(rows, key=lambda x: -x["lp"]):
        say(f"| {x['lp']:.5f} | {x['actor']} | {x['history']} | {x['k']:.3f} | {x['r']:.3f} | {x['loss']:.5f} | "
            f"{x['loss_reference']:.5f} | {x['unpriced']:.4f} |")
    lost = sum(x["lp"] * x["loss"] for x in rows)
    lost_reference = sum(x["lp"] * x["loss_reference"] for x in rows)
    say("")
    say(f"- sum of line probability x loss: {lost:.6f} reference EV units per hand "
        f"(the reference's own strategy: {lost_reference:.6f}); divided by k: {lost / k:.6f} of our value unit"
        + ("" if fits else " (the factor does not fit: not a result)"))
    return {"k": k, "correlation": corr, "inside": inside, "fits": fits, "nodes": rows, "loss": lost,
            "loss_reference": lost_reference}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--map", required=True, help="nodes.json of w_tree.py")
    parser.add_argument("--ends", required=True, help="ends.json of w_tree.py")
    parser.add_argument("--reference", nargs="+", required=True)
    parser.add_argument("--yardstick", help="EARLIER:LATER, two of the labels")
    parser.add_argument("--values", action="append", default=[], help="LABEL=node_ev_cards JSON")
    parser.add_argument("--nodes", type=int, default=0, help="print the N most likely reference nodes")
    parser.add_argument("--json", help="write the per-node table and the summaries as JSON")
    parser.add_argument("profiles", nargs="+")
    args = parser.parse_args()
    say = print
    entries = {tuple(e["tokens"]): e for e in json.loads(Path(args.map).read_text(encoding="utf-8"))["nodes"]}
    ends = json.loads(Path(args.ends).read_text(encoding="utf-8"))["ends"]
    classes, reference = load_reference(args.reference)
    records, missing = matched_nodes(classes, reference, entries)
    names, profiles, strategies, lines = [], {}, {}, {}
    for spec in args.profiles:
        name, path = spec.split("=", 1)
        names.append(name)
        profiles[name] = load_profile(path)
        strategies[name] = {id(r): strategy_of(profiles[name], r) for r in records}
        lines[name] = line_report(profiles[name], entries, ends)
        for r in records:
            r["distance:" + name] = distance(strategies[name][id(r)], r["theirs"], r)
            r["ours:" + name] = frequencies(strategies[name][id(r)], r)
    for r in records:
        r["reference"] = frequencies(r["theirs"], r)
    pair = args.yardstick.split(":") if args.yardstick else None
    if pair:
        for r in records:
            r["yardstick"] = distance(strategies[pair[0]][id(r)], strategies[pair[1]][id(r)], r)

    resized = [r for r in records if r["resized"]]
    say(f"matched {len(records)} of {len(reference)} reference nodes"
        + (f"; not matched: {', '.join(missing)}" if missing else "")
        + (f"; resized: {', '.join(('-'.join(r['history']) or 'root') + ' ' + r['resized'] for r in resized)}"
           if resized else ""))
    say("")
    say("### Distance by group (weighted by the reference's line probability / plain mean)")
    say("")
    say("| group | nodes | sum of line p | " + " | ".join(names)
        + (f" | own movement {pair[0]} -> {pair[1]} |" if pair else " |"))
    say("|---|---|---|" + "---|" * (len(names) + bool(pair)))
    sums = {n: summary(records, "distance:" + n) for n in names}
    yard = summary(records, "yardstick") if pair else None
    for g in GROUPS + ["all"]:
        first = sums[names[0]][g]
        if not first["nodes"]:
            continue
        say(f"| {g} | {first['nodes']} | {first['lp']:.4f} | "
            + " | ".join(f"{sums[n][g]['weighted']:.3f} / {sums[n][g]['mean']:.3f}" for n in names)
            + (f" | {yard[g]['weighted']:.3f} / {yard[g]['mean']:.3f} |" if pair else " |"))

    say("")
    say("### Our own line probabilities")
    say("")
    kinds = sorted({k for n in names for k in lines[n]["ends"]})
    say("| where our lines go | " + " | ".join(names) + " |")
    say("|---|" + "---|" * len(names))
    for kind in kinds:
        say(f"| end: {kind} | " + " | ".join(f"{lines[n]['ends'].get(kind, 0.0):.5%}" for n in names) + " |")
    for source in UNCAPTURED + ["any uncaptured"]:
        say(f"| passes a decision of source `{source}` | "
            + " | ".join(f"{lines[n]['through'][source]:.5%}" for n in names) + " |")
    for n in names:
        marked = [r for r in records if lines[n]["checkdown_share"][tuple(r["entry"]["tokens"])] > 0]
        say("")
        say(f"- {n}: our lines into two-player flops made a checkdown by rule: {lines[n]['checkdown']:.5%} "
            f"({'above' if lines[n]['checkdown'] > 0.01 else 'not above'} 1%); reference nodes upstream of such "
            f"a flop: {len(marked)}")
        worst = sorted(marked, key=lambda r: -lines[n]["checkdown_share"][tuple(r["entry"]["tokens"])])[:10]
        for r in worst:
            key = tuple(r["entry"]["tokens"])
            say(f"  - {'-'.join(r['history']) or 'root'}: {lines[n]['checkdown_share'][key]:.4%} of our lines "
                f"from this node end in such a flop (our line p of the node {lines[n]['node_lp'][key]:.5f})")

    if args.nodes:
        say("")
        say(f"### The {args.nodes} most likely reference nodes (frequencies on the reference's range)")
        say("")
        say("| line p | actor | history | group | action: reference / " + " / ".join(names) + " | distance "
            + " / ".join(names) + " |")
        say("|---|---|---|---|---|---|")
        for r in sorted(records, key=lambda r: -r["lp"])[:args.nodes]:
            acts = ", ".join(
                f"{a['code']}{'(all-in)' if a['all_in'] else ''}: {r['reference'][j]:.3f} / "
                + " / ".join(f"{r['ours:' + n][j]:.3f}" for n in names)
                for j, a in enumerate(r["node"]["actions"]))
            say(f"| {r['lp']:.5f} | {r['node']['actor']} | {'-'.join(r['history']) or 'root'} | {r['group']} | "
                f"{acts} | " + " / ".join(f"{r['distance:' + n]:.3f}" for n in names) + " |")

    evs = {}
    for spec in args.values:
        name, path = spec.split("=", 1)
        dump = {tuple(n["path"]): n for n in json.loads(Path(path).read_text(encoding="utf-8"))["nodes"]}
        say("")
        say(f"### EVs: {name}")
        say("")
        evs[name] = ev_report(records, dump, strategies[name], say)

    if args.json:
        table = [{
            "history": list(r["history"]), "actor": r["node"]["actor"], "line_probability": r["lp"],
            "group": r["group"], "facing_all_in": r["entry"]["facing_all_in"],
            "actions": [a["code"] + (":all-in" if a["all_in"] else "") for a in r["node"]["actions"]],
            "labels": r["labels"], "reference": r["reference"],
            "ours": {n: r["ours:" + n] for n in names}, "distance": {n: r["distance:" + n] for n in names},
            "yardstick": r.get("yardstick"), "resized": r["resized"],
            "our_line_probability": {n: lines[n]["node_lp"][tuple(r["entry"]["tokens"])] for n in names},
            "checkdown_share": {n: lines[n]["checkdown_share"][tuple(r["entry"]["tokens"])] for n in names},
        } for r in sorted(records, key=lambda r: -r["lp"])]
        Path(args.json).write_text(json.dumps({
            "labels": names, "yardstick": pair, "groups": {n: sums[n] for n in names}, "yardstick_groups": yard,
            "lines": {n: {k: lines[n][k] for k in ("ends", "through", "checkdown")} for n in names},
            "evs": evs, "nodes": table}, indent=1) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
