#!/usr/bin/env python3
"""Compare experimental P2 class profiles; A is the baseline, deltas are B - A.

At a node, own reach is each class's combo count times that seat's preceding
action probabilities for the class. Local action frequencies normalize this
range separately for A and B. Path probability multiplies the seats' marginal
reaches (each divided by 1326), ignoring all card removal.

TV is half the L1 distance of a class's full, label-aligned action distribution.
baseline_weighted_tv averages TV with weights equal to A's path probability
times the class's share of the acting seat's A reach. Its unnormalized numerator
is baseline_tv_contribution. Class summaries restrict the same average to each
class. combo_mean_tv instead averages over nodes and unconditional combos.
Family local frequencies average each profile's local frequencies on common
own support, using A path weights and grouping labels by action kind. Null
means no denominator. Probabilities, frequencies and distances are fractions.
"""

import argparse
from array import array
from contextlib import contextmanager
import gzip
import hashlib
import heapq
import io
from itertools import chain
import json
import math
from pathlib import Path
import re
from sys import intern
from tempfile import TemporaryFile

RANKS = "AKQJT98765432"
CLASSES = [RANKS[min(r, c)] + RANKS[max(r, c)] + ("s" if r < c else "o" if r > c else "")
           for r in range(13) for c in range(13)]
COMBOS = tuple(6 if len(hand) == 2 else 4 if hand.endswith("s") else 12 for hand in CLASSES)
TOTAL_COMBOS = sum(COMBOS)
NONBLINDS = ("", "CO", "HJ CO", "UTG HJ CO", "UTG LJ HJ CO",
             "UTG UTG1 LJ HJ CO", "UTG UTG1 UTG2 LJ HJ CO")
FAMILIES = ("first_in", "limped_unraised", "vs_open", "squeeze", "vs_open_after_call",
            "vs_3bet", "vs_4bet_plus")
KINDS = ("fold", "check", "call", "raise", "all_in_raise")
TOP = 5
LOCAL_PATH_FLOOR = 0.001
SPACE = re.compile(r"[ \t\r\n]*")
ACTION = re.compile(r"fold|check|call(?::[0-9]+(?::all-in)?)?|(?:bet-to|raise-to):[0-9]+(?::all-in)?")


class Document:
    """Decode one node at a time, independent of line/JSON key ordering."""

    def __init__(self, stream):
        self.stream = stream
        self.buffer = ""
        self.pos = 0
        self.eof = False
        self.decode = json.JSONDecoder().raw_decode

    def more(self):
        chunk = self.stream.read(65536)
        self.buffer = self.buffer[self.pos:] + chunk
        self.pos = 0
        self.eof = not chunk

    def peek(self):
        while True:
            self.pos = SPACE.match(self.buffer, self.pos).end()
            if self.pos < len(self.buffer) or self.eof:
                return self.buffer[self.pos:self.pos + 1]
            self.more()

    def take(self, token):
        if self.peek() != token:
            raise ValueError(f"expected JSON {token!r}, got {self.peek()!r}")
        self.pos += 1

    def value(self):
        self.peek()
        while True:
            try:
                value, end = self.decode(self.buffer, self.pos)
            except json.JSONDecodeError:
                if self.eof:
                    raise
            else:
                if end < len(self.buffer) or self.eof:
                    self.pos = end
                    return value
            self.more()

    def items(self, start, stop, read):
        self.take(start)
        if self.peek() != stop:
            yield read()
            while self.peek() == ",":
                self.take(",")
                yield read()
        self.take(stop)

    def key(self):
        key = self.value()
        self.take(":")
        return key

    def nodes(self):
        header = {}
        for key in self.items("{", "}", self.key):
            if key not in ("format", "version", "nodes") or key in header:
                raise ValueError(f"unexpected or duplicate profile key {key!r}")
            if key == "nodes":
                header[key] = True
                yield from self.items("[", "]", self.value)
            else:
                header[key] = self.value()
        if (header != {"format": "p2-class-profile", "version": 1, "nodes": True}
                or type(header["version"]) is not int or self.peek()):
            raise ValueError("expected one p2-class-profile v1 document")


@contextmanager
def index(source):
    """Index paths in RAM and spool contiguous float64 rows to scratch storage."""
    with source.open("rb") as raw, TemporaryFile() as data:
        decoded = gzip.GzipFile(fileobj=raw) if raw.peek(2).startswith(b"\x1f\x8b") else raw
        nodes = {}
        with io.TextIOWrapper(decoded, encoding="utf-8") as stream:
            for node in Document(stream).nodes():
                if not isinstance(node, dict) or node.keys() != {"path", "actor", "actions", "probabilities"}:
                    raise ValueError("invalid profile node fields")
                path, actor, actions, rows = (node[k] for k in ("path", "actor", "actions", "probabilities"))
                if (not isinstance(path, list) or any(not isinstance(a, str) for a in path)
                        or type(actor) is not int or not 0 <= actor < 9
                        or not isinstance(actions, list) or not actions
                        or any(not isinstance(a, str) or not ACTION.fullmatch(a) for a in actions)):
                    raise ValueError(f"invalid path, actor or action labels at {path!r}")
                path = tuple(map(intern, path))
                if len(set(actions)) != len(actions) or path in nodes:
                    raise ValueError(f"duplicate node or action label at {path!r}")
                if not isinstance(rows, list) or len(rows) != len(CLASSES):
                    raise ValueError(f"expected 169 class rows at {path!r}")
                for i, row in enumerate(rows):
                    if (not isinstance(row, list) or len(row) != len(actions)
                            or any(type(p) not in (float, int) or not 0 <= p <= 1.000001 for p in row)):
                        raise ValueError(f"invalid probability at {path!r} / {CLASSES[i]}")
                    total = math.fsum(row)
                    if abs(total - 1) > 1e-6:
                        raise ValueError(f"probabilities do not sum to 1 at {path!r} / {CLASSES[i]}")
                    if total != 1:
                        rows[i] = [p / total for p in row]
                nodes[path] = actor, tuple(map(intern, actions)), data.tell()
                array("d", chain.from_iterable(rows)).tofile(data)
        yield nodes, data


def rows_at(data, offset, width):
    data.seek(offset)
    rows = array("d")
    rows.fromfile(data, len(CLASSES) * width)
    return rows


def kind(label):
    action = label.split(":", 1)[0]
    if action in ("bet-to", "raise-to"):
        return "all_in_raise" if label.endswith(":all-in") else "raise"
    return action


def family(raises, callers, invested, actor, actions):
    if not raises:
        return "limped_unraised" if callers else "first_in"
    if raises == 1:
        if not callers:
            return "vs_open"
        if not invested & (1 << actor) and any(a in ("raise", "all_in_raise") for a in actions):
            return "squeeze"
        return "vs_open_after_call"
    return "vs_3bet" if raises == 2 else "vs_4bet_plus"


def seat_names(count):
    if count == 2:
        return ("BTN", "BB")
    # BTN, SB, BB, then early-to-late nonblind positions, as in P2 cash configs.
    if count == 1:
        return ("0",)
    return ("BTN", "SB", "BB", *NONBLINDS[count - 3].split())


def ratio(num, den):
    return num / den if den else None


def frequencies(mass, own, actions):
    return dict(zip(actions, (ratio(m, own) for m in mass)))


def retain(heap, score, serial, record):
    if score > 0:
        item = (score, -serial, record)
        if len(heap) < TOP:
            heapq.heappush(heap, item)
        elif item[:2] > heap[0][:2]:
            heapq.heapreplace(heap, item)


class Totals:
    def __init__(self):
        self.count = 0
        self.path_a = self.path_b = self.common_path_a = self.distance = self.combo_tv = 0.0
        self.kinds_a = dict.fromkeys(KINDS, 0.0)
        self.kinds_b = dict.fromkeys(KINDS, 0.0)
        self.class_mass = [0.0] * len(CLASSES)
        self.class_distance = [0.0] * len(CLASSES)
        self.by_contribution = []
        self.by_local_delta = []

    def add(self, pa, pb, wa, tv, actions, mass_a, mass_b, own_a, own_b, contribution):
        self.count += 1
        self.path_a += pa
        self.path_b += pb
        self.combo_tv += math.fsum(t * c for t, c in zip(tv, COMBOS)) / TOTAL_COMBOS
        self.distance += contribution
        if pa:
            for i, (weight, dist) in enumerate(zip(wa, tv)):
                mass = pa * (weight / own_a)
                self.class_mass[i] += mass
                self.class_distance[i] += mass * dist
        if pa and own_b:
            self.common_path_a += pa
            for a, ma, mb in zip(actions, mass_a, mass_b):
                self.kinds_a[a] += pa * ma / own_a
                self.kinds_b[a] += pa * mb / own_b

    def merge(self, other):
        self.count += other.count
        self.path_a += other.path_a
        self.path_b += other.path_b
        self.common_path_a += other.common_path_a
        self.distance += other.distance
        self.combo_tv += other.combo_tv
        for k in KINDS:
            self.kinds_a[k] += other.kinds_a[k]
            self.kinds_b[k] += other.kinds_b[k]
        for i in range(len(CLASSES)):
            self.class_mass[i] += other.class_mass[i]
            self.class_distance[i] += other.class_distance[i]

    def summary(self):
        a = {k: ratio(v, self.common_path_a) for k, v in self.kinds_a.items()}
        b = {k: ratio(v, self.common_path_a) for k, v in self.kinds_b.items()}
        return {
            "nodes": self.count,
            "path_mass_A": self.path_a, "path_mass_B": self.path_b,
            "common_local_frequency_path_mass_A": self.common_path_a,
            "local_frequency": {k: {"A": a[k], "B": b[k], "delta": b[k] - a[k] if a[k] is not None else None}
                                for k in KINDS},
            "combo_mean_tv": ratio(self.combo_tv, self.count),
            "baseline_weighted_tv": ratio(self.distance, self.path_a),
            "baseline_tv_contribution": self.distance,
            "per_class_baseline_reach_tv": [ratio(d, m) for d, m in zip(self.class_distance, self.class_mass)],
            "largest_baseline_contribution": [r for _, _, r in sorted(self.by_contribution, reverse=True)],
            "largest_local_delta": [r for _, _, r in sorted(self.by_local_delta, reverse=True)],
        }


def compare(a, b):
    with index(a) as (nodes_a, data_a), index(b) as (nodes_b, data_b):
        return compare_indexed(nodes_a, data_a, nodes_b, data_b)


def compare_indexed(nodes_a, data_a, nodes_b, data_b):
    if nodes_a.keys() != nodes_b.keys():
        missing = next((p for p in nodes_a if p not in nodes_b), None)
        extra = next((p for p in nodes_b if p not in nodes_a), None)
        raise ValueError(f"decision paths differ: missing from B {missing!r}; extra in B {extra!r}")
    if () not in nodes_a:
        raise ValueError("profiles have no root decision")
    count = 1 + max(n[0] for n in nodes_a.values())
    seats = seat_names(count)
    own_a = [COMBOS] * count
    own_b = [COMBOS] * count
    totals = {key: Totals() for key in ("overall", *FAMILIES)}
    first_in, bb_unraised = [], []
    digest = hashlib.sha256()
    visited = 0

    def visit(path, pa, pb, raises, callers, invested):
        nonlocal visited
        visited += 1
        actor, labels_a, offset_a = nodes_a[path]
        actor_b, labels_b, offset_b = nodes_b[path]
        if actor != actor_b or set(labels_a) != set(labels_b):
            raise ValueError(f"tree actor or action labels differ at {path!r}")
        labels = sorted(labels_a)
        digest.update(json.dumps((path, actor, labels), separators=(",", ":")).encode("ascii"))
        width = len(labels)
        a = rows_at(data_a, offset_a, width)
        b = rows_at(data_b, offset_b, width)
        columns = [(labels_a.index(k), labels_b.index(k)) for k in labels]
        kinds = [kind(label) for label in labels]
        kids = [path + (label,) for label in labels]
        reach_a = [[] if p in nodes_a else None for p in kids]
        reach_b = [[] if p in nodes_a else None for p in kids]
        wa, wb = own_a[actor], own_b[actor]
        sa, sb = math.fsum(wa), math.fsum(wb)
        mass_a, mass_b, tv = [0.0] * width, [0.0] * width, []
        for i, (w_a, w_b) in enumerate(zip(wa, wb)):
            j = i * width
            dist = 0.0
            for k, (ia, ib) in enumerate(columns):
                p, q = a[j + ia], b[j + ib]
                ma, mb = w_a * p, w_b * q
                mass_a[k] += ma
                mass_b[k] += mb
                dist += abs(q - p)
                if reach_a[k] is not None:
                    reach_a[k].append(ma)
                    reach_b[k].append(mb)
            tv.append(dist * 0.5)

        group = family(raises, callers, invested, actor, kinds)
        overall, bucket = totals["overall"], totals[group]
        baseline_tv = ratio(math.fsum(w * t for w, t in zip(wa, tv)), sa)
        contribution = pa * (baseline_tv or 0.0)
        bucket.add(pa, pb, wa, tv, kinds, mass_a, mass_b, sa, sb, contribution)
        fa, fb = frequencies(mass_a, sa, labels), frequencies(mass_b, sb, labels)
        delta = {k: fb[k] - fa[k] if sa and sb else None for k in labels}
        local = max(abs(v) for v in delta.values()) if pa >= LOCAL_PATH_FLOOR and sa and sb else 0.0
        blind_option = group == "limped_unraised" and seats[actor] == "BB" and "check" in labels
        # In heads-up the BTN posts the SB.
        blind_option = blind_option and callers == 1 and invested == (1 if count == 2 else 2)
        if contribution or local or group == "first_in" or blind_option:
            record = {"path": path, "actor": actor, "seat": seats[actor], "family": group,
                      "path_probability_A": pa, "path_probability_B": pb,
                      "own_reach_combos_A": sa, "own_reach_combos_B": sb,
                      "frequency_A": fa, "frequency_B": fb, "frequency_delta": delta,
                      "baseline_own_reach_tv": baseline_tv, "baseline_tv_contribution": contribution}
            if group == "first_in":
                first_in.append(record)
            if blind_option:
                bb_unraised.append(record)
            for result in (overall, bucket):
                retain(result.by_contribution, contribution, visited, record)
                retain(result.by_local_delta, local, visited, record)

        for k, (child, action) in enumerate(zip(kids, kinds)):
            if reach_a[k] is None:
                continue
            aggressive = action in ("raise", "all_in_raise")
            own_a[actor], own_b[actor] = reach_a[k], reach_b[k]
            visit(child, pa * (ratio(mass_a[k], sa) or 0.0), pb * (ratio(mass_b[k], sb) or 0.0),
                  raises + aggressive, 0 if aggressive else callers + (action == "call"),
                  invested | (1 << actor if aggressive or action == "call" else 0))
            own_a[actor], own_b[actor] = wa, wb

    visit((), 1.0, 1.0, 0, 0, 0)
    if visited != len(nodes_a):
        raise ValueError("profile has a decision disconnected from the root (missing parent or illegal path action)")
    for key in FAMILIES:
        totals["overall"].merge(totals[key])
    return {
        "format": "p2-class-profile-comparison", "version": 1,
        "decision_tree_sha256": digest.hexdigest(), "classes": CLASSES, "assumed_seats": seats,
        "reach_model": "Full unrestricted starting ranges. Products of independent seat marginals; "
                       "ignores card removal, bunching, and configured starting ranges. "
                       "Summed decision path mass counts visits, not disjoint events.",
        "frequency_delta_direction": "B-A",
        "local_delta_min_baseline_path_probability": LOCAL_PATH_FLOOR,
        "overall": totals["overall"].summary(),
        "families": {key: totals[key].summary() for key in FAMILIES},
        "first_in": sorted(first_in, key=lambda r: r["actor"]),
        "bb_unraised_after_sb_completion": bb_unraised,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("A", type=Path, help="baseline p2-class-profile JSON (plain or gzip)")
    parser.add_argument("B", type=Path, help="candidate p2-class-profile JSON (plain or gzip)")
    parser.add_argument("--out", required=True, type=Path, help="write compact JSON summary")
    args = parser.parse_args()
    try:
        result = compare(args.A, args.B)
        args.out.write_text(json.dumps(result, allow_nan=False, separators=(",", ":")) + "\n", encoding="utf-8")
    except (ValueError, OSError, EOFError) as err:
        parser.exit(2, f"{parser.prog}: {err}\n")


if __name__ == "__main__":
    main()
