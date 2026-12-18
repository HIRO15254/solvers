#!/usr/bin/env python3
"""Tables of job_score.sh: a solution's value in the trunk model against physical deals, with flop leaves.

usage: table.py DIR --prizes SUM NAME [NAME...] [--json FILE]

Reads DIR/NAME.real.json (trunk_solve --evaluate-profile with --real-deals and the card corrections in the model)
and, where it exists, DIR/NAME.plain.json (the same solution and boards in the model without the corrections; its
physical values are those of NAME.real.json, which do not depend on the model). Printed per 100 hands in percent
of the prize pool (SUM is the sum of the payouts in the config's unit), model minus physical:
  each seat's difference in each model, with the sums over the seats of the absolute differences;
  the corrected model's difference by the kind of the hand's end, signed and absolute sums over the seats, and how
  many seats differ by more than three standard errors there;
  the corrected model's NashConv of the solution, and what responses gain against it on physical deals, summed over
  the seats: the model's best responses of each half of the boards read on the other half, the responses fitted
  to physical deals on other boards, and the fitted ones kept only where their fitted gain is z errors above zero.
An error is a standard error over the boards; the corrected model's difference is paired with the deals board by
board, the plain model's is not (its error is that of the physical value). The error of a sum over seats is the sum
of the seats' errors, an upper bound. With --json the numbers are also written to FILE.
"""
import argparse
import json
import pathlib

# The trunk's seat order.
SEATS = ["BTN", "SB", "BB", "UTG", "HJ", "CO"]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("dir", type=pathlib.Path)
    parser.add_argument("names", nargs="+")
    parser.add_argument("--prizes", type=float, required=True)
    parser.add_argument("--json", type=pathlib.Path)
    args = parser.parse_args()
    unit = 100 * 100 / args.prizes
    record = {}
    for name in args.names:
        scored = json.loads((args.dir / f"{name}.real.json").read_text(encoding="utf-8"))
        real = scored["real"]["evaluation"]
        seats = real["seats"]
        plain_path = args.dir / f"{name}.plain.json"
        plain = json.loads(plain_path.read_text(encoding="utf-8")) if plain_path.exists() else None
        if plain:
            assert plain["evaluation_options"]["boards"] == real["boards"], "the plain model's boards differ"
        row = {"boards": real["boards"], "deals_per_board": real["deals_per_board"], "seats": [], "kinds": []}
        print(f"### {name}\n\n{real['boards']:,} boards x {real['deals_per_board']:,} deals; the board avoids "
              f"{100 * real['real_deal_share']:.1f}% of them\n")
        print("| seat | physical | corrected model - physical |" + (" plain model - physical |" if plain else ""))
        print("|---|---:|---:|" + ("---:|" if plain else ""))
        for i, seat in enumerate(seats):
            value = seat["value"]
            entry = {"seat": SEATS[i], "physical": unit * value["real"]["mean"],
                     "physical_error": unit * value["real"]["stderr"],
                     "corrected": -unit * value["real_minus_model"]["mean"],
                     "corrected_error": unit * value["real_minus_model"]["stderr"]}
            line = (f"| {SEATS[i]} | {entry['physical']:+.3f} ± {entry['physical_error']:.3f} | "
                    f"{entry['corrected']:+.3f} ± {entry['corrected_error']:.3f} |")
            if plain:
                entry["plain"] = unit * (plain["evaluation"]["seats"][i]["value"] - value["real"]["mean"])
                line += f" {entry['plain']:+.3f} ± {entry['physical_error']:.3f} |"
            row["seats"].append(entry)
            print(line)
        row["corrected_absolute"] = sum(abs(s["corrected"]) for s in row["seats"])
        row["corrected_error"] = sum(s["corrected_error"] for s in row["seats"])
        line = f"| sum of absolute values | | {row['corrected_absolute']:.3f} ± {row['corrected_error']:.3f} |"
        if plain:
            row["plain_absolute"] = sum(abs(s["plain"]) for s in row["seats"])
            row["plain_error"] = sum(s["physical_error"] for s in row["seats"])
            line += f" {row['plain_absolute']:.3f} ± {row['plain_error']:.3f} |"
        print(line)
        print("\n| end of the hand | signed sum | absolute sum | error | seats beyond three errors |")
        print("|---|---:|---:|---:|---:|")
        for k, kind in enumerate(real["kinds"]):
            differences = [(-unit * s["kinds"][k]["real_minus_model"]["mean"],
                            unit * s["kinds"][k]["real_minus_model"]["stderr"]) for s in seats]
            entry = {"kind": kind, "signed": sum(d for d, _ in differences),
                     "absolute": sum(abs(d) for d, _ in differences), "error": sum(e for _, e in differences),
                     "beyond_three_errors": sum(abs(d) > 3 * e for d, e in differences if e > 0)}
            row["kinds"].append(entry)
            print(f"| {kind} | {entry['signed']:+.3f} | {entry['absolute']:.3f} | {entry['error']:.3f} | "
                  f"{entry['beyond_three_errors']} |")
        sets = scored["real"]["response_sets"]
        sums = real["response_gain_sums"]
        a, b = sums[0]["half_gains"][1], sums[1]["half_gains"][0]
        row["nash_conv"] = unit * scored["evaluation"]["nash_conv"]
        row["held_nash_conv"] = unit * scored["evaluation"]["held_nash_conv"]
        row["responses"] = {"model": {"gain": unit * (a["mean"] + b["mean"]) / 2,
                                      "error": unit * (a["stderr"] ** 2 + b["stderr"] ** 2) ** 0.5 / 2}}
        for s, label in enumerate(sets[2:], 2):
            row["responses"][label] = {"gain": unit * sums[s]["gain"]["mean"], "error": unit * sums[s]["gain"]["stderr"]}
        print(f"\nThe corrected model's NashConv of the solution: {row['nash_conv']:.3f} "
              f"(best responses of one half of the boards read on the other: {row['held_nash_conv']:.3f})\n")
        print("| responses | gain on physical deals, summed over the seats |")
        print("|---|---:|")
        for label, response in row["responses"].items():
            print(f"| {label} | {response['gain']:+.3f} ± {response['error']:.3f} |")
        print()
        record[name] = row
    if args.json:
        args.json.write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
