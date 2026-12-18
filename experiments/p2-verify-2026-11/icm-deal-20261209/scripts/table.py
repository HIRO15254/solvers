#!/usr/bin/env python3
"""Tables of yardstick.sh check: a profile's value in the trunk model against physical deals, with tournament prizes.

usage: table.py OUT NAME [NAME...] [--json FILE]

Reads OUT/NAME.model.json (l0_real). Printed per 100 hands in the unit of the payouts (percent of the prize pool
where they sum to 100), model minus physical:
  each seat's whole value, and its parts while the seat is in the hand and after its fold;
  by the number of seats left at the end of the hand, the share of the hands and the sums over the seats of the
  signed and of the absolute differences, whole and after the fold;
  on physical deals, what the seats' responses gain against the profile, summed over the seats: the model's best
  responses and the responses fitted on other physical deals (a lower bound of the exploitability), next to the
  model's own NashConv.
An error is a standard error; that of a sum over seats is the sum of the seats' standard errors, an upper bound
(the seats share the deals). With --json the numbers are also written to FILE.
"""
import argparse
import json
import pathlib

# The trunk's seat order, for the two configs of this experiment.
SEATS = {2: ["BTN", "BB"], 6: ["BTN", "SB", "BB", "UTG", "HJ", "CO"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=pathlib.Path)
    parser.add_argument("names", nargs="+")
    parser.add_argument("--json", type=pathlib.Path)
    args = parser.parse_args()
    record = {}
    for name in args.names:
        result = json.loads((args.out / f"{name}.model.json").read_text(encoding="utf-8"))
        model, real = result["l0"]["seats"], result["real"]["seats"]
        seats = SEATS.get(len(real), [seat["name"] for seat in real])
        counts = range(1, len(seats) + 1)
        print(f"### {name}\n\n{result['real']['deals']:,} deals; model NashConv {100 * result['l0']['nash_conv']:.4f}\n")
        print("| seat | model | physical | difference | in the hand | after the fold |")
        print("|---|---:|---:|---:|---:|---:|")
        rows = []
        for seat, m, r in zip(seats, model, real):
            folded = sum(m["folded_value_by_active_count"]) - sum(x["mean"] for x in r["folded_value_by_active_count"])
            # The parts share the deals: their errors are bounded by the sums over the counts.
            folded_error = sum(x["stderr"] for x in r["folded_value_by_active_count"])
            whole = m["value"] - r["value"]["mean"]
            rows.append({"seat": seat, "model": 100 * m["value"], "physical": 100 * r["value"]["mean"],
                         "error": 100 * r["value"]["stderr"], "difference": 100 * whole,
                         "active": 100 * (whole - folded), "folded": 100 * folded, "folded_error": 100 * folded_error})
            row = rows[-1]
            print(f"| {row['seat']} | {row['model']:+.4f} | {row['physical']:+.4f} ± {row['error']:.4f} | "
                  f"{row['difference']:+.4f} | {row['active']:+.4f} | {row['folded']:+.4f} ± {row['folded_error']:.4f} |")
        totals = {key: sum(abs(row[key]) for row in rows) for key in ("difference", "active", "folded")}
        totals["error"] = sum(row["error"] for row in rows)
        totals["folded_error"] = sum(row["folded_error"] for row in rows)
        print(f"| sum of absolute values | | ± {totals['error']:.4f} | {totals['difference']:.4f} | "
              f"{totals['active']:.4f} | {totals['folded']:.4f} ± {totals['folded_error']:.4f} |")
        print("\n| seats left | hands | signed | absolute | after the fold, signed | after the fold, absolute | error |")
        print("|---:|---:|---:|---:|---:|---:|---:|")
        by_count = []
        for k in counts:
            whole = [100 * (m["value_by_active_count"][k] - r["value_by_active_count"][k]["mean"])
                     for m, r in zip(model, real)]
            folded = [100 * (m["folded_value_by_active_count"][k] - r["folded_value_by_active_count"][k]["mean"])
                      for m, r in zip(model, real)]
            error = 100 * sum(r["value_by_active_count"][k]["stderr"] for r in real)
            by_count.append({"seats_left": k, "share": result["real"]["reach_by_active_count"][k]["mean"],
                             "signed": sum(whole), "absolute": sum(map(abs, whole)),
                             "folded_signed": sum(folded), "folded_absolute": sum(map(abs, folded)), "error": error,
                             "per_seat": whole, "per_seat_folded": folded})
            row = by_count[-1]
            print(f"| {k} | {100 * row['share']:.2f}% | {row['signed']:+.4f} | {row['absolute']:.4f} | "
                  f"{row['folded_signed']:+.4f} | {row['folded_absolute']:.4f} | {row['error']:.4f} |")
        print("\n| response | gain on physical deals, summed over the seats |")
        print("|---|---:|")
        responses = []
        for label, gain in zip(result["response_sets"], result["real"]["response_gain_sums"]):
            responses.append({"response": label, "gain": 100 * gain["mean"], "error": 100 * gain["stderr"]})
            print(f"| {label} | {responses[-1]['gain']:+.4f} ± {responses[-1]['error']:.4f} |")
        record[name] = {"deals": result["real"]["deals"], "units": result["units"], "per": "100 hands", "seats": rows,
                        "nash_conv": 100 * result["l0"]["nash_conv"], "totals": totals, "by_seats_left": by_count,
                        "responses": responses}
        print()
    if args.json:
        args.json.write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
