#!/usr/bin/env python3
"""The forms of the folded-card correction on a partial starting range, against physical deals.

usage: narrow_forms.py OUT NAME SEATS [--json FILE]

Reads OUT/NAME.form-{cards,pairs,solver}.json (fold_cards) for the corrected values of the three forms, and
OUT/NAME.fold-cards.json (l0_real) for the physical values. fold_cards deals every seat from the whole deck, so
on a partial range it keeps too few deals and its own physical values are not read; l0_real deals inside the
ranges. The solver's form has to agree with l0_real's --fold-cards model, which is checked. Prints, per seat in
bb/100, form − physical where one seat is left and where two are; with two left the forms take the showdown
from the class-pair table, so their differences also hold the board's part, the same for every form. SEATS
names the seats in file order.
"""
import argparse
import json
import pathlib

FORMS = ("cards", "pairs", "solver")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("out")
    parser.add_argument("name")
    parser.add_argument("seats")
    parser.add_argument("--json")
    args = parser.parse_args()
    out = pathlib.Path(args.out)
    forms = {
        form: json.loads((out / f"{args.name}.form-{form}.json").read_text(encoding="utf-8")) for form in FORMS
    }
    dealt = json.loads((out / f"{args.name}.fold-cards.json").read_text(encoding="utf-8"))
    names = args.seats.split(",")
    document = {}
    # Kind 0 is the end with one seat left, kinds 1 and 2 the ends with two.
    for left, kinds in ((1, (0,)), (2, (1, 2))):

        def value(form, key, seat):
            seat_kinds = forms[form]["seats"][seat]["kinds"]
            return 100 * sum(seat_kinds[kind][part][key] for kind in kinds for part in ("fixed", "duel"))

        print(f"{left} left, form − physical")
        print()
        print("| seat | none | cards | pairs | solver | standard error |")
        print("|---|---:|---:|---:|---:|---:|")
        rows = []
        for seat, name in enumerate(names):
            real = dealt["real"]["seats"][seat]["value_by_active_count"][left]
            model = 100 * dealt["l0"]["seats"][seat]["value_by_active_count"][left]
            if abs(value("solver", "corrected", seat) - model) > 1e-6:
                raise SystemExit(f"the two tools disagree on the solver's form at {name}")
            mean, error = 100 * real["mean"], 100 * real["stderr"]
            row = {"seat": name, "none": value("cards", "model", seat) - mean, "stderr": error}
            row.update({form: value(form, "corrected", seat) - mean for form in FORMS})
            rows.append(row)
            print(
                f"| {name} | {row['none']:+.2f} | {row['cards']:+.2f} | {row['pairs']:+.2f} "
                f"| {row['solver']:+.2f} | {error:.2f} |"
            )
        sums = {key: sum(abs(row[key]) for row in rows) for key in ("none", *FORMS, "stderr")}
        print(
            f"| sum of absolute values | {sums['none']:.2f} | {sums['cards']:.2f} | {sums['pairs']:.2f} "
            f"| {sums['solver']:.2f} | {sums['stderr']:.2f} |"
        )
        print()
        document[f"{left}_left"] = {"seats": rows, "absolute_sums": sums}
    if args.json:
        pathlib.Path(args.json).write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
