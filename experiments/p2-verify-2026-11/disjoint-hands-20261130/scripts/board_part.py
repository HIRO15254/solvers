#!/usr/bin/env python3
"""What the board adds where two seats are left: physical deals with and without a dealt board.

usage: board_part.py OUT NAME SEATS [--json FILE]

Reads OUT/NAME.form-solver.json (fold_cards: physical hole cards, the showdown from the class-pair table, so the
board ignores the folded seats' cards) and OUT/NAME.fold-cards.json (l0_real: physical hole cards and a board
dealt from the cards nobody holds). Both value the same profile where two seats are left; their models agree,
which is checked. Prints, per seat in bb/100, the --fold-cards model's value, the two physical values and their
difference, the part of the model's error that comes from the board. SEATS names the seats in file order.
"""
import argparse
import json
import pathlib


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("out")
    parser.add_argument("name")
    parser.add_argument("seats")
    parser.add_argument("--json")
    args = parser.parse_args()
    out = pathlib.Path(args.out)
    forms = json.loads((out / f"{args.name}.form-solver.json").read_text(encoding="utf-8"))
    dealt = json.loads((out / f"{args.name}.fold-cards.json").read_text(encoding="utf-8"))
    rows = []
    print("| seat | model | no board | board dealt | model − no board | board part |")
    print("|---|---:|---:|---:|---:|---:|")
    for seat, name in enumerate(args.seats.split(",")):
        # Kinds 1 and 2 are the ends with two seats left; `fixed` is what a folded seat pays, `duel` the showdown.
        parts = [forms["seats"][seat]["kinds"][kind][part] for kind in (1, 2) for part in ("fixed", "duel")]
        model = 100 * sum(part["corrected"] for part in parts)
        table = 100 * sum(part["real"] for part in parts)
        table_error = 100 * sum(part["stderr"] ** 2 for part in parts) ** 0.5
        real = dealt["real"]["seats"][seat]["value_by_active_count"][2]
        other = 100 * dealt["l0"]["seats"][seat]["value_by_active_count"][2]
        if abs(model - other) > 1e-6:
            raise SystemExit(f"the two tools disagree on the model's value of {name}: {model} and {other}")
        board, board_error = 100 * real["mean"], 100 * real["stderr"]
        error = (table_error**2 + board_error**2) ** 0.5
        rows.append(
            {
                "seat": name,
                "model": model,
                "no_board": {"mean": table, "stderr": table_error},
                "board_dealt": {"mean": board, "stderr": board_error},
                "board_part": {"mean": board - table, "stderr": error},
            }
        )
        print(
            f"| {name} | {model:+.2f} | {table:+.2f} ± {table_error:.2f} | {board:+.2f} ± {board_error:.2f} "
            f"| {model - table:+.2f} | {board - table:+.2f} ± {error:.2f} |"
        )
    print()
    print(
        f"sum of |model − no board| {sum(abs(r['model'] - r['no_board']['mean']) for r in rows):.2f}, "
        f"of |board part| {sum(abs(r['board_part']['mean']) for r in rows):.2f}, "
        f"of its standard errors {sum(r['board_part']['stderr'] for r in rows):.2f}"
    )
    if args.json:
        pathlib.Path(args.json).write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
