"""Compare native- and Rank-trained policies under one common grader per file.

Only score curves are interpolated. Strategy and conditional action EVs are
never interpolated. All EV differences use the panel's units.
"""

import argparse
from array import array
from bisect import bisect_left
from collections import defaultdict
from contextlib import ExitStack
import csv
from dataclasses import dataclass
from itertools import combinations
import json
import math
from pathlib import Path
from statistics import mean, stdev

RANKS = "AKQJT98765432"
HANDS = tuple(RANKS[min(i, j)] + RANKS[max(i, j)] + ("s" if i < j else "o" if i > j else "")
              for i in range(13) for j in range(13))
COMBOS = tuple(4 if i < j else 12 if i > j else 6 for i in range(13) for j in range(13))
NCLASS = len(HANDS)
NCOMBO = sum(COMBOS)
# Inclusive endpoints, allowing roundoff such as 1.0 - 0.9.
MIX_LOW, MIX_HIGH = 0.1 - 1e-15, 0.9 + 1e-15
JAM_CALL_PARTS = ("jam_vs_call", "call_vs_fold_facing_jam")
GROUPS = ("all", "rfi", "jam_call", *JAM_CALL_PARTS, "jam_other", "other")
ARMS = ("native", "rank")
GAPS = ("signed", "abs", "positive", "negative")
EXCLUSIONS = ("common", "native_null", "rank_null", "both_null", "missing_node", "missing_checkpoint")
SCORES = ("nash", "held")
KEY = ("game", "seed", "eval_seed")


@dataclass(frozen=True)
class Checkpoint:
    t: int
    seconds: float
    nash: float
    held: float
    offset: int
    line: int


@dataclass(frozen=True)
class Node:
    seat: int
    path: tuple
    actions: tuple
    strategy: array
    ev: array


def require(condition, message):
    if not condition:
        raise ValueError(message)


def integer(value):
    return type(value) is int and value >= 0


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def index(panel):
    runs = defaultdict(lambda: {arm: {} for arm in ARMS})
    line = 0
    while raw := panel.readline():
        offset = panel.tell() - len(raw)
        line += 1
        if not raw.strip():
            continue
        try:
            row = json.loads(raw)
            game, arm = row["game"], row["arm"]
            require(isinstance(game, str) and game and arm in ARMS, "invalid game or arm")
            seed, eval_seed, t = (row[k] for k in ("seed", "eval_seed", "t"))
            require(all(map(integer, (seed, eval_seed, t))), "invalid seed, eval_seed or t")
            seconds, nash, held = (row[k] for k in ("seconds", "nash", "held"))
            require(all(map(finite, (seconds, nash, held))) and seconds >= 0,
                    "non-finite score/time or negative time")
            run = runs[game, seed, eval_seed][arm]
            require(t not in run, "duplicate (game, arm, seed, eval_seed, t)")
            run[t] = Checkpoint(t, seconds, nash, held, offset, line)
        except (KeyError, ValueError, TypeError, OverflowError) as exc:
            raise ValueError(f"panel line {line}: {exc}") from exc
    require(runs, "panel has no checkpoints")
    for key, arms in runs.items():
        for arm, run in arms.items():
            require(run, f"{key}: no {arm} arm for paired seed/eval_seed")
            checkpoints = [run[t] for t in sorted(run)]
            require(all(a.seconds < b.seconds for a, b in zip(checkpoints, checkpoints[1:])),
                    f"{key}, {arm}: seconds must strictly increase with t")
            arms[arm] = checkpoints
    return runs


def load_nodes(panel, checkpoint, ids, paths):
    panel.seek(checkpoint.offset)
    try:
        source = json.loads(panel.readline())["nodes"]
        require(isinstance(source, list), "nodes must be an array")
        nodes = {}
        for item in source:
            node_id, seat = item["id"], item["seat"]
            require(integer(node_id) and integer(seat), "invalid node id or seat")
            try:
                require(node_id not in nodes, "duplicate node id")
                path, actions = item["path"], item["actions"]
                require(isinstance(path, list) and isinstance(actions, list) and actions
                        and all(isinstance(s, str) and s for s in path + actions), "invalid path/actions")
                path, actions = tuple(path), tuple(actions)
                require(len(set(actions)) == len(actions), "duplicate action")
                width = len(actions)
                strategy, ev = item["strategy"], item["ev"]
                require(isinstance(strategy, list) and isinstance(ev, list)
                        and len(strategy) == len(ev) == NCLASS * width, "invalid class-major vector lengths")
                require(all(finite(p) and 0 <= p <= 1 for p in strategy), "invalid probability")
                require(all(abs(sum(strategy[i:i + width]) - 1) <= 1e-6
                            for i in range(0, len(strategy), width)), "strategy class does not sum to 1")
                require(all(v is None or finite(v) for v in ev), "EV must be finite or null")
                meta = seat, path, frozenset(actions)
                require(ids.setdefault(node_id, meta) == meta, "arena id changed seat/path/action set")
                require(paths.setdefault(path, node_id) == node_id, "path changed arena id")
                nodes[node_id] = Node(seat, path, actions, array("d", strategy),
                                      array("d", (math.nan if v is None else v for v in ev)))
            except (KeyError, ValueError, TypeError, OverflowError) as exc:
                raise ValueError(f"node {node_id}: {exc}") from exc
        return nodes
    except (KeyError, ValueError, TypeError, OverflowError) as exc:
        raise ValueError(f"panel line {checkpoint.line}: {exc}") from exc


def kind(action):
    return action.split(":", 1)[0]


def jam(action):
    return action == "jam" or (kind(action) in ("raise-to", "bet-to") and action.endswith(":all-in"))


def orient(action):
    # Descending aggression; ties are ordered by the literal label, not array order.
    return (4 if jam(action) else {"raise-to": 3, "bet-to": 3, "call": 2,
                                   "check": 1, "fold": 0}.get(kind(action), 1), action)


def subgroup(path, a, b):
    if jam(a):
        return "jam_vs_call" if kind(b) == "call" else "jam_other"
    if kind(a) == "call" and b == "fold":
        latest_raise = next((x for x in reversed(path)
                             if jam(x) or kind(x) in ("raise-to", "bet-to")), "")
        if jam(latest_raise):
            return "call_vs_fold_facing_jam"
    if kind(a) == "raise-to" and b == "fold" and all(x == "fold" for x in path):
        return "rfi"
    return "other"


def approx_reach(node, nodes, paths):
    """Actor's class reach times the product of other seats' marginal reaches.

    Within a seat, multiply actions conditional on the same class *before*
    class marginalization. Uniform combo priors, no card-removal correction.
    """
    seat_reach = {}
    for step, action in enumerate(node.path):
        ancestor = nodes.get(paths.get(node.path[:step]))
        if ancestor is None:
            return None
        require(action in ancestor.actions, f"path {node.path!r} uses illegal ancestor action {action!r}")
        i, width = ancestor.actions.index(action), len(ancestor.actions)
        probs = ancestor.strategy[i::width]
        prior = seat_reach.get(ancestor.seat)
        seat_reach[ancestor.seat] = probs if prior is None else [p * q for p, q in zip(probs, prior)]
    others = math.prod(sum(n * p for n, p in zip(COMBOS, probs)) / NCOMBO
                       for seat, probs in seat_reach.items() if seat != node.seat)
    own = seat_reach.get(node.seat)
    return [others] * NCLASS if own is None else [p * others for p in own]


def frozen_cohort(nodes, paths):
    # Store only mixed pairs, addressed by their stable node ID and action labels.
    for node_id, node in sorted(nodes.items()):
        width = len(node.actions)
        reach = None
        have_reach = False
        for ai, bi in combinations(sorted(range(width), key=lambda i: orient(node.actions[i]), reverse=True), 2):
            a, b = node.actions[ai], node.actions[bi]
            group = subgroup(node.path, a, b)
            classes, local, reached = array("B"), array("d"), array("d")
            for c, n in enumerate(COMBOS):
                p, q = node.strategy[c * width + ai], node.strategy[c * width + bi]
                if MIX_LOW <= p <= MIX_HIGH and MIX_LOW <= q <= MIX_HIGH:
                    if not have_reach:
                        reach = approx_reach(node, nodes, paths)
                        have_reach = True
                    weight = n * p * q
                    classes.append(c)
                    local.append(weight)
                    reached.append(math.nan if reach is None else weight * reach[c])
            if classes:
                yield node_id, node.seat, node.path, a, b, group, classes, local, reached


def gap_parts(d):
    return d, abs(d), d > 0, d < 0


class IdStats:
    def __init__(self):
        self.counts = dict.fromkeys(EXCLUSIONS, 0)
        self.weights = dict.fromkeys(EXCLUSIONS, 0.0)
        self.unknown = 0
        self.unknown_local = 0.0
        self.local_total = 0.0
        self.positive_common = 0
        self.sums = [[0.0] * len(GAPS) for _ in ARMS]
        self.gap_shift_abs = 0.0

    def add(self, exclusion, local, weight, native, rank):
        self.counts[exclusion] += 1
        self.local_total += local
        if math.isnan(weight):
            self.unknown += 1
            self.unknown_local += local
        else:
            self.weights[exclusion] += weight
            if exclusion == "common" and weight > 0:
                self.positive_common += 1
                for sums, gap in zip(self.sums, (native, rank)):
                    for i, value in enumerate(gap_parts(gap)):
                        sums[i] += weight * value
                self.gap_shift_abs += weight * abs(rank - native)

    def result(self):
        count, support = sum(self.counts.values()), self.weights["common"]
        total = sum(self.weights.values())
        result = dict(mixed_count=count, paired_count=self.counts["common"],
                      paired_count_fraction=self.counts["common"] / count if count else None,
                      positive_weight_paired_count=self.positive_common,
                      unknown_weight_count=self.unknown,
                      unknown_weight_local_fraction=self.unknown_local / self.local_total if count else None,
                      known_weight=total, paired_weight=support,
                      paired_weight_coverage=support / total if total else None)
        for label in EXCLUSIONS[1:]:
            result[f"excluded_{label}_count"] = self.counts[label]
            result[f"excluded_{label}_weight"] = self.weights[label]
        for arm, sums in zip(ARMS, self.sums):
            for name, value in zip(GAPS, sums):
                result[f"{arm}_{name}"] = value / support if support else None
            result[f"{arm}_sign_bias"] = (sums[2] - sums[3]) / support if support else None
        for metric in (*GAPS, "sign_bias"):
            result[f"rank_minus_native_{metric}"] = (result[f"rank_{metric}"] - result[f"native_{metric}"]
                                                      if support else None)
        result["mean_abs_gap_shift"] = self.gap_shift_abs / support if support else None
        return result


def ev_gap(node, a, b):
    if node is None:
        return None
    width, ai, bi = len(node.actions), node.actions.index(a), node.actions.index(b)
    return width, ai, bi, node.ev


def compare_id(cohort, native, rank):
    stats = {(g, w): IdStats() for g in GROUPS for w in ("local", "reach")}
    matched = native is not None and rank is not None
    for node_id, _, _, a, b, group, classes, local, reach in cohort:
        n = ev_gap(native.get(node_id), a, b) if matched else None
        r = ev_gap(rank.get(node_id), a, b) if matched else None
        slices = ("all", group, "jam_call") if group in JAM_CALL_PARTS else ("all", group)
        local_stats = [stats[g, "local"] for g in slices]
        reach_stats = [stats[g, "reach"] for g in slices]
        for c, local_weight, reach_weight in zip(classes, local, reach):
            if n is None or r is None:
                ng = rg = math.nan
                exclusion = "missing_node" if matched else "missing_checkpoint"
            else:
                nw, na, nb, nev = n
                rw, ra, rb, rev = r
                ng = nev[c * nw + na] - nev[c * nw + nb]
                rg = rev[c * rw + ra] - rev[c * rw + rb]
                exclusion = ("both_null" if math.isnan(rg) else "native_null") if math.isnan(ng) else (
                    "rank_null" if math.isnan(rg) else "common")
            for target in local_stats:
                target.add(exclusion, local_weight, local_weight, ng, rg)
            for target in reach_stats:
                target.add(exclusion, local_weight, reach_weight, ng, rg)
    for (group, weighting), stat in stats.items():
        yield dict(group=group, weighting=weighting, **stat.result())


def interpolate(checkpoints, seconds):
    i = bisect_left(checkpoints, seconds, key=lambda cp: cp.seconds)
    if i < len(checkpoints) and checkpoints[i].seconds == seconds:
        point = checkpoints[i]
        return point.t, point.t, point.nash, point.held
    if i == 0 or i == len(checkpoints):
        return None, None, None, None
    lo, hi = checkpoints[i - 1], checkpoints[i]
    f = (seconds - lo.seconds) / (hi.seconds - lo.seconds)
    return lo.t, hi.t, (1 - f) * lo.nash + f * hi.nash, (1 - f) * lo.held + f * hi.held


def compare_time(native, rank):
    n_final, r_final = native[next(reversed(native))], rank[next(reversed(rank))]
    finals = {"native_final_t": n_final.t, "rank_final_t": r_final.t,
              "native_final_seconds": n_final.seconds, "rank_final_seconds": r_final.seconds}
    for t in sorted(native.keys() & rank.keys()):
        n, r = native[t], rank[t]
        yield dict(match="iteration", t=t, status="ok", native_seconds=n.seconds, rank_seconds=r.seconds,
                   native_lo_t=t, native_hi_t=t, rank_lo_t=t, rank_hi_t=t,
                   native_nash=n.nash, rank_nash=r.nash, native_held=n.held, rank_held=r.held, **finals)
    n, r = list(native.values()), list(rank.values())
    target = min(n[-1].seconds, r[-1].seconds)
    nlo, nhi, nn, nh = interpolate(n, target)
    rlo, rhi, rn, rh = interpolate(r, target)
    valid = nlo is not None and rlo is not None
    yield dict(match="elapsed", target_seconds=target, status="ok" if valid else "no_overlap",
               native_seconds=target if valid else None, rank_seconds=target if valid else None,
               native_lo_t=nlo, native_hi_t=nhi, rank_lo_t=rlo, rank_hi_t=rhi,
               native_nash=nn if valid else None, rank_nash=rn if valid else None,
               native_held=nh if valid else None, rank_held=rh if valid else None, **finals)


def deltas(row):
    for metric in (*SCORES, "seconds"):
        row[f"rank_minus_native_{metric}"] = (row[f"rank_{metric}"] - row[f"native_{metric}"]
                                             if row["status"] == "ok" else None)
    return row


def summarize_time(groups):
    across = defaultdict(list)
    columns = [f"{arm}_{metric}" for arm in (*ARMS, "rank_minus_native") for metric in (*SCORES, "seconds")]
    for (game, match, t), rows in sorted(groups.items()):
        ok = [row for row in rows if row["status"] == "ok"]
        tree = dict(scope="tree", game=game, match=match, t=t, pairs=len(rows), valid_pairs=len(ok),
                    trees=1, valid_trees=int(bool(ok)), status="ok" if ok else "no_overlap")
        if ok:
            tree.update((col, mean(row[col] for row in ok)) for col in columns)
        if len(ok) > 1:
            for metric in SCORES:
                col = f"rank_minus_native_{metric}"
                tree[f"{col}_sd"] = stdev(row[col] for row in ok)
        across[match, t].append(tree)
        yield tree
    for (match, t), trees in sorted(across.items()):
        ok = [tree for tree in trees if tree["valid_pairs"]]
        overall = dict(scope="all", match=match, t=t, pairs=sum(tree["pairs"] for tree in trees),
                       valid_pairs=sum(tree["valid_pairs"] for tree in ok), trees=len(trees),
                       valid_trees=len(ok), status="ok" if ok else "no_overlap")
        if ok:
            overall.update((col, mean(tree[col] for tree in ok)) for col in columns)
        yield overall


TIME_FIELDS = (*KEY, "scope", "match", "t", "status", "pairs", "valid_pairs", "trees", "valid_trees",
               "target_seconds", *(f"{arm}_{metric}" for arm in ARMS for metric in
                                   ("seconds", "lo_t", "hi_t", "final_t", "final_seconds", *SCORES)),
               *(f"rank_minus_native_{metric}" for metric in (*SCORES, "seconds")),
               *(f"rank_minus_native_{metric}_sd" for metric in SCORES))
ID_FIELDS = (*KEY, "t", "native_final_t", "rank_final_t", "status", "group", "weighting", *IdStats().result())
NODE_FIELDS = ("node_id", "seat", "path", "class_id", "hand", "combos")
RANGE_FIELDS = (*KEY, "arm", "t", "seconds", "is_final", *NODE_FIELDS, "action", "probability", "ev")
COHORT_FIELDS = (*KEY, "native_final_t", *NODE_FIELDS, "action_a", "action_b", "group", "weight_local",
                 "weight_reach")


def writer(stack, path, fields):
    output = csv.DictWriter(stack.enter_context(path.open("w", encoding="utf-8", newline="")), fields)
    output.writeheader()
    return output


def node_fields(node_id, seat, path, c):
    return dict(node_id=node_id, seat=seat, path=path, class_id=c, hand=HANDS[c], combos=COMBOS[c])


def range_rows(key, arm, point, final_t, nodes):
    row = dict(**key, arm=arm, t=point.t, seconds=point.seconds, is_final=int(point.t == final_t))
    for node_id, node in sorted(nodes.items()):
        path, width = json.dumps(node.path, separators=(",", ":")), len(node.actions)
        for c in range(NCLASS):
            row.update(node_fields(node_id, node.seat, path, c))
            for i, action in enumerate(node.actions):
                j = c * width + i
                ev = node.ev[j]
                row.update(action=action, probability=node.strategy[j], ev=None if math.isnan(ev) else ev)
                yield row


def cohort_rows(key, final_t, cohort):
    for node_id, seat, path, a, b, group, classes, local, reach in cohort:
        path = json.dumps(path, separators=(",", ":"))
        for c, lw, rw in zip(classes, local, reach):
            yield dict(**key, native_final_t=final_t, **node_fields(node_id, seat, path, c),
                       action_a=a, action_b=b, group=group, weight_local=lw,
                       weight_reach=None if math.isnan(rw) else rw)


def grade(panel_path, out, emit_cohort):
    with ExitStack() as stack:
        panel = stack.enter_context(panel_path.open("rb"))
        runs = index(panel)
        out.mkdir(parents=True, exist_ok=True)
        time_out = writer(stack, out / "rank-time.csv", TIME_FIELDS)
        id_out = writer(stack, out / "rank-id.csv", ID_FIELDS)
        ranges = writer(stack, out / "rank-ranges.csv", RANGE_FIELDS)
        cohorts = writer(stack, out / "rank-cohort.csv", COHORT_FIELDS) if emit_cohort else None
        groups = defaultdict(list)
        old_game = None
        for pair, arms in sorted(runs.items()):
            key = dict(zip(KEY, pair))
            game = key["game"]
            if game != old_game:
                ids, paths = {}, {}
                old_game = game
            n, r = ({cp.t: cp for cp in arms[arm]} for arm in ARMS)
            nt, rt = next(reversed(n)), next(reversed(r))
            for row in compare_time(n, r):
                row = deltas(row)
                time_out.writerow(dict(**key, scope="pair", pairs=1, valid_pairs=int(row["status"] == "ok"),
                                       trees=1, valid_trees=int(row["status"] == "ok"), **row))
                groups[game, row["match"], row.get("t")].append(row)
            nodes = load_nodes(panel, n[nt], ids, paths)
            cohort = list(frozen_cohort(nodes, paths))
            del nodes
            if cohorts is not None:
                cohorts.writerows(cohort_rows(key, nt, cohort))
            for t in sorted(n.keys() | r.keys()):
                native = load_nodes(panel, n[t], ids, paths) if t in n else None
                rank = load_nodes(panel, r[t], ids, paths) if t in r else None
                if native is not None:
                    ranges.writerows(range_rows(key, "native", n[t], nt, native))
                if rank is not None:
                    ranges.writerows(range_rows(key, "rank", r[t], rt, rank))
                status = "missing_native" if native is None else "missing_rank" if rank is None else "ok"
                id_out.writerows(dict(**key, t=t, native_final_t=nt, rank_final_t=rt, status=status, **row)
                                 for row in compare_id(cohort, native, rank))
                del native, rank
            del cohort
        time_out.writerows(summarize_time(groups))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("panel", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--cohort", action="store_true", help="also write native-final mixed identities and weights")
    args = parser.parse_args()
    try:
        grade(args.panel, args.out, args.cohort)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"grade: {exc}\n")


if __name__ == "__main__":
    main()
