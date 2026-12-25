"""Independent check of the P2 trunk fold-card (bunching) weights against exact deals.

Reimplements, in numpy, the formulas of `crates/mw-preflop/src/trunk/l0/fold_cards.rs`
(`Walk::step`, `Walk::visit`, `refresh_in_pool`), `joint.rs` (`Sums`, `disjoint`) and
`eval.rs` (`Reach::mass`, `Reach::others`, `deal_normalizers`) for whole (random) ranges and
chip payoffs, and compares the opponents' reach of every terminal below an open with the
exact reach over physical deals (all hands pairwise disjoint and disjoint from the hero's
representative combo). The product is not run: the comparison is between the documented
algorithm and exact enumeration.

Sub-commands:
  three    the saved 3-max class profile (two opponents, exact by inclusion-exclusion).
  checks   unit checks of the pair-share formula and the normalizers on small ranges.
  six      a synthetic 6-max RFI (five opponents, Rao-Blackwellized Monte Carlo of exact deals).
"""
from argparse import ArgumentParser
import json
import math
from pathlib import Path
import time

import numpy as np

NC, NV = 169, 1326
RANKS = 'AKQJT98765432'


def _combos():
    hi = np.empty(NV, np.int64)
    lo = np.empty(NV, np.int64)
    v = 0
    for h in range(1, 52):
        for low in range(h):
            hi[v], lo[v] = h, low
            v += 1
    return hi, lo


HI, LO = _combos()


def class_index(hr, lr, suited):
    row, col = 12 - hr, 12 - lr
    if hr == lr:
        return row * 13 + row
    return row * 13 + col if suited else col * 13 + row


CLS = np.array([class_index(HI[v] // 4, LO[v] // 4, HI[v] % 4 == LO[v] % 4) for v in range(NV)])
INC = np.zeros((NV, 52))
INC[np.arange(NV), HI] = 1.0
INC[np.arange(NV), LO] = 1.0
N = np.bincount(CLS, minlength=NC).astype(float)
REP = np.array([np.flatnonzero(CLS == c)[0] for c in range(NC)])
# Combos sharing a card with the representative of each class.
HERO_OVER = (INC[REP] @ INC.T) > 0
K = np.array([np.bincount(CLS[~HERO_OVER[c]], minlength=NC) for c in range(NC)], float)
HAND = np.zeros((52, 52), np.int64)
HAND[HI, LO] = CLS
HAND[LO, HI] = CLS


def label(c):
    row, col = divmod(c, 13)
    suffix = '' if row == col else ('s' if row < col else 'o')
    return RANKS[min(row, col)] + RANKS[max(row, col)] + suffix


LABEL = {label(c): c for c in range(NC)}


# ---------------------------------------------------------------- tree and profile

class Node:
    def __init__(self, path, parent, actor, labels):
        self.path, self.parent, self.actor, self.labels = path, parent, actor, labels
        self.children = []
        self.terminal = None  # (active seats, payoff per seat, pot, rake)


def load_tree(profile_path, seats, posts, ante, rake_rate, rake_cap):
    """The class profile's decision nodes plus the terminals they imply. `posts` are the
    preflop street contributions; `ante` is dead money. Rake follows `ceil(rate * pot)`
    capped, taken only when the hand reaches a showdown or a flop (two or more left)."""
    data = json.loads(Path(profile_path).read_text())
    rows = {tuple(n['path']): n for n in data['nodes']}
    nodes, probs, pi = [], [], []

    def build(path, parent, contrib, folded, reach):
        z = len(nodes)
        info = rows.get(path)
        node = Node(path, parent, None if info is None else info['actor'],
                    [] if info is None else info['actions'])
        nodes.append(node)
        pi.append(reach)
        if info is None:
            active = [s for s in range(seats) if s not in folded]
            pot = sum(contrib) + ante
            if len(active) == 1:
                payoff = [-x for x in contrib]
                payoff[active[0]] += pot
                node.terminal = (active, payoff, pot, 0.0)
            else:
                rake = min(rake_cap, math.ceil(rake_rate * pot - 1e-9))
                node.terminal = (active, [-x for x in contrib], pot, rake)
            probs.append(None)
            return z
        p = np.asarray(info['probabilities'], float)
        probs.append(p)
        actor = info['actor']
        for a, lab in enumerate(info['actions']):
            c2 = list(contrib)
            f2 = set(folded)
            if lab == 'fold':
                f2.add(actor)
            elif lab.startswith('raise-to:'):
                c2[actor] = int(lab.split(':')[1])
            elif lab.startswith('call:'):
                c2[actor] += int(lab.split(':')[1])
            r2 = reach.copy()
            r2[actor] = r2[actor] * p[:, a]
            child = build(path + (lab,), z, c2, f2, r2)
            nodes[z].children.append(child)
        return z

    build((), None, list(posts), set(), np.ones((seats, NC)))
    return nodes, probs, np.array(pi)


def below(nodes, z0):
    out, stack = [], [z0]
    while stack:
        z = stack.pop()
        out.append(z)
        stack.extend(nodes[z].children)
    return sorted(out)


# ---------------------------------------------------------------- the product's model

def hero_decks():
    """Lanes 0..168: the deck without each class's representative; lane 169: full deck."""
    deck = np.ones((NC + 1, 52))
    for c in range(NC):
        deck[c, HI[REP[c]]] = 0.0
        deck[c, LO[REP[c]]] = 0.0
    counts = np.vstack([K, N])  # (170, 169)
    return deck, counts, counts.sum(1)


def walk_step(deck, line, counts, totals):
    """`Walk::step`, whole-range branch (fold_cards.rs:132-163): the chance that the seat
    took `line` with the cards left, that chance over the model's, the deck's pair count,
    and the deck without the cards the seat is expected to hold."""
    model = counts @ line
    free = deck[:, HI] * deck[:, LO]
    total = free.sum(1)
    x = free * line[CLS]
    taken = x.sum(1)
    used = x @ INC
    ok = (model > 0) & (taken > 0)
    safe = np.where(taken > 0, taken, 1.0)
    new = np.where(ok[:, None], np.maximum(deck - used / safe[:, None], 0.0), deck)
    chance = np.where(ok, taken / np.where(total > 0, total, 1.0), 0.0)
    ratio = np.where(ok, chance / np.where(model > 0, model / totals, 1.0), 0.0)
    return np.stack([chance, ratio, total], 1), new


class Walks:
    """`fold_cards::refresh_in_pool` for whole ranges and chip payoffs: lanes 0..168 are
    the hero classes (deck without the representative's cards), lane 169 is the walk
    without a hero."""

    def __init__(self, nodes, pi, seats):
        self.nodes, self.pi, self.seats = nodes, pi, seats
        self.order = list(range(nodes[0].actor, seats)) + list(range(0, nodes[0].actor))
        deck, self.counts, self.totals = hero_decks()
        self.edge, self.latest = {}, {}
        self.own = {}
        self.out = {}
        self._index(0, None, {})
        self._visit(0, deck, np.ones((NC + 1, 3)), 0, 0)

    def _index(self, z, latest, own):
        node = self.nodes[z]
        self.latest[z] = latest
        self.own[z] = dict(own)
        for a, child in enumerate(node.children):
            if node.labels[a] == 'fold':
                e = len(self.edge)
                self.edge[child] = e
                o = dict(own)
                o[node.actor] = e
                self._index(child, e, o)
            else:
                self._index(child, latest, own)

    def step(self, deck, line):
        return walk_step(deck, line, self.counts, self.totals)

    def _visit(self, z, deck, state, folded, acted):
        node = self.nodes[z]
        if node.actor is None:
            return
        actor = node.actor
        for a, child in enumerate(node.children):
            if node.labels[a] != 'fold':
                self._visit(child, deck, state, folded, acted | 1 << actor)
                continue
            # The folding seat's own counterfactual reach (fold_cards.rs:182-201).
            others = state[:, 1].copy()
            left = deck.copy()
            skipped = folded | ~acted
            for seat in self.order:
                if seat == actor or skipped >> seat & 1:
                    continue
                st, left = self.step(left, self.pi[child][seat])
                others *= st[:, 1]
            st, left = self.step(deck.copy(), self.pi[child][actor])
            nxt = state * st
            self.out[self.edge[child]] = (nxt.copy(), others)
            self._visit(child, left, nxt, folded | 1 << actor, acted | 1 << actor)

    def factors(self, z, hero):
        """`Reach::others` over `Π mass` for `hero` at terminal z (fold_cards.rs:568-684)."""
        node = self.nodes[z]
        active = node.terminal[0]
        state = self.latest[z]
        folded = np.ones(NC)
        rng = np.ones(NC)
        if state is not None:
            walk, _ = self.out[state]
            folded = walk[:NC, 1].copy()
            if walk[NC, 0] > 0:
                rng = walk[:NC, 0] / walk[NC, 0]
        if hero not in active:
            fold = self.own[z].get(hero)
            return self.out[fold][1][:NC].copy() if fold is not None else np.ones(NC)
        f = folded.copy()
        for other in active:
            if other == hero:
                continue
            r = self.pi[z][other]
            mass = K @ r
            weighted = K @ (r * rng)
            f *= np.where(mass > 0, weighted / np.where(mass > 0, mass, 1.0), 1.0)
        if len(active) >= 3:
            opp = [j for j in active if j != hero]
            now = [self.pi[z][j] * rng for j in opp]
            start = [np.ones(NC) for _ in opp]
            f *= pair_product_share(now) / pair_product_share(start)
        return f

    def mass(self, z, hero):
        return np.prod([K @ self.pi[z][j] for j in range(self.seats) if j != hero], 0)


# ---------------------------------------------------------------- joint.rs

def sums(weights):
    """`joint::Sums::new`: total, weight of hands holding each card, per class weights."""
    w = weights[CLS]
    return w.sum(), w @ INC, weights


def left(s, c):
    total, cards, weights = s
    x, y = HI[REP[c]], LO[REP[c]]
    return total - cards[x] - cards[y] + weights[HAND[x, y]]


def disjoint_code(a, b, c):
    """`joint::disjoint` (joint.rs:94-108), literally."""
    both = sums(a[2] * b[2])
    x, y = HI[REP[c]], LO[REP[c]]
    shared = -left(both, c)
    for card in range(52):
        if card != x and card != y:
            dx, dy = HAND[card, x], HAND[card, y]
            shared += (a[1][card] - a[2][dx] - a[2][dy]) * (b[1][card] - b[2][dx] - b[2][dy])
    return max(left(a, c) * left(b, c) - shared, 0.0)


def pair_share(wa, wb):
    """Per hero class: the share of disjoint pairs among the model's pairs (Ranges::pair)."""
    sa, sb = sums(wa), sums(wb)
    out = np.zeros(NC)
    for c in range(NC):
        all_ = left(sa, c) * left(sb, c)
        out[c] = disjoint_code(sa, sb, c) / all_ if all_ > 0 else 0.0
    return out


def pair_product_share(ranges):
    share = np.ones(NC)
    for i in range(len(ranges)):
        for j in range(i + 1, len(ranges)):
            share *= pair_share(ranges[i], ranges[j])
    return share


# ---------------------------------------------------------------- exact deals

def exact_pair(f, g, c):
    """Σ over physical pairs (s, b) of opponent hands, pairwise disjoint and disjoint from
    the representative of c, of f(s) g(b). f, g: per combo weights, shape (T, 1326)."""
    keep = ~HERO_OVER[c]
    f = f * keep
    g = g * keep
    gc = g @ INC
    gt = g.sum(1, keepdims=True)
    inner = gt - gc[:, HI] - gc[:, LO] + g
    return (f * inner).sum(1), f * inner


def exact_composition(f, g, c):
    """Per combo of the first seat: f(s) times the weight of the second seat's hands disjoint
    from s and the hero (the first seat's distribution given both lines)."""
    return exact_pair(f, g, c)[1]


# ---------------------------------------------------------------- T2 equity proxy

def load_t2(path):
    raw = Path(path).read_bytes()
    w = np.frombuffer(raw[242:], dtype='<u8').reshape(NC, NC, 3).astype(float)
    total = w.sum(2)
    return (w[:, :, 0] + 0.5 * w[:, :, 1]) / total


# ---------------------------------------------------------------- 3-max

def open_audit(nodes, pi, probs, walks, hero, z_open, eq, seats):
    """Per hero class: the opponents' reach of each terminal below the open, by the plain
    model, the fold-card model, and exact deals, plus an equity proxy of the open's value."""
    terms = [z for z in below(nodes, z_open) if nodes[z].terminal]
    opp = [j for j in range(seats) if j != hero]
    assert len(opp) == 2
    res = {k: np.zeros((len(terms), NC)) for k in ('plain', 'model', 'exact')}
    val = {k: np.zeros((len(terms), NC)) for k in ('plain', 'model', 'exact')}
    kind = []
    for i, z in enumerate(terms):
        active, payoff, pot, rake = nodes[z].terminal
        own = pi[z][hero]
        mass = walks.mass(z, hero)
        fac = walks.factors(z, hero)
        res['plain'][i] = own * mass / 1225.0 ** 2
        res['model'][i] = own * mass * fac / 1225.0 ** 2
        if hero not in active:
            kind.append('hero folded')
        elif len(active) == 1 and all(a == 'fold' for a in nodes[z].path[len(nodes[z_open].path):]):
            kind.append('fold-through')
        elif len(active) == 1:
            kind.append('opponents fold later')
        elif len(active) == 2:
            kind.append('heads-up')
        else:
            kind.append('three-way')
        for k in val:
            # Three-way: an equal-equity placeholder, the same for every weighting.
            val[k][i] = payoff[hero] + ((pot - rake) / 3.0 if len(active) == 3 else 0.0)
    F = np.array([pi[z][opp[0]][CLS] for z in terms])
    G = np.array([pi[z][opp[1]][CLS] for z in terms])
    pairs = 1225.0 * 1128.0
    for c in range(NC):
        s, _ = exact_pair(F, G, c)
        res['exact'][:, c] = np.array([pi[z][hero][c] for z in terms]) * s / pairs
    # Heads-up equity proxy: eq(c, d) * (pot - rake) - contribution, composition by model.
    walk_state = walks
    for i, z in enumerate(terms):
        active, payoff, pot, rake = nodes[z].terminal
        if hero not in active or len(active) != 2:
            continue
        other = [j for j in active if j != hero][0]
        folder = [j for j in opp if j != other][0]
        contrib = -payoff[hero]
        net = pot - rake
        r = pi[z][other]
        state = walk_state.latest[z]
        rng = np.ones(NC)
        if state is not None:
            w = walk_state.out[state][0]
            if w[NC, 0] > 0:
                rng = w[:NC, 0] / w[NC, 0]
        for k, comp in (('plain', K * r[None, :]), ('model', K * (r * rng)[None, :])):
            tot = comp.sum(1)
            e = np.where(tot > 0, (comp * eq).sum(1) / np.where(tot > 0, tot, 1), 0.5)
            val[k][i] = e * net - contrib
        fo = pi[z][other][CLS][None, :]
        fd = pi[z][folder][CLS][None, :]
        for c in range(NC):
            per = exact_composition(fo, fd, c)[0]
            comp = np.bincount(CLS, weights=per, minlength=NC)
            tot = comp.sum()
            e = (comp * eq[c]).sum() / tot if tot > 0 else 0.5
            val['exact'][i, c] = e * net - contrib
    return terms, kind, res, val


def summarize_open(nodes, terms, kind, res, val, open_prob, name):
    out = {'open': name, 'terminals': len(terms)}
    kinds = sorted(set(kind))
    idx = {k: [i for i, x in enumerate(kind) if x == k] for k in kinds}
    total = {k: res[k].sum(0) for k in res}
    # Class weight of the open: combos times the exact chance to open here.
    weight = N * total['exact']
    out['reach_sum'] = {k: {'min': float(total[k].min()), 'max': float(total[k].max()),
                            'weighted_mean': float((total[k] * weight).sum() / weight.sum())}
                        for k in res}
    # The action value's denominator (l1/eval.rs:90-127) over the exact one.
    rel = total['model'] / total['exact'] - 1.0
    out['model_reach_sum_relative_to_exact'] = {
        'min': [label(int(np.argmin(rel))), float(rel.min())],
        'max': [label(int(np.argmax(rel))), float(rel.max())],
        'weighted_mean': float((rel * weight).sum() / weight.sum())}
    share = {}
    for k in res:
        share[k] = {t: res[k][idx[t]].sum(0) / total[k] for t in kinds}
    out['share_by_kind_weighted'] = {k: {t: float((share[k][t] * weight).sum() / weight.sum()) for t in kinds}
                                     for k in res}
    ft = 'fold-through'
    d_model = share['model'][ft] - share['exact'][ft]
    d_plain = share['plain'][ft] - share['exact'][ft]
    out['fold_through'] = {
        'model_minus_exact': {'weighted_mean': float((d_model * weight).sum() / weight.sum()),
                              'min': float(d_model.min()), 'max': float(d_model.max())},
        'plain_minus_exact': {'weighted_mean': float((d_plain * weight).sum() / weight.sum()),
                              'min': float(d_plain.min()), 'max': float(d_plain.max())},
    }
    ev = {k: (res[k] * val[k]).sum(0) / total[k] for k in res}
    # Only the uncontested pots and the hero's folds have exact payoffs; the heads-up
    # proxy uses all-in equity, three-way terminals an equal-equity placeholder.
    for k in res:
        out.setdefault('ev_proxy_weighted', {})[k] = float((ev[k] * weight).sum() / weight.sum())
    dif = ev['model'] - ev['exact']
    difp = ev['plain'] - ev['exact']
    out['ev_proxy_model_minus_exact'] = {
        'weighted_mean': float((dif * weight).sum() / weight.sum()),
        'min': float(dif.min()), 'max': float(dif.max()),
        'argmax_abs': label(int(np.argmax(np.abs(dif)))),
    }
    out['ev_proxy_plain_minus_exact'] = {
        'weighted_mean': float((difp * weight).sum() / weight.sum()),
        'min': float(difp.min()), 'max': float(difp.max()),
        'argmax_abs': label(int(np.argmax(np.abs(difp)))),
    }
    # Weight-only channel: the same (exact-composition) terminal values, model weights.
    ev_w = {k: (res[k] * val['exact']).sum(0) / total[k] for k in res}
    out['ev_weights_only_model_minus_exact'] = {
        'weighted_mean': float(((ev_w['model'] - ev_w['exact']) * weight).sum() / weight.sum()),
        'min': float((ev_w['model'] - ev_w['exact']).min()),
        'max': float((ev_w['model'] - ev_w['exact']).max()),
    }
    out['ev_weights_only_plain_minus_exact'] = {
        'weighted_mean': float(((ev_w['plain'] - ev_w['exact']) * weight).sum() / weight.sum()),
        'min': float((ev_w['plain'] - ev_w['exact']).min()),
        'max': float((ev_w['plain'] - ev_w['exact']).max()),
    }
    # Fold-through channel alone in chips: the change of the fold-through share times the
    # gap between the steal and the rest, all with exact weights and values.
    assert len(idx[ft]) == 1
    gain = val['exact'][idx[ft][0]]
    rest = [i for i in range(len(terms)) if kind[i] != ft]
    rest_ev = (res['exact'][rest] * val['exact'][rest]).sum(0) / res['exact'][rest].sum(0)
    out['fold_through_channel_chips'] = {
        k: float(((share[k][ft] - share['exact'][ft]) * (gain - rest_ev) * weight).sum() / weight.sum())
        for k in ('model', 'plain')}
    out['three_way_share_diff_weighted'] = {
        k: float(((share[k].get('three-way', 0) - share['exact'].get('three-way', 0)) * weight).sum() / weight.sum())
        for k in ('model', 'plain')} if 'three-way' in kinds else None
    cls = {}
    for name_ in ('AA', 'AKs', 'AKo', 'A5s', 'KQo', 'T9s', '76s', '22', 'K2o', 'Q5o', 'J4o', '72o', '32o'):
        c = LABEL[name_]
        cls[name_] = {
            'open_probability': float(open_prob[c]),
            'fold_through': {k: float(share[k][ft][c]) for k in res},
            'reach_sum': {k: float(total[k][c]) for k in res},
            'ev_proxy': {k: float(ev[k][c]) for k in res},
        }
    out['classes'] = cls
    per = []
    for c in range(NC):
        per.append([label(c), float(open_prob[c]), float(share['exact'][ft][c]), float(d_model[c]),
                    float(d_plain[c]), float(dif[c]), float(difp[c])])
    out['per_class_columns'] = ['class', 'open_probability', 'fold_through_exact',
                                'fold_through_model_minus_exact', 'fold_through_plain_minus_exact',
                                'ev_proxy_model_minus_exact', 'ev_proxy_plain_minus_exact']
    out['per_class'] = per
    return out


def cmd_three(args):
    t0 = time.time()
    nodes, probs, pi = load_tree(args.profile, 3, [0, 1, 1], 1, 0.05, 4)
    walks = Walks(nodes, pi, 3)
    eq = load_t2(args.t2)
    report = {'profile': str(args.profile), 'nodes': len(nodes),
              'terminals': sum(1 for n in nodes if n.terminal)}
    # Per seat, the model's reach summed over every terminal (exactly one without the
    # fold-card factors; eval.rs:880-884 allows 0.1).
    roots = {}
    for hero in range(3):
        s = np.zeros(NC)
        for z, n in enumerate(nodes):
            if n.terminal:
                s += pi[z][hero] * walks.mass(z, hero) * walks.factors(z, hero) / 1225.0 ** 2
        roots[f'seat{hero}'] = [float(s.min()), float(s.max())]
    report['model_root_reach_sum_min_max'] = roots
    opens = []
    for hero, path in ((0, ('raise-to:3',)), (1, ('fold', 'raise-to:3'))):
        z = next(i for i, n in enumerate(nodes) if n.path == path)
        parent = nodes[z].parent
        a = nodes[parent].children.index(z)
        terms, kind, res, val = open_audit(nodes, pi, probs, walks, hero, z, eq, 3)
        name = {0: 'BTN open', 1: 'SB open after BTN fold'}[hero]
        opens.append(summarize_open(nodes, terms, kind, res, val, probs[parent][:, a], name))
    report['opens'] = opens
    report['seconds'] = time.time() - t0
    Path(args.out).write_text(json.dumps(report, indent=1))
    print(json.dumps({k: v for k, v in report.items() if k != 'opens'}, indent=1))
    for o in opens:
        print(json.dumps({k: v for k, v in o.items() if k not in ('per_class', 'per_class_columns')}, indent=1))


# ---------------------------------------------------------------- unit checks

DISJOINT = ((INC @ INC.T) == 0).astype(float)


def brute_pairs(wa, wb, c):
    """Σ wa(s) wb(b) over every pair of combos disjoint from each other and the hero."""
    keep = ~HERO_OVER[c]
    a = wa[CLS] * keep
    b = wb[CLS] * keep
    return float(a @ (DISJOINT @ b))


def parse_range(text):
    """The few range forms the checks use: 22+, A2s+, A8o+, T9s, QJo."""
    w = np.zeros(NC)
    r = {ch: 12 - i for i, ch in enumerate(RANKS)}  # A=12 .. 2=0
    for part in text.split(','):
        plus = part.endswith('+')
        part = part.rstrip('+')
        hi, lo = r[part[0]], r[part[1]]
        if hi == lo:
            for x in range(lo, 13 if plus else lo + 1):
                w[class_index(x, x, False)] = 1.0
            continue
        suited = part[2] == 's'
        for x in range(lo, hi if plus else lo + 1):
            w[class_index(hi, x, suited)] = 1.0
    return w


def cmd_checks(args):
    rng = np.random.default_rng(61)
    out = {}
    # 1. joint.rs `disjoint` (literal) and my inclusion-exclusion against brute force.
    worst = 0.0
    heroes = [LABEL[x] for x in ('AA', 'AKs', 'AKo', '72o', '55', 'T9s')]
    for trial in range(3):
        wa = rng.random(NC) * (rng.random(NC) < 0.7)
        wb = rng.random(NC) * (rng.random(NC) < 0.7)
        sa, sb = sums(wa), sums(wb)
        for c in heroes:
            brute = brute_pairs(wa, wb, c)
            code = disjoint_code(sa, sb, c)
            mine = float(exact_pair(wa[CLS][None], wb[CLS][None], c)[0][0])
            worst = max(worst, abs(code - brute) / brute, abs(mine - brute) / brute)
    out['disjoint_formula_max_relative_error'] = worst
    # 2. One fold is exact for the hero's cards; a second fold uses the expected deck.
    deck, counts, totals = hero_decks()
    f1 = rng.random(NC)
    f2 = rng.random(NC)
    st1, deck1 = walk_step(deck, f1, counts, totals)
    st2, _ = walk_step(deck1, f2, counts, totals)
    one, two = 0.0, 0.0
    for c in range(NC):
        keep = ~HERO_OVER[c]
        exact1 = (f1[CLS] * keep).sum() / 1225.0
        one = max(one, abs(st1[c, 0] - exact1))
        exact2 = brute_pairs(f1, f2, c) / (1225.0 * 1128.0)
        two = max(two, abs(st1[c, 0] * st2[c, 0] - exact2) / exact2)
    out['one_fold_max_abs_error'] = one
    out['two_random_folds_max_relative_error'] = two
    # 2b. The importance sampler of `six` against exact pairs (z-scores).
    zs = []
    for c in (LABEL['AA'], LABEL['T9s'], LABEL['72o']):
        w = sis(c, [f1, f2], None, None, 20000, rng)[0]
        exact2 = brute_pairs(f1, f2, c) / (1225.0 * 1128.0)
        m, se = mean_se(w)
        zs.append([label(c), (m - exact2) / se])
    out['sis_two_folds_z'] = zs
    # 2c. Strongly card-dependent folds (fold everything but the top 25% by rank sum): the
    # second fold's first-order error and the sampler, both against exact pairs.
    score = -np.array([(c // 13) + (c % 13) for c in range(NC)], float)
    fold = 1.0 - top_fraction(score, 0.25)
    st1, deck1 = walk_step(deck, fold, counts, totals)
    st2, _ = walk_step(deck1, fold, counts, totals)
    strong = []
    for name in ('AA', 'AKs', 'KQo', 'T9s', '72o', '22'):
        c = LABEL[name]
        exact2 = brute_pairs(fold, fold, c) / (1225.0 * 1128.0)
        plain = ((fold[CLS] * ~HERO_OVER[c]).sum() / 1225.0) ** 2
        w = sis(c, [fold, fold], None, None, 20000, rng)[0]
        m, se = mean_se(w)
        strong.append({'class': name, 'exact': exact2, 'model_minus_exact': float(st1[c, 0] * st2[c, 0] - exact2),
                       'plain_minus_exact': float(plain - exact2), 'sis_z': (m - exact2) / se})
    out['two_folds_top25_by_rank_sum'] = strong
    # 3. deal_normalizers (eval.rs:362-391): class prior of the hero with partial ranges.
    test = parse_range('22,33,44,55,66,77,88,99,TT,JJ,QQ,KK,AA,A2s+,K9s+,Q9s+,J9s+,T9s,A8o+,KTo+,QJo')
    z = K @ test
    model_prior = N * test * z * z
    exact_prior = np.array([N[c] * test[c] * brute_pairs(test, test, c) if test[c] else 0.0
                            for c in range(NC)])
    model_prior /= model_prior.sum()
    exact_prior /= exact_prior.sum()
    sup = test > 0
    ratio = model_prior[sup] / exact_prior[sup]
    names = [label(c) for c in range(NC) if sup[c]]
    out['partial_range_class_prior_model_over_exact'] = {
        'range': '22+,A2s+,K9s+,Q9s+,J9s+,T9s,A8o+,KTo+,QJo (three seats)',
        'min': [names[int(np.argmin(ratio))], float(ratio.min())],
        'max': [names[int(np.argmax(ratio))], float(ratio.max())],
    }
    full = np.ones(NC)
    zf = K @ full
    pf = N * zf * zf
    out['whole_range_normalizer'] = {'T_p': float(pf.sum()), 'expected': 1326.0 * 1225.0 ** 2}
    Path(args.out).write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


# ---------------------------------------------------------------- synthetic 6-max RFI

def top_fraction(score, fraction):
    """Pure class membership of the strongest `fraction` of the 1,326 combos."""
    order = np.argsort(-score, kind='stable')
    w = np.zeros(NC)
    n = 0.0
    for c in order:
        if n >= fraction * NV:
            break
        w[c] = 1.0
        n += N[c]
    return w


def sis(c, folds, last, eq_row, samples, rng, split=0, chunk=1000):
    """Exact deals by sequential importance sampling. Seats in `folds` fold with per-class
    probability; their hands are drawn from what is left in proportion to it, so each
    weight is the product of the exact conditional fold chances. `last` (per-class
    continue probability, or None) is a further seat whose hand is not drawn: its continue
    chance and the hero's mean equity against its continuing hands are exact given the
    hands drawn before. Returns per-sample (weight of the folds, last-seat continue chance,
    last-seat equity sum, weight of the first `split` folds)."""
    ws, conts, eqs, firsts = [], [], [], []
    hero = np.zeros(52, bool)
    hero[[HI[REP[c]], LO[REP[c]]]] = True
    for start in range(0, samples, chunk):
        m = min(chunk, samples - start)
        used = np.tile(hero, (m, 1))
        w = np.ones(m)
        first = np.ones(m)
        for j, f in enumerate(folds):
            if j == split:
                first = w.copy()
            avail = ~(used[:, HI] | used[:, LO])
            wj = avail * f[CLS]
            s = wj.sum(1)
            w *= s / avail.sum(1)
            # Draw a hand in proportion to its fold chance (float32 keeps the peak small).
            cum = np.cumsum(wj.astype(np.float32), 1)
            del wj
            # Keep u below the float32 total so the draw never lands past the last hand.
            u = np.minimum(rng.random(m), 1.0 - 1e-6).astype(np.float32) * cum[:, -1]
            pick = np.minimum((cum <= u[:, None]).sum(1), NV - 1)
            del cum
            used[np.arange(m), HI[pick]] = True
            used[np.arange(m), LO[pick]] = True
        if split >= len(folds):
            first = w.copy()
        if last is not None:
            avail = ~(used[:, HI] | used[:, LO])
            g = avail * last[CLS]
            conts.append(g.sum(1) / avail.sum(1))
            eqs.append((g * eq_row[CLS]).sum(1) / avail.sum(1))
        else:
            conts.append(np.zeros(m))
            eqs.append(np.zeros(m))
        ws.append(w)
        firsts.append(first)
    return np.concatenate(ws), np.concatenate(conts), np.concatenate(eqs), np.concatenate(firsts)


def mean_se(x):
    return float(x.mean()), float(x.std(ddof=1) / math.sqrt(len(x)))


def ratio_se(a, b):
    """Mean of a over mean of b, with a delta-method standard error."""
    ma, mb = a.mean(), b.mean()
    r = ma / mb
    d = (a - r * b) / mb
    return float(r), float(d.std(ddof=1) / math.sqrt(len(a)))


def cmd_six(args):
    t0 = time.time()
    eq = load_t2(args.t2)
    score = (K * eq).sum(1) / K.sum(1)
    seats = ['UTG', 'HJ', 'CO', 'BTN', 'SB', 'BB']
    rfi = {'UTG': 0.15, 'HJ': 0.19, 'CO': 0.27, 'BTN': 0.45, 'SB': 0.40}
    defend = {'HJ': 0.07, 'CO': 0.08, 'BTN': 0.10, 'SB': 0.09, 'BB': 0.30}
    opens = {s: top_fraction(score, f) for s, f in rfi.items()}
    cont = {s: top_fraction(score, f) for s, f in defend.items()}
    rng = np.random.default_rng(args.seed)
    deck0, counts, totals = hero_decks()
    report = {'ranking': 'equity versus a random hand (T2), pure class thresholds',
              'rfi_fraction': rfi, 'continue_fraction_vs_open': defend,
              'samples': args.samples, 'seed': args.seed, 'positions': []}
    for p, hero in enumerate(seats[:-1]):
        prior = seats[:p]
        after = seats[p + 1:]
        lines = [1.0 - opens[s] for s in prior] + [1.0 - cont[s] for s in after]
        # Model: the walk's chances along the path (prior folds, then later folds).
        deck = deck0.copy()
        chances = []
        for line in lines:
            st, deck = walk_step(deck, line, counts, totals)
            chances.append(st[:, 0])
        chances = np.array(chances)  # (folds, 170)
        # Heads-up against the BB: every seat but the BB folds, the BB continues. The BB's
        # classes take the fit to the folds (fold_cards.rs:570-582, 617-626).
        walk_b = chances[:-1].prod(0)
        fit = walk_b[:NC] / walk_b[NC]
        heroes = [c for c in np.argsort(-score) if opens[hero][c]]
        pick = heroes[::max(1, len(heroes) // args.classes)][:args.classes]
        rows = []
        for c in pick:
            keep = ~HERO_OVER[c]
            plain = [(line[CLS] * keep).sum() / 1225.0 for line in lines]
            np_prior = len(prior)
            # The same draws give every fold and the prior folds alone (`split`).
            w, _, _, wp = sis(c, lines, None, None, args.samples, rng, split=np_prior)
            exact_all = mean_se(w)
            exact_prior = mean_se(wp)
            exact_cond = ratio_se(w, wp)
            model_all = float(np.prod(chances[:, c]))
            model_prior = float(np.prod(chances[:np_prior, c])) if np_prior else 1.0
            plain_all = float(np.prod(plain))
            plain_prior = float(np.prod(plain[:np_prior])) if np_prior else 1.0
            # Heads-up with the BB: folds of every other seat, BB's continue and equity.
            wh, ch, eh, _ = sis(c, lines[:-1], cont['BB'], eq[c], args.samples, rng)
            p_hu, p_hu_se = mean_se(wh * ch)
            e_hu, e_hu_se = ratio_se(wh * eh, wh * ch)
            g = cont['BB']
            m_comp = K[c] * g * fit
            plain_comp = K[c] * g
            model_hu = float(walk_b[c]) * m_comp.sum() / 1225.0
            plain_hu = float(np.prod(plain[:-1])) * plain_comp.sum() / 1225.0
            rows.append({
                'class': label(int(c)),
                'fold_through': {'exact': exact_all, 'model': model_all, 'plain': plain_all},
                'prior_folds': {'exact': exact_prior, 'model': model_prior, 'plain': plain_prior},
                'conditional_fold_through': {
                    'exact': list(exact_cond),
                    'model': model_all / model_prior,
                    'plain': plain_all / plain_prior},
                'bb_continues': {'exact': [p_hu, p_hu_se], 'model': model_hu, 'plain': plain_hu},
                'equity_vs_bb_continue': {
                    'exact': [e_hu, e_hu_se],
                    'model': float((m_comp * eq[c]).sum() / m_comp.sum()),
                    'plain': float((plain_comp * eq[c]).sum() / plain_comp.sum())},
            })
        summary = {}
        for key in ('fold_through', 'conditional_fold_through', 'bb_continues', 'equity_vs_bb_continue'):
            ex = np.array([r[key]['exact'][0] for r in rows])
            se = np.array([r[key]['exact'][1] for r in rows])
            summary[key] = {
                k: {'mean_minus_exact': float((np.array([r[key][k] for r in rows]) - ex).mean()),
                    'max_abs_minus_exact': float(np.abs(np.array([r[key][k] for r in rows]) - ex).max()),
                    'max_abs_z': float(np.abs((np.array([r[key][k] for r in rows]) - ex) / se).max())}
                for k in ('model', 'plain')}
            summary[key]['exact_se_max'] = float(se.max())
        report['positions'].append({'hero': hero, 'prior_folds': prior, 'later_folds': after,
                                    'summary': summary, 'classes': rows})
        print(hero, f'{time.time() - t0:.0f}s', flush=True)
    report['seconds'] = time.time() - t0
    Path(args.out).write_text(json.dumps(report, indent=1))


def main():
    ap = ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('three')
    p.add_argument('profile')
    p.add_argument('t2')
    p.add_argument('--out', required=True)
    p.set_defaults(fn=cmd_three)
    p = sub.add_parser('checks')
    p.add_argument('--out', required=True)
    p.set_defaults(fn=cmd_checks)
    p = sub.add_parser('six')
    p.add_argument('t2')
    p.add_argument('--samples', type=int, default=20000)
    p.add_argument('--classes', type=int, default=8)
    p.add_argument('--seed', type=int, default=20261221)
    p.add_argument('--out', required=True)
    p.set_defaults(fn=cmd_six)
    args = ap.parse_args()
    args.fn(args)


if __name__ == '__main__':
    main()
