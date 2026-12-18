"""Write a tree that preserves the outside reference's Preflop actions, and check it.

usage: python w_tree.py --condition CONDITION.toml --postflop-from TREE.toml --reference JSON [JSON ...]
                        [--menu-dir DIR [--menu-min-lp P]] --dump-exe preflop_tree_dump.exe --out DIR
                        [--inferred all|children|none] [--nearest donor|like-all-in|fold-all-in]
                        [--cheap-leaves none|nearest|uncaptured] [--cut-players N]

The condition is an input TOML without `[tree]`. The Postflop rules (script lines that start with flop, turn or
river) are copied from another tree file. Every Preflop node gets its menu from one of these sources:

- captured: the reference's action set and raise-to amounts at that node;
- fold-call: not captured, and the actor cannot raise or no live opponent can match more than the current bet;
- over-all-in: not captured, faces an all-in and can go all-in over it: fold and all-in for a seat that has not
  yet called or raised, fold, call and all-in for one that has;
- nearest: not captured otherwise: the menu shape of the nearest captured node (same position, number of raises
  and number of callers where there is one), legal raise sizes carried over as multiples of the bet to match,
  with an all-in whenever it can raise the amount an opponent can match.

`--inferred` limits the last two sources, to see what they cost: `children` keeps them only at the uncaptured
children of captured nodes, `none` nowhere; the other nodes get the base menu and the source `cut`.

`--nearest` narrows the `nearest` nodes and keeps every captured menu: `like-all-in` gives them the menu of an
`over-all-in` node (fold and all-in, with the call for a seat that has already called or raised; check instead of
fold when nothing is to call), `fold-all-in` gives all of them fold (or check) and all-in. A `nearest` node that
no script variable tells from a captured node keeps that node's menu in both.
`--cheap-leaves nearest` keeps the menus and instead appends checkdown rules for the two-player flops that
follow a call at a `nearest` node, so those flops are played without betting and are no L1 leaves. A rule is
keyed by the two seats, the last Preflop aggressor, the pot and the SPR, and fires only while no bet has been
made on the street and, on the turn and river, the street before was checked through. A river of another leaf
whose flop was bet and whose turn was checked can still reach the same pot and SPR; that needs a check with the
Postflop sizes before a solve. Flops that share the key with another L1 leaf are left alone.
`--cheap-leaves uncaptured` does the same for the flops after a call at every node that has no captured strategy
(menu-only, cut, fold-call, over-all-in and nearest nodes), so only flops after captured nodes are L1 leaves.
`--cut-players N` removes the call at the cut and fold-call nodes where N or more live seats already have the
current bet in (an all-in for less counts), so the seat there can only fold and those nodes add no further player
to the pot. It makes the tree smaller where the cost of a solve comes from pots with four or more players (ICM).
`--menu-min-lp P` keeps only the menu-only nodes whose estimated line probability is at least P, and the
ancestors of the nodes with a strategy; the others are cut. The estimate is the parent's times the action's
frequency where the reference has it, otherwise 0.7 for a fold and 0.3 shared by the other actions.

An all-in is `a`, the actor's whole stack. The reference stops an all-in at the largest stack of a live opponent;
`100%effective` gives that amount, but where it is below the minimum raise and is not the actor's whole stack
the solver drops it or lifts it to the minimum raise, so it cannot be used at every captured all-in (check.md
counts those). The game is the same; the pot and the amount to call after such an all-in differ, and the keys
come from our own replay. One rule per group of nodes with the same key (position, aggressions, players, last
aggressor, pot, to_call); where nodes need different rules, the SPR, flats/limpers/participant and then
open_cold_calls are added. Where no key separates nodes, choose a shared rule that keeps every captured
action with as few extra actions as possible, then prefer keeping the uncaptured nodes' calls, folds
and all-ins. Replay the chosen menus before building their children. The check lists the unresolved
groups and identifies captured nodes whose menus were widened.

Outputs in DIR: tree.toml, tree-dump.json (the solver's own list of Preflop decisions), ends.json (every end of
the Preflop betting: tokens, kind, source of the last decision, and whether `--cheap-leaves` made the flop a
checkdown), nodes.json (one entry
per decision: tokens, solver path and labels, source, the reference history, any added action tokens
in `widened`, and the donor of a `nearest` node) and check.md. The exit code is 1 if the solver's tree
differs from the intended one or does not preserve a captured menu. The reference and outputs are local-only.
"""
import argparse
import json
import math
import subprocess
import sys
import tomllib
from collections import defaultdict
from heapq import heappop, heappush
from itertools import combinations
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import w_ref  # noqa: E402
from w_game import EPS, SEAT_INDEX, Preflop, raise_token, set_players, token_of_label  # noqa: E402


def replay(root, history):
    """The state after a reference history and its tokens (a raise code above the all-in amount is the all-in)."""
    state, tokens = root, []
    for code in history:
        assert state.to_act is not None, f"{'-'.join(history)}: the hand is over before {code}"
        token = code
        if code not in "FCX":
            all_in = float(code[1:]) >= state.cap() - EPS
            token = raise_token(state.max[state.to_act] if all_in else float(code[1:]))
        tokens.append(token)
        state = state.apply(token)
    return state, tuple(tokens)


def keep_likely_menus(reference, min_lp):
    """The reference without the menu-only nodes whose estimated line probability is below min_lp, except the
    ancestors of the nodes with a strategy."""
    estimate = {}
    for history in sorted(reference, key=len):
        node = reference[history]
        p = node["lp"] if node["lp"] is not None else estimate.get(history, 1.0 if not history else None)
        if p is None:
            continue
        estimate[history] = p
        others = 0.3 / max(1, len(node["actions"]) - 1)
        for a in node["actions"]:
            share = a["freq"] if a["freq"] is not None else 0.7 if a["code"] == "F" else others
            estimate.setdefault(history + (a["code"],), p * share)
    needed = {h[:i] for h, n in reference.items() if n["node"] is not None for i in range(len(h))}
    return {h: n for h, n in reference.items()
            if n["node"] is not None or h in needed or estimate.get(h, 0.0) >= min_lp}


def reference_menu(state, node, problems, name, short):
    """The reference's actions at a node as tokens, in the reference's order."""
    menu = []
    stack = state.max[state.to_act]
    for a in node["actions"]:
        if a["kind"] != "raise":
            menu.append(a["code"])
            continue
        size = float(a["size"]) if a["size"] is not None else float(a["code"][1:])
        # A covering stack's raise to the largest live opponent's stack puts every opponent all-in, but the
        # reference does not flag it (the raiser keeps chips); it is the same all-in as in `replay`.
        if a["all_in"] or size >= state.cap() - EPS:
            if abs(size - state.cap()) > 1e-6:
                problems.append(f"{name}: the all-in {a['code']} has size {size:g}, the stack stopped at the "
                                f"largest live opponent is {state.cap():g}")
            if state.cap() < stack - EPS and state.cap() < state.bet + state.last_full - EPS:
                short.append(f"{name}: {a['code']} (size {size:g}, stack {stack:g}, minimum raise to "
                             f"{state.bet + state.last_full:g})")
            menu.append(raise_token(stack))
        else:
            if abs(size - float(a["code"][1:])) > 1e-6:
                problems.append(f"{name}: the raise {a['code']} has size {size:g}")
            menu.append(raise_token(size))
    return menu


def callers(f):
    return f["flats"] if f["aggressions"] else f["limpers"]


def donor_keys(f):
    pos, aggs = f["position"], f["aggressions"]
    return (pos, aggs, callers(f)), (pos, aggs), aggs, None


def donor_index(captured):
    pool = [c for c in captured.values() if not c["state"].facing_all_in] or captured.values()
    index = defaultdict(list)
    for c in pool:
        for key in donor_keys(c["features"]):
            index[key].append(c)
    return index


def nearest(f, donors):
    """The captured node whose menu shape an uncaptured node takes, and the level of the match."""
    def distance(c):
        g = c["features"]
        return (abs(g["aggressions"] - f["aggressions"]), abs(callers(g) - callers(f)),
                g["participant"] != f["participant"], abs(g["players"] - f["players"]), g["last"] != f["last"],
                abs(math.log((g["to_call"] + 0.5) / (f["to_call"] + 0.5))), -(c["lp"] or 0.0))

    for level, key in enumerate(donor_keys(f)):
        if found := donors.get(key):
            return min(found, key=distance), level
    raise AssertionError("no captured node")


def inferred_menu(state, features, donors, cut):
    """(menu, source, donor) of a node the reference does not show."""
    base = ["X"] if state.to_call() < EPS else ["F", "C"]
    if not state.can_jam():
        return base, "fold-call", None
    if cut:
        return base, "cut", None
    stack = state.max[state.to_act]
    if state.facing_all_in:
        if state.to_act in state.participants:
            return ["F", "C", raise_token(stack)], "over-all-in", None
        return ["F", raise_token(stack)], "over-all-in", None
    donor, level = nearest(features, donors)
    cap, donor_cap = state.cap(), donor["state"].cap()
    sizes = {stack}
    for token in donor["menu"]:
        if token[0] != "R":
            continue
        amount = float(token[1:])
        if amount < donor_cap - EPS:
            to = round(amount / donor["features"]["bet"] * state.bet * 2) / 2
            if state.legal_raise(to) and to < cap - EPS:
                sizes.add(to)
    menu = [t for t in base if t == "X" or t in donor["menu"] or donor["features"]["to_call"] < EPS]
    return menu + [raise_token(x) for x in sorted(sizes)], "nearest", (donor, level)


def recipe(state, menu):
    """The passive actions and the raise literals to put in a rule."""
    cap = state.cap()
    return (tuple(t for t in menu if t[0] != "R"),
            tuple("a" if float(t[1:]) >= cap - EPS else float(t[1:]) for t in menu if t[0] == "R"))


def rule_body(to_call, rule):
    passive, sizes = rule
    text = ["a" if s == "a" else f"{s:g}bb" for s in sizes]
    body = [f"replace raise [{', '.join(text)}]"] if sizes else []
    if to_call > EPS:
        body += [f"remove {word}" for token, word in (("C", "call"), ("F", "fold")) if token not in passive]
    return " ".join(body)


def close_values(values, distance):
    values = sorted(set(values))
    return any(b - a < distance for a, b in zip(values, values[1:]))


def window(name, value, width, places, exact):
    if exact:
        return f"{name} == {value}"
    return f"{name} > {value - width:.{places}f} && {name} < {value + width:.{places}f}"


def condition(f, level, exact_pot, exact_call, exact_spr):
    text = (f'position == "{f["position"]}" && aggressions == {f["aggressions"]} && players == {f["players"]} && '
            f'last_preflop_aggressor_position == "{f["last"]}" && '
            f'{window("pot", f["pot"], 0.05, 3, exact_pot)} && '
            f'{window("to_call", f["to_call"], 0.05, 3, exact_call)}')
    if level >= 1:
        text += " && " + window("spr", f["spr"], 1e-4, 5, exact_spr)
    if level >= 2:
        text += (f' && flats == {f["flats"]} && limpers == {f["limpers"]} && '
                 f'{"" if f["participant"] else "!"}preflop_participant')
    if level >= 3:
        text += f' && open_cold_calls == {f["open_cold_calls"]}'
    return text


KEYS = [
    lambda f: (f["position"], f["aggressions"], f["players"], f["last"], f["pot"], f["to_call"]),
    lambda f: f["spr"],
    lambda f: (f["flats"], f["limpers"], f["participant"]),
    lambda f: f["open_cold_calls"],
]


def full_key(f):
    return tuple(key(f) for key in KEYS)


def resolve_group(group, keep_jams):
    """Choose one script rule for nodes with identical values of all script variables."""
    candidates = dict.fromkeys(n["rule"] for n in group)
    if len(candidates) == 1:
        return False

    jam = [keep_jams and n["state"].can_jam() for n in group]
    add_jam = any(jam)
    mandatory = [n["source"] in ("captured", "menu") for n in group]
    # A raise literal can be harmless on a captured node with closed raising rights, but needed on its twin.
    base = ("F", "C") if group[0]["features"]["to_call"] > EPS else ("X",)
    for passive, sizes in tuple(candidates):
        candidates.setdefault((base, sizes))
        if add_jam and "a" not in sizes:
            candidates.setdefault((passive, (*sizes, "a")))
            candidates.setdefault((base, (*sizes, "a")))

    def evaluate(rule):
        passive, sizes = rule
        menus, score = [], [0, 0, 0, 0, 0]
        for n, fixed, wants_jam in zip(group, mandatory, jam):
            state, preferred = n["state"], n["menu"]
            menu = [*passive, *state.resolve_raises(sizes)]
            differs = sorted(menu) != sorted(preferred)
            if fixed:
                if differs:
                    score[0] += sum(t not in menu for t in preferred)
                    score[1] += sum(t not in preferred for t in menu)
            else:
                score[2] += sum(t in preferred and t not in passive for t in ("F", "C"))
                score[3] += wants_jam and raise_token(state.max[state.to_act]) not in menu
                score[4] += differs
            menus.append(menu if differs else preferred)
        return score, menus

    rule, (score, menus) = min(((rule, evaluate(rule)) for rule in candidates), key=lambda item: item[1][0])
    if score[0] or score[1]:
        # In a captured collision, a shared rule may need sizes from more than one recipe. Once all
        # mandatory passive actions are kept, only the raise literals affect the size of the widening.
        fixed_passive = tuple(t for t in base if any(fixed and t in n["menu"] for n, fixed in zip(group, mandatory)))
        literals = sorted({s for _, sizes in candidates for s in sizes}, key=lambda s: math.inf if s == "a" else s)
        for count in range(len(literals) + 1):
            for sizes in combinations(literals, count):
                combined = (fixed_passive, sizes)
                if combined in candidates:
                    continue
                combined_score, combined_menus = evaluate(combined)
                if combined_score < score:
                    rule, score, menus = combined, combined_score, combined_menus
    conflict = False
    for n, fixed, menu in zip(group, mandatory, menus):
        n["rule"] = rule
        if menu != n["menu"]:
            n["preferred_menu"] = n["menu"]
            conflict = True
            if fixed and not score[0]:
                n["widened"] = [t for t in menu if t not in n["menu"]]
                n["menu"] = menu
            elif not fixed:
                n["menu"] = menu
    return conflict


def rules(nodes):
    """Emit the chosen rules, adding more keys only where the rule differs."""
    lines, by_level = [], [0] * len(KEYS)
    exact_pot = close_values((n["features"]["pot"] for n in nodes.values()), 0.05)
    exact_call = close_values((n["features"]["to_call"] for n in nodes.values()), 0.05)

    def emit(group, level, exact_spr):
        if len({n["rule"] for n in group}) == 1:
            by_level[level] += 1
            n = group[0]
            f = n["features"]
            if body := rule_body(f["to_call"], n["rule"]):
                lines.append(f"preflop when {condition(f, level, exact_pot, exact_call, exact_spr)} {{ {body} }}")
            return
        split = defaultdict(list)
        for n in group:
            split[KEYS[level + 1](n["features"])].append(n)
        for part in split.values():
            emit(part, level + 1, exact_spr)

    groups = defaultdict(list)
    for n in nodes.values():
        groups[KEYS[0](n["features"])].append(n)
    for group in groups.values():
        emit(group, 0, close_values((n["features"]["spr"] for n in group), 0.000105))
    return lines, by_level


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--condition", required=True)
    parser.add_argument("--postflop-from", required=True)
    parser.add_argument("--reference", nargs="+", required=True)
    parser.add_argument("--menu-dir")
    parser.add_argument("--dump-exe", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--inferred", choices=["all", "children", "none"], default="all")
    parser.add_argument("--nearest", choices=["donor", "like-all-in", "fold-all-in"], default="donor")
    parser.add_argument("--cheap-leaves", choices=["none", "nearest", "uncaptured"], default="none")
    parser.add_argument("--cut-players", type=int, default=0)
    parser.add_argument("--menu-min-lp", type=float, default=0.0)
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    report, failures = [], []

    def say(text=""):
        report.append(text)
        print(text)

    condition_text = Path(args.condition).read_text(encoding="utf-8")
    table = tomllib.loads(condition_text)["table"]
    set_players(table["players"])
    root = Preflop(table["stacks"], table.get("ante", 0.0))
    say("# Check of the tree against the reference")
    say()
    _, reference = w_ref.load(args.reference, args.menu_dir, say)
    if args.menu_min_lp:
        loaded = sum(n["node"] is None for n in reference.values())
        reference = keep_likely_menus(reference, args.menu_min_lp)
        say(f"- `--menu-min-lp {args.menu_min_lp:g}`: {sum(n['node'] is None for n in reference.values())} of the "
            f"{loaded} menu-only nodes kept")

    # 1. The reference replayed by the rules of the game.
    captured, all_in_notes, ends, short = {}, [], [], []
    for history, node in sorted(reference.items(), key=lambda kv: (len(kv[0]), kv[0])):
        name = "-".join(history) or "(root)"
        state, key = replay(root, history)
        if state.to_act != node["actor"]:
            failures.append(f"{name}: the reference's actor is {node['actor']}, the replay's is {state.to_act}")
            continue
        if key in captured:
            failures.append(f"{name}: the same node as {'-'.join(captured[key]['history'])}")
            continue
        differences = [f"{what} {ours:g} (reference {theirs:g})" for what, ours, theirs in
                       (("pot", state.pot(), node["pot"]), ("to_call", state.to_call(), node["to_call"]))
                       if abs(ours - theirs) > 1e-6]
        if differences and not state.any_all_in:
            failures.append(f"{name}: " + ", ".join(differences))
        elif differences:
            all_in_notes.append(f"{name}: " + ", ".join(differences))
        menu = reference_menu(state, node, failures, name, short)
        for token, a in zip(menu, node["actions"]):
            if (state.apply(token).to_act is None) != a["ends"]:
                ends.append(f"{name} {a['code']}: the reference says ends={a['ends']}")
        captured[key] = {"history": history, "state": state, "features": state.features(), "menu": menu,
                         "lp": node["lp"], "strategy": node["node"] is not None}
    for c in captured.values():  # the line probability of a menu-only node, where its parent has frequencies
        if c["lp"] is None and c["history"]:
            parent = reference.get(c["history"][:-1])
            if parent and parent["lp"] is not None:
                freq = next(a["freq"] for a in parent["actions"] if a["code"] == c["history"][-1])
                c["lp"] = parent["lp"] * freq
    say(f"- {len(captured)} captured nodes replayed; with an all-in in the history: "
        f"{sum(c['state'].any_all_in for c in captured.values())}")
    say(f"- pot or to_call different after an all-in (expected where the reference counts it otherwise): "
        f"{len(all_in_notes)}")
    for line in all_in_notes:
        say(f"  - {line}")
    say(f"- captured all-ins that `100%effective` cannot express (below the minimum raise and not the whole "
        f"stack; the solver drops them or lifts them to the minimum raise): {len(short)}")
    for line in short:
        say(f"  - {line}")
    say(f"- actions whose `ends_preflop` differs from the replay: {len(ends)}")
    for line in ends:
        say(f"  - {line}")

    # 2. Resolve menus before visiting their children. Every decision after an action either has more
    # chips in the pot or (on folding) fewer live players. All twins therefore arrive at the same rank.
    def rank(state):
        return round(state.pot() * 1000), -len(state.live())

    twins = {full_key(c["features"]): c for c in captured.values()}
    donors = donor_index(captured)

    def preferred_node(key, state):
        features = state.features()
        donor, changed = None, False
        if key in captured:
            menu, source = captured[key]["menu"], "captured" if captured[key]["strategy"] else "menu"
        else:
            cut = args.inferred == "none" or (args.inferred == "children" and key[:-1] not in captured)
            menu, source, donor = inferred_menu(state, features, donors, cut)
            if source == "nearest" and args.nearest != "donor":
                twin = twins.get(full_key(features))
                if twin:
                    narrow = [raise_token(state.max[state.to_act]) if t[0] == "R" and
                              float(t[1:]) >= twin["state"].cap() - EPS else t for t in twin["menu"]]
                    source = "nearest-twin"
                else:
                    narrow = ["X" if state.to_call() < EPS else "F", raise_token(state.max[state.to_act])]
                    if args.nearest == "like-all-in" and state.to_act in state.participants and narrow[0] == "F":
                        narrow.insert(1, "C")
                changed, menu = sorted(narrow) != sorted(menu), narrow
            if (args.cut_players and source in ("cut", "fold-call") and state.to_call() > EPS
                    and sum(state.wager[p] >= min(state.bet, state.max[p]) - EPS for p in state.live())
                    >= args.cut_players):
                menu = ["F"]
        return {"key": key, "state": state, "features": features, "menu": menu, "source": source,
                "rule": recipe(state, menu), "donor": donor, "changed": changed}

    nodes, conflicts, pending = {}, [], [(rank(root), (), root)]
    while pending:
        current = pending[0][0]
        groups = defaultdict(list)
        while pending and pending[0][0] == current:
            _, key, state = heappop(pending)
            n = preferred_node(key, state)
            groups[full_key(n["features"])].append(n)
        for group in groups.values():
            if resolve_group(group, args.inferred == "all"):
                conflicts.append(group)
            for n in group:
                key, state = n["key"], n["state"]
                nodes[key] = n
                for token in n["menu"]:
                    child = state.apply(token)
                    if child.to_act is not None:
                        next_rank = rank(child)
                        assert next_rank > current, (key, token)
                        heappush(pending, (next_rank, key + (token,), child))

    # Keep the rule and leaf order in the usual depth-first traversal.
    ordered, todo = {}, [()]
    while todo:
        key = todo.pop()
        if key in nodes:
            n = ordered[key] = nodes[key]
            todo.extend(key + (token,) for token in n["menu"])
    nodes = ordered
    missing = [c for key, c in captured.items() if key not in nodes]
    for c in missing:
        failures.append(f"{'-'.join(c['history'])}: captured, but not reached in the intended tree")
    counts = defaultdict(int)
    for n in nodes.values():
        counts[n["source"]] += 1
    say(f"- intended tree: {len(nodes)} Preflop decisions: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    if args.cut_players:
        say(f"- `--cut-players {args.cut_players}`: "
            f"{sum(n['menu'] == ['F'] and n['source'] in ('cut', 'fold-call') for n in nodes.values())} cut or "
            f"fold-call nodes lose the call")

    # The reference's line probability that enters uncaptured nodes (children of captured nodes).
    entering, unknown = defaultdict(float), defaultdict(int)
    frontier = defaultdict(int)
    for key, n in nodes.items():
        if n["source"] in ("captured", "menu") or not key or nodes[key[:-1]]["source"] not in ("captured", "menu"):
            continue
        parent = captured[key[:-1]]
        frontier[n["source"]] += 1
        if key[-1] in nodes[key[:-1]].get("widened", ()):
            continue  # No reference frequency enters a branch added by widening.
        action = reference[parent["history"]]["actions"][parent["menu"].index(key[-1])]
        if parent["lp"] is None or action["freq"] is None:
            unknown[n["source"]] += 1
        else:
            entering[n["source"]] += parent["lp"] * action["freq"]
            if n["source"] == "over-all-in" or (n["source"] == "nearest" and n["state"].facing_all_in):
                entering["facing an all-in"] += parent["lp"] * action["freq"]
            if n["changed"]:
                entering["changed"] += parent["lp"] * action["freq"]
    say("- uncaptured children of captured nodes, with the reference's line probability that enters them:")
    for source in ("fold-call", "over-all-in", "nearest", "nearest-twin", "cut"):
        say(f"  - {source}: {frontier[source]} nodes, {100 * entering[source]:.4f}%"
            + (f" ({unknown[source]} more with an unknown probability)" if unknown[source] else ""))
    if args.nearest != "donor":
        changed = [key for key, n in nodes.items() if n["changed"]]
        say(f"- `nearest` nodes whose menu `--nearest {args.nearest}` changed: {len(changed)} of "
            f"{counts['nearest'] + counts['nearest-twin']} ({counts['nearest-twin']} keep the menu of a captured "
            f"node that no script variable tells them from); children of captured nodes among the changed: "
            f"{sum(key[:-1] in captured for key in changed)}, entered with {100 * entering['changed']:.4f}% of the "
            f"reference's line probability")

    # The ends of the Preflop betting, by kind; the two-player flops with betting are the L1 leaves.
    kinds, leaves, ends = defaultdict(int), [], []
    for key, n in nodes.items():
        for token in n["menu"]:
            child = n["state"].apply(token)
            if child.to_act is not None:
                continue
            live, active = child.live(), child.active()
            kind = ("uncontested" if len(live) < 2 else "all-in showdown" if len(active) < 2 else
                    "flop with three or more players" if len(live) > 2 else "flop with two players (L1 leaf)")
            kinds[kind] += 1
            ends.append({"tokens": list(key + (token,)), "kind": kind, "source": n["source"], "checkdown": False})
            if len(live) == 2 and len(active) == 2:
                leaves.append({"key": key + (token,), "source": n["source"], "seats": tuple(live),
                               "last": child.last, "pot": child.pot(),
                               "spr": min(child.max[p] - child.wager[p] for p in live) / child.pot()})
    say("- ends of the Preflop betting: " + ", ".join(f"{k} {v}" for k, v in sorted(kinds.items())))
    by_source = defaultdict(int)
    for leaf in leaves:
        by_source[leaf["source"]] += 1
    say("- L1 leaves by the source of the last decision: " + ", ".join(f"{k} {v}" for k, v in sorted(by_source.items())))
    cheap = []
    if args.cheap_leaves != "none":
        def cheap_source(source):
            return source == "nearest" if args.cheap_leaves == "nearest" else source != "captured"

        def leaf_key(leaf):
            return leaf["seats"], leaf["last"], round(leaf["pot"], 3)
        wanted = {leaf_key(leaf): leaf for leaf in leaves if cheap_source(leaf["source"])}
        shared = {leaf_key(leaf) for leaf in leaves if not cheap_source(leaf["source"]) and leaf_key(leaf) in wanted}
        kept = [leaf for leaf in leaves if cheap_source(leaf["source"]) and leaf_key(leaf) in shared]
        made = {leaf["key"] for leaf in leaves if cheap_source(leaf["source"]) and leaf_key(leaf) not in shared}
        for end in ends:
            end["checkdown"] = tuple(end["tokens"]) in made
        for key in sorted(set(wanted) - shared):
            (seats, last, pot), spr = key, wanted[key]["spr"]
            where = (f'players == 2 && position in ["{seats[0]}", "{seats[1]}"] && '
                     f'last_preflop_aggressor_position == "{last}" && pot > {pot - 0.05:.3f} && '
                     f'pot < {pot + 0.05:.3f} && spr > {spr - 1e-4:.5f} && spr < {spr + 1e-4:.5f}')
            cheap.append(f"flop when aggressions == 0 && {where} {{ checkdown }}")
            cheap.append(f"turn, river when aggressions == 0 && !cbet && !donk && {where} {{ checkdown }}")
        total = sum(1 for leaf in leaves if cheap_source(leaf["source"]))
        say(f"- cheap leaves ({args.cheap_leaves}): {total - len(kept)} of the {total} L1 leaves after a call at such "
            f"a node get checkdown rules ({len(cheap) // 2} keys); {len(kept)} share the key with another L1 leaf "
            f"and stay L1 leaves")
        for leaf in kept[:40]:
            say(f"  - {'-'.join(leaf['key'])}")

    levels = defaultdict(int)
    for n in nodes.values():
        if n["donor"]:
            levels[n["donor"][1]] += 1
    say("- `nearest` nodes by the level of the match (0 same position, raises and callers; 1 same position and "
        "raises; 2 same raises; 3 any): " + ", ".join(f"{k}: {v}" for k, v in sorted(levels.items())))

    # 3. Rules and the tree file.
    lines, by_level = rules(nodes)
    captured_conflicts = sum(any(n["source"] in ("captured", "menu") for n in group) for group in conflicts)
    say(f"- {len(lines)} rules; groups keyed by the base key {by_level[0]}, with the SPR {by_level[1]}, "
        f"with flats, limpers and participant {by_level[2]}, with open cold calls {by_level[3]}; "
        f"groups no key separates: {len(conflicts)} ({captured_conflicts} include captured nodes)")
    def describe(n):
        if preferred := n.get("preferred_menu"):
            menu = " ".join([*n["rule"][0], *n["state"].resolve_raises(n["rule"][1])])
            detail = f"[{' '.join(preferred)}] -> [{menu}]"
        else:
            detail = f"[{' '.join(n['menu'])}]"
        return f"{'-'.join(n['key'])} {detail} ({n['source']})"

    for group in conflicts:
        say("  - " + " | ".join(map(describe, group)))
    postflop = [line for line in tomllib.loads(Path(args.postflop_from).read_text(encoding="utf-8"))["tree"]
                ["script"].splitlines() if line.split(" ")[0].rstrip(",") in ("flop", "turn", "river")]
    script = "\n".join(lines + postflop + cheap)
    assert "'''" not in script
    tree = out / "tree.toml"
    tree.write_text(condition_text.rstrip("\n") + f"\n\n[tree]\nscript = '''\n{script}\n'''\n", encoding="utf-8",
                    newline="\n")

    # 4. The solver's own tree.
    dump = out / "tree-dump.json"
    subprocess.run([args.dump_exe, "--config", str(tree), "--output", str(dump)], check=True)
    solver = {}
    for n in json.loads(dump.read_text(encoding="utf-8"))["nodes"]:
        solver[tuple(token_of_label(label) for label in n["path"])] = n
    different = []
    for key in sorted(set(nodes) | set(solver), key=lambda k: (len(k), k)):
        name = "-".join(key) or "(root)"
        if key not in solver:
            different.append(f"{name}: not in the solver's tree")
        elif key not in nodes:
            different.append(f"{name}: only in the solver's tree")
        else:
            ours = [token_of_label(label) for label in solver[key]["actions"]]
            if solver[key]["actor"] != SEAT_INDEX[nodes[key]["state"].to_act]:
                different.append(f"{name}: actor {solver[key]['actor']}, intended {nodes[key]['state'].to_act}")
            if sorted(ours) != sorted(nodes[key]["menu"]):
                different.append(f"{name} ({nodes[key]['source']}): solver [{' '.join(ours)}], intended "
                                 f"[{' '.join(nodes[key]['menu'])}]")
    states, solver_leaves = {(): root}, 0
    for key in sorted(solver, key=len):
        if key:
            states[key] = states[key[:-1]].apply(key[-1])
        for label in solver[key]["actions"]:
            child = states[key].apply(token_of_label(label))
            if child.to_act is None and len(child.live()) == 2 and len(child.active()) == 2:
                solver_leaves += 1
    say(f"- solver's tree: two-player flops with both players able to bet: {solver_leaves}")
    say(f"- solver's tree: {len(solver)} Preflop decisions; nodes that differ from the intended tree: "
        f"{len(different)}")
    for line in different[:60]:
        say(f"  - {line}")
    widened_nodes = {key: n for key, n in nodes.items() if "widened" in n}
    bad_captured = sum(
        key not in solver or solver[key]["actor"] != SEAT_INDEX[c["state"].to_act]
        or sorted(token_of_label(label) for label in solver[key]["actions"])
        != sorted(c["menu"] + widened_nodes[key]["widened"] if key in widened_nodes else c["menu"])
        for key, c in captured.items()
    )
    say(f"- captured nodes whose actor, action set or raise-to amounts differ in the solver's tree: "
        f"{bad_captured} of {len(captured)}")
    if widened_nodes:
        say()
        say(f"## Widened captured menus ({len(widened_nodes)} nodes)")
        say()
        widening_kinds = defaultdict(int)
        for key, n in sorted(widened_nodes.items(), key=lambda kn: (len(kn[0]), kn[0])):
            c = captured[key]
            built = " ".join(map(token_of_label, solver[key]["actions"])) if key in solver else "not built"
            descriptions = []
            for token in n["widened"]:
                if token == "C":
                    kind = "extra call"
                elif token == raise_token(n["state"].max[n["state"].to_act]) and not n["state"].can_jam():
                    kind = "extra all-in that no live opponent can match (same outcome as call)"
                else:
                    kind = f"extra {token}"
                descriptions.append(kind)
            for kind in set(descriptions):
                widening_kinds[kind] += 1
            say(f"- {'-'.join(c['history']) or '(root)'} ({n['state'].to_act}, {n['source']}): "
                f"reference [{' '.join(c['menu'])}], built [{built}]; {', '.join(descriptions)}")
        for kind, count in sorted(widening_kinds.items()):
            say(f"- {kind}: {count} nodes")
        say()
    failures += different
    say(f"- failures: {len(failures)}")
    for line in failures[:80]:
        say(f"  - {line}")

    table = []
    for key, n in sorted(nodes.items(), key=lambda kv: (len(kv[0]), kv[0])):
        s = solver.get(key)
        c = captured.get(key)
        table.append({
            "tokens": list(key), "actor": n["state"].to_act, "source": n["source"], "menu": n["menu"],
            "path": s["path"] if s else None, "labels": s["actions"] if s else None,
            "label_tokens": [token_of_label(label) for label in s["actions"]] if s else None,
            "reference_history": list(c["history"]) if c else None,
            "reference_codes": [a["code"] for a in reference[c["history"]]["actions"]] if c else None,
            "reference_lp": c["lp"] if c else None,
            "facing_all_in": n["state"].facing_all_in, "any_all_in": n["state"].any_all_in,
            "features": n["features"],
            "donor": "-".join(n["donor"][0]["history"]) if n["donor"] else None,
            "donor_level": n["donor"][1] if n["donor"] else None,
            "changed": n["changed"],
        })
        if "widened" in n:
            table[-1]["widened"] = n["widened"]
    (out / "nodes.json").write_text(json.dumps({"nodes": table}, indent=1), encoding="utf-8", newline="\n")
    (out / "ends.json").write_text(json.dumps({"ends": ends}, indent=1), encoding="utf-8", newline="\n")
    (out / "check.md").write_text("\n".join(report) + "\n", encoding="utf-8", newline="\n")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
