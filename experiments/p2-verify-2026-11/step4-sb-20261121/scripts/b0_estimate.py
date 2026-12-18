#!/usr/bin/env python3
"""Firm estimate of the cost of step B0 from the first measured flops (reads files only; runs nothing).

usage: python b0_estimate.py RESULTS_DIR LINES.tsv --recorded COND=DIR [...] --price USD_PER_HOUR
           (--env b0.env | --jobs BUNDLE=N [...]) [--ceiling USD] [--spent USD] [--overhead-min 10]
           [--target 0.1%pot] [--prize-divisor 3] [--power 2] [--factor 1.2]

RESULTS_DIR is a (possibly partial) downloaded `results` folder of a B0 run: RESULTS_DIR/out-BUNDLE/TASK/FLOP.json and
.log. LINES.tsv is the lines table of stage_b0.py with one more column, `pot` (the flop pot in the answer's unit;
K6: 100); optional `bundle` (default: cond). --recorded gives the folder of the recorded answers of each condition
(TASK/FLOP.json and .log): it fixes the flops of each line and gives the old iterations, NashConv, nodes and wall
time of each flop. --env b0.env (or --jobs) gives the solves side by side of each bundle; the machine time of a
bundle is the sum of its solves' seconds divided by that number (an upper bound for the concurrency when the memory
admission holds solves back, so the projection errs on the low side for the deepest lines).

Method, per flop:
  extrapolated (p1_precision.py): iterations needed = old iterations * max(1, old NashConv / goal)^(1/P), P = --power;
      goal = 2 * target (NashConv is twice the stopping exploitability) * pot / 100 (the new target of each flop's own
      answer: --target, or the recorded target divided by --prize-divisor when it is in %prizes);
      seconds = old wall / old iterations * iterations needed * --factor (the calibration of Stage C: i16-f32avg at 8
      threads against the recorded f32 at 4 threads; apply 1.0 to see the bare extrapolation)
  measured: a finished flop of the B0 run gives its iterations, its step seconds, its nodes and whether it reached the
      target (cap_hit false)
  projected (flops not finished yet): iterations = extrapolated iterations * c, c = (sum of measured iterations) /
      (sum of extrapolated iterations) over the line's finished flops; seconds = rho * nodes * iterations, rho = the
      line's own measured seconds per node and iteration (else the bundle's, else the extrapolated seconds are used).
      The column `basis` says which: line / bundle / extrap.

Output: per line the measured numbers (flops done, machine hours so far) and the projected ones (machine hours of
the rest, total, USD), next to the extrapolation as p1-precision.md prints it; the total; and the line
"spent so far + estimate of the rest = total, against the ceiling". Spent so far = --spent when given (the actual
instance cost from the launcher's bookkeeping), else the measured machine time of the finished flops * price +
--overhead-min of setup at the price (partial work of solves still running is not counted).
Exit status 1 when spent + rest is above --ceiling.
"""
import argparse
import csv
import json
import re
import statistics
import sys
from pathlib import Path

DONE = re.compile(r"done: iterations=(\d+) wall=([\d.]+)s .* nash_conv=([\d.e+-]+)")
NODES = re.compile(r"tree: nodes=(\d+)")
JOBS_REC = 8  # solves side by side of the recorded runs (8 jobs x 4 threads on 32 cores)


def pct_target(text):
    m = re.fullmatch(r"([\d.]+)%(pot|prizes)", text)
    if not m:
        raise SystemExit(f"unsupported target {text!r}")
    return float(m.group(1)), m.group(2)


def read_flop(folder, task, key):
    """(json dict, log dict) of one flop answer or None."""
    base = Path(folder) / task / key
    j = base.with_suffix(".json")
    if not j.exists():
        return None
    data = json.loads(j.read_text(encoding="utf-8"))
    log = base.with_suffix(".log").read_text(encoding="utf-8", errors="replace") if base.with_suffix(".log").exists() else ""
    d, n = DONE.search(log), NODES.search(log)
    return {"data": data, "iterations": data["summary"]["iterations"], "nash_conv": data["summary"]["nash_conv"],
            "wall": data["summary"]["wall_secs"], "step": data.get("step_seconds", data["summary"]["wall_secs"]),
            "nodes": int(n.group(1)) if n else None, "cap_hit": bool(data.get("cap_hit")),
            "target": data.get("target"), "log_wall": float(d.group(2)) if d else data["summary"]["wall_secs"]}


def read_table(path):
    with path.open(encoding="utf-8", newline="") as f:
        rows = [r for r in f.read().splitlines() if r.strip() and not r.startswith("#")]
    out = []
    for r in csv.DictReader(rows, delimiter="\t"):
        if not r.get("pot"):
            raise SystemExit("the lines table needs a pot column for b0_estimate.py")
        out.append({"cond": r["cond"].strip(), "line": r["line"].strip(), "flops": int(r["flops"]),
                    "pot": float(r["pot"]), "bundle": (r.get("bundle") or "").strip() or r["cond"].strip()})
    return out


def read_env(path):
    text = Path(path).read_text(encoding="utf-8")
    m = re.search(r'(?m)^BUNDLES="([^"]*)"', text)
    if not m:
        raise SystemExit("no BUNDLES= line in the env file")
    jobs = {}
    for item in m.group(1).split():
        parts = item.split(":")
        jobs[parts[0]] = int(parts[1])
    return jobs


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("results", type=Path)
    ap.add_argument("lines", type=Path)
    ap.add_argument("--recorded", action="append", default=[], metavar="COND=DIR", required=True)
    ap.add_argument("--price", type=float, required=True, help="USD per instance hour")
    ap.add_argument("--env", type=Path)
    ap.add_argument("--jobs", action="append", default=[], metavar="BUNDLE=N")
    ap.add_argument("--ceiling", type=float)
    ap.add_argument("--spent", type=float)
    ap.add_argument("--overhead-min", type=float, default=10.0)
    ap.add_argument("--target", default="0.1%pot")
    ap.add_argument("--prize-divisor", type=float, default=3.0)
    ap.add_argument("--power", type=float, default=2.0)
    ap.add_argument("--factor", type=float, default=1.2)
    args = ap.parse_args()

    recorded = {k: Path(v) for k, v in (i.split("=", 1) for i in args.recorded)}
    jobs = read_env(args.env) if args.env else {}
    jobs.update({k: int(v) for k, v in (i.split("=", 1) for i in (j for j in args.jobs))})
    table = read_table(args.lines)
    price_s = args.price / 3600
    tnew_pct, _ = pct_target(args.target)

    lines = []
    bundle_rate = {}  # bundle -> [sum seconds, sum node-iterations] of finished flops
    for row in table:
        cond, line, bundle = row["cond"], row["line"], row["bundle"]
        if bundle not in jobs:
            raise SystemExit(f"no jobs-side-by-side for bundle {bundle} (use --env or --jobs {bundle}=N)")
        rec = recorded[cond]
        task = next((p.name for p in rec.iterdir() if p.name.startswith(line + "-")), None)
        if task is None:
            raise SystemExit(f"{cond} {line}: no recorded answer in {rec}")
        keys = sorted(p.stem for p in (rec / task).glob("*.json"))
        flops = []
        for key in keys:
            old = read_flop(rec, task, key)
            if old is None or old["nodes"] is None:
                raise SystemExit(f"{cond} {line} {key}: recorded log missing")
            if not old["data"]["target"].endswith(("%pot", "%prizes")):
                raise SystemExit("unsupported recorded target")
            vold, unit = pct_target(old["data"]["target"])
            vnew = vold / args.prize_divisor if unit == "prizes" else tnew_pct
            goal = 2 * vnew / 100 * row["pot"]
            need = old["iterations"] * max(1.0, old["nash_conv"] / goal) ** (1 / args.power)
            extrap_s = old["log_wall"] / old["iterations"] * need * args.factor
            new = read_flop(args.results / f"out-{bundle}", task, key)
            flops.append({"key": key, "old": old, "need": need, "extrap_s": extrap_s, "new": new, "nodes": old["nodes"]})
        if len(flops) != row["flops"]:
            print(f"WARNING {cond} {line}: table says {row['flops']} flops, recorded answer has {len(flops)}", file=sys.stderr)
        for f in flops:
            if f["new"] and f["new"]["nodes"]:
                r = bundle_rate.setdefault(bundle, [0.0, 0.0])
                r[0] += f["new"]["wall"]
                r[1] += f["new"]["nodes"] * f["new"]["iterations"]
        lines.append({"row": row, "task": task, "flops": flops})

    print(f"B0 estimate from {args.results} at {args.price} USD/h; extrapolation P={args.power:g}, calibration factor {args.factor:g}")
    print("MEASURED = from finished flops of this run; PROJECTED = model for the flops not finished; "
          "EXTRAPOLATED = p1-precision.md method on the recorded answers only.")
    print()
    print("| bundle | line | jobs | flops done / total (MEASURED) | target not reached (MEASURED) | machine h so far (MEASURED) | "
          "iterations per flop measured / extrapolated (median) | basis | machine h of the rest (PROJECTED) | "
          "line total h | line total USD (measured + projected) | EXTRAPOLATED h, factor 1 | EXTRAPOLATED USD, factor applied |")
    print("|---|---|---:|---:|---:|---:|---|---|---:|---:|---:|---:|---:|")
    tot = {"meas": 0.0, "rest": 0.0, "extrap1": 0.0, "extrap": 0.0}
    done_n = all_n = 0
    for item in lines:
        row, flops = item["row"], item["flops"]
        j = jobs[row["bundle"]]
        fin = [f for f in flops if f["new"]]
        meas = sum(f["new"]["step"] for f in fin) / j
        notreached = sum(f["new"]["cap_hit"] for f in fin)
        extrap1 = sum(f["extrap_s"] for f in flops) / args.factor / JOBS_REC
        extrap = sum(f["extrap_s"] for f in flops) / JOBS_REC
        rest_flops = [f for f in flops if not f["new"]]
        if fin and all(f["new"]["nodes"] for f in fin):
            c = sum(f["new"]["iterations"] for f in fin) / sum(f["need"] for f in fin)
            rho = sum(f["new"]["wall"] for f in fin) / sum(f["new"]["nodes"] * f["new"]["iterations"] for f in fin)
            basis = "line"
        elif row["bundle"] in bundle_rate and bundle_rate[row["bundle"]][1] > 0:
            c, rho = 1.0, bundle_rate[row["bundle"]][0] / bundle_rate[row["bundle"]][1]
            basis = "bundle"
        else:
            c, rho, basis = 1.0, None, "extrap"
        if rest_flops and rho is not None:
            rest = sum(rho * f["nodes"] * f["need"] * c for f in rest_flops) / j
        else:
            rest = sum(f["extrap_s"] for f in rest_flops) / JOBS_REC if rest_flops else 0.0
            if rest_flops:
                basis = "extrap"
        if not rest_flops:
            basis = "done"
        mi = f"{statistics.median(f['new']['iterations'] for f in fin):.0f}" if fin else "-"
        ei = statistics.median(f["need"] for f in (fin or flops))
        tot["meas"] += meas
        tot["rest"] += rest
        tot["extrap1"] += extrap1
        tot["extrap"] += extrap
        done_n += len(fin)
        all_n += len(flops)
        print(f"| {row['bundle']} | {row['cond']} {row['line']} | {j} | {len(fin)} / {len(flops)} | {notreached} | "
              f"{meas / 3600:.3f} | {mi} / {ei:.0f} | {basis} | {rest / 3600:.3f} | {(meas + rest) / 3600:.3f} | "
              f"{(meas + rest) * price_s:.3f} | {extrap1 / 3600:.3f} | {extrap * price_s:.3f} |")
    print()
    spent_basis = "given by --spent" if args.spent is not None else \
        f"MEASURED machine time of the finished flops x price + {args.overhead_min:g} min setup at the price"
    spent = args.spent if args.spent is not None else tot["meas"] * price_s + args.overhead_min * 60 * price_s
    rest_usd = tot["rest"] * price_s
    total = spent + rest_usd
    print(f"flops finished {done_n} / {all_n}")
    print(f"MEASURED: machine time of finished flops {tot['meas'] / 3600:.2f} h")
    print(f"PROJECTED: machine time of the rest {tot['rest'] / 3600:.2f} h = {rest_usd:.2f} USD")
    print(f"EXTRAPOLATED (p1-precision.md method, all flops, no measurement): {tot['extrap1'] / 3600:.2f} h at factor 1, "
          f"{tot['extrap'] / 3600:.2f} h = {tot['extrap'] * price_s:.2f} USD at factor {args.factor:g}")
    print(f"spent so far ({spent_basis}) {spent:.2f} USD + estimate of the rest (PROJECTED) {rest_usd:.2f} USD = {total:.2f} USD")
    if args.ceiling is not None:
        above = total > args.ceiling
        print(f"ceiling {args.ceiling:.2f} USD: {'ABOVE the ceiling' if above else 'within the ceiling'}")
        sys.exit(1 if above else 0)


if __name__ == "__main__":
    main()
