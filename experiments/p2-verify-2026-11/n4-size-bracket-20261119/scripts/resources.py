#!/usr/bin/env python3
"""Tabulate tree size and memory of the N4 configs with `solvers validate --resources` (nothing is solved).

usage: python resources.py INPUT_DIR --solvers PATH --out TSV [--names L06-n4-11,...] [--threads 4]

For every config in INPUT_DIR/configs (or --names) and one flop of each kind of its line, the placeholder board
is replaced and the config validated once per storage format (f32, i16-f32avg). Columns: nodes, terminals, the
bytes of the strategy storage and the memory estimate of a solve (which also holds the game and workspaces).
"""
import argparse
import csv
import json
from pathlib import Path
import re
import subprocess
import tempfile

# One flop of each kind from the shared band sample of the line (L06: 3bet band, L01: SRP band).
FLOPS = {
    "L06": {"monotone": "2c 7c Tc", "two-tone": "4c Td Qc", "rainbow": "2c 4d 5h", "paired": "9c Jd Jh"},
    "L01": {"monotone": "3c Qc Ac", "two-tone": "3c Jd Kd", "rainbow": "2c 5d Th", "paired": "5c 5d Jh"},
}
STORAGES = ("f32", "i16-f32avg")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input", type=Path)
    ap.add_argument("--solvers", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--names")
    ap.add_argument("--threads", type=int, default=4)
    args = ap.parse_args()
    names = args.names.split(",") if args.names else sorted(p.stem for p in (args.input / "configs").glob("*.toml"))
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for name in names:
            text = (args.input / "configs" / f"{name}.toml").read_text(encoding="utf-8")
            line = name.split("-", 1)[0]
            for kind, flop in FLOPS[line].items():
                row = {"name": name, "kind": kind, "flop": flop}
                for storage in STORAGES:
                    updated, n = re.subn(r'(?m)^board\s*=\s*"Ks 7h 2d"\s*$', f'board = "{flop}"', text)
                    updated, m = re.subn(r'(?m)^storage\s*=\s*"[^"]*"\s*$', f'storage = "{storage}"', updated)
                    if n != 1 or m != 1:
                        raise SystemExit(f"{name}: placeholder board or storage line not found")
                    updated = updated.replace("[run]\n", f"[run]\nthreads = {args.threads}\n", 1)
                    path = Path(tmp) / "run.toml"
                    path.write_text(updated, encoding="utf-8", newline="\n")
                    done = subprocess.run([str(args.solvers), "validate", str(path), "--resources", "--format", "json"],
                                          capture_output=True, text=True)
                    if done.returncode != 0:
                        raise SystemExit(f"{name} {flop} {storage}: {done.stderr.strip()}")
                    r = json.loads(done.stdout)["resources"]
                    if r["storage"] != storage:
                        raise SystemExit(f"{name}: storage {r['storage']} instead of {storage}")
                    row.update(nodes=r["nodes"], terminals=r["terminals"])
                    key = "f32" if storage == "f32" else "mixed"
                    row[f"{key}_storage_gib"] = round(r["f32Bytes" if storage == "f32" else "i16F32avgBytes"] / 2**30, 3)
                    row[f"{key}_estimate_gib"] = round(r["memoryEstimateBytes"] / 2**30, 3)
                rows.append(row)
                print(*row.values(), sep="\t", flush=True)
    with args.out.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
