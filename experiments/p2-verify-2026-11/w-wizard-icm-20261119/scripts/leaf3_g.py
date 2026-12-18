"""The transferred amounts g of the leaf3 transfer mode at the HU leaves "one raise, everyone else folds, the BB calls".

usage: python leaf3_g.py LOG.jsonl          (the file of trunk_solve --l1-leaf3-log)
       python leaf3_g.py EXPORT.json[.gz]   (a node_ev_cards export made with --l1-leaf3-transfer true)

Rows of both inputs: {"path", "seat", "terminal", "g", "weight"} (the log also has "iteration"). Only the leaves
whose path has six actions, one raise and one call at the end are kept: the caller is the BB (seat 2) and the
raiser is the other seat of the leaf. Per leaf and iteration: g of the caller and of the raiser, their sum, and
the relative difference of the two seats' weights (caller minus raiser, over their mean).
"""
import collections
import gzip
import json
import sys


def rows_of(path):
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as f:
        if path.endswith(".jsonl"):
            return [json.loads(line) for line in f if line.strip()]
        return [dict(r, iteration=None) for r in json.load(f)["leaf3_transfer"]]


def main():
    leaves = collections.defaultdict(lambda: collections.defaultdict(dict))
    for r in rows_of(sys.argv[1]):
        kinds = [t.split(":")[0] for t in r["path"].split("/")]
        if len(kinds) != 6 or kinds[-1] != "call" or sum(k.startswith("raise") for k in kinds) != 1 or kinds.count("call") != 1:
            continue
        leaves[r["path"]][r.get("iteration")][r["seat"]] = (r["g"], r["weight"])
    names = ["LJ", "HJ", "CO", "BTN", "SB"]
    print("| leaf (raiser) | iteration | g caller | g raiser | sum | weights: caller - raiser, % of their mean |")
    print("|---|---:|---:|---:|---:|---:|")
    for path in sorted(leaves, key=lambda p: [t.split(":")[0] for t in p.split("/")].index("raise-to")):
        position = names[[t.split(":")[0].startswith("raise") for t in path.split("/")].index(True)]
        for iteration, seats in sorted(leaves[path].items(), key=lambda kv: kv[0] or 0):
            if len(seats) != 2:
                continue
            # Seat numbers count from the button: BTN 0, SB 1, BB 2, then LJ 3, HJ 4, CO 5 at six seats.
            caller = 2 if 2 in seats else max(seats)
            raiser = next(s for s in seats if s != caller)
            (gc, wc), (gr, wr) = seats[caller], seats[raiser]
            print(f"| {position} | {'' if iteration is None else iteration} | {gc:+.4f} | {gr:+.4f} | {gc + gr:+.4f} | "
                  f"{100 * (wc - wr) / ((wc + wr) / 2):+.2f} |")


if __name__ == "__main__":
    main()
