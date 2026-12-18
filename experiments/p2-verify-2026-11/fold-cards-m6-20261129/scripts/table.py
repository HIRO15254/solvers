"""Prints the tables of a `fold_cards` result.

usage: python table.py RESULT.json SEAT_NAME,... [REVERSE.json]

Values are read as bb per hand and printed as bb per 100 hands; probabilities are printed in percent. `model` is the
trunk model's view of each seat, `corrected` the view with the card-availability correction, `real` a sample of
physical deals (± its standard error). `left` is |corrected − real| / |model − real|. REVERSE.json is a run with
`--order reverse`; only its corrected values are read.
"""

import json
import sys


def values(document, part, kind):
    return [seat["kinds"][kind][part] for seat in document["seats"]]


def error_table(names, rows, scale=100.0, digits=2):
    print("| seat | model | corrected | real | model − real | corrected − real |")
    print("|---|---|---|---|---|---|")
    before = after = noise = 0.0
    for name, row in zip(names, rows):
        m, c, r, se = (scale * row[key] for key in ["model", "corrected", "real", "stderr"])
        before, after, noise = before + abs(m - r), after + abs(c - r), noise + se
        print(
            f"| {name} | {m:+.{digits}f} | {c:+.{digits}f} | {r:+.{digits}f} ± {se:.{digits}f} "
            f"| {m - r:+.{digits}f} | {c - r:+.{digits}f} |"
        )
    left = f"{after / before:.2f}" if before > 0 else "-"
    print()
    print(
        f"sum of |model − real| {before:.{digits}f}, of |corrected − real| {after:.{digits}f} (left {left}), "
        f"of the standard errors {noise:.{digits}f}"
    )


def main():
    document = json.load(open(sys.argv[1], encoding="utf-8"))
    names = sys.argv[2].split(",")
    kinds = document["kinds"]
    print(f"deals {document['deals']}, seed {document['deal_seed']}, order {document['order']}")
    for kind, part, title in [
        (0, "fixed", "uncontested: value (bb/100)"),
        (1, "fixed", "two_player_flop: paid by the folded seats (bb/100)"),
        (2, "fixed", "two_player_showdown: paid by the folded seats (bb/100)"),
        (2, "duel", "two_player_showdown: value of the two seats left (bb/100)"),
        (1, "duel", "two_player_flop: checked-down value of the two seats left (bb/100)"),
    ]:
        print()
        print(title)
        print()
        error_table(names, values(document, part, kind))
    print()
    print("reach by kind (%), each seat's own view")
    print()
    print("| seat | view | " + " | ".join(kinds) + " |")
    print("|---|---|" + "---|" * len(kinds))
    for name, seat in zip(names, document["seats"]):
        for view in ["model", "corrected"]:
            print(f"| {name} | {view} | " + " | ".join(f"{100 * k['reach'][view]:.3f}" for k in seat["kinds"]) + " |")
    seat = document["seats"][0]
    print(
        "| all | real | "
        + " | ".join(f"{100 * k['reach']['real']:.3f} ± {100 * k['reach']['stderr']:.3f}" for k in seat["kinds"])
        + " |"
    )
    print()
    print("first-in raise: chance that every later seat folds (%), the raiser's view")
    print()
    rows = [(f"{names[o['seat']]} raise {o['raise'] + 1}", o["all_fold"]) for o in document["opens"]]
    if document["walk"]:
        rows.append((f"walk ({names[document['walk']['seat']]})", document["walk"]["reach"]))
    error_table([name for name, _ in rows], [row for _, row in rows], digits=2)
    print()
    print("reach over all ends: sum, and distance to the real reach (sum of absolute differences)")
    print()
    print("| seat | sum model | sum corrected | distance model | distance corrected | sampling noise |")
    print("|---|---|---|---|---|---|")
    for name, seat in zip(names, document["seats"]):
        s, d = seat["reach_sum"], seat["reach_distance"]
        print(
            f"| {name} | {s['model']:.6f} | {s['corrected']:.6f} | {d['model']:.5f} | {d['corrected']:.5f} "
            f"| {d['noise']:.5f} |"
        )
    if len(sys.argv) > 3:
        reverse = json.load(open(sys.argv[3], encoding="utf-8"))
        print()
        print("order of the walk: corrected uncontested value (bb/100)")
        print()
        print("| seat | acting | reverse | difference |")
        print("|---|---|---|---|")
        for name, a, b in zip(names, values(document, "fixed", 0), values(reverse, "fixed", 0)):
            a, b = 100 * a["corrected"], 100 * b["corrected"]
            print(f"| {name} | {a:+.3f} | {b:+.3f} | {b - a:+.3f} |")


main()
