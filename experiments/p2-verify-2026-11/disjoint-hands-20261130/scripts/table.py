#!/usr/bin/env python3
"""Tables of run.sh check: a profile's value in each model against physical deals.

usage: table.py OUT NAME [NAME...] [--json FILE]

Reads OUT/NAME.{model,fold-cards,disjoint-hands}.json (l0_real) and prints, per profile, the model's value minus the
physical value by the number of seats left at the end of the hand, in bb/100: summed over the seats with its sign
(what the model adds to or takes from the whole table) and as the sum of the seats' absolute differences (which
also sees value moved from one seat to another). The error given is the sum of the seats' standard errors, an
upper bound (the seats share the deals). With --json the numbers are also written to FILE.
"""
import argparse
import json
import pathlib

VARIANTS = ["model", "fold-cards", "disjoint-hands"]


def load(out, name):
    rows = {}
    for variant in VARIANTS:
        path = pathlib.Path(out) / f"{name}.{variant}.json"
        if path.exists():
            rows[variant] = json.loads(path.read_text(encoding="utf-8"))
    return rows


def by_count(result):
    """Per count of seats left: (sum over seats of model - physical, of its absolute value, of the standard errors)."""
    model = result["l0"]["seats"]
    real = result["real"]["seats"]
    counts = len(model[0]["value_by_active_count"])
    rows = []
    for k in range(1, counts):
        differences = [
            m["value_by_active_count"][k] - r["value_by_active_count"][k]["mean"] for m, r in zip(model, real)
        ]
        error = sum(r["value_by_active_count"][k]["stderr"] for r in real)
        rows.append((100 * sum(differences), 100 * sum(abs(d) for d in differences), 100 * error))
    return rows


def seats(result):
    """Sum over seats of |model - physical| of the whole value, and of the standard errors, bb/100."""
    model = result["l0"]["seats"]
    real = result["real"]["seats"]
    return (
        100 * sum(abs(m["value"] - r["value"]["mean"]) for m, r in zip(model, real)),
        100 * sum(r["value"]["stderr"] for r in real),
    )


def gains(result):
    """Lower bounds of the exploitability on physical deals, bb/100: name -> (sum over seats, standard error)."""
    sums = result["real"]["response_gain_sums"]
    return {name: (100 * s["mean"], 100 * s["stderr"]) for name, s in zip(result["response_sets"], sums)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("out")
    parser.add_argument("names", nargs="+")
    parser.add_argument("--json")
    args = parser.parse_args()
    record = {}
    for name in args.names:
        results = load(args.out, name)
        if not results:
            raise SystemExit(f"no results for {name}")
        first = next(iter(results.values()))
        counts = len(first["l0"]["seats"][0]["value_by_active_count"]) - 1
        print(f"### {name}\n")
        record[name] = {}
        signed, absolute = [], []
        for variant, result in results.items():
            rows = by_count(result)
            total = seats(result)
            nash = 100 * result["l0"]["nash_conv"]
            signed.append(f"|{variant}|" + "|".join(f"{d:+.2f}" for d, _, _ in rows) + f"|{nash:.2f}|")
            absolute.append(f"|{variant}|" + "|".join(f"{a:.2f}" for _, a, _ in rows) + f"|{total[0]:.2f}|")
            record[name][variant] = {
                "by_seats_left": [{"difference": d, "absolute": a, "stderr_bound": e} for d, a, e in rows],
                "per_seat_abs_sum": {"value": total[0], "stderr_bound": total[1]},
                "model_nash_conv": nash,
                "gains": {k: {"sum": v[0], "stderr": v[1]} for k, v in gains(result).items()},
                "deals": result["real"]["deals"],
                "seconds_model": result["timings"]["l0"],
            }
        head = "|".join(f"{k} left" for k in range(1, counts + 1))
        print(f"model - physical, summed over the seats\n\n|model|{head}|model NashConv|")
        print("|---|" + "---:|" * (counts + 1))
        print("\n".join(signed))
        print(f"\nsum over the seats of |model - physical|\n\n|model|{head}|whole value|")
        print("|---|" + "---:|" * (counts + 1))
        print("\n".join(absolute))
        noise = "|".join(f"{e:.2f}" for _, _, e in rows)
        print(f"|sum of the standard errors|{noise}|{total[1]:.2f}|")
        print()
        print("|best responses of|" + "|".join(next(iter(record[name].values()))["gains"]) + "|")
        print("|---|" + "---:|" * len(next(iter(record[name].values()))["gains"]))
        for variant, row in record[name].items():
            cells = "|".join(f"{g['sum']:+.2f} ± {g['stderr']:.2f}" for g in row["gains"].values())
            print(f"|{variant}|{cells}|")
        print()
    if args.json:
        pathlib.Path(args.json).write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
