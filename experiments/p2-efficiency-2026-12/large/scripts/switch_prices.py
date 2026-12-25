"""Price 250 phase-two sweeps after Large t=7500 using archived data only.

Run: python switch_prices.py runs/large/study232/late-switch/prices [--check]
The input directory contains the evidence and scope notes in assumptions.json.
Default projections are hot/on-VM subtotals, not cloud admission or an invoice.
"""

import argparse
import csv
import hashlib
import io
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from statistics import median


def load(root, name):
    return json.loads((root / f"{name}.json").read_bytes())


def utc(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds")


def calibration(root, assumptions, history, timing):
    run = load(root, "study232-run")
    prior = load(root, "study232-prior-run")
    budget = load(root, "study232-budget")
    proof = load(root, "study232-checkpoint")
    (attempt,) = run["attempts"]
    checkpoints = {e["sweeps"]: e["unixMs"] for e in load(root, "study232-late-events")
                   if e["kind"] == "checkpoint"}
    sweeps, evals, hot, rest = 250, [], [], []
    for segment in load(root, "study232-late-runs"):
        n = segment["iterations"]
        secs = (checkpoints[n] - checkpoints[n - sweeps]) / 1000
        ev = segment["formal_eval_s"]
        if segment["pass1Iterations"] != 500 or n - 500 <= assumptions["calibration_after_phase_iter"]:
            raise ValueError("calibration is not late phase two")
        evals.append(ev)
        hot.append(secs)
        rest.append(secs - sweeps * timing[attempt["machine"]]["median_s"] - ev)
    invested = prior["total_upper"] + history["provision_usd"]
    ceiling = (invested + budget["reserve"] + budget["analysis"] + budget["s3"]
               + assumptions["historical_transfer_allowance_usd"]
               + assumptions["historical_storage_tail_allowance_usd"]
               + assumptions["historical_booking_hours"]
               * (assumptions["historical_recovery_bid_usd_h"]
                  + assumptions["historical_hourly_infrastructure_allowance_usd"]))
    if (prior["phase"] != "discarded" or run["phase"] != "finished"
            or not math.isclose(invested, budget["prior"])
            or not math.isclose(ceiling, budget["max_planned"])
            or not math.isclose(ceiling, run["total_upper"])):
        raise ValueError("historical account provisions do not reconcile")
    if proof["phase"] != 2 or proof["t"] != 7500 or proof["resume"] != 8000:
        raise ValueError("not the verified Large t=7500 checkpoint")
    return dict(
        checkpoint_phase_iter=proof["t"], checkpoint_global_iter=proof["resume"],
        checkpoint_bytes=proof["bytes"], checkpoint_compressed_bytes=proof["size"],
        calibration_machine=attempt["machine"], calibration_samples=len(hot),
        late_hot_250_min_s=min(hot), late_hot_250_max_s=max(hot),
        late_hot_250_median_s=median(hot), late_hot_median_s_iter=median(hot) / sweeps,
        formal_eval_median_s=median(evals), mixed_residual_per_250_s=median(rest),
        historical_initial_staging_s=attempt["staged"] - attempt["started"],
        historical_after_final_checkpoint_to_termination_s=attempt["ended"] - checkpoints[8000] / 1000,
        historical_vm_seconds=attempt["ended"] - attempt["started"],
        historical_launch_price_usd_h=attempt["price"], historical_release_utc=utc(run["released"]),
        hard_cap_usd=budget["cap"], booked_upper_usd=ceiling,
        remaining_provision_usd=budget["cap"] - ceiling,
    )


def mark_frontier(rows, prefix, cost):
    """Ties at the same time and price remain on the frontier."""
    def coordinates(row):
        return row[f"{prefix}_s"], row[cost]

    best = math.inf
    previous = None
    for row in sorted((r for r in rows if r["screened"]), key=coordinates):
        pair = coordinates(row)
        if pair[1] < best or pair == previous:
            row[f"{prefix}_pareto"] = True
            best, previous = pair[1], pair


def planning_rows(markets, model, args, factor):
    historical_extra = (model["historical_initial_staging_s"]
                        + model["historical_after_final_checkpoint_to_termination_s"])
    for market in markets:
        sweeps = args.iterations
        sweep_s = market["bench_median_s_iter"] * factor
        pure = sweeps * sweep_s
        residual = model["mixed_residual_per_250_s"] * (sweeps / 250)
        eval_s = args.evals * args.eval_factor * model["formal_eval_median_s"]
        hot = pure + residual + eval_s
        wall = hot + args.extra_vm_seconds
        rate = market["spot_usd_h"]
        compute = pure * rate / 3600
        billed_spot = wall * rate / 3600
        infra = wall * args.infrastructure_rate / 3600
        subtotal = billed_spot + infra + args.fixed_usd
        archive_reference = (hot + historical_extra) * (rate + args.infrastructure_rate) / 3600 + args.fixed_usd
        yield dict(
            **market, iterations=sweeps, sweep_factor=factor, eval_factor=args.eval_factor,
            formal_evals=args.evals, projected_pure_s_iter=sweep_s,
            projected_pure_usd_iter=compute / sweeps, pure_s=pure, pure_usd=compute,
            hot_s=hot, mixed_residual_s=residual, formal_eval_s=eval_s,
            extra_vm_s=args.extra_vm_seconds, vm_s=wall, vm_s_iter=wall / sweeps,
            vm_spot_usd=billed_spot, infrastructure_usd_h=args.infrastructure_rate,
            infrastructure_usd=infra, fixed_usd=args.fixed_usd, subtotal_usd=subtotal,
            subtotal_usd_iter=subtotal / sweeps,
            historical_archive_ref_extra_vm_s=historical_extra,
            historical_archive_ref_subtotal_usd=archive_reference,
            historical_archive_ref_usd_iter=archive_reference / sweeps,
            remaining_provision_usd=model["remaining_provision_usd"],
            model_subtotal_fits_provision=(subtotal <= model["remaining_provision_usd"]),
            remaining_after_model_usd=model["remaining_provision_usd"] - subtotal,
            pure_pareto=False, vm_pareto=False,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path)
    parser.add_argument("--output", type=Path, help="default: same directory as inputs")
    parser.add_argument("--check", action="store_true", help="compare CSV bytes without rewriting")
    parser.add_argument("--iterations", type=int, default=250)
    parser.add_argument("--evals", type=int, default=1, help="formal evaluation count for this run")
    parser.add_argument("--sweep-factor", type=float, action="append", help="repeat for Ordered sensitivity")
    parser.add_argument("--eval-factor", type=float, default=1)
    parser.add_argument("--extra-vm-seconds", type=float, default=0, help="extra billed VM time outside hot run")
    parser.add_argument("--fixed-usd", type=float, default=0, help="additional storage/transfer/etc., not included by default")
    parser.add_argument("--infrastructure-rate", type=float, help="hourly allowance; default from historical budget")
    args = parser.parse_args()
    a = load(args.inputs, "assumptions")
    if args.infrastructure_rate is None:
        args.infrastructure_rate = a["historical_hourly_infrastructure_allowance_usd"]
    factors = args.sweep_factor or a["sensitivity_factors"]
    if (args.iterations < 1 or args.evals < 0
            or any(not math.isfinite(x) or x < 0 for x in [*factors, args.eval_factor, args.extra_vm_seconds,
                                                         args.fixed_usd, args.infrastructure_rate])
            or min(factors) == 0 or args.eval_factor == 0):
        parser.error("need positive iterations and factors, and finite nonnegative overheads")

    h = load(args.inputs, "study233-benchmark")
    timing = {row["type"]: row for row in h["timings"]}
    template = (args.inputs / "study233-bench.toml").read_bytes()
    for row in timing.values():
        variant = template.replace(b"threads = 32", f"threads = {row['threads']}".encode())
        if (len(row["seconds"]) != 8 or median(row["seconds"]) != row["median_s"]
                or hashlib.sha256(variant).hexdigest() != row["config"]):
            raise ValueError(f"Study233 timing/config mismatch for {row['type']}")
    model = calibration(args.inputs, a, h, timing)
    catalog = {t["name"]: t for group in (16, 65)
               for t in load(args.inputs, f"spot-catalog-x86-{group}")["result"]["types"]}
    mem = load(args.inputs, "study232-admission")["resources"]["memoryEstimateBytes"]
    quota = load(args.inputs, "spot-quota")
    headroom = {r["region"]: q for r in quota["result"]["regions"] for q in r["quotas"]
                if q["quota_code"] == a["standard_quota_code"]}
    markets, placement = [], {}
    for name in ("spot-current", "spot-current-other"):
        doc = load(args.inputs, name)
        snapshots = {r["region"]: r for r in doc["result"]["price_regions"]}
        for sps in doc["result"]["sps"]:
            for loc in sps.get("locations") or ():
                request = sps["request"]
                key = sps["config_id"], loc["location"]
                exact = set(request["types"] or []) == {f"m8a.{n}xlarge" for n in (8, 16, 24)}
                placement[key] = dict(config_id=key[0], location=key[1], profile=sps["profile"],
                                      matched_by=sps["matched_by"], exact_m8a_mix=exact,
                                      capacity=request["capacity"], unit=request["unit"],
                                      single_az=request["single_az"],
                                      types=" ".join(request["types"] or []),
                                      requirements=json.dumps(request["requirements"], sort_keys=True),
                                      score=loc["score"], censored_max=loc["censored_max"], stale=loc["stale"],
                                      quote_utc=utc(doc["as_of"]), observed_utc=utc(loc["last_seen"]))
        for m in doc["result"]["markets"]:
            region, machine, price = m["region"], m["type"], m["min_price_usd"]
            if price is None:
                continue
            b, c, q = timing[machine], catalog[machine], headroom.get(region)
            p = snapshots[region]
            if b["threads"] != c["vcpu"]:
                raise ValueError(f"Study233 affinity/config does not match {machine}")
            available = q is not None and not q["stale"] and q["headroom"] >= c["vcpu"]
            screened = (available and p["price_collection_current"] and c["full_cpu_sustained"]
                        and c["arch"] == "x86_64" and mem < c["memory_gib"] * 2**30)
            advisor = m["advisor"] or {}
            markets.append(dict(
                type=machine, region=region, az_id=m["cheapest_az_id"],
                home_region=(region == a["home_region"]), spot_usd_h=price,
                price_quote_utc=utc(doc["as_of"]), price_snapshot_utc=utc(p["snapshot_at"]),
                price_collection_current=p["price_collection_current"],
                vcpu=c["vcpu"], physical_cores=c["physical_cores"], memory_gib=c["memory_gib"],
                arch=c["arch"], sustained_cpu=c["full_cpu_sustained"], screened=screened,
                quota_utc=utc(q["last_seen"]) if q else None, quota_vcpu=q and q["value"],
                recorded_use_vcpu=q and q["used_vcpu"], headroom_vcpu=q and q["headroom"],
                headroom_after_vcpu=q["headroom"] - c["vcpu"] if q else None,
                advisor_band=advisor.get("band"), advisor_source_utc=(utc(advisor["source_last_modified"])
                                                                      if advisor else None),
                bench_median_s_iter=b["median_s"], bench_min_s_iter=min(b["seconds"]),
                bench_max_s_iter=max(b["seconds"]), bench_utc=utc(b["measured_at"]),
                bench_az_id=b["az"], bench_cpu=b["cpu"], bench_config_sha256=b["config"],
                bench_binary_sha256=h["hashes"]["binary"], bench_tree_sha256=h["hashes"]["tree"],
            ))
    outputs = {"switch-prices-model.csv": [model],
               "switch-prices-placement.csv": [placement[key] for key in sorted(placement)]}
    scenarios = []
    for factor in sorted(set(factors)):
        rows = list(planning_rows(markets, model, args, factor))
        mark_frontier(rows, "pure", "pure_usd")
        mark_frontier(rows, "vm", "subtotal_usd")
        scenarios.extend(sorted(rows, key=lambda r: (not r["screened"], r["subtotal_usd"], r["region"], r["type"])))
    outputs["switch-prices.csv"] = scenarios
    target = args.output or args.inputs
    if not args.check:
        target.mkdir(parents=True, exist_ok=True)
    for name, rows in outputs.items():
        text = io.StringIO()
        writer = csv.DictWriter(text, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: format(value, ".12g") if isinstance(value, float) else value
                             for key, value in row.items()})
        path = target / name
        result = text.getvalue().encode()
        if args.check:
            if path.read_bytes() != result:
                raise ValueError(f"stale or inconsistent output: {path}")
        else:
            path.write_bytes(result)
    print(f"{len(timing)} benchmark types; {len(markets)} regional quotes; "
          f"{len(scenarios)} projected rows; {len(placement)} SPS observations; "
          f"${model['remaining_provision_usd']:.6f} unallocated under historical cap")


if __name__ == "__main__":
    main()
