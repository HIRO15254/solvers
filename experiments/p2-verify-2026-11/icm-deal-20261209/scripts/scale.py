#!/usr/bin/env python3
"""What a big blind is worth at the yardstick's table, in percent of the prize pool: a guide to the size of the
differences that table.py prints. Computed here with the Malmuth-Harville formula, not by the solver.

usage: scale.py

Prints each seat's equity before the hand, what it gains when it takes the blinds and the ante uncontested, and
what one big blind moved from the BB (for the BB: from the BTN) is worth to it.
"""
from functools import lru_cache

SEATS = ["BTN", "SB", "BB", "UTG", "HJ", "CO"]
STACKS = [40.0, 10.0, 20.0, 25.0, 60.0, 15.0]
PAYOUTS = [40.0, 25.0, 15.0, 10.0, 6.0, 4.0]


def equities(stacks):
    stacks = tuple(stacks)

    @lru_cache(None)
    def place(left, rank):
        total = sum(stacks[i] for i in left)
        values = [0.0] * len(stacks)
        if rank == len(PAYOUTS) or total == 0:
            return values
        for i in left:
            chance = stacks[i] / total
            values[i] += chance * PAYOUTS[rank]
            for j, value in enumerate(place(tuple(k for k in left if k != i), rank + 1)):
                values[j] += chance * value
        return values

    return place(tuple(range(len(stacks))), 0)


def main():
    start = equities(STACKS)
    print("| seat | stack (bb) | equity | takes the blinds and the ante | one bb from the BB (BB: from the BTN) |")
    print("|---|---:|---:|---:|---:|")
    for i, seat in enumerate(SEATS):
        stolen = list(STACKS)
        stolen[1] -= 0.5
        stolen[2] -= 2.0
        stolen[i] += 2.5
        moved = list(STACKS)
        moved[0 if i == 2 else 2] -= 1.0
        moved[i] += 1.0
        one = f"{equities(moved)[i] - start[i]:+.3f}"
        print(f"| {seat} | {STACKS[i]:.0f} | {start[i]:.3f} | {equities(stolen)[i] - start[i]:+.3f} | {one} |")


if __name__ == "__main__":
    main()
