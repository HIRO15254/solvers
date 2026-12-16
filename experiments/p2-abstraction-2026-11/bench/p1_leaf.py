"""Generate a P1 config for a P2 class-profile leaf.

Usage: python p1_leaf.py CONFIG PROFILE LINE OUTPUT [--menu same|base|raise|NAME]
       [--target TARGET] [--max-time TIME] [--min-weight WEIGHT]

CONFIG is the source NLH TOML: its table and economics are preserved, including
per-seat stacks and tournament field. LINE is the slash-separated P2 action
labels. `same` uses the source tree script; NAME can also be a menu from the
optional local-only gtow_menus.py. The board is a placeholder for report's
--boards-file. Probabilities are each player's own class reach along LINE.
"""
import argparse
import importlib.util
import json
import math
from pathlib import Path
import re
import tomllib

RANKS = "AKQJT98765432"
SEATS = {
    2: ("BTN", "BB"), 3: ("BTN", "SB", "BB"),
    4: ("BTN", "SB", "BB", "CO"), 5: ("BTN", "SB", "BB", "HJ", "CO"),
    6: ("BTN", "SB", "BB", "UTG", "HJ", "CO"),
    7: ("BTN", "SB", "BB", "UTG", "LJ", "HJ", "CO"),
    8: ("BTN", "SB", "BB", "UTG", "UTG1", "LJ", "HJ", "CO"),
    9: ("BTN", "SB", "BB", "UTG", "UTG1", "UTG2", "LJ", "HJ", "CO"),
}
MENUS = {
    "base": ("flop, turn, river { replace bet [50%, a] }", 1),
    "raise": ("flop, turn, river { replace bet [50%, a] replace raise [50%, 100%, a] }", 2),
    # Phase 5 (C22): one other bet size, or one raise size, against the 50% `raise` menu.
    "b33": ("flop, turn, river { replace bet [33%, a] replace raise [50%, 100%, a] }", 2),
    "b75": ("flop, turn, river { replace bet [75%, a] replace raise [50%, 100%, a] }", 2),
    "r100": ("flop, turn, river { replace bet [50%, a] replace raise [100%, a] }", 2),
}


def menu_script(name, source, local_menus=None):
    if name == "same":
        return source["tree"]["script"]
    menus = dict(MENUS)
    if local_menus:
        spec = importlib.util.spec_from_file_location("local_gtow_menus", local_menus)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        menus.update(module.MENUS)
    if name not in menus:
        raise ValueError(f"unknown menu {name!r}; provide --local-menus for local-only menus")
    script, aggressive = menus[name]
    caps = aggressive if isinstance(aggressive, tuple) else (aggressive,) * 3
    if len(caps) != 3:
        raise ValueError("menu must specify three street aggression caps")
    return script + "\n" + "".join(
        f"{street} when aggressions >= {n} {{ remove raise }}\n" if n else
        f"{street} {{ remove bet remove raise }}\n"
        for street, n in zip(("flop", "turn", "river"), caps))


def class_names():
    for i, a in enumerate(RANKS):
        for j, b in enumerate(RANKS):
            yield a + b if i == j else (a + b + "s" if i < j else b + a + "o")


def toml_value(value):
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("non-finite TOML value")
        return repr(value)
    if isinstance(value, list):
        return "[" + ", ".join(toml_value(v) for v in value) + "]"
    raise ValueError(f"unsupported TOML value: {value!r}")


def table_text(name, table):
    lines = [f"[{name}]"]
    for key, value in table.items():
        if not isinstance(value, dict):
            lines.append(f"{key} = {toml_value(value)}")
    for key, value in table.items():
        if isinstance(value, dict):
            lines.extend(("", table_text(f"{name}.{key}", value)))
    return "\n".join(lines)


def generate(source, profile, line, menu="same", target=None, max_time="3m", min_weight=1e-6, local_menus=None):
    seats = SEATS[source["table"]["players"]]
    if not 0 <= min_weight < 1 or not math.isfinite(min_weight):
        raise ValueError("min-weight must be finite and in [0, 1)")
    nodes = {tuple(node["path"]): node for node in profile["nodes"]}
    labels = line.split("/")
    reach = [[1.0] * 169 for _ in seats]
    folded = set()
    actions = []
    for k, label in enumerate(labels):
        node = nodes[tuple(labels[:k])]
        seat = node["actor"]
        if not isinstance(seat, int) or not 0 <= seat < len(seats) or seat in folded:
            raise ValueError(f"invalid actor at {labels[:k]}")
        choice = node["actions"].index(label)
        probabilities = node["probabilities"]
        if len(probabilities) != 169:
            raise ValueError("profile node must contain 169 class rows")
        for c, row in enumerate(probabilities):
            p = row[choice]
            if not math.isfinite(p) or not 0 <= p <= 1:
                raise ValueError("invalid action probability")
            reach[seat][c] *= p
        if label == "fold":
            folded.add(seat)
        elif label == "check":
            actions.append(f"{seats[seat]} x")
        elif re.fullmatch(r"call:\d+(?::all-in)?", label):
            actions.append(f"{seats[seat]} c")
        elif re.fullmatch(r"raise-to:\d+(?::all-in)?", label):
            amount = label.split(":")[1]
            actions.append(f"{seats[seat]} a" if label.endswith(":all-in") else f"{seats[seat]} r{amount}c")
        else:
            raise ValueError(f"unsupported action label: {label}")
    active = [s for s in range(len(seats)) if s not in folded]
    if len(active) != 2:
        raise ValueError(f"line must end at a heads-up leaf, got {len(active)} active seats")
    ranges = {}
    names = list(class_names())
    for s in active:
        entries = [f"{name}:{w:.12g}" for name, w in zip(names, reach[s]) if w > min_weight]
        if not entries:
            raise ValueError(f"empty range for {seats[s]}")
        ranges[seats[s]] = ",".join(entries)
    economics = source.get("economics", {"kind": "cash"})
    if target is None:
        target = "0.01%prizes" if economics.get("kind") == "tournament" else "0.3%pot"
    script = menu_script(menu, source, local_menus)
    return "\n\n".join((
        'schema = "solvers.nlh/v1"', table_text("table", source["table"]),
        table_text("economics", economics),
        table_text("spot", {"line": ", ".join(actions), "board": "Ks 7h 2d"}),
        table_text("ranges", ranges), table_text("tree", {"script": script}),
        table_text("solver.stop", {"target": target}), table_text("run", {"max_time": max_time}),
    )) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("profile", type=Path)
    parser.add_argument("line")
    parser.add_argument("output", type=Path)
    parser.add_argument("--menu", default="same")
    parser.add_argument("--local-menus", type=Path)
    parser.add_argument("--target")
    parser.add_argument("--max-time", default="3m")
    parser.add_argument("--min-weight", type=float, default=1e-6)
    args = parser.parse_args()
    source = tomllib.loads(args.config.read_text(encoding="utf-8"))
    profile = json.loads(args.profile.read_text(encoding="utf-8"))
    result = generate(source, profile, args.line, args.menu, args.target, args.max_time, args.min_weight, args.local_menus)
    args.output.write_text(result, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
