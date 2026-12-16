"""Prints the stage-2 readings from `trunk_solve --real-deals` results and a `profile_distance` result.

usage: python stage2_table.py SEATS LABEL=RESULT.json [LABEL=RESULT.json ...] [--distance DISTANCE.json]

SEATS names the seats in file order (comma separated). Every RESULT.json is one scoring of one solution on
physical deals; values are read as bb per hand and printed as bb per 100 hands. The lower bound of a scoring is
the largest summed real gain among the model's best responses (read on the other half of the boards) and the
fitted response sets.
"""

import json
import sys


def held(responses):
    """A half's best response is read on the other half of the boards."""
    a, b = responses[0]["half_gains"][1], responses[1]["half_gains"][0]
    return {"mean": (a["mean"] + b["mean"]) / 2, "stderr": (a["stderr"] ** 2 + b["stderr"] ** 2) ** 0.5 / 2}


def cell(estimate):
    return f"{100 * estimate['mean']:+.2f} ± {100 * estimate['stderr']:.2f}"


def main():
    args = sys.argv[1:]
    distance = None
    if "--distance" in args:
        at = args.index("--distance")
        distance = json.load(open(args[at + 1], encoding="utf-8"))
        del args[at : at + 2]
    names = args[0].split(",")
    runs = []
    for arg in args[1:]:
        label, path = arg.split("=", 1)
        runs.append((label, json.load(open(path, encoding="utf-8"))))

    print("value error, real − model")
    print()
    print("| seat | " + " | ".join(label for label, _ in runs) + " |")
    print("|---|" + "---|" * len(runs))
    for seat, name in enumerate(names):
        cells = [cell(run["real"]["evaluation"]["seats"][seat]["value"]["real_minus_model"]) for _, run in runs]
        print(f"| {name} | " + " | ".join(cells) + " |")
    sums = []
    for _, run in runs:
        errors = [seat["value"]["real_minus_model"] for seat in run["real"]["evaluation"]["seats"]]
        sums.append(
            f"{100 * sum(abs(e['mean']) for e in errors):.2f} (SE sum {100 * sum(e['stderr'] for e in errors):.2f})"
        )
    print("| sum of absolute values | " + " | ".join(sums) + " |")

    kinds = runs[0][1]["real"]["evaluation"]["kinds"]
    print()
    print("value error by terminal kind, summed over seats")
    print()
    print("| kind | " + " | ".join(label for label, _ in runs) + " |")
    print("|---|" + "---|" * len(runs))
    for k, kind in enumerate(kinds):
        cells = []
        for _, run in runs:
            parts = [seat["kinds"][k]["real_minus_model"] for seat in run["real"]["evaluation"]["seats"]]
            cells.append(f"{100 * sum(p['mean'] for p in parts):+.2f}")
        print(f"| {kind} | " + " | ".join(cells) + " |")

    print()
    print("exploitability, summed over seats")
    print()
    sets = runs[0][1]["real"]["response_sets"]
    print("| scoring | model NashConv | held | real gain of the model's response | " + " | ".join(sets[2:]) + " | lower bound |")
    print("|---|---|---|---|" + "---|" * len(sets[2:]) + "---|")
    bounds = {}
    for label, run in runs:
        model = run["evaluation"]
        responses = run["real"]["evaluation"]["response_gain_sums"]
        candidates = [held(responses)] + [response["gain"] for response in responses[2:]]
        bound = max(candidates, key=lambda e: e["mean"])
        bounds[label] = bound
        print(
            f"| {label} | {100 * model['nash_conv']:.2f} | {100 * model['held_nash_conv']:.2f} | "
            + " | ".join(cell(e) for e in candidates)
            + f" | {cell(bound)} |"
        )
    labels = [label for label, _ in runs]
    print()
    for at, first in enumerate(labels):
        for second in labels[at + 1 :]:
            a, b = bounds[first], bounds[second]
            se = (a["stderr"] ** 2 + b["stderr"] ** 2) ** 0.5
            print(f"lower bound, {first} − {second}: {100 * (a['mean'] - b['mean']):+.2f} ± {100 * se:.2f}")

    if distance:
        print()
        print("first-in raise frequency (%), every raise and all-in")
        print()
        tables = distance["first_in"]
        print("| seat | " + " | ".join(t["profile"] for t in tables) + " |")
        print("|---|" + "---|" * len(tables))
        for row in range(len(tables[0]["first_in"])):
            seat = tables[0]["first_in"][row]["seat"]
            cells = []
            for t in tables:
                entry = t["first_in"][row]
                raised = sum(f for label, f in zip(entry["actions"], entry["frequency"]) if label.startswith("raise"))
                cells.append(f"{100 * raised:.2f}")
            print(f"| {names[seat]} | " + " | ".join(cells) + " |")
        print()
        print("distance of the action rows from the first profile (% of the seat's decisions), and the decisions per hand")
        print()
        print("| seat | " + " | ".join(d["profile"] for d in distance["distances"]) + " | decisions per hand |")
        print("|---|" + "---|" * (len(distance["distances"]) + 1))
        for seat, name in enumerate(names):
            cells = [f"{100 * d['distance'][seat] / d['decisions'][seat]:.2f}" for d in distance["distances"]]
            print(f"| {name} | " + " | ".join(cells) + f" | {distance['distances'][0]['decisions'][seat]:.3f} |")


if __name__ == "__main__":
    main()
