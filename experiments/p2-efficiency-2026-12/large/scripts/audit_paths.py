"""Split saved first-in (RFI) action prices into disjoint preflop routes.

Read-only over completed runs: `pf-*.json` (class profile) and `<pf>-<hu>-<seed>.jsonl.zst`
(evaluation prices written by `sync_study.rs::grade`). No solver call, no build.

A saved price is value / mass of the child of an action, both counterfactual for the
actor's class. The mass is not saved per action, so this script rebuilds the solver's own
masses: per-seat masses from the class profile and the hero-conditioned card counts, the
`fold_cards` terminal factors and the `disjoint_hands` pair shares
(`crates/mw-preflop/src/trunk/l0/{eval,fold_cards,joint}.rs`). The rebuild is accepted only
if it reproduces every saved `reach` row (own reach times mass) of every seat.

Every terminal below the open belongs to exactly one route by its full path: one raise and
the opener alone (fold_out), one raise and two or three-plus seats left (hu_flop,
multiway_flop), two raises (three_bet), three or more (four_bet_plus). Values are known
where the opener folded (minus its investment) or everyone else folded (plus their
investments; no flop, no rake). A saved price at a later decision of the opener fixes the
total of each action's subtree. Inside each such unit the unknown terminals carry the
remainder; a remainder is assigned to a route only if all of its unknown terminals are of
that route, otherwise it stays a named mixed group. Rake lives only inside unknown terminal
values and is never separated here.

A second grouping (`responses`) splits the same price by what the others did before the
opener acts again: fold_out, facing a 3bet / 4bet by the opener's action there, and
single-raised flops. Both groupings sum to the saved open price per class.
"""
from argparse import ArgumentParser
import hashlib
import json
from math import fsum
import os
from pathlib import Path

os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')
os.environ.setdefault('OMP_NUM_THREADS', '1')
import numpy as np  # noqa: E402
import zstandard  # noqa: E402

ROUTES = ('fold_out', 'hu_flop', 'multiway_flop', 'three_bet', 'four_bet_plus')
NONE = 169


# ---------------------------------------------------------------- cards and classes
def class_index(hi, lo, suited):
    row, col = 12 - hi, 12 - lo
    if hi == lo:
        return row * 13 + row
    return row * 13 + col if suited else col * 13 + row


HI = np.array([hi for hi in range(1, 52) for _ in range(hi)])
LO = np.array([lo for hi in range(1, 52) for lo in range(hi)])
CLS = np.array([class_index(h // 4, l // 4, h % 4 == l % 4) for h, l in zip(HI, LO)])
N = np.bincount(CLS, minlength=169).astype(float)
REP = np.array([int(np.flatnonzero(CLS == c)[0]) for c in range(169)])
REP_CARDS = np.stack([HI[REP], LO[REP]], axis=1)
HAND = np.zeros((52, 52), dtype=int)
HAND[HI, LO] = CLS
HAND[LO, HI] = CLS
_masks = (np.int64(1) << HI.astype(np.int64)) | (np.int64(1) << LO.astype(np.int64))
K = np.zeros((169, 169))
for _c in range(169):
    K[_c] = np.bincount(CLS[(_masks & _masks[REP[_c]]) == 0], minlength=169)
INCIDENCE = np.zeros((1326, 52))
INCIDENCE[np.arange(1326), HI] = 1.0
INCIDENCE[np.arange(1326), LO] = 1.0
# Per hero class, the 50 cards it does not hold and the classes they make with its cards.
LIVE = np.array([[v for v in range(52) if v not in REP_CARDS[c]] for c in range(169)])
LIVE_X = HAND[LIVE, REP_CARDS[:, :1]]
LIVE_Y = HAND[LIVE, REP_CARDS[:, 1:]]
PER_CARD = np.where(N == 4, 1.0, 3.0)


def sums(w):
    """joint::Sums: total weight and per-card weight of a class-uniform range."""
    ranks = np.zeros(13)
    np.add.at(ranks, REP_CARDS[:, 0] // 4, w * PER_CARD)
    off = REP_CARDS[:, 0] // 4 != REP_CARDS[:, 1] // 4
    np.add.at(ranks, REP_CARDS[off, 1] // 4, (w * PER_CARD)[off])
    return w, fsum(N * w), ranks[np.arange(52) // 4]


def left(s):
    w, total, cards = s
    return total - cards[REP_CARDS[:, 0]] - cards[REP_CARDS[:, 1]] + w


def pair_share(a, b):
    """joint::all_shares pair factor: share of disjoint deals of two ranges next to each class."""
    both = sums(a[0] * b[0])
    total = left(a) * left(b)
    ha = a[2][LIVE] - a[0][LIVE_X] - a[0][LIVE_Y]
    hb = b[2][LIVE] - b[0][LIVE_X] - b[0][LIVE_Y]
    shared = -left(both) + (ha * hb).sum(axis=1)
    out = np.zeros(169)
    ok = total > 0
    out[ok] = np.maximum(total[ok] - shared[ok], 0.0) / total[ok]
    return out


ROOT_PAIR = pair_share(sums(np.ones(169)), sums(np.ones(169)))


# ---------------------------------------------------------------- inputs
def rows(path):
    with zstandard.open(path, 'rt', encoding='utf-8') as f:
        for line in f:
            yield json.loads(line)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def kind(label):
    return label.split(':', 1)[0]


class Tree:
    """Decision nodes from the class profile; terminals are the missing children."""

    def __init__(self, profile, seats):
        self.seats = seats
        decisions = {tuple(n['path']): n for n in profile['nodes']}
        self.nodes = []
        self.index = {}

        def add(path, parent):
            z = len(self.nodes)
            node = decisions.get(path)
            self.index[path] = z
            item = dict(path=path, parent=parent, children=[], actor=None, labels=[], probs=None)
            self.nodes.append(item)
            if node is not None:
                item['actor'] = node['actor']
                item['labels'] = node['actions']
                item['probs'] = np.array(node['probabilities'], dtype=float)
                if item['probs'].shape != (169, len(node['actions'])):
                    raise ValueError('profile row shape')
                for a, label in enumerate(node['actions']):
                    item['children'].append(add(path + (label,), (z, a)))
            return z

        add((), None)
        if len(decisions) != sum(n['actor'] is not None for n in self.nodes):
            raise ValueError('profile nodes outside the tree')
        self.first = self.nodes[0]['actor']
        self.order = [(self.first + i) % seats for i in range(seats)]
        self._chips()
        self._reach()

    def _chips(self):
        # Seat 1 posts SB 1, seat 2 posts BB 1 and a dead BB ante 1 (`[table]` of the inputs).
        for n in self.nodes:
            if n['parent'] is None:
                n['street'] = [0.0] * self.seats
                n['street'][1], n['street'][2] = 1.0, 1.0
                n['folded'] = 0
                n['raises'] = 0
                continue
            p, a = n['parent']
            parent = self.nodes[p]
            actor, label = parent['actor'], parent['labels'][a]
            street = list(parent['street'])
            folded, raises = parent['folded'], parent['raises']
            if label == 'fold':
                folded |= 1 << actor
            elif kind(label) == 'call':
                street[actor] += float(label.split(':')[1])
            elif kind(label) == 'raise-to':
                street[actor] = float(label.split(':')[1])
                raises += 1
            elif label != 'check':
                raise ValueError(f'unknown action {label}')
            n.update(street=street, folded=folded, raises=raises)
            n['invested'] = [s + (1.0 if j == 2 else 0.0) for j, s in enumerate(street)]
        self.nodes[0]['invested'] = [s + (1.0 if j == 2 else 0.0) for j, s in enumerate(self.nodes[0]['street'])]
        for n in self.nodes:
            n['active'] = [j for j in range(self.seats) if not n['folded'] >> j & 1]

    def _reach(self):
        for n in self.nodes:
            if n['parent'] is None:
                n['pi'] = np.ones((self.seats, 169))
                continue
            p, a = n['parent']
            parent = self.nodes[p]
            n['pi'] = parent['pi'].copy()
            n['pi'][parent['actor']] *= parent['probs'][:, a]
            n['mass'] = None
        for n in self.nodes:
            n['mass'] = n['pi'] @ K.T  # mass[j, c] = sum_d K[c, d] pi_j[d]

    def terminal(self, z):
        return self.nodes[z]['actor'] is None

    def route(self, z):
        n = self.nodes[z]
        if n['raises'] >= 3:
            return 'four_bet_plus'
        if n['raises'] == 2:
            return 'three_bet'
        if n['raises'] != 1:
            return 'unraised'
        return ('fold_out', 'hu_flop', 'multiway_flop')[min(len(n['active']), 3) - 1]


# ---------------------------------------------------------------- fold_cards factors
def step(decks, counts, totals, line):
    """fold_cards::Walk::step for whole ranges, for all hero walks at once."""
    model = counts @ line
    free = decks[:, HI] * decks[:, LO]
    total = free.sum(axis=1)
    x = free * line[CLS]
    taken = x.sum(axis=1)
    used = x @ INCIDENCE
    out = np.zeros((len(decks), 3))
    ok = model != 0
    out[ok, 2] = total[ok]
    go = ok & (taken != 0)
    new = decks.copy()
    new[go] = np.maximum(decks[go] - used[go] / taken[go, None], 0.0)
    chance = np.where(go, taken / np.where(go, total, 1.0), 0.0)
    out[go, 0] = chance[go]
    out[go, 1] = chance[go] / (model[go] / totals[go])
    return new, out


def walks(tree):
    decks = np.ones((170, 52))
    for c in range(169):
        decks[c, REP_CARDS[c]] = 0.0
    counts = np.vstack([K, N[None, :]])
    totals = counts.sum(axis=1)
    out = {}

    def visit(z, decks, state, folded, acted, alive):
        node = tree.nodes[z]
        actor = node['actor']
        if actor is None:
            return
        for label, child in zip(node['labels'], node['children']):
            if label != 'fold':
                visit(child, decks, state, folded, acted | 1 << actor, alive)
                continue
            line = lambda seat: tree.nodes[child]['pi'][seat]  # noqa: E731
            others = np.where(np.arange(170) < NONE, state[:, 1], 0.0)
            others = np.where(state[:, 1] > 0, others, 0.0)
            left_decks = decks
            skipped = folded | ~acted
            for seat in tree.order:
                if seat == actor or skipped >> seat & 1:
                    continue
                left_decks, s = step(left_decks, counts, totals, line(seat))
                others = others * s[:, 1]
            new, s = step(decks, counts, totals, line(actor))
            nxt = state * s
            row = np.column_stack([nxt[:, 0], nxt[:, 1], others, nxt[:, 2]])
            out[child] = np.where(alive[:, None], row, 0.0)
            go = alive & (nxt[:, 0] > 0)
            if go.any():
                visit(child, new, nxt, folded | 1 << actor, acted | 1 << actor, go)

    visit(0, decks, np.ones((170, 3)), 0, 0, np.ones(170, dtype=bool))
    return out


def terminal_masses(tree):
    """Per terminal and seat: reach of the other seats for each class of the seat."""
    fold = walks(tree)
    result = {}
    for z, n in enumerate(tree.nodes):
        if n['actor'] is not None:
            continue
        latest, own = None, {}
        x = z
        while tree.nodes[x]['parent'] is not None:
            p, a = tree.nodes[x]['parent']
            if tree.nodes[p]['labels'][a] == 'fold':
                latest = x if latest is None else latest
                own[tree.nodes[p]['actor']] = x
            x = p
        folded_f, rng = np.ones(169), np.ones(169)
        if latest is not None:
            w = fold[latest]
            folded_f = w[:NONE, 1].copy()
            if w[NONE, 0] > 0:
                rng = w[:NONE, 0] / w[NONE, 0]
        active = n['active']
        others = {}
        for p in range(tree.seats):
            if p not in active:
                others[p] = fold[own[p]][:NONE, 2].copy()
                continue
            f = folded_f.copy()
            for o in active:
                if o != p:
                    mass = n['mass'][o]
                    weighted = K @ (n['pi'][o] * rng)
                    f *= np.where(mass > 0, weighted / np.where(mass > 0, mass, 1.0), 1.0)
            others[p] = f
        if len(active) >= 3:
            ranges = {j: sums(n['pi'][j] * rng) for j in active}
            for p in active:
                rest = [j for j in active if j != p]
                share = np.ones(169)
                start = np.ones(169)
                for i, a in enumerate(rest):
                    for b in rest[i + 1:]:
                        share *= pair_share(ranges[a], ranges[b])
                        start *= ROOT_PAIR
                others[p] *= np.where(start > 0, share / np.where(start > 0, start, 1.0), 0.0)
        result[z] = {p: np.prod([n['mass'][j] for j in range(tree.seats) if j != p], axis=0) * others[p]
                     for p in range(tree.seats)}
    return result


def backward(tree, term, p):
    """Counterfactual mass of each node for seat p, own strategy averaged (eval.rs)."""
    m = [None] * len(tree.nodes)
    for z in range(len(tree.nodes) - 1, -1, -1):
        n = tree.nodes[z]
        if n['actor'] is None:
            m[z] = term[z][p]
        elif n['actor'] == p:
            m[z] = sum(n['probs'][:, a] * m[c] for a, c in enumerate(n['children']))
        else:
            m[z] = sum(m[c] for c in n['children'])
    return m


# ---------------------------------------------------------------- decomposition
def first_in(tree):
    for z, n in enumerate(tree.nodes):
        if n['actor'] is not None and all(x == 'fold' for x in n['path']) and 'fold' in n['labels']:
            yield z


def payoff(tree, t, p):
    """Chip result of seat p from the start where it is fixed before any flop: None otherwise."""
    n = tree.nodes[t]
    if p not in n['active']:
        return -n['invested'][p]
    if len(n['active']) == 1:
        return sum(n['invested'][j] for j in range(tree.seats) if j != p)
    return None


def units(tree, term, mass, saved, p, z, weight, total):
    """Split the subtree at z for seat p into units whose total value is known.

    `total` is the known value of the subtree (None at the root, which has no price).
    Each unit keeps the terminals directly in it: known ones with their value, unknown ones
    with their mass. A saved price at a decision of p opens one unit per action.
    """
    out = []

    def unit(z, weight, total, label, parent=None, action=None):
        u = dict(label=label, total=total, rest=np.zeros(169), known={}, unknown={}, parent=parent,
                 action=action)
        index = len(out)
        out.append(u)

        def walk(x, w):
            n = tree.nodes[x]
            if n['actor'] is None:
                m = w * term[x][p]
                v = payoff(tree, x, p)
                if v is None:
                    u['unknown'][x] = m
                else:
                    u['known'][x] = (m, m * v)
                    u['rest'] = u['rest'] + m * v
                return
            if n['actor'] == p and tuple(n['path']) in saved:
                ev = saved[tuple(n['path'])]
                for a, c in enumerate(n['children']):
                    sub = w * n['probs'][:, a]
                    v = sub * ev[:, a] * mass[c]
                    u['rest'] = u['rest'] + v
                    action = 'raise' if kind(n['labels'][a]) == 'raise-to' else kind(n['labels'][a])
                    unit(c, sub, v, list(tree.nodes[c]['path']), index, (n['raises'], action))
                return
            for a, c in enumerate(n['children']):
                walk(c, w * n['probs'][:, a] if n['actor'] == p else w)

        walk(z, weight)
        u['remainder'] = None if total is None else total - u['rest']

    unit(z, weight, total, list(tree.nodes[z]['path']))
    return out


def decompose(tree, term, mass, saved, p, z_open):
    """Route values of the open's subtree for seat p, per class, in value * mass units."""
    known_fold = {r: np.zeros(169) for r in ROUTES}
    known_win = {r: np.zeros(169) for r in ROUTES}
    identified = {r: np.zeros(169) for r in ROUTES}
    share = {r: np.zeros(169) for r in ROUTES}
    known_share = {r: np.zeros(169) for r in ROUTES}
    mixed = {}
    closures = []
    node = tree.nodes[z_open]
    if 'raise-to:3' not in node['labels']:
        raise ValueError('no one-size open')
    o = node['labels'].index('raise-to:3')
    child = node['children'][o]
    ev = saved[tuple(node['path'])]
    total = ev[:, o] * mass[child]
    parts = units(tree, term, mass, saved, p, child, np.ones(169), total)
    for u in parts:
        for t, (m, v) in u['known'].items():
            route = tree.route(t)
            share[route] += m
            known_share[route] += m
            (known_fold if p not in tree.nodes[t]['active'] else known_win)[route] += v
        unknown = {}
        for t, m in u['unknown'].items():
            route = tree.route(t)
            share[route] += m
            unknown[route] = unknown.get(route, 0.0) + m
        if not unknown:
            closures.append(float((np.abs(u['remainder']) / np.maximum(np.abs(u['total']), 1e-300)).max()))
        elif len(unknown) == 1:
            identified[next(iter(unknown))] += u['remainder']
        else:
            key = '+'.join(r for r in ROUTES if r in unknown)
            g = mixed.setdefault(key, dict(value=np.zeros(169), share={}))
            g['value'] += u['remainder']
            for r, m in unknown.items():
                g['share'][r] = g['share'].get(r, 0.0) + m
    return dict(open=o, mass=mass[child], total=total, known_fold=known_fold, known_win=known_win,
                identified=identified, share=share, known_share=known_share, mixed=mixed, closures=closures,
                used=[u['label'] for u in parts[1:]], responses=responses(tree, parts, p))


def responses(tree, parts, p):
    """Group the open by what the others did before the opener acts again.

    fold_out and every action at a saved later decision of the opener are identified; the
    single-raised flops and the continuations of unsaved later decisions share one remainder.
    """
    out = {}

    def add(key, value, share, known):
        e = out.setdefault(key, dict(value=np.zeros(169), share=np.zeros(169), known=np.zeros(169)))
        e['value'] += value
        e['share'] += share
        e['known'] += known

    top = parts[0]
    open_node = tree.nodes[tree.index[tuple(top['label'])]]['parent'][0]

    def first_after_open(t):
        x, first = t, None
        while True:
            q, _ = tree.nodes[x]['parent']
            if q == open_node:
                return first
            if tree.nodes[q]['actor'] == p:
                first = q
            x = q

    rest = top['total'].copy()
    members = {}
    for t, (m, v) in top['known'].items():
        n = first_after_open(t)
        key = 'fold_out' if n is None else f"faces_{min(tree.nodes[n]['raises'] + 1, 4)}bet:chip_fixed_unsaved"
        add(key, v, m, v)
        rest -= v
    for t, m in top['unknown'].items():
        n = first_after_open(t)
        key = 'srp_flop' if n is None else f"faces_{min(tree.nodes[n]['raises'] + 1, 4)}bet:continued_unsaved"
        members[key] = members.get(key, 0.0) + m
    ancestor = {}
    for i, u in enumerate(parts[1:], start=1):
        ancestor[i] = i if u['parent'] == 0 else ancestor[u['parent']]
        raises, action = parts[ancestor[i]]['action']
        key = f"faces_{min(raises + 1, 4)}bet:{action}"
        share = sum((m for m, _ in u['known'].values()), np.zeros(169)) + sum(u['unknown'].values(), np.zeros(169))
        known = sum((v for _, v in u['known'].values()), np.zeros(169))
        add(key, u['total'] if u['parent'] == 0 else np.zeros(169), share, known)
        if u['parent'] == 0:
            rest -= u['total']
    if members:
        e = out.setdefault('mixed:' + '+'.join(sorted(members)), dict(value=np.zeros(169), share=np.zeros(169),
                                                                       known=np.zeros(169), members={}))
        e['value'] += rest
        for k, m in members.items():
            e['share'] += m
            e['members'][k] = m
    return out


# ---------------------------------------------------------------- chip conservation
STACK = 150.0


def payoff_bounds(tree, t, j):
    """Chip-feasible result of an active seat at an unknown terminal, rake ignored."""
    n = tree.nodes[t]
    inv = n['invested']  # the BB ante comes out of the same 150 stack
    folded = sum(inv[i] for i in range(tree.seats) if i not in n['active'])
    if all(inv[i] >= STACK for i in n['active']):
        return -inv[j], folded + sum(inv[i] for i in n['active'] if i != j)
    return -STACK, folded + STACK * (len(n['active']) - 1)


def rake_floor(tree, t):
    pot = sum(tree.nodes[t]['invested'])
    return min(4.0, float(np.ceil(0.05 * pot - 1e-12)))


def conservation(tree, term, masses, saved, z_open, open_index):
    """Aggregate identity over the single-raised flops after one open.

    For every seat the units of its saved prices that hold such a terminal give its total
    there; terminals of those units outside the set are bounded by chips. The sum over
    seats is minus (rake + any non-conservation of the model's leaf values).
    """
    child = tree.nodes[z_open]['children'][open_index]
    target = set()

    def collect(x):
        n = tree.nodes[x]
        if n['actor'] is None:
            if tree.route(x) in ('hu_flop', 'multiway_flop'):
                target.add(x)
            return
        for c in n['children']:
            collect(c)

    collect(child)
    seats = tree.seats
    norm = 1326.0 * 1225.0 ** (seats - 1)
    per_seat = []
    for j in range(seats):
        parts = units(tree, term, masses[j], saved[j], j, 0, np.ones(169), None)
        value = 0.0
        lo_leak = hi_leak = 0.0
        deals = 0.0
        open_units = 0
        for u in parts:
            for t, (m, v) in u['known'].items():
                if t in target:
                    value += fsum(N * v) / norm
                    deals += fsum(N * m) / norm
            hit = [t for t in u['unknown'] if t in target]
            if not hit:
                continue
            if u['total'] is None:
                open_units += 1
                continue
            value += fsum(N * u['remainder']) / norm
            for t, m in u['unknown'].items():
                agg = fsum(N * m) / norm
                if t in target:
                    deals += agg
                else:
                    lo, hi = payoff_bounds(tree, t, j)
                    lo_leak += agg * lo
                    hi_leak += agg * hi
        per_seat.append(dict(seat=j, value=value, deals=deals, leak=[lo_leak, hi_leak], unidentified_units=open_units))
    floor = 0.0
    deals_open = 0.0
    p = tree.nodes[z_open]['actor']
    for t in target:
        agg = fsum(N * backward_terminal(tree, term, t, p)) / norm
        deals_open += agg
        floor += agg * rake_floor(tree, t)
    if any(s['unidentified_units'] for s in per_seat):
        return dict(target=len(target), seats=per_seat, identified=False)
    total = sum(s['value'] for s in per_seat)
    lo = total - sum(s['leak'][1] for s in per_seat)
    hi = total - sum(s['leak'][0] for s in per_seat)
    d = [s['deals'] for s in per_seat]
    mean_deals = fsum(d) / len(d)
    return dict(target=len(target), seats=per_seat, identified=True,
                deals_spread=(max(d) - min(d)) / mean_deals,
                implied_rake_per_deal=[-hi / mean_deals, -lo / mean_deals],
                rake_floor_per_deal=floor / deals_open, rake_cap=4.0)


def backward_terminal(tree, term, t, p):
    """Own reach times mass of terminal t for seat p."""
    return tree.nodes[t]['pi'][p] * term[t][p]


# ---------------------------------------------------------------- one evaluation file
def load_profile(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def analyse(run, pf_name, file_name):
    profile = load_profile(run / f'{pf_name}.json')
    records = list(rows(run / file_name))
    seats = 1 + max(r['actor'] for r in records)
    tree = Tree(profile, seats)
    term = terminal_masses(tree)
    checks = dict(reach_rows=0, reach_max_rel=0.0, prob_max_abs=0.0, fold_price_max_abs=0.0, missing_rows=0)
    masses = {}
    saved = {p: {} for p in range(seats)}
    for p in range(seats):
        masses[p] = backward(tree, term, p)
    for r in records:
        z = tree.index[tuple(r['path'])]
        n = tree.nodes[z]
        p = r['actor']
        if n['actor'] != p or n['labels'] != r['actions']:
            raise ValueError('record does not match the profile tree')
        live = n['pi'][p] * masses[p][z]
        reach = np.array(r['reach'], dtype=float)
        rel = np.abs(live - reach) / np.maximum(np.abs(reach), 1e-300)
        checks['reach_rows'] += 1
        checks['reach_max_rel'] = max(checks['reach_max_rel'], float(rel.max()))
        checks['prob_max_abs'] = max(checks['prob_max_abs'],
                                     float(np.abs(n['probs'] - np.array(r['probabilities'])).max()))
        if any(v is None for v in r['ev']):
            checks['missing_rows'] += 1
            continue
        ev = np.array(r['ev'], dtype=float)
        saved[p][tuple(r['path'])] = ev
        if 'fold' in n['labels']:
            f = n['labels'].index('fold')
            checks['fold_price_max_abs'] = max(checks['fold_price_max_abs'],
                                               float(np.abs(ev[:, f] + n['invested'][p]).max()))
    spots = []
    for z in first_in(tree):
        n = tree.nodes[z]
        p = n['actor']
        if tuple(n['path']) not in saved[p]:
            raise ValueError('first-in price missing')
        d = decompose(tree, term, masses[p], saved[p], p, z)
        ev = saved[p][tuple(n['path'])]
        f = n['labels'].index('fold')
        d.update(seat=p, path=list(n['path']), p_open=n['probs'][:, d['open']], ev_open=ev[:, d['open']],
                 ev_fold=ev[:, f], conservation=conservation(tree, term, masses, saved, z, d['open']))
        spots.append(d)
    return tree, checks, spots


# ---------------------------------------------------------------- summaries
def groupings(d):
    """Per class, normalised by the open mass: two disjoint groupings of the open price.

    `routes` by the full path of each terminal, `responses` by what the others did before
    the opener acts again. In both, a `mixed:` key holds a remainder that no saved price
    splits; its `members` give the share of each member. `known` is the part from terminals
    whose result is fixed in chips (no flop, so no rake); the rest of a value is a remainder
    of saved prices that contains the rake of its flops and all-ins.
    """
    m = d['mass']
    routes = {}
    inside = {r: np.zeros(169) for r in ROUTES}
    for k, g in d['mixed'].items():
        for r, s in g['share'].items():
            inside[r] = inside[r] + s
        routes['mixed:' + k] = dict(value=g['value'] / m, share=sum(g['share'].values()) / m, known=np.zeros(169),
                                    members={r: s / m for r, s in g['share'].items()})
    for r in ROUTES:
        routes[r] = dict(value=(d['known_fold'][r] + d['known_win'][r] + d['identified'][r]) / m,
                         share=(d['share'][r] - inside[r]) / m, known=(d['known_fold'][r] + d['known_win'][r]) / m,
                         frequency=d['share'][r] / m)
    responses = {}
    for k, e in d['responses'].items():
        responses[k] = dict(value=e['value'] / m, share=e['share'] / m, known=e['known'] / m)
        if 'members' in e:
            responses[k]['members'] = {x: s / m for x, s in e['members'].items()}
    return dict(routes=routes, responses=responses)


def weighted(x, w):
    return float(fsum(x * w) / fsum(w))


def summary(d, w):
    g = groupings(d)
    out = dict(open=weighted(d['ev_open'], w), fold=weighted(d['ev_fold'], w),
               open_minus_fold=weighted(d['ev_open'] - d['ev_fold'], w))
    for name, table in g.items():
        rebuilt = sum(v['value'] for v in table.values())
        out[name + '_sum_check_max_abs'] = float(np.abs(rebuilt - d['ev_open']).max())
        out[name + '_share_sum_max_abs'] = float(np.abs(sum(v['share'] for v in table.values()) - 1.0).max())
        out[name] = {k: {f: (weighted(x, w) if not isinstance(x, dict) else {y: weighted(z, w) for y, z in x.items()})
                         for f, x in v.items()} for k, v in table.items()}
    return out


def rfi_weight(p):
    return N * p * (1 - p)


# ---------------------------------------------------------------- matched comparison
LABELS = [('AKQJT98765432'[min(c // 13, c % 13)] + 'AKQJT98765432'[max(c // 13, c % 13)]
           + ('' if c // 13 == c % 13 else 's' if c // 13 < c % 13 else 'o')) for c in range(169)]
ZERO = dict(value=np.zeros(169), share=np.zeros(169), known=np.zeros(169))


def split(a, b):
    """Per class: change of a value, its share part and its price part (midpoint weights)."""
    sa, sb, va, vb = a['share'], b['share'], a['value'], b['value']
    both = (sa > 0) & (sb > 0)
    qa = np.where(sa > 0, va / np.where(sa > 0, sa, 1.0), 0.0)
    qb = np.where(sb > 0, vb / np.where(sb > 0, sb, 1.0), 0.0)
    price = np.where(both, 0.5 * (sa + sb) * (qb - qa), 0.0)
    return vb - va, (vb - va) - price, price


def mean_group(ds, name):
    """Mean over evaluation seeds; shares depend on the PF only and agree across seeds."""
    gs = [groupings(d)[name] for d in ds]
    keys = sorted(set().union(*gs), key=lambda k: (k.startswith('mixed:'), k))
    out = {}
    for k in keys:
        e = {f: sum(g.get(k, ZERO)[f] for g in gs) / len(gs) for f in ('value', 'share', 'known')}
        for f in ('frequency', 'members'):
            if f in gs[0].get(k, {}):
                x = gs[0][k][f]
                e[f] = x if not isinstance(x, dict) else dict(x)
        out[k] = e
    return out


def compare(base, acc, weights, name):
    """One grouping of two runs at fixed class weights, and the change acc - base."""
    a, b = mean_group(base, name), mean_group(acc, name)
    table = {}
    changes = {}
    for k in sorted(set(a) | set(b), key=lambda k: (k.startswith('mixed:'), k)):
        x, y = a.get(k, ZERO), b.get(k, ZERO)
        total, share_part, price_part = split(x, y)
        changes[k] = total
        row = dict(base=weighted(x['value'], weights), acc=weighted(y['value'], weights),
                   share_base=weighted(x['share'], weights), share_acc=weighted(y['share'], weights),
                   change=weighted(total, weights), from_share=weighted(share_part, weights),
                   from_price=weighted(price_part, weights),
                   chip_fixed_change=weighted(y['known'] - x['known'], weights),
                   remainder_change=weighted((y['value'] - y['known']) - (x['value'] - x['known']), weights))
        if 'frequency' in x:
            row['frequency'] = [weighted(x['frequency'], weights), weighted(y['frequency'], weights)]
        if 'members' in x or 'members' in y:
            row['members'] = {m: [weighted(x.get('members', {}).get(m, np.zeros(169)), weights),
                                  weighted(y.get('members', {}).get(m, np.zeros(169)), weights)]
                              for m in sorted(set(x.get('members', {})) | set(y.get('members', {})))}
        if not (x['share'].any() or y['share'].any()):
            # Wholly inside a mixed remainder: no value of its own exists.
            row = dict(frequency=row.get('frequency'), value=None)
        table[k] = row
    subtotals = {}
    for k, row in table.items():
        if ':' in k and not k.startswith('mixed:'):
            s = subtotals.setdefault(k.split(':')[0], dict(base=0.0, acc=0.0, share_base=0.0, share_acc=0.0, change=0.0))
            for f in s:
                s[f] += row[f]
    ev = lambda ds, key: sum(d[key] for d in ds) / len(ds)  # noqa: E731
    gap_a = ev(base, 'ev_open') - ev(base, 'ev_fold')
    gap_b = ev(acc, 'ev_open') - ev(acc, 'ev_fold')
    fold_change = weighted(ev(acc, 'ev_fold') - ev(base, 'ev_fold'), weights)
    contributions = weights * (gap_b - gap_a) / fsum(weights)
    top = [c for c in np.argsort(-np.abs(contributions))[:10] if weights[c] > 0]
    return dict(
        open_minus_fold=dict(base=weighted(gap_a, weights), acc=weighted(gap_b, weights),
                             change=weighted(gap_b - gap_a, weights),
                             rebuilt_change=sum(v['change'] for v in table.values() if 'change' in v) - fold_change),
        identified_change=sum(v['change'] for k, v in table.items() if not k.startswith('mixed:') and 'change' in v),
        unidentified_change=sum(v['change'] for k, v in table.items() if k.startswith('mixed:')),
        groups=table,
        subtotals=subtotals,
        classes=[dict(hand=LABELS[c], weight=float(weights[c] / fsum(weights)), change=float((gap_b - gap_a)[c]),
                      groups={k: round(float(v[c]), 5) for k, v in changes.items() if abs(v[c]) > 5e-4})
                 for c in top],
    )


def class_table(base, acc):
    out = []
    tables = {name: (mean_group(base, name), mean_group(acc, name)) for name in ('routes', 'responses')}
    for c in range(169):
        row = dict(hand=LABELS[c], p_open=[float(base[0]['p_open'][c]), float(acc[0]['p_open'][c])],
                   open_minus_fold=[float(np.mean([d['ev_open'][c] - d['ev_fold'][c] for d in ds])) for ds in (base, acc)])
        for name, (a, b) in tables.items():
            row[name] = {k: dict(value=[float(a.get(k, ZERO)['value'][c]), float(b.get(k, ZERO)['value'][c])],
                                 share=[float(a.get(k, ZERO)['share'][c]), float(b.get(k, ZERO)['share'][c])])
                         for k in sorted(set(a) | set(b))}
        out.append(row)
    return out


def training_gap(run, path, weights):
    for r in rows(run / 'training.jsonl.zst'):
        if r['path'] == path:
            o, f = r['actions'].index('raise-to:3'), r['actions'].index('fold')
            out = {}
            for key in ('all_ev', 'recent_ev'):
                ev = np.array([[np.nan if x is None else x for x in row] for row in r[key]], dtype=float)
                out[key] = weighted(ev[:, o] - ev[:, f], weights)
            return out
    raise ValueError('training row missing')


def evaluation_files(run, scenario):
    t = json.loads((run / 'trial.json').read_text(encoding='utf-8'))
    seeds = (t['eval_seed'], t['eval_seed'] + 1)
    files = [f'{scenario}-{s}.jsonl.zst' for s in seeds]
    if not all((run / f).exists() for f in files):
        raise ValueError(f'missing evaluation files in {run}')
    return t, files


def run_pair(label, base_dir, acc_dir, scenario, reference):
    pf = scenario.split('-')[0]
    out = dict(label=label, scenario=scenario, runs={}, spots=[])
    details = []
    found = {}
    for arm, run in (('base', base_dir), ('acc', acc_dir)):
        trial, files = evaluation_files(run, scenario)
        sources = {name: sha(run / name) for name in (f'pf-{pf}.json', 'input.toml', 'trial.json', *files)}
        analysed = [analyse(run, f'pf-{pf}', f) for f in files]
        checks = [c for _, c, _ in analysed]
        spots = [s for _, _, s in analysed]
        out['runs'][arm] = dict(case=trial['case'], arm=trial['arm'], seats=trial['seats'], steps=trial['steps'],
                                seed=trial['seed'], eval_seeds=[trial['eval_seed'], trial['eval_seed'] + 1],
                                config=trial['config'], binary=trial['binary'], dir=run.as_posix(), sha256=sources,
                                checks=dict(
                                    reach_rows=sum(c['reach_rows'] for c in checks),
                                    price_rows_with_missing_class=sum(c['missing_rows'] for c in checks),
                                    reach_max_rel=max(c['reach_max_rel'] for c in checks),
                                    profile_vs_record_max_abs=max(c['prob_max_abs'] for c in checks),
                                    fold_price_vs_chips_max_abs=max(c['fold_price_max_abs'] for c in checks),
                                    known_unit_closure_max_rel=max(max(d['closures'], default=0.0)
                                                                   for s in spots for d in s),
                                    **{k: max(summary(d, np.ones(169))[k] for s in spots for d in s)
                                       for k in ('routes_sum_check_max_abs', 'responses_sum_check_max_abs',
                                                 'routes_share_sum_max_abs', 'responses_share_sum_max_abs')}))
        found[arm] = (trial, spots, run)
    tb, sb, rb = found['base']
    ta, sa, ra = found['acc']
    if tb['config'] != ta['config'] or tb['seats'] != ta['seats']:
        raise ValueError('unmatched game')
    for i, d0 in enumerate(sb[0]):
        path = d0['path']
        base = [s[i] for s in sb]
        acc = [s[i] for s in sa]
        if any(d['path'] != path for d in base + acc):
            raise ValueError('unmatched first-in spot')
        pb, pa = base[0]['p_open'], acc[0]['p_open']
        weights = dict(base=rfi_weight(pb), acc=rfi_weight(pa),
                       common_mixed=np.where((pb >= 0.1) & (pb <= 0.9) & (pa >= 0.1) & (pa <= 0.9), rfi_weight(pb), 0.0))
        spot = dict(seat=d0['seat'], path=path, mixed_classes=dict(
            base=int(((pb >= 0.1) & (pb <= 0.9)).sum()), acc=int(((pa >= 0.1) & (pa <= 0.9)).sum()),
            common=int((weights['common_mixed'] > 0).sum())))
        spot['own_weight_open_minus_fold'] = {
            arm: [summary(d, rfi_weight(d['p_open']))['open_minus_fold'] for d in ds]
            for arm, ds in (('base', base), ('acc', acc))}
        if reference is not None:
            spot['reference_signed'] = reference_signed(reference, tb['case'], ta['case'], tb['seats'], d0['seat'])
        spot['compare'] = {name: {k: compare(base, acc, w, name) for k, w in weights.items() if w.sum() > 0}
                           for name in ('routes', 'responses')}
        for name in spot['compare']:
            for k in ('acc', 'common_mixed'):
                spot['compare'][name].get(k, {}).pop('classes', None)
        spot['per_seed_change'] = {
            name: [{k: v['change'] for k, v in compare([x], [y], weights['base'], name)['groups'].items() if 'change' in v}
                   for x, y in zip(base, acc, strict=True)]
            for name in ('routes', 'responses')}
        spot['training_open_minus_fold'] = {arm: training_gap(run, path, weights['base'])
                                            for arm, run in (('base', rb), ('acc', ra))}
        spot['conservation'] = {arm: [d['conservation'] for d in ds] for arm, ds in (('base', base), ('acc', acc))}
        spot['used_prices'] = base[0]['used']
        out['spots'].append(spot)
        details.append(dict(label=label, path=path, seat=d0['seat'], classes=class_table(base, acc)))
    return out, details


def reference_signed(reference, base_case, acc_case, seats, seat):
    """RFI signed values that sync_report.py stored (rounded to 7 digits) for comparison."""
    data = json.loads(Path(reference).read_text(encoding='utf-8'))
    names = ('BTN', 'SB', 'BB', *(('CO',) if seats == 4 else ()))
    out = {}
    for arm, case in (('base', base_case), ('acc', acc_case)):
        by_seat = data[case]['scores']['all-all']['by_seat']
        out[arm] = by_seat.get(names[seat])
    return out


def compact(x):
    """Six significant digits; enough for every reported quantity and for the 1e-14 checks."""
    if isinstance(x, float):
        return float(f'{x:.6g}')
    if isinstance(x, dict):
        return {k: compact(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [compact(v) for v in x]
    return x


def main():
    ap = ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--pair', nargs=3, action='append', metavar=('LABEL', 'BASE', 'ACC'), required=True)
    ap.add_argument('--reference', action='append', default=[],
                    help='LABEL=sync-*.json with the stored RFI signed values of that pair')
    ap.add_argument('--scenario', default='all-all')
    ap.add_argument('--out', required=True)
    ap.add_argument('--details', help='optional per-class table (scratch)')
    a = ap.parse_args()
    refs = dict(x.split('=', 1) for x in a.reference)
    done = [run_pair(label, Path(b), Path(c), a.scenario, refs.get(label)) for label, b, c in a.pair]
    result = dict(
        script=Path(__file__).name, script_sha256=sha(__file__), scenario=a.scenario,
        units='bb per hand of the opener, normalised by its open mass; weights combos*p*(1-p) unless stated',
        fields=dict(
            share='mass share of the open outside any mixed remainder',
            frequency='full mass share of a route, including the part inside mixed remainders',
            chip_fixed_change='change of the part from terminals fixed in chips (no flop, no rake)',
            remainder_change='change of the part from saved-price remainders (flops and all-ins, rake included)',
            from_share='share part of the change at midpoint prices',
            from_price='price part of the change at midpoint shares',
            value_null='route lies wholly inside a mixed remainder; no value of its own is identified'),
        routes=list(ROUTES), pairs=[p for p, _ in done])
    text = json.dumps(compact(result), ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    Path(a.out).write_text(text + '\n', encoding='utf-8')
    if a.details:
        Path(a.details).parent.mkdir(parents=True, exist_ok=True)
        Path(a.details).write_text(json.dumps([x for _, d in done for x in d], separators=(',', ':')) + '\n',
                                   encoding='utf-8')


if __name__ == '__main__':
    main()
