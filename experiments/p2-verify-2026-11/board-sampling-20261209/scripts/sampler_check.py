#!/usr/bin/env python3
"""Count what the training-board sampler of the trunk deals (board-sampling-20261209).

usage: sampler_check.py DIR [--json FILE]

Reads every DIR/boards-SAMPLING-sSEED.csv written by the example l1_boards (iteration, index of the board in the
iteration, five cards as 4 * rank + suit: flop, turn, river) and prints one table per file. Per feature of a board:
  exact     its mean over every board (each flop with each ordered turn and river), from an enumeration
  mean      its mean over the file's boards, and the difference from exact in the standard errors of as many
            independent boards
  1, 10, 100  the mean squared distance from exact of the means of runs of 1, 10 and 100 consecutive iterations, over
            what independent boards would give (the feature's variance over the number of boards in the run).
            Below 1: the run's boards are spread more evenly than independent draws; above 1: less evenly.
The ratio of n runs is known to about sqrt(2 / n) of itself (2,000 iterations: 3%, 10% and 32%).
"""
import argparse
import itertools
import json
import pathlib
import re

import numpy as np


def features(cards):
    """Feature columns of boards given as an (n, 5) array of 4 * rank + suit."""
    rank, suit = cards // 4, cards % 4
    flop = rank[:, :3]
    sorted_ranks = np.sort(rank, axis=1)
    suits = lambda n: np.stack([(suit[:, :n] == s).sum(axis=1) for s in range(4)], axis=1).max(axis=1)
    # A straight is possible on the river when three board ranks fit in five consecutive ranks (the ace also low).
    have = np.zeros((len(cards), 14), dtype=bool)
    for column in range(5):
        have[np.arange(len(cards)), rank[:, column] + 1] = True
    have[:, 0] = have[:, 13]
    windows = np.stack([have[:, low:low + 5].sum(axis=1) for low in range(10)], axis=1).max(axis=1)
    return {
        "flop: paired": (flop[:, 0] == flop[:, 1]) | (flop[:, 1] == flop[:, 2]) | (flop[:, 0] == flop[:, 2]),
        "flop: one suit": (suit[:, 0] == suit[:, 1]) & (suit[:, 1] == suit[:, 2]),
        "flop: highest rank": flop.max(axis=1),
        "turn: rank": rank[:, 3],
        "turn: pairs the flop": (rank[:, 3:4] == flop).any(axis=1),
        "turn: above the flop": rank[:, 3] > flop.max(axis=1),
        "turn: three of a suit on board": suits(4) >= 3,
        "river: rank": rank[:, 4],
        "river: above the turn board": rank[:, 4] > rank[:, :4].max(axis=1),
        "river: board paired": (sorted_ranks[:, 1:] == sorted_ranks[:, :-1]).any(axis=1),
        "river: three of a suit on board": suits(5) >= 3,
        "river: four of a suit on board": suits(5) >= 4,
        "river: three ranks within five": windows >= 3,
    }


def exact():
    """Mean and variance of every feature over all boards."""
    pairs = np.array([(t, r) for t in range(52) for r in range(52) if t != r])
    sums = squares = None
    count = 0
    for first in range(50):
        flops = np.array([(first, b, c) for b, c in itertools.combinations(range(first + 1, 52), 2)])
        cards = np.concatenate([np.repeat(flops, len(pairs), axis=0), np.tile(pairs, (len(flops), 1))], axis=1)
        live = (cards[:, 3:4] != cards[:, :3]).all(axis=1) & (cards[:, 4:5] != cards[:, :3]).all(axis=1)
        values = np.stack([column.astype(float) for column in features(cards[live]).values()])
        count += values.shape[1]
        total, square = values.sum(axis=1), (values ** 2).sum(axis=1)
        sums = total if sums is None else sums + total
        squares = square if squares is None else squares + square
    assert count == 22100 * 49 * 48
    mean = sums / count
    return mean, squares / count - mean ** 2


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("dir", type=pathlib.Path)
    parser.add_argument("--json", type=pathlib.Path)
    args = parser.parse_args()
    mean, variance = exact()
    record = {}
    for path in sorted(args.dir.glob("boards-*-s*.csv")):
        sampling, seed = re.fullmatch(r"boards-(\w+)-s(\d+)", path.stem).groups()
        rows = np.loadtxt(path, delimiter=",", dtype=np.int64)
        iterations = int(rows[:, 0].max())
        boards = len(rows) // iterations
        assert len(rows) == iterations * boards
        columns = features(rows[:, 2:])
        print(f"### {sampling}, seed {seed}: {iterations:,} iterations of {boards} boards\n")
        print("| feature | exact | mean | difference, in errors | 1 | 10 | 100 |")
        print("|---|---:|---:|---:|---:|---:|---:|")
        entry = record.setdefault(sampling, {})[seed] = {"iterations": iterations, "boards": boards, "features": {}}
        for index, (name, column) in enumerate(columns.items()):
            by_iteration = column.astype(float).reshape(iterations, boards).mean(axis=1)
            ratios = []
            for run in (1, 10, 100):
                means = by_iteration[:iterations // run * run].reshape(-1, run).mean(axis=1)
                ratios.append(((means - mean[index]) ** 2).mean() / (variance[index] / (boards * run)))
            found = by_iteration.mean()
            errors = (found - mean[index]) / (variance[index] / len(rows)) ** 0.5
            print(f"| {name} | {mean[index]:.4f} | {found:.4f} | {errors:+.2f} | "
                  + " | ".join(f"{ratio:.2f}" for ratio in ratios) + " |")
            entry["features"][name] = {"exact": mean[index], "variance": variance[index], "mean": found,
                                       "difference_in_errors": errors, "ratios": dict(zip(("1", "10", "100"), ratios))}
        print()
    if args.json:
        args.json.write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
