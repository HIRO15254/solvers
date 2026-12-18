"""Compare our per-class action values with an outside reference's per-class EVs at nodes where those are complete.

usage: python w_ev.py --map NODES.json --ends ENDS.json --reference REF.json [REF.json ...] [--extra REF.json ...]
           --unit K --groups GROUPS.json --values LABEL=NODE_EV.json [--values ...] [--tables OUT.md] [--json OUT.json]
           LABEL=PROFILE.json [LABEL=PROFILE.json ...]

Inputs as for w_compare.py. A later `--reference` file wins for a node that is in several. `--extra` files hold
nodes that the node map does not know as captured: they are matched by their action sequence to the node of our
tree with the same tokens, reported per node and left out of every sum; a node whose actions differ from ours is
listed as a mismatch. `--unit K`: reference EV = K x our action value (ours: `node_ev_cards`, fold = 0). The unit
is given, not fitted. GROUPS.json names the nodes of each measurement by their reference history, for example
{"M1": ["HISTORY", ...], "A1": [...], "A2": [...], "A4": [...], "A5": [...]}; it is an input because the
histories carry the reference's sizes. Every LABEL is one point of our solve; each needs a profile and values.

Weights inside a node: the reference's range x combos of the class, normalised. Between nodes: the reference's
line probability. All values are printed in our unit (reference values divided by K).

- M1 (nodes of group M1; showdown-only decisions): weighted least squares of the reference's EV of the call on
  K x ours, class by class: slope, intercept, rms residual, correlation; and the strategy distance at the node
  where the all-in is made (the opponent's range differs between the two solutions).
- M2: loss of a strategy in the reference's EVs, per hand reaching the node:
  sum_class w * sum_a p(a) * (max_b EV(b) - EV(a)), for our strategy at every LABEL and for the reference's own
  strategy. A node counts when every action that some LABEL plays above 1% overall has a reference EV for every
  class of the range; the probability on actions without EVs is printed. Summed with the line probability by
  group: A1, A2, A4, A5 of GROUPS.json, the other nodes by the six groups of w_compare.py.
- M3 (nodes of A1, A2, A4): D(class) = ours(call) - reference(call) / K; its weighted mean, the mean of |D|, the
  mean over the classes where we call at least 50% and the reference at most 5%, and the same for the all-in
  action as a control. `--tables` writes D of the call as a 13 x 13 table per node (last LABEL).
- M4 (nodes of A1, A2, A4): where our lines go after the call: the kinds of end of the Preflop betting, and the
  share of the lines that see another raise first.
- M5 (`--checkdown NPZ`, nodes of A1): our EV of the call minus a checkdown value computed elsewhere from the
  reference's ranges (per node an array named by the history with _ for -, 169 rows in the reference's class
  order, column 0 the value in our unit): weighted mean and rms.
- M6 (nodes of group M6 in GROUPS.json): the overall frequencies of the answers to the actor's all-in (the next
  node and its children), ours on our own ranges next to the reference's where captured; with `--all-in-rows
  NPY` (169 rows, column 0 the class index, column 3 the all-in value in our unit) our EV of the all-in minus it.

Python standard library only. The reference and every number measured against it are local-only.
"""
import argparse
import array
import ast
import json
import math
import struct
import zipfile
from pathlib import Path

from w_compare import (COMBOS_BY_INDEX, GROUPS, RANKS, distance, frequencies, load_profile, load_reference, matched_nodes, own_lines,
                       priced, strategy_of)

AREAS = ["A1", "A2", "A4", "A5"]


def read_npy(data):
    """Rows of a little-endian float64 C-order 2-D .npy array (standard library only)."""
    assert data[:6] == b"\x93NUMPY"
    size, start = (struct.unpack("<H", data[8:10])[0], 10) if data[6] == 1 else (struct.unpack("<I", data[8:12])[0], 12)
    head = ast.literal_eval(data[start:start + size].decode("latin1"))
    assert head["descr"] == "<f8" and not head["fortran_order"] and len(head["shape"]) == 2
    flat = array.array("d")
    flat.frombytes(data[start + size:])
    rows, width = head["shape"]
    return [flat[i * width:(i + 1) * width] for i in range(rows)]


def own_shares(profile, entries, key):
    """Our overall frequency of each action at a node, on the actor's own range there (as own_lines does)."""
    actor = entries[key]["actor"]
    mine = [1.0] * 169
    for i in range(len(key)):
        e = entries[key[:i]]
        if e["actor"] == actor:
            j = e["label_tokens"].index(key[i])
            mine = [r * row[j] for r, row in zip(mine, profile[tuple(e["path"])]["probabilities"])]
    node = profile[tuple(entries[key]["path"])]
    mass = sum(n * r for n, r in zip(COMBOS_BY_INDEX, mine))
    return [sum(n * r * row[j] for n, r, row in zip(COMBOS_BY_INDEX, mine, node["probabilities"])) / mass if mass > 0 else 0.0
            for j in range(len(node["actions"]))]


def name_of(r):
    return "-".join(r["history"]) or "root"


def column(r, kind):
    """Index of the reference's call or all-in raise at the node, or None."""
    for j, a in enumerate(r["node"]["actions"]):
        if (kind == "call" and a["code"] == "C") or (kind == "all-in" and a["code"][0] == "R" and a["all_in"]):
            return j
    return None


def our_values(dump, r):
    """Our action values per reference class and reference action, fold = 0; None where the actor cannot fold."""
    node = dump[tuple(r["entry"]["path"])]
    if node["actions"][node["baseline"]] != "fold":
        return None
    columns = [node["actions"].index(x) for x in r["labels"]]
    return [[node["ev"][i][c] for c in columns] for i in r["index"]]


def fit(points):
    """Weighted least squares y = a + b x over (w, x, y): slope, intercept, rms residual, correlation."""
    w = sum(p[0] for p in points)
    mx = sum(p[0] * p[1] for p in points) / w
    my = sum(p[0] * p[2] for p in points) / w
    sxx = sum(p[0] * (p[1] - mx) ** 2 for p in points)
    sxy = sum(p[0] * (p[1] - mx) * (p[2] - my) for p in points)
    syy = sum(p[0] * (p[2] - my) ** 2 for p in points)
    slope = sxy / sxx
    intercept = my - slope * mx
    rms = math.sqrt(sum(p[0] * (p[2] - intercept - slope * p[1]) ** 2 for p in points) / w)
    return slope, intercept, rms, sxy / math.sqrt(sxx * syy)


def loss(r, strategy):
    """(loss per hand at the node in the reference's unit, probability on actions without EVs)."""
    acts = r["node"]["actions"]
    total = unpriced = 0.0
    for k, w in enumerate(r["weights"]):
        if not w:
            continue
        evs = {j: a["ev"][k] for j, a in enumerate(acts) if a.get("ev") is not None and a["ev"][k] is not None}
        best = max(evs.values()) if evs else 0.0
        total += w * sum(strategy[k][j] * (best - e) for j, e in evs.items())
        unpriced += w * sum(strategy[k][j] for j in range(len(acts)) if j not in evs)
    return total / r["total"], unpriced / r["total"]


def complete(r, used):
    """Every action in `used` has a reference EV for every class of the range."""
    acts = r["node"]["actions"]
    return bool(priced(r["node"])) and all(
        acts[j].get("ev") is not None and all(acts[j]["ev"][k] is not None for k, w in enumerate(r["weights"]) if w)
        for j in used)


def call_difference(r, values, strategy, unit, kind):
    """D per class for the call or the all-in, with the weighted means; None when the node lacks the action."""
    j, call = column(r, kind), column(r, "call")
    if j is None or call is None:
        return None
    acts = r["node"]["actions"]
    rows = []
    for k, w in enumerate(r["weights"]):
        if w and acts[j]["ev"][k] is not None:
            d = values[k][j] - acts[j]["ev"][k] / unit
            flagged = strategy[k][call] >= 0.5 and r["theirs"][k][call] <= 0.05
            rows.append((k, w, d, flagged))
    total = sum(x[1] for x in rows)
    marked = sum(x[1] for x in rows if x[3])
    return {"rows": rows, "mean": sum(x[1] * x[2] for x in rows) / total,
            "abs": sum(x[1] * abs(x[2]) for x in rows) / total, "share": marked / total,
            "marked": sum(x[1] * x[2] for x in rows if x[3]) / marked if marked else None}


def after_call(r, profile_lines, entries, kinds):
    node_lp, end_lp = profile_lines
    key = tuple(r["entry"]["tokens"])
    call = next(t for t, x in zip(r["entry"]["label_tokens"], r["entry"]["labels"]) if x.startswith("call:"))
    child = key + (call,)
    below = {end: p for end, p in end_lp.items() if end[:len(child)] == child}
    total = sum(below.values())
    out = dict.fromkeys(sorted(set(kinds.values())), 0.0)
    for end, p in below.items():
        out[kinds[end]] += p / total if total > 0 else 0.0
    raised = sum(p for end, p in below.items() if any(t[0] == "R" for t in end[len(child):]))
    return out, raised / total if total > 0 else 0.0, total


def table(r, rows, classes):
    """13 x 13 text table of a per-class value; suited above the diagonal, blank outside the range."""
    grid = {}
    for k, _, d, flagged in rows:
        name = classes[k]
        a, b = sorted((RANKS.index(name[0]), RANKS.index(name[1])))
        cell = (a, b) if len(name) == 2 or name[2] == "s" else (b, a)
        grid[cell] = f"{d:+.2f}" + ("*" if flagged else "")
    lines = ["| | " + " | ".join(RANKS) + " |", "|---|" + "---|" * 13]
    for a in range(13):
        lines.append(f"| {RANKS[a]} | " + " | ".join(grid.get((a, b), "") for b in range(13)) + " |")
    return lines


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--map", required=True)
    parser.add_argument("--ends", required=True)
    parser.add_argument("--reference", nargs="+", required=True)
    parser.add_argument("--extra", nargs="*", default=[])
    parser.add_argument("--unit", type=float, required=True)
    parser.add_argument("--groups", required=True)
    parser.add_argument("--values", action="append", default=[], help="LABEL=node_ev_cards JSON")
    parser.add_argument("--tables")
    parser.add_argument("--checkdown", help="M5: npz with one 169 x 3 array per A1 node, column 0 the checkdown value")
    parser.add_argument("--all-in-rows", help="M6: npy with 169 rows, column 0 the class, column 3 the all-in value")
    parser.add_argument("--json")
    parser.add_argument("profiles", nargs="+")
    args = parser.parse_args()
    say = print
    unit = args.unit
    entries = {tuple(e["tokens"]): e for e in json.loads(Path(args.map).read_text(encoding="utf-8"))["nodes"]}
    ends = json.loads(Path(args.ends).read_text(encoding="utf-8"))["ends"]
    kinds = {tuple(e["tokens"]): e["kind"] for e in ends}
    named = json.loads(Path(args.groups).read_text(encoding="utf-8"))
    classes, reference = load_reference(args.reference)
    records, missing = matched_nodes(classes, reference, entries)
    extra, extra_missing = [], []
    if args.extra:
        extra_classes, new = load_reference(args.extra)
        assert extra_classes == classes
        new = {h: n for h, n in new.items() if h not in reference}
        patched = {h: {**entries[h], "reference_history": list(h)} for h in new if h in entries}
        extra, extra_missing = matched_nodes(classes, new, patched)
        for h in extra_missing:
            key = tuple(h.split("-"))
            ours = " ".join(entries[key]["menu"]) if key in entries else "not in our tree"
            theirs = " ".join(a["code"] + ("(all-in)" if a["all_in"] else "") for a in new[key]["actions"])
            say(f"- extra node {h}: actions differ; reference: {theirs}; ours: {ours}")
    outside = {id(r) for r in extra}
    by_name = {name_of(r): r for r in records + extra}
    for group, names in named.items():
        for name in names:
            if name not in by_name:
                say(f"- {group}: {name} is not among the matched nodes")
    area = {name: g for g in AREAS for name in named.get(g, [])}

    labels, profiles, strategies, values, lines = [], {}, {}, {}, {}
    dumps = dict(spec.split("=", 1) for spec in args.values)
    for spec in args.profiles:
        label, path = spec.split("=", 1)
        labels.append(label)
        profiles[label] = load_profile(path)
        dump = {tuple(n["path"]): n for n in json.loads(Path(dumps[label]).read_text(encoding="utf-8"))["nodes"]}
        strategies[label] = {id(r): strategy_of(profiles[label], r) for r in records + extra}
        values[label] = {id(r): our_values(dump, r) for r in records + extra}
        lines[label] = own_lines(profiles[label], entries)
    last = labels[-1]
    result = {"unit": unit, "labels": labels}
    say(f"unit: reference EV = {unit} x ours (given). Values below are in our unit. Points: {', '.join(labels)}.")

    say("")
    say("### M1: showdown-only decisions, the reference's EV of the call against ours")
    say("")
    say("| node | actor | line p | point | slope | intercept | rms residual | correlation | distance where the all-in is made |")
    say("|---|---|---|---|---|---|---|---|---|")
    result["M1"] = []
    for name in named.get("M1", []):
        r = by_name.get(name)
        if r is None:
            continue
        j = column(r, "call")
        path = r["entry"]["path"]
        made = max(i for i, x in enumerate(path) if x.startswith("raise-to:") and x.endswith(":all-in"))
        maker = next((m for m in records if tuple(m["entry"]["tokens"]) == tuple(r["entry"]["tokens"][:made])), None)
        for label in labels:
            points = [(w, unit * values[label][id(r)][k][j], r["node"]["actions"][j]["ev"][k])
                      for k, w in enumerate(r["weights"]) if w and r["node"]["actions"][j]["ev"][k] is not None]
            slope, intercept, rms, corr = fit(points)
            where = (f"{name_of(maker)} {distance(strategies[label][id(maker)], maker['theirs'], maker):.3f}"
                     if maker else "not captured")
            say(f"| {name} | {r['node']['actor']} | {r['lp']:.5f} | {label} | {slope:.3f} | {intercept / unit:+.3f} | "
                f"{rms / unit:.3f} | {corr:.3f} | {where} |")
            result["M1"].append({"node": name, "point": label, "slope": slope, "intercept": intercept / unit,
                                 "rms": rms / unit, "correlation": corr})

    say("")
    say("### M2: loss of the strategy in the reference's EVs (per hand reaching the node)")
    say("")
    say("| node | actor | group | line p | reference's own | " + " | ".join(labels) + f" | on actions without EVs ({last}) |")
    say("|---|---|---|---|---|" + "---|" * (len(labels) + 1))
    sums, rows = {}, []
    for r in sorted(records + extra, key=lambda r: -r["lp"]):
        used = {j for label in labels for j, f in enumerate(frequencies(strategies[label][id(r)], r)) if f > 0.01}
        if not complete(r, used) or values[last][id(r)] is None:
            continue
        name = name_of(r)
        group = "extra (not in the sums)" if id(r) in outside else area.get(name, r["group"])
        own = loss(r, r["theirs"])[0] / unit
        mine = {label: loss(r, strategies[label][id(r)]) for label in labels}
        say(f"| {name} | {r['node']['actor']} | {group} | {r['lp']:.5f} | {own:.4f} | "
            + " | ".join(f"{mine[label][0] / unit:.4f}" for label in labels) + f" | {mine[last][1]:.4f} |")
        rows.append({"node": name, "group": group, "lp": r["lp"], "reference": own,
                     **{label: mine[label][0] / unit for label in labels}})
        if id(r) not in outside:
            s = sums.setdefault(group, {"nodes": 0, "lp": 0.0, "reference": 0.0, **dict.fromkeys(labels, 0.0)})
            s["nodes"] += 1
            s["lp"] += r["lp"]
            s["reference"] += r["lp"] * own
            for label in labels:
                s[label] += r["lp"] * mine[label][0] / unit
    say("")
    say("Sums of line probability x loss, per hand dealt:")
    say("")
    say("| group | nodes | sum of line p | reference's own | " + " | ".join(labels) + " |")
    say("|---|---|---|---|" + "---|" * len(labels))
    total = {"nodes": 0, "lp": 0.0, "reference": 0.0, **dict.fromkeys(labels, 0.0)}
    for group in AREAS + GROUPS:
        s = sums.get(group)
        if not s:
            continue
        for key in total:
            total[key] += s[key]
        say(f"| {group} | {s['nodes']} | {s['lp']:.4f} | {s['reference']:.5f} | "
            + " | ".join(f"{s[label]:.5f}" for label in labels) + " |")
    say(f"| all | {total['nodes']} | {total['lp']:.4f} | {total['reference']:.5f} | "
        + " | ".join(f"{total[label]:.5f}" for label in labels) + " |")
    result["M2"] = {"nodes": rows, "groups": sums, "all": total}

    say("")
    say("### M3: the value of a call, ours minus the reference's (the all-in columns are information, not a control)")
    say("")
    say("`marked` = classes where we call at least 50% and the reference at most 5%.")
    say("")
    say("| node | actor | area | line p | point | call: mean D | mean abs D | marked share | D on marked | "
        "all-in: mean D | mean abs D | D on marked |")
    say("|---|---|---|---|---|---|---|---|---|---|---|---|")
    result["M3"] = []
    tables = []
    group_sums = {}
    for group in ("A1", "A2", "A4"):
        for name in named.get(group, []):
            r = by_name.get(name)
            if r is None:
                continue
            for label in labels:
                call = call_difference(r, values[label][id(r)], strategies[label][id(r)], unit, "call")
                jam = call_difference(r, values[label][id(r)], strategies[label][id(r)], unit, "all-in")
                if call is None:
                    continue
                marked = {x[0] for x in call["rows"] if x[3]}
                jam_marked = None
                if jam and marked:
                    sel = [x for x in jam["rows"] if x[0] in marked]
                    jam_marked = sum(x[1] * x[2] for x in sel) / sum(x[1] for x in sel)

                def cell(v):
                    return "-" if v is None else f"{v:+.3f}"
                say(f"| {name} | {r['node']['actor']} | {group} | {r['lp']:.5f} | {label} | {call['mean']:+.3f} | "
                    f"{call['abs']:.3f} | {call['share']:.3f} | {cell(call['marked'])} | "
                    f"{cell(jam and jam['mean'])} | {'-' if not jam else format(jam['abs'], '.3f')} | {cell(jam_marked)} |")
                result["M3"].append({"node": name, "area": group, "point": label, "lp": r["lp"],
                                     "call": {k: call[k] for k in ("mean", "abs", "share", "marked")},
                                     "all_in": jam and {"mean": jam["mean"], "abs": jam["abs"], "marked": jam_marked}})
                s = group_sums.setdefault((group, label), {"lp": 0.0, "call": 0.0, "call_abs": 0.0, "jam": 0.0,
                                                           "jam_abs": 0.0, "m_lp": 0.0, "m_call": 0.0, "m_jam": 0.0})
                s["lp"] += r["lp"]
                s["call"] += r["lp"] * call["mean"]
                s["call_abs"] += r["lp"] * call["abs"]
                s["jam"] += r["lp"] * (jam["mean"] if jam else 0.0)
                s["jam_abs"] += r["lp"] * (jam["abs"] if jam else 0.0)
                if call["marked"] is not None and jam_marked is not None:
                    weight = r["lp"] * call["share"]
                    s["m_lp"] += weight
                    s["m_call"] += weight * call["marked"]
                    s["m_jam"] += weight * jam_marked
                if label == last:
                    tables += ["", f"#### {name} ({r['node']['actor']}, {group}): D of the call, {label}; * = marked", ""]
                    tables += table(r, call["rows"], classes)
    say("")
    say("By area, weighted by the line probability (marked: also by the marked share):")
    say("")
    say("| area | point | call: mean D | mean abs D | all-in: mean D | mean abs D | marked: call D | all-in D |")
    say("|---|---|---|---|---|---|---|---|")
    result["M3_areas"] = []
    for (group, label), s in group_sums.items():
        m = s["m_lp"]
        say(f"| {group} | {label} | {s['call'] / s['lp']:+.3f} | {s['call_abs'] / s['lp']:.3f} | {s['jam'] / s['lp']:+.3f} | "
            f"{s['jam_abs'] / s['lp']:.3f} | "
            + (f"{s['m_call'] / m:+.3f} | {s['m_jam'] / m:+.3f} |" if m else "- | - |"))
        result["M3_areas"].append({"area": group, "point": label, "call": s["call"] / s["lp"],
                                   "call_abs": s["call_abs"] / s["lp"], "all_in": s["jam"] / s["lp"],
                                   "all_in_abs": s["jam_abs"] / s["lp"],
                                   "marked_call": s["m_call"] / m if m else None,
                                   "marked_all_in": s["m_jam"] / m if m else None})

    say("")
    say(f"### M4: where our lines go after the call ({last})")
    say("")
    names = sorted(set(kinds.values()))
    say("| node | actor | area | our line p of the call | " + " | ".join(names) + " | another raise first |")
    say("|---|---|---|---|" + "---|" * (len(names) + 1))
    result["M4"] = []
    for group in ("A1", "A2", "A4"):
        for name in named.get(group, []):
            r = by_name.get(name)
            if r is None or column(r, "call") is None:
                continue
            shares, raised, lp = after_call(r, lines[last], entries, kinds)
            say(f"| {name} | {r['node']['actor']} | {group} | {lp:.5f} | "
                + " | ".join(f"{shares[k]:.3f}" for k in names) + f" | {raised:.3f} |")
            result["M4"].append({"node": name, "area": group, "lp": lp, "ends": shares, "raised": raised})

    if args.checkdown:
        say("")
        say("### M5: our EV of the call minus the checkdown value from the reference's ranges (A1)")
        say("")
        say("| node | actor | line p | point | mean | rms | mean of our call EV | mean of the checkdown value |")
        say("|---|---|---|---|---|---|---|---|")
        result["M5"] = []
        with zipfile.ZipFile(args.checkdown) as archive:
            for name in named.get("A1", []):
                r, member = by_name.get(name), name.replace("-", "_") + ".npy"
                if r is None or member not in archive.namelist():
                    continue
                model = [row[0] for row in read_npy(archive.read(member))]
                j = column(r, "call")
                for label in labels:
                    rows5 = [(w, values[label][id(r)][k][j], model[k]) for k, w in enumerate(r["weights"]) if w]
                    weight = sum(x[0] for x in rows5)
                    mean = sum(x[0] * (x[1] - x[2]) for x in rows5) / weight
                    rms = math.sqrt(sum(x[0] * (x[1] - x[2]) ** 2 for x in rows5) / weight)
                    say(f"| {name} | {r['node']['actor']} | {r['lp']:.5f} | {label} | {mean:+.3f} | {rms:.3f} | "
                        f"{sum(x[0] * x[1] for x in rows5) / weight:+.3f} | {sum(x[0] * x[2] for x in rows5) / weight:+.3f} |")
                    result["M5"].append({"node": name, "point": label, "mean": mean, "rms": rms})

    if named.get("M6"):
        say("")
        say("### M6: the answers to the all-in, and our EV of the all-in against the reference's strategies")
        result["M6"] = []
        for name in named["M6"]:
            r = by_name.get(name)
            if r is None:
                continue
            entry = r["entry"]
            jam = next(tok for tok, x in zip(entry["label_tokens"], entry["labels"]) if x.endswith(":all-in"))
            first = tuple(entry["tokens"]) + (jam,)
            say("")
            say(f"Answers after the all-in at {name} (overall frequencies on the actor's own range in each solution):")
            say("")
            say("| node | actor | actions | reference | " + " | ".join(labels) + " |")
            say("|---|---|---|---|" + "---|" * len(labels))
            for key in [first] + [first + (tok,) for tok in entries[first]["label_tokens"] if first + (tok,) in entries]:
                e = entries[key]
                theirs = reference.get(tuple(e["reference_history"])) if e["reference_history"] is not None else None
                ref = (" / ".join(f"{a['code']} {a['total_frequency']:.3f}" for a in theirs["actions"])
                       if theirs else "not captured")
                cells = []
                for label in labels:
                    shares = own_shares(profiles[label], entries, key)
                    cells.append(" / ".join(f"{tok} {s:.3f}" for tok, s in zip(e["label_tokens"], shares)))
                say(f"| {'-'.join(key)} | {e['actor']} | {' '.join(e['label_tokens'])} | {ref} | " + " | ".join(cells) + " |")
            if args.all_in_rows:
                model = {int(row[0]): row[3] for row in read_npy(Path(args.all_in_rows).read_bytes())}
                j = column(r, "all-in")
                say("")
                say("| node | point | our all-in EV minus the model's: mean | rms | mean of ours | mean of the model | "
                    "mean of the reference's EV |")
                say("|---|---|---|---|---|---|---|")
                for label in labels:
                    pts = [(w, values[label][id(r)][k][j], model[k], r["node"]["actions"][j]["ev"][k] / unit)
                           for k, w in enumerate(r["weights"]) if w and k in model]
                    weight = sum(x[0] for x in pts)
                    mean = sum(x[0] * (x[1] - x[2]) for x in pts) / weight
                    rms = math.sqrt(sum(x[0] * (x[1] - x[2]) ** 2 for x in pts) / weight)
                    say(f"| {name} | {label} | {mean:+.3f} | {rms:.3f} | {sum(x[0] * x[1] for x in pts) / weight:+.3f} | "
                        f"{sum(x[0] * x[2] for x in pts) / weight:+.3f} | {sum(x[0] * x[3] for x in pts) / weight:+.3f} |")
                    result["M6"].append({"node": name, "point": label, "mean": mean, "rms": rms})

    if args.tables:
        Path(args.tables).write_text("\n".join(tables) + "\n", encoding="utf-8", newline="\n")
    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
