"""Distance of class profiles from the captured Preflop nodes of an outside reference solution of the same table.

usage: python reference_distance.py --reference REF.json [--nodes N] [--json OUT.json]
           LABEL=PROFILE.json [LABEL=PROFILE.json ...]

REF.json holds reference nodes with `history`, `actor`, `line_probability`, `range` and the per-class `strategy`
of every action (the fields that ../../w-wizard-icm-20261119/scripts/w_compare.py reads). The profiles' tree need
not have the reference's menus: a reference node is found by replaying its history through the tree, every action
by its kind (fold, check, call, the all-in raise, any other raise by the nearest raise-to amount; a raise that
the reference's own parent node marks as all-in, or whose amount is exactly our all-in's, is the all-in, since
some references write the all-in as the amount that the largest other stack can match), and the two
strategies are compared after merging the actions of a node into three kinds: fold, call or check, and raise
(every size, the all-in too). A kind that one side does not have counts as probability 0 there. A node is left
out only when its history cannot be replayed.

Printed, on the reference's range of the actor (class weight = combos x range) and with nodes weighted by the
reference's line probability:
- the distance (total variation per class over the three kinds) of every LABEL from the reference, by the groups
  of w_compare.py and over all nodes, and over the nodes whose menu has the same actions on both sides;
- the same distance between the first LABEL and every other one (our own movement);
- the first-in raise frequency of every seat, the reference's and ours.

Python standard library only. The reference and every number measured against it are local-only.
"""
import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "w-wizard-icm-20261119" / "scripts"))
import w_compare as wc  # noqa: E402

KINDS = ["fold", "call", "raise"]


def is_all_in(label):
    return label.startswith("raise-to:") and label.endswith(":all-in")


def kind_of_label(label):
    return "fold" if label == "fold" else "raise" if label.startswith("raise-to:") else "call"


def kind_of_code(code):
    return "fold" if code == "F" else "call" if code in ("C", "X") else "raise"


def step(token, labels, all_in=False):
    """Our label for one token of a reference history, or None. `all_in`: the reference marks the raise all-in."""
    if token == "F":
        return "fold" if "fold" in labels else None
    if token == "X":
        return "check" if "check" in labels else None
    if token == "C":
        return next((x for x in labels if x.startswith("call:")), None)
    if token == "RAI" or all_in:
        return next((x for x in labels if is_all_in(x)), None)
    wanted = round(float(token[1:]) * 1000)
    exact = next((x for x in labels if is_all_in(x) and int(x.split(":")[1]) == wanted), None)
    if exact:
        return exact
    raises = [x for x in labels if x.startswith("raise-to:") and not is_all_in(x)]
    raises = raises or [x for x in labels if x.startswith("raise-to:")]
    return min(raises, key=lambda x: abs(int(x.split(":")[1]) - wanted)) if raises else None


def merged(rows, kinds):
    """Per class, the probability of every kind in KINDS; `kinds` names the kind of every column."""
    return [[sum(p for p, kind in zip(row, kinds) if kind == wanted) for wanted in KINDS] for row in rows]


def distance(a, b, record):
    total = sum(w * sum(abs(x - y) for x, y in zip(a[k], b[k])) / 2 for k, w in enumerate(record["weights"]) if w)
    return total / record["total"]


def frequencies(a, record):
    return [sum(w * a[k][j] for k, w in enumerate(record["weights"])) / record["total"] for j in range(len(KINDS))]


def records_of(classes, reference, profile):
    index = [wc.our_index(c) for c in classes]
    base = [wc.combos(c) for c in classes]
    out, missing = [], []
    for history, node in reference.items():
        path, facing_all_in = (), False
        for depth, token in enumerate(history):
            ours = profile.get(path)
            parent = reference.get(history[:depth])
            shove = parent is not None and any(
                a["code"] == token and a["all_in"] and kind_of_code(token) == "raise" for a in parent["actions"])
            label = step(token, ours["actions"], shove) if ours else None
            if label is None:
                path = None
                break
            facing_all_in, path = facing_all_in or is_all_in(label), path + (label,)
        if path is None or path not in profile:
            missing.append("-".join(history) or "root")
            continue
        entry = {"path": list(path), "tokens": list(history), "facing_all_in": facing_all_in}
        codes = [a["code"] for a in node["actions"]]
        ours = sorted(("all-in" if is_all_in(x) else kind_of_label(x)) for x in profile[path]["actions"])
        theirs = sorted(("all-in" if a["all_in"] and kind_of_code(a["code"]) == "raise" else kind_of_code(a["code"]))
                        for a in node["actions"])
        weights = [b * r for b, r in zip(base, node["range"])]
        rows = [[a["strategy"][k] for a in node["actions"]] for k in range(len(classes))]
        out.append({
            "history": history, "entry": entry, "node": node, "index": index, "same_menu": ours == theirs,
            "weights": weights, "total": sum(weights), "lp": node["line_probability"], "group": wc.group(entry),
            "theirs": merged(rows, [kind_of_code(code) for code in codes]),
        })
    return out, missing


def strategy_of(profile, record):
    node = profile[tuple(record["entry"]["path"])]
    return merged([node["probabilities"][i] for i in record["index"]], [kind_of_label(x) for x in node["actions"]])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--reference", nargs="+", required=True)
    parser.add_argument("--nodes", type=int, default=0, help="print the N most likely reference nodes")
    parser.add_argument("--json", help="write the per-node table and the summaries as JSON")
    parser.add_argument("profiles", nargs="+")
    args = parser.parse_args()
    classes, reference = wc.load_reference(args.reference)
    names, profiles = [], {}
    for spec in args.profiles:
        name, path = spec.split("=", 1)
        names.append(name)
        profiles[name] = wc.load_profile(path)
    records, missing = records_of(classes, reference, profiles[names[0]])
    for r in records:
        r["reference"] = frequencies(r["theirs"], r)
        for name in names:
            r["strategy:" + name] = strategy_of(profiles[name], r)
            r["distance:" + name] = distance(r["strategy:" + name], r["theirs"], r)
            r["ours:" + name] = frequencies(r["strategy:" + name], r)
        for name in names[1:]:
            r["movement:" + name] = distance(r["strategy:" + names[0]], r["strategy:" + name], r)

    same = [r for r in records if r["same_menu"]]
    print(f"replayed {len(records)} of {len(reference)} reference nodes; {len(same)} of them have the same menu"
          + (f"; not replayed: {', '.join(missing)}" if missing else ""))
    print()
    print("### Distance from the reference by group (weighted by the reference's line probability / plain mean)")
    print()
    moved = [f"movement {names[0]} -> {name}" for name in names[1:]]
    print("| group | nodes | sum of line p | " + " | ".join(names + moved) + " |")
    print("|---|---|---|" + "---|" * (len(names) + len(moved)))
    keys = ["distance:" + name for name in names] + ["movement:" + name for name in names[1:]]
    sums = {key: wc.summary(records, key) for key in keys}
    sums_same = {key: wc.summary(same, key) for key in keys}
    for g in wc.GROUPS + ["all"]:
        first = sums[keys[0]][g]
        if not first["nodes"]:
            continue
        print(f"| {g} | {first['nodes']} | {first['lp']:.4f} | "
              + " | ".join(f"{sums[key][g]['weighted']:.4f} / {sums[key][g]['mean']:.4f}" for key in keys) + " |")
    first = sums_same[keys[0]]["all"]
    if first["nodes"]:
        print(f"| all, same menu | {first['nodes']} | {first['lp']:.4f} | " + " | ".join(
            f"{sums_same[key]['all']['weighted']:.4f} / {sums_same[key]['all']['mean']:.4f}" for key in keys) + " |")

    print()
    print("### First-in raise frequency (%), every raise and all-in")
    print()
    print("| seat | reference | " + " | ".join(names) + " | " + " | ".join(f"{name} - reference" for name in names)
          + " |")
    print("|---|---|" + "---|" * (2 * len(names)))
    raising = KINDS.index("raise")
    first_in = []
    for r in sorted(records, key=lambda r: len(r["history"])):
        if any(token != "F" for token in r["history"]):
            continue
        theirs = 100 * r["reference"][raising]
        ours = [100 * r["ours:" + name][raising] for name in names]
        first_in.append({"seat": r["node"]["actor"], "reference": theirs, **dict(zip(names, ours))})
        print(f"| {r['node']['actor']} | {theirs:.2f} | " + " | ".join(f"{x:.2f}" for x in ours) + " | "
              + " | ".join(f"{x - theirs:+.2f}" for x in ours) + " |")

    if args.nodes:
        print()
        print(f"### The {args.nodes} most likely reference nodes (frequencies on the reference's range)")
        print()
        print("| line p | actor | history | group | same menu | kind: reference / " + " / ".join(names)
              + " | distance " + " / ".join(names) + " |")
        print("|---|---|---|---|---|---|---|")
        for r in sorted(records, key=lambda r: -r["lp"])[:args.nodes]:
            acts = ", ".join(
                f"{kind}: {r['reference'][j]:.3f} / " + " / ".join(f"{r['ours:' + n][j]:.3f}" for n in names)
                for j, kind in enumerate(KINDS))
            print(f"| {r['lp']:.5f} | {r['node']['actor']} | {'-'.join(r['history']) or 'root'} | {r['group']} | "
                  f"{'yes' if r['same_menu'] else 'no'} | {acts} | "
                  + " / ".join(f"{r['distance:' + n]:.3f}" for n in names) + " |")

    if args.json:
        table = [{
            "history": list(r["history"]), "actor": r["node"]["actor"], "line_probability": r["lp"],
            "group": r["group"], "same_menu": r["same_menu"], "path": r["entry"]["path"],
            "reference": r["reference"], "ours": {n: r["ours:" + n] for n in names},
            "distance": {n: r["distance:" + n] for n in names},
            "movement": {n: r["movement:" + n] for n in names[1:]},
        } for r in records]
        Path(args.json).write_text(json.dumps({
            "replayed": len(records), "same_menu": len(same), "missing": missing, "labels": names, "kinds": KINDS,
            "summary": sums, "summary_same_menu": sums_same, "first_in": first_in, "nodes": table,
        }, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
