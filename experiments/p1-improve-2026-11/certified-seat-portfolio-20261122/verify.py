"""Verify exact portfolio identities and summarize JSONL from the standalone probe."""
import argparse
import hashlib
import json
import math
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
RUNS = ("river-fixed", "turn-fixed", "flop-fixed", "turn-auto")


def require(predicate, message):
    if not predicate:
        raise ValueError(message)


def close(actual, expected, tolerance=1e-12):
    return abs(actual - expected) <= tolerance


def maxerr(xs, ys):
    return max(abs(x - y) for x, y in zip(xs, ys, strict=True))


def next_auto(points, target, cap):
    # Mirrors hu_postflop::run::next_evaluation, with stock half-NashConv input.
    step = 25
    if len(points) >= 2:
        (t0, v0), (t1, v1) = points[-2:]
        if t0 > 0 and v0 > 0 and v1 > 0:
            slope = math.log(v0 / v1) / math.log(t1 / t0)
            if slope > 0.05:
                try:
                    pred = 0.8 * (t1 * math.pow(v1 / target, 1 / slope) - t1)
                except OverflowError:
                    pred = math.inf
                if math.isfinite(pred):
                    step = max(3, min(50, math.ceil(pred)))
    return min((points[-1][0] if points else 0) + step, cap)


def scan(path):
    meta, *rows, stop = [json.loads(line) for line in path.read_text().splitlines()]
    pot = meta["pot_bb"]
    c = meta["payoff_sum_bb"]
    cap = meta["cap"]
    tol = meta["abs_tolerance_bb"]
    require(meta["type"] == "meta" and meta["threads"] == 2, "run header")
    require(meta["seat_order"] == ["OOP", "IP"] and close(tol, 2e-6 * pot), "units/orientation")
    require(meta["targets_pct_pot"] == [0.1, 0.05, 0.02], "report targets")
    require(close(c, 0.5 if path.name.startswith("turn-") else 0.0), "wrong offset for fixture")
    require(meta["terminal_sum_max_abs_err_bb"] <= 1e-11 * pot, "terminal sum")
    require(stop["type"] == "stop" and stop["i"] == cap and stop["reason"] == "iteration_cap", "missing cap")
    require(rows[-1]["i"] == cap and all(row["type"] == "check" for row in rows), "missing checkpoints")
    stock_hist = []
    best = [(math.inf, 0), (math.inf, 0)]  # per responding seat, not policy seat
    proxy = best.copy()
    totals = dict.fromkeys(rows[0]["sec"], 0.0)
    last_cert = math.inf
    by_age = {}
    for row in rows:
        i = row["i"]
        label = f"{path.name}:{i}"
        check = meta["cadence"]
        expected = (next_auto(stock_hist, meta["auto_target_bb"], cap) if check == "auto"
                    else min((stock_hist[-1][0] if stock_hist else 0) + check, cap))
        require(i == expected, f"{label}: cadence")
        stock, mixed = row["stock"], row["mixed"]
        for observed in (stock, mixed):
            ev = observed["ev_bb"]
            gains = observed["gain_bb"]
            require(close(sum(ev), c, tol), f"{label}: EV sum")
            require(min(gains) >= -tol, f"{label}: negative gain")
            origin = [ev[0], -ev[0] if meta["engine_zero_sum"] else ev[1]]
            require(maxerr(observed["br_bb"], [a + b for a, b in zip(origin, gains)]) <= 1e-12,
                    f"{label}: absolute BR reconstruction")
            require(close(observed["pct_pot"], sum(gains) * 50 / pot), f"{label}: % pot conversion")
        stock_hist.append((i, sum(stock["gain_bb"]) / 2))
        previous = best.copy()
        for seat in range(2):
            best[seat] = min(best[seat], (row["exact_br_bb"][seat], i))
            proxy[seat] = min(proxy[seat], (stock["br_bb"][seat], i))
        chosen = [b[0] for b in best]
        ages = [b[1] for b in reversed(best)]
        require(row["ages"] == ages and maxerr(row["incumbent_br_bb"], chosen) <= 1e-12,
                f"{label}: opposing BR minimizers")
        require(row["stock_proxy_ages"] == [b[1] for b in reversed(proxy)], f"{label}: stock proxy ages")
        require(row["capture_bytes"] == [meta["incumbent_bytes"][p] if best[1 - p] != previous[1 - p] else 0
                                          for p in range(2)], f"{label}: capture footprint")
        cert = (sum(chosen) - c) * 50 / pot
        require(close(row["certificate_pct_pot"], cert) and cert <= last_cert + 1e-12,
                f"{label}: monotone constant-sum certificate")
        require(cert <= (sum(row["exact_br_bb"]) - c) * 50 / pot + 1e-12, f"{label}: lost to current")
        last_cert = cert
        errors = {
            "stock_br": maxerr(stock["br_bb"], row["exact_br_bb"]),
            "mixed_br": maxerr(mixed["br_bb"], chosen),
            "mixed_half": abs(cert * pot / 100 - sum(mixed["gain_bb"]) / 2),
            "stock_ev_sum": abs(sum(stock["ev_bb"]) - c),
            "mixed_ev_sum": abs(sum(mixed["ev_bb"]) - c),
        }
        for kind, error in errors.items():
            require(error <= tol and close(row["error_bb"][kind], error), f"{label}: {kind} tolerance")
        seconds = row["sec"]
        require(set(seconds) == set(totals) and all(math.isfinite(s) and s >= 0 for s in seconds.values()),
                f"{label}: timings")
        key = tuple(ages)
        if key not in by_age:
            by_age[key] = row
            if ages == [i, i]:
                require(stock == mixed and seconds["verify_mixed"] == 0, f"{label}: reuse stock")
            else:
                require(seconds["verify_mixed"] > 0 and seconds["swap"] > 0, f"{label}: no stock mix evaluation")
        else:
            require(by_age[key]["mixed"] == mixed and seconds["verify_mixed"] == 0, f"{label}: invalid cached mix")
        for k, v in seconds.items():
            totals[k] += v
        common = totals["cfr"] + totals["stock"]
        confirm = sum(by_age[key]["sec"][k] for k in ("verify_mixed", "swap"))
        row["timings"] = [common, common + sum(totals[k] for k in ("exact_br", "capture", "swap", "verify_mixed")),
                          common + totals["exact_br"] + totals["capture"] + confirm,
                          common + totals["capture"] + confirm]
    split = [r for r in rows if r["ages"][0] != r["ages"][1]]
    audits = [r for r in rows if r["error_bb"]["exact_mixed_br"] is not None]
    require(stop["split_audited"] == bool(split) and audits == split[:1], "first split lacks independent audit")
    if audits:
        require(audits[0]["error_bb"]["exact_mixed_br"] <= 4e-13 * pot, "exact mixed identity")
    print(f'{path.stem}: {len(rows)} checks; cap={cap}; split={len(split)}; '
          f'proxy_age_differences={sum(r["ages"] != r["stock_proxy_ages"] for r in rows)}; '
          f'capture_bytes={sum(sum(r["capture_bytes"]) for r in rows)}; '
          f'mixed_evals={sum(r["sec"]["verify_mixed"] > 0 for r in rows)}')
    print("  final stock/mixed/cert %pot:", rows[-1]["stock"]["pct_pot"],
          rows[-1]["mixed"]["pct_pot"], rows[-1]["certificate_pct_pot"])
    print("  phases (seconds):", {k: round(v, 6) for k, v in totals.items()})
    print("  max errors (BB):", {k: max(r["error_bb"][k] or 0 for r in rows) for k in rows[0]["error_bb"]})
    if split:
        first = split[0]
        historical = min(r["stock"]["pct_pot"] for r in rows if r["i"] <= first["i"])
        print(f'  first split: i={first["i"]} ages={first["ages"]} '
              f'latest={first["stock"]["pct_pot"]:.9f} best_same_age={historical:.9f} '
              f'mix={first["mixed"]["pct_pot"]:.9f} EV={first["mixed"]["ev_bb"]} gain={first["mixed"]["gain_bb"]}')
    for pct in meta["targets_pct_pot"]:
        stock_stop = next((r for r in rows if r["stock"]["pct_pot"] <= pct), None)
        port_stop = next((r for r in rows if max(r["certificate_pct_pot"], r["mixed"]["pct_pot"]) <= pct), None)
        present = lambda r: r["i"] if r else "unreached"
        print(f'  target {pct}%: stock={present(stock_stop)} portfolio={present(port_stop)}', end="")
        if stock_stop and port_stop:
            b = stock_stop["timings"][0]
            print(f"; stock={b:.6f}s portfolio(each/final-only/proxy-final-only)="
                  f"{[round(s, 6) for s in port_stop['timings'][1:]]}")
        else:
            print()
    return meta, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=HERE / "raw")
    parser.add_argument("--binary", type=Path, help="optionally check the original compiled binary")
    args = parser.parse_args()
    manifest = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))
    for relative, expected in manifest["sha256"].items():
        path = ROOT / relative if relative in ("Cargo.lock", ".cargo/config.toml", "Cargo.toml") else HERE / relative
        if relative.startswith("raw/"):
            if args.data != HERE / "raw":
                continue  # replay wall times differ; verify checkpoint structure below instead
            path = args.data / Path(relative).name
        require(hashlib.sha256(path.read_bytes()).hexdigest() == expected, f"SHA-256 mismatch: {relative}")
    if args.binary:
        require(hashlib.sha256(args.binary.read_bytes()).hexdigest() == manifest["binary_sha256"], "binary hash")
    for name in RUNS:
        try:
            meta, rows = scan(args.data / f"{name}.jsonl")
        except ValueError as exc:
            raise SystemExit(f"{name}: {exc}") from exc
        if args.data != HERE / "raw":
            original_meta, *original, _ = [json.loads(line) for line in (HERE / "raw" / f"{name}.jsonl").read_text().splitlines()]
            for key in ("board", "pot_bb", "spr", "nodes", "chance_edges", "hands", "incumbent_bytes"):
                require(meta[key] == original_meta[key], f"{name}: replay {key} differs")
            for row, reference in zip(rows, original, strict=True):
                require(row["i"] == reference["i"] and row["ages"] == reference["ages"], f"{name}: replay ages/cadence differ")
                require(maxerr(row["exact_br_bb"], reference["exact_br_bb"]) <= meta["abs_tolerance_bb"],
                        f"{name}: replay f64 BR differs")
    print("verified:", ", ".join(RUNS))


if __name__ == "__main__":
    main()
