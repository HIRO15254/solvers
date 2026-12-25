"""Grade each challenger against native under each judge, with two seeds per game.

Elapsed uses the smaller final training time. Only Nash and Held are linearly
interpolated, never extrapolated. Elapsed ID statistics use actual checkpoints
at or before the budget. The additional budget_score stratum interpolates
scalar ID metrics on full support, not strategies or individual EVs. Iteration uses both finals
only when their iteration numbers match. Each ID cohort and its weights come
from the other seed's native final under the same judge. Positive is the
weighted fraction of strictly positive stance-oriented gaps, not positive EV.
Summary means weight valid seeds equally within a game, then games equally;
wins/losses/ties always count individual usable pairs (lower is better).
"""

import argparse
from bisect import bisect_left
from collections import defaultdict
from contextlib import ExitStack
from itertools import pairwise
import json
from pathlib import Path
from statistics import mean

import rank_live_grade as live


BASELINE = "native"
KEY = (*live.KEY, "judge")
PAIR = (*KEY, "challenger", "match")
SIDES = ("native", "challenger")
DELTA = "challenger_minus_native_"
SOURCE = ("cohort_seed", "cohort_eval_seed")
GROUP = ("group", "weighting")
SCORE_METRICS = (*live.SCORES, "seconds")
GAP_METRICS = (*live.GAPS, "sign_bias")
SUMMARY_SIDES = (*SIDES, DELTA.removesuffix("_"))


def relabel(key):
    return key.replace("rank_", "challenger_")


TIME_FIELDS = (*PAIR, "status", "t", "target_seconds",
               *(f"{side}_{metric}" for side in SIDES for metric in
                 ("seconds", "lo_t", "hi_t", "final_t", "final_seconds", *live.SCORES)),
               *(DELTA + metric for metric in SCORE_METRICS))
ID_FIELDS = (*PAIR, *SOURCE, "cohort_final_t", "status", "checkpoint_basis", "target_seconds",
             *(f"{side}_{metric}" for side in SIDES for metric in ("t", "seconds", "final_t")),
             *GROUP, *map(relabel, live.IdStats().result()))
TIME_SUMMARY = tuple(f"{side}_{metric}" for side in SUMMARY_SIDES for metric in SCORE_METRICS)
ID_SUMMARY = (*(f"{side}_{metric}" for side in SUMMARY_SIDES for metric in GAP_METRICS),
              "mean_abs_gap_shift")
SUPPORT_SUMMARY = ("mixed_count", "paired_count", "paired_count_fraction", "paired_weight_coverage",
                   "unknown_weight_count")
SUMMARY_FIELDS = ("scope", "game", "judge", "challenger", "match", "status", "pairs", "valid_pairs",
                  "partial_pairs", "games", "valid_games")


def index(panel):
    runs = defaultdict(lambda: defaultdict(lambda: defaultdict(lambda: defaultdict(list))))
    seeds = defaultdict(set)
    for line, raw in enumerate(panel, 1):
        if not raw.strip():
            continue
        try:
            row = json.loads(raw)
            game, judge, arm = (row[k] for k in ("game", "judge", "arm"))
            live.require(all(isinstance(s, str) and s for s in (game, judge, arm)),
                         "game, judge and arm must be nonempty strings")
            seed, eval_seed, t = (row[k] for k in ("seed", "eval_seed", "t"))
            live.require(all(map(live.integer, (seed, eval_seed, t))), "invalid seed, eval_seed or t")
            seconds, nash, held = (row[k] for k in ("seconds", *live.SCORES))
            live.require(all(map(live.finite, (seconds, nash, held))) and seconds >= 0,
                         "non-finite score/time or negative time")
            pair = seed, eval_seed
            seeds[game].add(pair)
            runs[game][judge][pair][arm].append(
                live.Checkpoint(t, seconds, nash, held, panel.tell() - len(raw), line))
        except (KeyError, ValueError, TypeError, OverflowError) as exc:
            raise ValueError(f"panel line {line}: {exc}") from exc
    live.require(runs, "panel has no checkpoints")
    for game, judges in runs.items():
        pairs = seeds[game]
        live.require(len(pairs) == 2 and all(len(set(col)) == 2 for col in zip(*pairs)),
                     f"{game}: expected two independent training/evaluation seed pairs")
        for judge, trials in judges.items():
            for pair, arms in trials.items():
                for arm, run in arms.items():
                    run.sort(key=lambda cp: cp.t)
                    for lo, hi in pairwise(run):
                        prefix = f"{game}, {judge}, {pair}, {arm} (panel lines {lo.line}, {hi.line})"
                        live.require(lo.t < hi.t, f"{prefix}: duplicate checkpoint iteration")
                        live.require(lo.seconds < hi.seconds, f"{prefix}: seconds must strictly increase with t")
    return runs, seeds


def compare_times(native, challenger):
    runs = native, challenger
    finals = [run[-1] if run else None for run in runs]
    fields = {f"{side}_final_{metric}": getattr(point, metric, None)
              for side, point in zip(SIDES, finals) for metric in ("t", "seconds")}
    if not all(finals):
        status = "missing_native" if challenger else "missing_challenger" if native else "missing_pair"
        for match in ("iteration", "elapsed"):
            yield dict(match=match, status=status, **fields), (None, None)
        return

    n, c = finals
    target = min(n.seconds, c.seconds)
    for match in ("iteration", "elapsed"):
        row = dict(match=match, **fields)
        if match == "iteration":
            if n.t != c.t:
                yield dict(row, status="unequal_final_iteration"), (None, None)
                continue
            row["t"] = n.t
            grades = [(cp.t, cp.t, cp.nash, cp.held) for cp in finals]
            points = finals
        else:
            row["target_seconds"] = target
            grades = [live.interpolate(run, target) for run in runs]
            for side, (lo, hi, _, _) in zip(SIDES, grades):
                row[f"{side}_lo_t"], row[f"{side}_hi_t"] = lo, hi
            if any(lo is None for lo, _, _, _ in grades):
                yield dict(row, status="no_overlap"), (None, None)
                continue
            points = [run[bisect_left(run, lo, key=lambda cp: cp.t)]
                      for run, (lo, _, _, _) in zip(runs, grades)]
        for side, final, (lo, hi, nash, held) in zip(SIDES, finals, grades):
            row.update({f"{side}_lo_t": lo, f"{side}_hi_t": hi, f"{side}_nash": nash,
                        f"{side}_held": held, f"{side}_seconds": final.seconds if match == "iteration" else target})
        for metric in SCORE_METRICS:
            row[DELTA + metric] = row[f"challenger_{metric}"] - row[f"native_{metric}"]
        yield dict(row, status="ok"), points


def id_status(time_status, cohort_point, stat):
    if time_status != "ok":
        return time_status
    if cohort_point is None:
        return "missing_cohort"
    if not stat["mixed_count"]:
        return "empty_cohort"
    if not stat["positive_weight_paired_count"]:
        return "no_paired_support"
    if stat["paired_count"] < stat["mixed_count"] or stat["unknown_weight_count"]:
        return "partial_support"
    return "ok"


def wins(metric):
    return tuple(f"{metric}_{result}" for result in ("wins", "losses", "ties"))


def summarize(groups, columns, outcomes):
    by_panel = defaultdict(list)
    for (game, *stratum), rows in sorted(groups.items()):
        valid = sum(r["status"] in ("ok", "partial_support") for r in rows)
        partial = sum(r["status"] == "partial_support" for r in rows)
        tree = dict(scope="game", game=game, pairs=len(rows), valid_pairs=valid, partial_pairs=partial,
                    games=1, valid_games=int(valid > 0))
        for col in columns:
            if values := [r[col] for r in rows if r.get(col) is not None]:
                tree[col] = mean(values)
        for metric in outcomes:
            ds = [r[DELTA + metric] for r in rows if r.get(DELTA + metric) is not None]
            tree.update(zip(wins(metric), (sum(d < 0 for d in ds), sum(d > 0 for d in ds), sum(d == 0 for d in ds))))
        by_panel[tuple(stratum)].append(tree)
    for stratum, trees in sorted(by_panel.items()):
        labels = dict(zip(("judge", "challenger", "match", *GROUP), stratum))
        totals = dict(scope="overall", games=len(trees))
        counts = ("pairs", "valid_pairs", "partial_pairs", "valid_games", *(col for m in outcomes for col in wins(m)))
        totals.update((col, sum(tree[col] for tree in trees)) for col in counts)
        for col in columns:
            if values := [tree[col] for tree in trees if col in tree]:
                totals[col] = mean(values)
        for row in (*trees, totals):
            status = ("no_valid_pairs" if not row["valid_pairs"] else
                      "partial" if row["valid_pairs"] < row["pairs"] or row["partial_pairs"] else "ok")
            yield dict(row, **labels, status=status)


def grade(panel_path, out):
    with ExitStack() as stack:
        panel = stack.enter_context(panel_path.open("rb"))
        runs, seeds = index(panel)
        out.mkdir(parents=True, exist_ok=True)

        def output(name, fields):
            return live.writer(stack, out / f"ordered-{name}.csv", fields)

        time_out = output("time", TIME_FIELDS)
        id_out = output("id", ID_FIELDS)
        ranges_out = output("ranges", ("judge", *live.RANGE_FIELDS))
        cohort_out = output("cohort", ("judge", *SOURCE, *live.COHORT_FIELDS))
        time_groups, id_groups = defaultdict(list), defaultdict(list)
        for game, judges in sorted(runs.items()):
            ids, paths = {}, {}
            p0, p1 = sorted(seeds[game])
            for judge, trials in sorted(judges.items()):
                arms = sorted({arm for entry in trials.values() for arm in entry} - {BASELINE})
                cohorts, native_finals = {}, {}
                for pair, other in ((p0, p1), (p1, p0)):
                    if native := trials.get(pair, {}).get(BASELINE):
                        point = native[-1]
                        nodes = live.load_nodes(panel, point, ids, paths)
                        native_finals[pair] = nodes
                        cohorts[pair] = point, list(live.frozen_cohort(nodes, paths))
                        key = dict(zip(live.KEY, (game, *other)))
                        cohort_out.writerows(dict(judge=judge, cohort_seed=pair[0], cohort_eval_seed=pair[1], **r)
                                             for r in live.cohort_rows(key, point.t, cohorts[pair][1]))
                for pair, other in ((p0, p1), (p1, p0)):
                    trial_key = dict(zip(live.KEY, (game, *pair)))
                    key = dict(trial_key, judge=judge)
                    entry = trials.get(pair, {})
                    native = entry.get(BASELINE, ())
                    native_nodes = {native[-1].t: native_finals[pair]} if native else {}
                    cohort_point, cohort = cohorts.get(other, (None, ()))
                    cohort_key = dict(cohort_seed=other[0], cohort_eval_seed=other[1],
                                      cohort_final_t=cohort_point.t if cohort_point else None)
                    if judge == BASELINE and native:
                        ranges_out.writerows(dict(judge=judge, **r) for r in live.range_rows(
                            trial_key, BASELINE, native[-1], native[-1].t, native_finals[pair]))
                    for arm in arms:
                        challenger = entry.get(arm, ())
                        challenger_nodes = {}
                        if judge == BASELINE and challenger:
                            point = challenger[-1]
                            nodes = live.load_nodes(panel, point, ids, paths)
                            challenger_nodes[point.t] = nodes
                            ranges_out.writerows(dict(judge=judge, **r) for r in live.range_rows(
                                trial_key, arm, point, point.t, nodes))
                        pair_key = dict(key, challenger=arm)
                        for time, points in compare_times(native, challenger):
                            time_out.writerow(dict(pair_key, **time))
                            stratum = game, judge, arm, time["match"]
                            time_groups[stratum].append(time)
                            actual = []
                            detail = dict(match=time["match"], target_seconds=time.get("target_seconds"))
                            for side, point, cache in zip(SIDES, points, (native_nodes, challenger_nodes)):
                                detail[f"{side}_final_t"] = time.get(f"{side}_final_t")
                                detail[f"{side}_t"] = point.t if point else None
                                detail[f"{side}_seconds"] = point.seconds if point else None
                                if point and cohort:
                                    if point.t not in cache:
                                        cache[point.t] = live.load_nodes(panel, point, ids, paths)
                                    actual.append(cache[point.t])
                                else:
                                    actual.append(None)
                            if time["status"] == "ok":
                                detail["checkpoint_basis"] = ("exact" if time["match"] == "iteration" or
                                    all(p.seconds == time["target_seconds"] for p in points) else "at_or_before")
                            upper_stats = None
                            if time["match"] == "elapsed" and time["status"] == "ok" and cohort_point:
                                # One endpoint is always the exact final. Bracket only
                                # the slower arm; changes in coverage forbid interpolation.
                                high = list(actual)
                                fraction = 0.
                                for i, (side, run) in enumerate(zip(SIDES, (native, challenger))):
                                    if time[side+"_lo_t"] != time[side+"_hi_t"]:
                                        cp = next(x for x in run if x.t == time[side+"_hi_t"])
                                        lower = points[i].seconds
                                        fraction = (time["target_seconds"]-lower)/(cp.seconds-lower)
                                        high[i] = live.load_nodes(panel, cp, ids, paths)
                                upper_stats = iter(live.compare_id(cohort, *high))
                            for row in live.compare_id(cohort, *actual):
                                stat = {relabel(k): v for k, v in row.items()}
                                stat["status"] = id_status(time["status"], cohort_point, stat)
                                id_out.writerow(dict(pair_key, **cohort_key, **detail, **stat))
                                if time["status"] != "ok" or cohort_point is None:
                                    # Known cohort size/exclusions remain in the detail; they aren't matched support.
                                    for metric in SUPPORT_SUMMARY:
                                        stat.pop(metric)
                                id_groups[(*stratum, stat["group"], stat["weighting"])].append(stat)
                                if upper_stats is not None:
                                    upper = {relabel(k): v for k,v in next(upper_stats).items()}
                                    assert (upper["group"],upper["weighting"]) == (stat["group"],stat["weighting"])
                                    score = stat.copy()
                                    if stat["status"] == "ok" and id_status("ok", cohort_point, upper) == "ok":
                                        for k in ID_SUMMARY:
                                            score[k] += fraction*(upper[k]-score[k])
                                    else:
                                        score["status"] = "incomplete_support"
                                        for k in ID_SUMMARY:
                                            score[k] = None
                                    budget = dict(detail, match="budget_score", checkpoint_basis="interpolated_score")
                                    id_out.writerow(dict(pair_key, **cohort_key, **budget, **score))
                                    id_groups[game,judge,arm,"budget_score",stat["group"],stat["weighting"]].append(score)
        score_outcomes, id_outcomes = SCORE_METRICS, ("abs",)
        output("time-summary", (*SUMMARY_FIELDS, *TIME_SUMMARY,
                                *(c for m in score_outcomes for c in wins(m)))).writerows(
            summarize(time_groups, TIME_SUMMARY, score_outcomes))
        output("id-summary", (*SUMMARY_FIELDS, *GROUP, *ID_SUMMARY, *SUPPORT_SUMMARY,
                              *wins("abs"))).writerows(
            summarize(id_groups, (*ID_SUMMARY, *SUPPORT_SUMMARY), id_outcomes))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("panel", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    try:
        grade(args.panel, args.out)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"ordered grade: {exc}\n")


if __name__ == "__main__":
    main()
