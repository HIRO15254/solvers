"""Load captured Preflop nodes of an outside reference solution (schema `gtowizard-icm-preflop-nodes/v1`).

load(files, menu_dir=None, say=print) -> (solution, nodes). `nodes` maps a history (tuple of codes: F, C, X,
R<raise-to in bb>) to {"actor", "lp", "src", "pot", "to_call", "actions", "node"}; an action is
{"code", "kind" (fold, call, check, raise), "all_in", "ends", "size", "freq"}. Later files win where two files
hold the same history (reported through `say`). `menu_dir` may hold menu-only captures (one JSON per history
with `history_actions` and optionally `future_actions`, the preset continuation after the requested node); they
add the nodes that are not among the others and are checked against them.

The reference data itself is local-only: this file holds no value of it.
"""
import glob
import json
import os
from pathlib import Path

import w_game


def kind(code):
    return {"F": "fold", "C": "call", "X": "check"}.get(code, "raise")


def seat(name):
    """Our name of a reference seat: the reference calls the 6-max UTG "LJ" and the 8-max UTG1 "UTG+1"."""
    return ({"LJ": "UTG"} if len(w_game.ORDER) == 6 else {"UTG+1": "UTG1"}).get(name, name)


def load(files, menu_dir=None, say=print):
    nodes = {}
    solution = None
    for name in files:
        document = json.loads(Path(name).read_text(encoding="utf-8"))
        solution = solution or document["solution"]
        for n in document["nodes"]:
            key = tuple(n["history"])
            actions = [{"code": a["code"], "kind": kind(a["code"]), "all_in": bool(a["all_in"]),
                        "ends": bool(a["ends_preflop"]), "size": a["size_bb"], "freq": a["total_frequency"]}
                       for a in n["actions"]]
            if key in nodes:
                old = [(a["code"], a["all_in"]) for a in nodes[key]["actions"]]
                new = [(a["code"], a["all_in"]) for a in actions]
                say(f"duplicate {'-'.join(key)} in {Path(name).name}: "
                    + ("same menu" if old == new else f"{old} -> {new} (the later file wins)"))
            chips = {p["position"]: p["chips_on_table_bb"] for p in n["players"]}
            nodes[key] = {"actor": seat(n["actor"]), "lp": n["line_probability"], "src": Path(name).name,
                          "pot": float(n["pot_bb"]), "to_call": max(chips.values()) - chips[n["actor"]],
                          "actions": actions, "node": n}
    strategy_nodes = len(nodes)
    added = []
    for path in sorted(glob.glob(os.path.join(menu_dir, "*.json"))) if menu_dir else []:
        j = json.loads(Path(path).read_text(encoding="utf-8"))
        name = os.path.basename(path)[:-5]
        history = [] if name == "root" else name.split("-")
        line = []
        for k, e in enumerate(j["history_actions"] + j.get("future_actions", [])):
            key = tuple(line)
            # Some solutions call every all-in "RAI"; the rest of the scripts name it by its raise-to amount.
            code = {av["action"]["code"]: f"R{float(av['action']['betsize']):g}" if av["action"]["code"] == "RAI"
                    else av["action"]["code"] for av in e["available_actions"]}
            chosen = [av["action"]["code"] for av in e["available_actions"] if av.get("selected")]
            step = chosen[0] if chosen and k < len(history) else e.get("preset_action_code")
            line.append(code.get(step))
            actions = []
            for av in e["available_actions"]:
                a = av["action"]
                actions.append({"code": code[a["code"]], "kind": kind(a["code"]), "all_in": bool(a["allin"]),
                                "ends": bool(a["is_hand_end"] or a["next_street"] or a["is_showdown"]),
                                "size": float(a["betsize"]) if kind(a["code"]) == "raise" else None, "freq": None})
            actor = e["game"]["active_position"]
            chips = {p["position"]: float(p["chips_on_table"]) for p in e["game"]["players"]}
            if key in nodes:
                old = [(a["code"], a["all_in"]) for a in nodes[key]["actions"]]
                new = [(a["code"], a["all_in"]) for a in actions]
                if old != new or nodes[key]["actor"] != seat(actor):
                    say(f"menu-only capture {name} disagrees at {'-'.join(key)}: {old} / {new}")
            else:
                nodes[key] = {"actor": seat(actor), "lp": None, "src": "menu:" + name, "pot": float(e["game"]["pot"]),
                              "to_call": max(chips.values()) - chips[actor], "actions": actions, "node": None}
                added.append("-".join(key))
            if line[-1] is None:
                break
    shown = ", ".join(added[:20]) + (f", ... ({len(added) - 20} more)" if len(added) > 20 else "")
    say(f"{strategy_nodes} strategy nodes, {len(added)} more from menu-only captures ({shown}), "
        f"{len(nodes)} known menus")
    return solution, nodes
