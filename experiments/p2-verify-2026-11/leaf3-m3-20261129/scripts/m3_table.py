"""Tables of the local leaf diagnostics of measure 3 (README.md, checks 2 to 5).

    python m3_table.py --dir OUT [--stage main|deep|sweep|direct|holdout|buckets|fine|dealt ...]

Reads the three_leaf outputs written by run_leaves.sh (<set>-<rank>.<label>.json) and prints
Markdown. Cash sets (b7, g) are in bb and percent of the leaf's pot; the ICM set (w) is in prize
units.
"""

from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path

CHIPS_PER_BB = 1000
SETS = {"b7": "B7", "g": "cashの参照の木", "w": "Wの木"}
ANTE_BB = {"b7": 0.0, "g": 0.0, "w": 0.125}
FLOPS = ["AsKd7h", "9h8h4c", "QsQd5c", "7c4d2s"]
# Second direct comparison, on leaves and flops the mixed value was not designed on.
HOLDOUT_RANKS = {"b7": 4, "g": 2, "w": 4}
HOLDOUT_FLOPS = ["KhQh9d", "8s5d3c", "JcJs7d", "Ac6c2h"]


def combos(index: int) -> int:
    row, col = divmod(index, 13)
    return 6 if row == col else 4 if col > row else 12


def path_pot(path: str, players: int = 6) -> float:
    """Pot in bb from the action path, without antes: seats act from seat 3 (UTG) around."""
    put = [0] * players
    put[1], put[2] = CHIPS_PER_BB // 2, CHIPS_PER_BB
    out = [False] * players
    seat = 3 % players
    for action in path.split("/"):
        while out[seat]:
            seat = (seat + 1) % players
        if action == "fold":
            out[seat] = True
        elif action.startswith("call:"):
            put[seat] += int(action.split(":")[1])
        elif action.startswith("raise-to:"):
            put[seat] = int(action.split(":")[1])
        elif action != "check":
            raise ValueError(f"unknown action {action}")
        if action.endswith(":all-in"):
            out[seat] = True
        seat = (seat + 1) % players
    return sum(put) / CHIPS_PER_BB


def load(directory: Path, name: str) -> dict | None:
    file = directory / f"{name}.json"
    if not file.exists():
        return None
    data = json.loads(file.read_text())
    stem = name.split(".")[0]
    data["set"] = stem.split("-")[0]
    data["rank"] = int(stem.split("-")[1])
    pot = path_pot(data["path"]) + 6 * ANTE_BB[data["set"]]
    if "pot" in data:
        assert abs(data["pot"] / CHIPS_PER_BB - pot) < 1e-9, (name, data["pot"], pot)
    data["pot_bb"] = pot
    return data


def leaves(directory: Path, label: str) -> list[dict]:
    found = []
    for file in sorted(directory.glob(f"*.{label}.json")):
        found.append(load(directory, file.name[: -len(".json")]))
    order = list(SETS)
    return sorted(found, key=lambda d: (order.index(d["set"]), d["rank"]))


def scale(data: dict) -> tuple[float, str]:
    """Multiplier and unit of a value: percent of the pot for cash, prize units for ICM."""
    if data["set"] == "w":
        return 1.0, ""
    return 100.0 / data["pot_bb"], "%"


def fmt(value: float, data: dict, digits: int = 2) -> str:
    factor, unit = scale(data)
    places = 4 if data["set"] == "w" else digits
    return f"{value * factor:+.{places}f}{unit}"


def band(reach: float) -> str:
    return "in" if reach >= 0.5 else "out" if reach < 0.01 else "edge"


def seat_rows(data: dict):
    """Per active seat: the class entries with their weights."""
    response = data["table"]["response"]
    for i, seat in enumerate(data["active"]):
        rows = []
        for c in range(169):
            entry = response["classes"][i][c] if response["classes"] else None
            active = data["table"]["active"][i][c]
            if entry is None or active is None:
                continue
            rows.append(
                {
                    "class": c,
                    "weight": data["ranges"][i][c],
                    "combos": combos(c),
                    "band": band(data["reach"][i][c]),
                    "active": active,
                    "shared": entry[0],
                    "shared_se": entry[1],
                    "gain": entry[2],
                    "gain_se": entry[3],
                    "floor": entry[4],
                    "floor_se": entry[5],
                }
            )
        yield i, seat, rows


def mean(rows: list[dict], key: str, weight: str, error: str | None = None):
    total = sum(r[weight] for r in rows)
    if total <= 0:
        return None, None
    value = sum(r[weight] * r[key] for r in rows) / total
    se = None
    if error:
        se = math.sqrt(sum((r[weight] * r[error]) ** 2 for r in rows)) / total
    return value, se


SEATS = ["BTN", "SB", "BB", "UTG", "HJ", "CO"]


def main_table(directory: Path) -> None:
    data_list = leaves(directory, "main")
    print("### 確かめ3：範囲の外の手と、範囲の中の手\n")
    print(
        "| 木 | 順位 | 席 | 範囲の外：得の平均 | 範囲の外：check・foldより低い手 | 範囲の中：得の平均 | 境：得の平均 | 外が低すぎる | 中も粗い |"
    )
    print("|---|---:|---|---:|---:|---:|---:|---|---|")
    low_count = seats = 0
    ratio_ok = 0
    for data in data_list:
        limit = 0.02 if data["set"] == "w" else 0.02 * data["pot_bb"]
        for _i, seat, rows in seat_rows(data):
            out = [r for r in rows if r["band"] == "out"]
            inside = [r for r in rows if r["band"] == "in"]
            edge = [r for r in rows if r["band"] == "edge"]
            out_gain, out_se = mean(out, "gain", "combos", "gain_se")
            in_gain, in_se = mean(inside, "gain", "weight", "gain_se")
            edge_gain, _ = mean(edge, "gain", "weight", "gain_se")
            below = [r for r in out if r["floor"] >= 2 * r["floor_se"] and r["floor"] > 0]
            total = sum(r["combos"] for r in out)
            share = sum(r["combos"] for r in below) / total if total else None
            low = out_gain is not None and (out_gain >= limit or share >= 0.10)
            coarse = in_gain is not None and in_gain >= limit
            seats += 1
            low_count += bool(low)
            if low and in_gain is not None and out_gain is not None and in_gain <= out_gain / 3:
                ratio_ok += 1

            def cell(value, se=None):
                if value is None:
                    return "—"
                text = fmt(value, data)
                return f"{text} ± {fmt(se, data)[1:]}" if se is not None else text

            print(
                f"| {SETS[data['set']]} | {data['rank']} | {SEATS[seat]} | {cell(out_gain, out_se)} | "
                f"{'—' if share is None else f'{share:.0%}'} | {cell(in_gain, in_se)} | {cell(edge_gain)} | "
                f"{'はい' if low else 'いいえ'} | {'はい' if coarse else 'いいえ'} |"
            )
    print(
        f"\n- 範囲の外の手の値が低すぎる席：{low_count} / {seats}。"
        f"そのうち、範囲の中の得が範囲の外の3分の1以下の席：{ratio_ok}。\n"
    )

    print("### 確かめ2と5：flopの重みと、leafの収束（200万回）\n")
    print(
        "| 木 | 順位 | pot（bb） | 席 | flopの通る割合（最小〜最大） | 席の平均の差（先に決めた測り方） | 席ごとの得 |"
    )
    print("|---|---:|---:|---|---:|---:|---:|")
    for data in data_list:
        response = data["table"]["response"]
        acceptance = response["flop_acceptance"]
        for i, seat, rows in seat_rows(data):
            weighted, _ = mean(rows, "active", "weight")
            difference = data["table"]["range_means"][i] - weighted
            gain, se = response["exploit"][i]
            print(
                f"| {SETS[data['set']]} | {data['rank']} | {data['pot_bb']:.2f} | {SEATS[seat]} | "
                f"{min(acceptance):.2f}〜{max(acceptance):.2f} | {fmt(difference, data)} | "
                f"{fmt(gain, data)} ± {fmt(se, data)[1:]} |"
            )
    print()


def deep_table(directory: Path) -> None:
    print("### 確かめ2と5：学習を1,000万回にしたときの、席ごとの得と、flopの重みの効き方\n")
    print(
        "| 木 | 順位 | 席 | 席ごとの得（200万回） | 席ごとの得（1,000万回） | 席の平均の差（同じ回数 − 通る割合の重み） |"
    )
    print("|---|---:|---|---:|---:|---:|")
    for deep in leaves(directory, "deep"):
        base = load(directory, f"{deep['set']}-{deep['rank']}.main")
        for i, seat in enumerate(deep["active"]):
            cells = []
            for data in (base, deep):
                gain, se = data["table"]["response"]["exploit"][i]
                cells.append(f"{fmt(gain, data)} ± {fmt(se, data)[1:]}")
            difference, se = deep["table"]["response"]["flop_weighting"][i]
            cells.append(f"{fmt(difference, deep)} ± {fmt(se, deep)[1:]}")
            print(
                f"| {SETS[deep['set']]} | {deep['rank']} | {SEATS[seat]} | " + " | ".join(cells) + " |"
            )
    print()


def gain_table(directory: Path, title: str, columns: list[tuple[str, str]]) -> None:
    """Mean class gains of the rank-1 leaves across runs: `columns` are (label, heading)."""
    print(f"### {title}\n")
    print("| 木 | 席 | 範囲 | " + " | ".join(heading for _label, heading in columns) + " |")
    print("|---|---|---|" + "---:|" * len(columns))
    for key in SETS:
        runs = [load(directory, f"{key}-1.{label}") for label, _heading in columns]
        if any(run is None for run in runs):
            continue
        per_run = [list(seat_rows(run)) for run in runs]
        for index, (_i, seat, _rows) in enumerate(per_run[0]):
            for name, weight, text in (("out", "combos", "外"), ("in", "weight", "中")):
                cells = []
                for run, seats in zip(runs, per_run):
                    rows = [r for r in seats[index][2] if r["band"] == name]
                    value, se = mean(rows, "gain", weight, "gain_se")
                    cells.append("—" if value is None else f"{fmt(value, run)} ± {fmt(se, run)[1:]}")
                print(f"| {SETS[key]} | {SEATS[seat]} | {text} | " + " | ".join(cells) + " |")
    print()


def sweep_table(directory: Path) -> None:
    gain_table(
        directory,
        "確かめ3の補い：1巡の回数を変えたときの、classごとの得の平均",
        [("sweep500", "500回"), ("main", "2,000回"), ("sweep8000", "8,000回")],
    )


def fine_table(directory: Path) -> None:
    gain_table(
        directory,
        "足した調べ：組を細かくしたときの、classごとの得の平均（1巡2,000回）",
        [("main", "16の組"), ("fine64", "64の組"), ("fine256", "256の組")],
    )


def dealt_table(directory: Path) -> None:
    """Class values of the shared strategy trained on dealt flops, against the main run's."""
    print("### 足した調べ：学習のflopを、rangeとぶつからない割合で配ったときの、classの値の変わり方\n")
    print("| 木 | 順位 | 席 | 範囲の中：値の差の平均（配り直し − 元） | 範囲の中：差の大きさ |")
    print("|---|---:|---|---:|---:|")
    for after in leaves(directory, "dealt"):
        before = load(directory, f"{after['set']}-{after['rank']}.main")
        if before is None:
            continue
        before_rows = {i: {r["class"]: r for r in rows} for i, _s, rows in seat_rows(before)}
        for i, seat, rows in seat_rows(after):
            pairs = [
                (r, before_rows[i][r["class"]])
                for r in rows
                if r["band"] == "in" and r["class"] in before_rows[i]
            ]
            total = sum(a["weight"] for a, _ in pairs)
            if total <= 0:
                continue
            signed = squares = noise = error = 0.0
            for a, b in pairs:
                # Two independent estimates of each shared value.
                x = (a["active"] + a["shared"]) / 2 - (b["active"] + b["shared"]) / 2
                variance = (a["shared_se"] ** 2 + b["shared_se"] ** 2) / 2
                w = a["weight"] / total
                signed += w * x
                squares += w * x * x
                noise += w * variance
                error += w * w * variance
            print(
                f"| {SETS[after['set']]} | {after['rank']} | {SEATS[seat]} | "
                f"{fmt(signed, after)} ± {fmt(math.sqrt(error), after)[1:]} | "
                f"{fmt(math.sqrt(max(squares - noise, 0.0)), after)[1:]} |"
            )
    print()


def difference(a: dict, b: dict, candidate: str, heaviest: float) -> tuple[float, float]:
    """A coarse class value less the fine game's, and the noise variance of the difference.

    `a` is the coarse run's class and `b` the fine run's, whose value is its shared value plus
    its own response's gain. "mixed" is what --l1-leaf3-d-own writes: the shared value at the
    class's share of the seat's heaviest class, the own response's for the rest.
    """
    reference = b["shared"] + b["gain"]
    variance = b["shared_se"] ** 2 + b["gain_se"] ** 2
    if candidate == "shared":
        # Two independent estimates of the shared value.
        return (a["active"] + a["shared"]) / 2 - reference, variance + a["shared_se"] ** 2 / 2
    rest = 1.0 if candidate == "own" else 1.0 - a["weight"] / heaviest
    return (
        a["shared"] + rest * a["gain"] - reference,
        variance + a["shared_se"] ** 2 + (rest * a["gain_se"]) ** 2,
    )


def flop_average(seats, flops: int) -> tuple[float, float, float, float] | None:
    """The differences' signed mean, and their mean squares: on one flop, of a class's mean over
    the flops, and of the part common to every flop.

    `seats` holds, per seat, class -> per flop (difference, noise variance, weight). A table
    averages a class over many flops: the part of the difference that is the same on every flop
    stays, the rest shrinks. With V1 the mean square on one flop and Vn that of the mean over
    the n flops, the common part is (n Vn - V1) / (n - 1).
    """
    single, averaged, signed = [], [], []
    for classes in seats:
        full = [v for v in classes.values() if len(v) == flops]
        total = sum(v[0][2] for v in full)
        if total <= 0:
            continue
        one = many = bias = 0.0
        for v in full:
            w = v[0][2] / total
            one += w * sum(x * x - var for x, var, _ in v) / flops
            m = sum(x for x, _, _ in v) / flops
            many += w * (m * m - sum(var for _, var, _ in v) / flops**2)
            bias += w * m
        single.append(one)
        averaged.append(many)
        signed.append(bias)
    if not single:
        return None
    v1 = sum(single) / len(single)
    vn = sum(averaged) / len(averaged)
    return sum(signed) / len(signed), v1, vn, (flops * vn - v1) / (flops - 1)


def shown(stats: tuple[float, float, float, float], key: str, pot: float) -> list[str]:
    """The signed mean and the three magnitudes of `flop_average` as table cells."""
    factor = 1.0 if key == "w" else 100.0 / pot
    cells = [stats[0] * factor] + [math.sqrt(max(v, 0.0)) * factor for v in stats[1:]]
    text = [f"{c:.4f}" if key == "w" else f"{c:.2f}%" for c in cells]
    text[0] = f"{cells[0]:+.4f}" if key == "w" else f"{cells[0]:+.2f}%"
    return text


def bucket_table(directory: Path) -> None:
    """The shared value's difference from the fine game's, by the number of buckets."""
    print("### 足した比べ：組の数を増やしたときの、共有の戦略の値と1,176組の値の差\n")
    print(
        "| leafとflop | 木 | 範囲 | 候補 | 差の平均 | 大きさ：flop 1枚 | 大きさ：4枚の平均 "
        "| 大きさ：どのflopにも共通の部分（見積り） |"
    )
    print("|---|---|---|---|---:|---:|---:|---:|")
    designs = (
        ("確かめ4", dict.fromkeys(SETS, 1), FLOPS),
        ("別のleaf", HOLDOUT_RANKS, HOLDOUT_FLOPS),
    )
    candidates = (
        ("b16", "shared", "16の組"),
        ("b16", "mixed", "16の組の、2つを混ぜた値"),
        ("b64", "shared", "64の組"),
        ("b256", "shared", "256の組"),
    )
    for title, ranks, flops in designs:
        for key in SETS:
            for name, weight, text in (("in", "weight", "中"), ("out", "combos", "外")):
                for label, candidate, heading in candidates:
                    seats: dict[int, dict[int, list[tuple[float, float, float]]]] = {}
                    pot = 0.0
                    for flop in flops:
                        coarse = load(directory, f"{key}-{ranks[key]}.{flop}.{label}")
                        fine = load(directory, f"{key}-{ranks[key]}.{flop}.b1176")
                        if coarse is None or fine is None:
                            continue
                        pot = coarse["pot_bb"]
                        fine_rows = {
                            i: {r["class"]: r for r in rows} for i, _s, rows in seat_rows(fine)
                        }
                        for i, _seat, rows in seat_rows(coarse):
                            heaviest = max(coarse["ranges"][i])
                            for a in rows:
                                b = fine_rows[i].get(a["class"])
                                if a["band"] != name or b is None:
                                    continue
                                x, variance = difference(a, b, candidate, heaviest)
                                seats.setdefault(i, {}).setdefault(a["class"], []).append(
                                    (x, variance, a[weight])
                                )
                    stats = flop_average(seats.values(), len(flops))
                    if stats is not None:
                        print(
                            f"| {title} | {SETS[key]} | {text} | {heading} | "
                            + " | ".join(shown(stats, key, pot))
                            + " |"
                        )
    print()


def direct_table(
    directory: Path,
    ranks: dict[str, int] | None = None,
    flops: list[str] = FLOPS,
    title: str = "確かめ4：16の組の値と、まとめない組（1,176組）の値",
) -> None:
    """16 buckets against one bucket per hand, on one flop with betting on the flop only.

    The reference value of a class is the fine game's: its shared value plus its own response's
    gain (near zero inside the range of a converged fine solve). The candidate table values of
    the coarse game are compared with it: the shared strategy's, the class's own response's and
    their mix.
    """
    ranks = ranks or dict.fromkeys(SETS, 1)
    print(f"### {title}\n")
    print(
        "| 木 | flop | 席 | 1,176組の席ごとの得 | 中：共有の戦略の値の差 | 大きさ | 中：自分だけの応じ方の値の差 | 大きさ "
        "| 外：共有の戦略の値の差 | 大きさ | 外：自分だけの応じ方の値の差 | 大きさ |"
    )
    print("|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    pooled: dict[tuple[str, str, str], list[float]] = {}
    # (set, seat, band, candidate) -> class -> per flop (difference, noise variance, weight).
    per_class: dict[tuple, dict[int, list[tuple[float, float, float]]]] = {}
    for key in SETS:
        for flop in flops:
            coarse = load(directory, f"{key}-{ranks[key]}.{flop}.b16")
            fine = load(directory, f"{key}-{ranks[key]}.{flop}.b1176")
            if coarse is None or fine is None:
                continue
            fine_rows = {i: {r["class"]: r for r in rows} for i, _s, rows in seat_rows(fine)}
            # Control: the fine solve with another seed against the fine solve.
            again = load(directory, f"{key}-{ranks[key]}.{flop}.b1176s1")
            if again is not None:
                for i, _seat, rows in seat_rows(again):
                    for name, weight in (("in", "weight"), ("out", "combos")):
                        pairs = [
                            (r, fine_rows[i][r["class"]])
                            for r in rows
                            if r["band"] == name and r["class"] in fine_rows[i]
                        ]
                        total = sum(a[weight] for a, _ in pairs)
                        if total <= 0:
                            continue
                        squares = noise = 0.0
                        for a, b in pairs:
                            x = a["shared"] + a["gain"] - b["shared"] - b["gain"]
                            variance = sum(
                                r[k] ** 2 for r in (a, b) for k in ("shared_se", "gain_se")
                            )
                            squares += a[weight] / total * x * x
                            noise += a[weight] / total * variance
                        factor, _unit = scale(fine)
                        pooled.setdefault((key, name, "control"), []).append(
                            max(squares - noise, 0.0) * factor**2
                        )
            for i, seat, rows in seat_rows(coarse):
                cells = []
                heaviest = max(coarse["ranges"][i])
                for name, weight in (("in", "weight"), ("out", "combos")):
                    pairs = [
                        (r, fine_rows[i][r["class"]])
                        for r in rows
                        if r["band"] == name and r["class"] in fine_rows[i]
                    ]
                    total = sum(a[weight] for a, _ in pairs)
                    for candidate in ("shared", "own", "mixed"):
                        if total <= 0:
                            if candidate != "mixed":
                                cells += ["—", "—"]
                            continue
                        signed = squares = noise = error = 0.0
                        for a, b in pairs:
                            x, variance = difference(a, b, candidate, heaviest)
                            w = a[weight] / total
                            per_class.setdefault((key, i, name, candidate), {}).setdefault(
                                a["class"], []
                            ).append((x, variance, a[weight]))
                            signed += w * x
                            squares += w * x * x
                            noise += w * variance
                            error += w * w * variance
                        excess = max(squares - noise, 0.0)
                        factor, _unit = scale(coarse)
                        pooled.setdefault((key, name, candidate), []).append(excess * factor**2)
                        if candidate != "mixed":
                            cells.append(
                                f"{fmt(signed, coarse)} ± {fmt(math.sqrt(error), coarse)[1:]}"
                            )
                            cells.append(fmt(math.sqrt(excess), coarse)[1:])
                gain, se = fine["table"]["response"]["exploit"][i]
                print(
                    f"| {SETS[key]} | {flop} | {SEATS[seat]} | {fmt(gain, fine)} ± {fmt(se, fine)[1:]} | "
                    + " | ".join(cells)
                    + " |"
                )
    print("\n差の大きさを、flopと席でまとめたもの（2乗の平均の平方根）：\n")
    print(
        "| 木 | 範囲 | 共有の戦略の値 | 自分だけの応じ方の値 | 2つを混ぜた値 "
        "| 対照：1,176組をseedを替えて解いた値 |"
    )
    print("|---|---|---:|---:|---:|---:|")
    for key in SETS:
        for name, text in (("in", "中"), ("out", "外")):
            cells = []
            for candidate in ("shared", "own", "mixed", "control"):
                values = pooled.get((key, name, candidate))
                if not values:
                    cells.append("—")
                    continue
                rms = math.sqrt(sum(values) / len(values))
                cells.append(f"{rms:.4f}" if key == "w" else f"{rms:.2f}%")
            if any(cell != "—" for cell in cells):
                print(f"| {SETS[key]} | {text} | " + " | ".join(cells) + " |")
    print()

    print("classごとに4枚のflopで平均したときの、差の平均と大きさ：\n")
    print(
        "| 木 | 範囲 | 候補 | 差の平均 | 大きさ：flop 1枚 | 大きさ：4枚の平均 "
        "| 大きさ：どのflopにも共通の部分（見積り） |"
    )
    print("|---|---|---|---:|---:|---:|---:|")
    labels = (
        ("shared", "共有の戦略の値"),
        ("own", "自分だけの応じ方の値"),
        ("mixed", "2つを混ぜた値"),
    )
    for key in SETS:
        for name, text in (("in", "中"), ("out", "外")):
            for candidate, label in labels:
                stats = flop_average(
                    [
                        classes
                        for (k, _i, n, c), classes in per_class.items()
                        if (k, n, c) == (key, name, candidate)
                    ],
                    len(flops),
                )
                if stats is None:
                    continue
                pot = load(directory, f"{key}-{ranks[key]}.{flops[0]}.b16")["pot_bb"]
                cells = shown(stats, key, pot)
                print(f"| {SETS[key]} | {text} | {label} | " + " | ".join(cells) + " |")
    print()


def main() -> None:
    stages = {
        "main": main_table,
        "deep": deep_table,
        "sweep": sweep_table,
        "direct": direct_table,
        "holdout": lambda directory: direct_table(
            directory,
            HOLDOUT_RANKS,
            HOLDOUT_FLOPS,
            "足した確かめ：別のleafと別のflopでの、確かめ4と同じ比べ",
        ),
        "buckets": bucket_table,
        "fine": fine_table,
        "dealt": dealt_table,
    }
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--dir", required=True, type=Path)
    parser.add_argument("--stage", nargs="+", default=["main"], choices=list(stages))
    args = parser.parse_args()
    for stage in args.stage:
        stages[stage](args.dir)


if __name__ == "__main__":
    main()
