"""Recount sampled entries of the product's heads-up showdown table (T2) independently.

python -B audit_duel_equity.py T2_FILE OUT_JSON [--random 8] [--seed 201] [--partial JSONL]

T2_FILE is the product cache `p2-trunk/t2-v1.bin` (read as data only). Every entry is checked
for symmetry and for its total against independent combo counting; sampled class pairs are
recounted over all 48C5 boards with the evaluator in audit_duel_core. With --partial, finished
pairs are appended to a scratch JSONL and reused by a rerun (memory pressure can stop a run).
"""
from argparse import ArgumentParser
import hashlib
import json
import os
import time

import numpy as np
import psutil

import audit_duel_core as core

FIXED = [("AA", "KK"), ("KK", "AA"), ("AKs", "AKo"), ("72o", "72o"), ("54s", "A2o"), ("T9s", "98s"),
         ("22", "AKo"), ("A5s", "KQo"), ("32o", "32s"), ("QJs", "QJs")]


def main():
    p = ArgumentParser()
    p.add_argument("t2")
    p.add_argument("out")
    p.add_argument("--random", type=int, default=8)
    p.add_argument("--seed", type=int, default=201)
    p.add_argument("--partial")
    a = p.parse_args()
    proc = psutil.Process()
    proc.cpu_affinity([0])
    started = time.time()
    t2 = core.load_t2(a.t2)
    pairs = core.pair_counts()
    totals_ok = bool((t2.sum(2) == pairs * core.BOARDS_48).all())
    symmetric = bool((t2[:, :, 0] == t2.transpose(1, 0, 2)[:, :, 2]).all()
                     and (t2[:, :, 1] == t2[:, :, 1].T).all())
    rng = np.random.default_rng(a.seed)
    sample = [(core.INDEX[x], core.INDEX[y]) for x, y in FIXED]
    sample += [tuple(int(v) for v in rng.integers(0, core.NUM_CLASSES, 2)) for _ in range(a.random)]
    boards50 = core.combination_index(50, 5)
    done = {}
    if a.partial and os.path.exists(a.partial):
        with open(a.partial, encoding="utf8") as f:
            for line in f:
                row = json.loads(line)
                done[(row["hero"], row["villain"])] = row
    rows = []
    for c, d in sample:
        key = (core.LABELS[c], core.LABELS[d])
        if key not in done:
            t = time.time()
            mine = core.exact_counts(c, d, boards50)
            done[key] = {"hero": key[0], "villain": key[1], "independent": mine.tolist(),
                         "equity": float((mine[0] + mine[1] / 2) / mine.sum()), "seconds": round(time.time() - t, 2)}
            if a.partial:
                with open(a.partial, "a", encoding="utf8") as f:
                    f.write(json.dumps(done[key]) + "\n")
        row = dict(done[key], product_t2=t2[c, d].tolist())
        row["equal"] = row["independent"] == row["product_t2"]
        rows.append(row)
        print(row, flush=True)
    result = {
        "t2_file_sha256": hashlib.sha256(open(a.t2, "rb").read()).hexdigest(),
        "all_entries": {"count": core.NUM_CLASSES ** 2, "totals_equal_pairs_times_48c5": totals_ok,
                        "win_lose_symmetric": symmetric},
        "sampled_pairs": rows,
        "sampled_equal": sum(r["equal"] for r in rows),
        "sampled_total": len(rows),
        "seed": a.seed,
        "seconds": round(time.time() - started, 1),
        "peak_working_set_mib": round(proc.memory_info().peak_wset / 2 ** 20, 1),
        "cpu_affinity": proc.cpu_affinity(),
    }
    with open(a.out, "w", encoding="utf8") as f:
        json.dump(result, f, indent=1, ensure_ascii=False)
        f.write("\n")


if __name__ == "__main__":
    main()
