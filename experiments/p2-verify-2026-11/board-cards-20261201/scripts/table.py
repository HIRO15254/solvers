#!/usr/bin/env python3
"""Tables of run.sh check/model: a profile's value in each model against physical deals.

usage: table.py OUT PREV NAME [NAME...] [--json FILE]

Per profile NAME, the physical values are those of the l0_real output with the most physical deals among
OUT/NAME.*.json and PREV/NAME.*.json (run.sh check; run.sh model keeps 1,024 deals, which are not read). The
model values are read from every OUT/NAME.VARIANT.json and PREV/NAME.VARIANT.json; a PREV file is listed as
`VARIANT (20261130)` and is left out where OUT has the same variant with the same values.

Printed in bb/100, model minus physical: each seat's whole value and the sum of the absolute differences; by the
number of seats left at the end of the hand, the sum over the seats of the absolute differences and of the signed
ones. The error given is the sum of the seats' standard errors, an upper bound (the seats share the deals). The
last table gives, on physical deals, what each seat's response gains against the profile, summed over the seats
(a lower bound of the exploitability): the best responses of the model that produced the physical values, and the
responses fitted on physical deals. With --json the numbers are also written to FILE.
"""
import argparse
import json
import pathlib

VARIANTS = ["model", "fold-cards", "disjoint-hands", "board-cards"]
SEATS = ["BTN", "SB", "BB", "UTG", "HJ", "CO"]


def load(directory, name):
    rows = {}
    for variant in VARIANTS:
        path = pathlib.Path(directory) / f"{name}.{variant}.json"
        if path.exists():
            rows[variant] = json.loads(path.read_text(encoding="utf-8"))
    return rows


def values(result):
    return [(seat["value"], seat["value_by_active_count"]) for seat in result["l0"]["seats"]]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("out")
    parser.add_argument("prev")
    parser.add_argument("names", nargs="+")
    parser.add_argument("--json")
    args = parser.parse_args()
    record = {}
    for name in args.names:
        new, old = load(args.out, name), load(args.prev, name)
        columns = {}
        for variant in VARIANTS:
            if variant in old and (variant not in new or values(old[variant]) != values(new[variant])):
                columns[f"{variant} (20261130)" if variant in new else variant] = old[variant]
            if variant in new:
                columns[variant] = new[variant]
        if not columns:
            raise SystemExit(f"no results for {name}")
        source, physical = max(
            ((f"{where}/{name}.{variant}.json", result) for where, rows in (("OUT", new), ("PREV", old))
             for variant, result in rows.items()),
            key=lambda item: item[1]["real"]["deals"],
        )
        real = physical["real"]["seats"]
        deals = physical["real"]["deals"]
        if deals <= 1024:
            raise SystemExit(f"no physical values for {name}")
        counts = len(real[0]["value_by_active_count"]) - 1
        seats = SEATS[: len(real)]
        print(f"### {name}\n\nphysical values: {source}, {deals:,} deals\n")
        entry = record[name] = {"physical": {"source": source, "deals": deals}, "models": {}}
        whole, absolute, signed = [], [], []
        for label, result in columns.items():
            model = result["l0"]["seats"]
            per_seat = [100 * (m["value"] - r["value"]["mean"]) for m, r in zip(model, real)]
            rows = []
            for k in range(1, counts + 1):
                differences = [
                    100 * (m["value_by_active_count"][k] - r["value_by_active_count"][k]["mean"])
                    for m, r in zip(model, real)
                ]
                rows.append((sum(differences), sum(abs(d) for d in differences), differences))
            nash = 100 * result["l0"]["nash_conv"]
            whole.append(f"|{label}|" + "|".join(f"{d:+.2f}" for d in per_seat)
                         + f"|{sum(abs(d) for d in per_seat):.2f}|")
            absolute.append(f"|{label}|" + "|".join(f"{a:.2f}" for _, a, _ in rows) + "|")
            signed.append(f"|{label}|" + "|".join(f"{d:+.2f}" for d, _, _ in rows) + f"|{nash:.2f}|")
            entry["models"][label] = {
                "per_seat": dict(zip(seats, per_seat)),
                "per_seat_abs_sum": sum(abs(d) for d in per_seat),
                "by_seats_left": [
                    {"difference": d, "absolute": a, "per_seat": dict(zip(seats, each))} for d, a, each in rows
                ],
                "model_nash_conv": nash,
                "seconds_model": result["timings"]["l0"],
            }
        errors = [100 * r["value"]["stderr"] for r in real]
        by_count = [100 * sum(r["value_by_active_count"][k]["stderr"] for r in real) for k in range(1, counts + 1)]
        entry["physical"]["stderr"] = {"per_seat": dict(zip(seats, errors)), "by_seats_left_bound": by_count}
        head = "|".join(f"{k} left" for k in range(1, counts + 1))
        print("model - physical, each seat's whole value\n\n|model|" + "|".join(seats) + "|sum of the absolute|")
        print("|---|" + "---:|" * (len(seats) + 1))
        print("\n".join(whole))
        print("|standard error|" + "|".join(f"{e:.2f}" for e in errors) + f"|{sum(errors):.2f}|")
        print(f"\nsum over the seats of |model - physical|\n\n|model|{head}|")
        print("|---|" + "---:|" * counts)
        print("\n".join(absolute))
        print("|sum of the standard errors|" + "|".join(f"{e:.2f}" for e in by_count) + "|")
        print(f"\nmodel - physical, summed over the seats\n\n|model|{head}|model NashConv|")
        print("|---|" + "---:|" * (counts + 1))
        print("\n".join(signed))
        gains = {
            label: {"sum": 100 * s["mean"], "stderr": 100 * s["stderr"]}
            for label, s in zip(physical["response_sets"], physical["real"]["response_gain_sums"])
        }
        entry["physical"]["response_gains"] = gains
        print("\n|responses on physical deals|" + "|".join(gains) + "|")
        print("|---|" + "---:|" * len(gains))
        print("|gain summed over the seats|" + "|".join(f"{g['sum']:+.2f} ± {g['stderr']:.2f}" for g in gains.values()) + "|\n")
    if args.json:
        pathlib.Path(args.json).write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
