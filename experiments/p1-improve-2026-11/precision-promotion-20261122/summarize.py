"""Check matching experiment controls and condense one or more case/repeat triplets."""
import argparse
import json
import math
from pathlib import Path


TARGETS = (0.1, 0.02, 0.005)
MODES = ("f32", "mixed", "promotion")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def summarize(paths):
    groups = {}
    for path in paths:
        label, mode = path.stem.rsplit("-", 1)
        row = json.loads(path.read_bytes())
        group = groups.setdefault(label, {})
        require(mode == row["mode"] and mode not in group, f"bad or repeated mode: {path}")
        group[mode] = row

    summaries = {}
    for label, group in sorted(groups.items()):
        require(set(group) == set(MODES), f"missing control: {label}")
        f32, mixed, promotion = (group[mode] for mode in MODES)
        keys = ("config", "config_blake3", "threads", "cap", "check_every", "metric", "pot_bb",
                "max_memory_bytes", "target_pct", "promotion_threshold_pct")
        meta = {k: f32[k] for k in keys}
        cap = meta["cap"]
        every = meta["check_every"]
        traces = {}
        for mode, row in group.items():
            require(all(row[k] == meta[k] for k in keys), f"unmatched controls: {label}/{mode}")
            require(tuple(row["target_pct"]) == TARGETS, f"unexpected targets: {label}/{mode}")
            checks = row["checks"]
            trace = {i: pct for i, pct, _, _ in checks}
            traces[mode] = trace
            require(list(trace) == list(range(every, cap + 1, every)) and len(trace) == len(checks),
                    f"nonuniform cadence or cap: {label}/{mode}")
            require(all(math.isfinite(pct) for pct in trace.values()), f"nonfinite: {label}/{mode}")
            for target, hit in zip(TARGETS, row["targets"], strict=True):
                first = next(((i, pct, core, elapsed) for i, pct, core, elapsed in checks
                              if pct <= target), None)
                observed = None if hit is None else tuple(hit[k] for k in row["check_columns"])
                require(first == observed, f"wrong first hit at {target}: {label}/{mode}")
            require(sum(row["iterations_mixed_f32"]) == cap, f"step count: {label}/{mode}")
            require(row["stop_reason"] == "iteration_cap_all_curves", f"stop reason: {label}/{mode}")

        first_promote = next((i for i, pct in traces["mixed"].items()
                              if pct <= meta["promotion_threshold_pct"]), None)
        event = promotion["promotion"]
        require(f32["promotion"] is None and mixed["promotion"] is None,
                f"static mode switched: {label}")
        require(f32["iterations_mixed_f32"] == [0, cap] and mixed["iterations_mixed_f32"] == [cap, 0],
                f"static backend not constant: {label}")
        if first_promote is not None:
            require(event is not None and event["iteration"] == first_promote,
                    f"wrong promotion boundary: {label}")
            require(promotion["iterations_mixed_f32"] == [first_promote, cap - first_promote],
                    f"phase iterations: {label}")
            require(all(event[k] for k in ("same_game_and_root_weight_bits",
                                          "average_sum_and_policy_bits_equal", "decode_bits_checked")),
                    f"conversion invariant: {label}")
            require(max(event["max_current_policy_error_f32"], event["max_current_policy_error_f64"])
                    <= 1e-6 and event["max_ev_br_gain_error_bb"] <= 1e-10,
                    f"policy/value conversion tolerance: {label}")
            require(event["before"]["pct_pot"] == traces["mixed"][first_promote],
                    f"conversion score not from scheduled check: {label}")
            value_error = max(abs(a - b) for k in ("ev_bb", "br_bb", "gain_bb")
                              for a, b in zip(event["before"][k], event["after"][k], strict=True))
            require(value_error <= 1e-10 and value_error == event["max_ev_br_gain_error_bb"],
                    f"reported EV/BR error disagrees with raw values: {label}")
        else:
            require(event is None and promotion["iterations_mixed_f32"] == [cap, 0],
                    f"promotion without eligible check: {label}")
        prefix_end = first_promote if first_promote is not None else cap
        require(all(traces["mixed"][i] == traces["promotion"][i] for i in traces["mixed"]
                    if i <= prefix_end), f"mixed prefix not identical: {label}")

        modes = {}
        for mode in MODES:
            row = group[mode]
            trace = traces[mode]
            tail = [pct for i, pct in trace.items() if i * 5 > cap * 4]
            modes[mode] = {k: v for k, v in row.items() if k not in meta and k not in
                           ("checks", "check_columns", "mode")}
            modes[mode].update(last_pct=trace[cap], best_pct=min(trace.values()),
                               tail_pct_min_max=[min(tail), max(tail)],
                               total_algorithm_s=row["checks"][-1][2],
                               total_elapsed_s=row["checks"][-1][3])
        summaries[label] = {"settings": meta, "modes": modes}
    return summaries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path)
    args = parser.parse_args()
    print(json.dumps(summarize(args.files), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
