"""Prints the tables of a `trunk_solve --real-deals` result in bb/100.

usage: python table.py RESULT.json [SEAT_NAME,...]

Values are read from the file as bb per hand and printed as bb per 100 hands. `real - model` is the error of the
model's value, `real - loose` the part from folded cards leaving the board, `loose - model` the part from the
dependence between hole cards. The second argument names the seats in file order (the public benchmark configs
keep positions, not names).
"""

import json
import sys


def cell(estimate):
    return f"{100 * estimate['mean']:+.2f} ± {100 * estimate['stderr']:.2f}"


def held(responses):
    """A half's best response is read on the other half of the boards."""
    a, b = responses[0]["half_gains"][1], responses[1]["half_gains"][0]
    return {"mean": (a["mean"] + b["mean"]) / 2, "stderr": (a["stderr"] ** 2 + b["stderr"] ** 2) ** 0.5 / 2}


def main():
    document = json.load(open(sys.argv[1], encoding="utf-8"))
    model, real = document["evaluation"], document["real"]
    result = real["evaluation"]
    names = sys.argv[2].split(",") if len(sys.argv) > 2 else [seat["name"] for seat in result["seats"]]
    print(f"boards {result['boards']}, deals per board {result['deals_per_board']}, seed {result['seed']}")
    print()
    print("| seat | model | real − model | real − loose | loose − model |")
    print("|---|---|---|---|---|")
    for name, seat in zip(names, result["seats"]):
        v = seat["value"]
        print(
            f"| {name} | {100 * v['model']:+.2f} | {cell(v['real_minus_model'])} | {cell(v['real_minus_loose'])} "
            f"| {cell(v['loose_minus_model'])} |"
        )
    for part in ["real_minus_model", "real_minus_loose", "loose_minus_model"]:
        print()
        print(f"{part} by terminal kind")
        print()
        print("| seat | " + " | ".join(result["kinds"]) + " |")
        print("|---|" + "---|" * len(result["kinds"]))
        for name, seat in zip(names, result["seats"]):
            print(f"| {name} | " + " | ".join(cell(kind[part]) for kind in seat["kinds"]) + " |")
    sets = real["response_sets"]
    print()
    print("| seat | model gain (held) | real gain of the model's response | " + " | ".join(sets[2:]) + " |")
    print("|---|---|---|" + "---|" * len(sets[2:]))
    rows = [(name, m["held_gain"], seat["responses"]) for name, m, seat in zip(names, model["seats"], result["seats"])]
    rows.append(("sum", model["held_nash_conv"], result["response_gain_sums"]))
    for name, gain, responses in rows:
        fitted = " | ".join(cell(response["gain"]) for response in responses[2:])
        print(f"| {name} | {100 * gain:+.2f} | {cell(held(responses))} | {fitted} |")
    if real["fit"]:
        print()
        print("fit: " + json.dumps(real["fit_options"]))


if __name__ == "__main__":
    main()
