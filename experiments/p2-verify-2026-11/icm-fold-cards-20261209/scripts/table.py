#!/usr/bin/env python3
"""Tables of yardstick.sh: a profile's value in several trunk models against the same physical deals.

usage: table.py OUT NAME [NAME...] [--physical VARIANT] [--variants VARIANT...] [--json FILE]

A profile's physical values do not depend on the model: they are read from OUT/NAME.PHYSICAL.json (default model),
and each model's values from OUT/NAME.VARIANT.json (l0_real; a file written by run.sh model holds 1,024 physical
deals, which are not read). Printed per 100 hands in the unit of the payouts (percent of the prize pool where they
sum to 100), model minus physical:
  each seat's difference by model, with the sums over the seats of the absolute differences: whole, while the seat
  is in the hand, and after its fold;
  by the number of seats left at the end of the hand, the sums over the seats of the signed differences, whole and
  after the fold;
  each model's own NashConv of the profile and, where its file holds the full physical deals, what its best
  responses gain against the profile on physical deals, summed over the seats;
  over the cells (a seat and a number of seats left, with deals), whole and after the fold: how many differ by
  more than three standard errors, the sum of the absolute differences with that of the errors, and the cell with
  the largest difference in errors.
An error is a standard error; that of a sum over seats is the sum of the seats' standard errors, an upper bound
(the seats share the deals). With --json the numbers are also written to FILE.
"""
import argparse
import json
import pathlib

# The trunk's seat order, for the config of this experiment.
SEATS = ["BTN", "SB", "BB", "UTG", "HJ", "CO"]
VARIANTS = ["model", "fold-cards", "disjoint-hands", "board-cards"]


def cells(result, real, key):
    """A summary of the differences of every seat and number of seats left that has deals."""
    found = [(100 * (m[key][k] - x["mean"]), 100 * x["stderr"], seat, k)
             for seat, (m, r) in enumerate(zip(result["l0"]["seats"], real))
             for k, x in enumerate(r[key]) if x["stderr"] > 0]
    difference, error, seat, k = max(found, key=lambda cell: abs(cell[0]) / cell[1])
    return {"count": len(found), "beyond_three_errors": sum(abs(d) > 3 * e for d, e, _, _ in found),
            "absolute": sum(abs(d) for d, _, _, _ in found), "error": sum(e for _, e, _, _ in found),
            "largest": {"seat": SEATS[seat], "seats_left": k, "difference": difference, "error": error}}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=pathlib.Path)
    parser.add_argument("names", nargs="+")
    parser.add_argument("--physical", default="model")
    parser.add_argument("--variants", nargs="+", default=VARIANTS)
    parser.add_argument("--json", type=pathlib.Path)
    args = parser.parse_args()
    record = {}
    for name in args.names:
        load = lambda variant: json.loads((args.out / f"{name}.{variant}.json").read_text(encoding="utf-8"))
        physical = load(args.physical)["real"]
        real, deals = physical["seats"], physical["deals"]
        counts = range(1, len(real) + 1)
        models = {variant: load(variant) for variant in args.variants if (args.out / f"{name}.{variant}.json").exists()}
        errors = [100 * r["value"]["stderr"] for r in real]
        # The parts share the deals: their errors are bounded by the sums over the counts.
        folded_errors = [100 * sum(x["stderr"] for x in r["folded_value_by_active_count"]) for r in real]
        rows = {}
        for variant, result in models.items():
            whole = [100 * (m["value"] - r["value"]["mean"]) for m, r in zip(result["l0"]["seats"], real)]
            folded = [100 * (sum(m["folded_value_by_active_count"])
                             - sum(x["mean"] for x in r["folded_value_by_active_count"]))
                      for m, r in zip(result["l0"]["seats"], real)]
            by_count = []
            for k in counts:
                by_count.append({
                    "seats_left": k,
                    "signed": 100 * sum(m["value_by_active_count"][k] - r["value_by_active_count"][k]["mean"]
                                        for m, r in zip(result["l0"]["seats"], real)),
                    "absolute": 100 * sum(abs(m["value_by_active_count"][k] - r["value_by_active_count"][k]["mean"])
                                          for m, r in zip(result["l0"]["seats"], real)),
                    "folded_signed": 100 * sum(
                        m["folded_value_by_active_count"][k] - r["folded_value_by_active_count"][k]["mean"]
                        for m, r in zip(result["l0"]["seats"], real)),
                    "folded_absolute": 100 * sum(
                        abs(m["folded_value_by_active_count"][k] - r["folded_value_by_active_count"][k]["mean"])
                        for m, r in zip(result["l0"]["seats"], real)),
                })
            rows[variant] = {
                "difference": whole, "folded": folded, "active": [w - f for w, f in zip(whole, folded)],
                "absolute": sum(map(abs, whole)), "folded_absolute": sum(map(abs, folded)),
                "active_absolute": sum(abs(w - f) for w, f in zip(whole, folded)),
                "model_value_sum": 100 * sum(m["value"] for m in result["l0"]["seats"]),
                "nash_conv": 100 * result["l0"]["nash_conv"], "by_seats_left": by_count,
                "cells": {"whole": cells(result, real, "value_by_active_count"),
                          "folded": cells(result, real, "folded_value_by_active_count")},
            }
            if result["real"]["deals"] == deals:
                gain = result["real"]["response_gain_sums"][result["response_sets"].index("l0")]
                rows[variant]["response"] = {"gain": 100 * gain["mean"], "error": 100 * gain["stderr"]}
        variants = list(rows)
        print(f"### {name}\n\n{deals:,} deals\n")
        print("| seat | physical | " + " | ".join(variants) + " |")
        print("|---|---:|" + "---:|" * len(variants))
        for i, seat in enumerate(SEATS[:len(real)]):
            print(f"| {seat} | {100 * real[i]['value']['mean']:+.4f} ± {errors[i]:.4f} | "
                  + " | ".join(f"{rows[v]['difference'][i]:+.4f}" for v in variants) + " |")
        for label, key, error in (("sum of absolute values", "absolute", sum(errors)),
                                  ("in the hand", "active_absolute", sum(errors)),
                                  ("after the fold", "folded_absolute", sum(folded_errors))):
            print(f"| {label} | ± {error:.4f} | " + " | ".join(f"{rows[v][key]:.4f}" for v in variants) + " |")
        print("| sum of the model's values | | " + " | ".join(f"{rows[v]['model_value_sum']:+.4f}" for v in variants)
              + " |")
        print("\n| seats left | hands | error | " + " | ".join(f"{v} | {v}, after the fold" for v in variants) + " |")
        print("|---:|---:|---:|" + "---:|---:|" * len(variants))
        shares, count_errors = [], []
        for k in counts:
            shares.append(physical["reach_by_active_count"][k]["mean"])
            count_errors.append(100 * sum(r["value_by_active_count"][k]["stderr"] for r in real))
            print(f"| {k} | {100 * shares[-1]:.2f}% | {count_errors[-1]:.4f} | "
                  + " | ".join(f"{rows[v]['by_seats_left'][k - 1]['signed']:+.4f} | "
                               f"{rows[v]['by_seats_left'][k - 1]['folded_signed']:+.4f}" for v in variants) + " |")
        print("\n| model | its NashConv of the profile | gain of its best responses on physical deals |")
        print("|---|---:|---:|")
        for v in variants:
            response = rows[v].get("response")
            gain = f"{response['gain']:+.4f} ± {response['error']:.4f}" if response else "not measured"
            print(f"| {v} | {rows[v]['nash_conv']:.4f} | {gain} |")
        print("\n| model | part | cells | beyond 3 errors | sum of absolute differences | largest, in errors |")
        print("|---|---|---:|---:|---:|---|")
        for v in variants:
            for label, key in (("whole", "whole"), ("after the fold", "folded")):
                part = rows[v]["cells"][key]
                top = part["largest"]
                print(f"| {v} | {label} | {part['count']} | {part['beyond_three_errors']} | "
                      f"{part['absolute']:.4f} ± {part['error']:.4f} | {top['seat']}, {top['seats_left']} left: "
                      f"{top['difference']:+.4f} ± {top['error']:.4f} ({top['difference'] / top['error']:+.1f}) |")
        print()
        record[name] = {"deals": deals, "per": "100 hands", "seats": SEATS[:len(real)],
                        "physical": [100 * r["value"]["mean"] for r in real], "errors": errors,
                        "folded_errors": folded_errors, "shares_by_seats_left": shares,
                        "errors_by_seats_left": count_errors, "models": rows}
    if args.json:
        args.json.write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
