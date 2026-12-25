"""Cash settlement checks on the saved 8-seat Large solution (read-only).

1. The stored class profile (`2-1000.json`) equals the `.mwsol` average within u16 rounding.
2. Every Preflop path is replayed with the spec engine of `audit_cash.py`: actor, call amount,
   raise target, all-in flag and the end of the round must agree with the saved tree.
3. Each Preflop terminal gets the rake the spec fixes at the flop (no flop no drop, ceil 5%,
   cap 4). Only 2-way (joint) and 3-way (solve) flops can add rake by betting later.
   The terminal reach of the saved profile bounds E[rake] from below (fixed flop rake) and
   above (rake an all-in could reach); the solver's root values must sum to -E[rake].
   Reach is computed exactly without card removal and by Monte Carlo with card removal.
4. Every class row's stored fold value equals minus that seat's posted and wagered chips.

    python -B audit_cash_large.py SOLVERS RUN_DIR PROFILE OUT.json [--deals N] [--fold-nodes N]
"""
from argparse import ArgumentParser
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import random
import subprocess

import numpy as np

from audit_cash import CAP, RATE_PCT, SEATS, Hand, checksum, rake_of

RANKS = 'AKQJT98765432'


def class_names():
    """Row-major 13x13 grid as stored: pairs on the diagonal, suited above."""
    out = []
    for i, a in enumerate(RANKS):
        for j, b in enumerate(RANKS):
            out.append(a + b if i == j else (a + b + 's' if j > i else b + a + 'o'))
    return out


CLASSES = class_names()
COMBOS = np.array([6 if len(c) == 2 else (4 if c[2] == 's' else 12) for c in CLASSES], float)


def class_of(c1, c2):
    r1, r2 = c1 // 4, c2 // 4
    if r1 == r2:
        return r1 * 13 + r1
    hi, lo = min(r1, r2), max(r1, r2)
    return hi * 13 + lo if c1 % 4 == c2 % 4 else lo * 13 + hi


def apply_label(h, label):
    """Apply a stored action label, checking it against the spec engine."""
    s = h.actor
    kind, _, rest = label.partition(':')
    allin = label.endswith(':all-in')
    if kind == 'fold':
        h.act('f')
    elif kind == 'check':
        h.act('x')
    elif kind == 'call':
        amount = int(rest.split(':')[0])
        assert amount == h.to_call(s), (label, h.to_call(s))
        assert allin == (amount == h.left[s]), label
        h.act('c')
    elif kind == 'raise-to':
        target = int(rest.split(':')[0])
        assert allin == (target == h.wager[s] + h.left[s]), label
        h.act(f'r{target}')
    else:
        raise ValueError(label)


def replay(nodes):
    """Walk the saved tree; return terminals as (parent path, action index, record)."""
    by_path = {tuple(n['path']): n for n in nodes}
    terminals, seen = [], 0
    stack = [((), Hand())]
    while stack:
        path, h = stack.pop()
        node = by_path[path]
        assert node['actor'] == h.actor, (path, node['actor'], h.actor)
        seen += 1
        for a, label in enumerate(node['actions']):
            child = Hand.__new__(Hand)
            child.__dict__ = {k: (list(v) if isinstance(v, list) else v) for k, v in h.__dict__.items()}
            apply_label(child, label)
            cpath = path + (label,)
            if child.done:
                assert cpath not in by_path, cpath
                terminals.append((path, a, describe(child)))
            else:
                assert cpath in by_path, cpath
                stack.append((cpath, child))
    assert seen == len(nodes)
    return by_path, terminals


def describe(h):
    live = h.live()
    refund, pots, gross, rake = h.pots()
    k = len(live)
    can_bet = sum(1 for s in live if h.left[s] > 0) >= 2
    if k == 1:
        kind = 'uncontested'
    elif not can_bet:
        kind = f'{min(k, 4)}way_allin'
    elif k == 2:
        kind = '2way_joint'
    elif k == 3:
        kind = '3way_solve'
    else:
        kind = '4plus_checkdown'
    # The most rake postflop betting could reach: every live seat matches the
    # second-largest remaining stack among them.
    ceiling = rake
    if can_bet and kind in ('2way_joint', '3way_solve'):
        lefts = sorted(h.left[s] for s in live)
        extra = sum(min(x, lefts[-2]) for x in lefts)
        ceiling = rake_of(gross + extra, True)
    raises = sum(1 for _, _, m, _ in h.history if m[0] in 'ra')
    xx = [m for _, _, m, _ in h.history][-2:] == ['x', 'x']
    return dict(kind=kind, players=k, gross=gross, rake=rake, ceiling=ceiling,
                exact_5pct=min(CAP, gross * RATE_PCT / 100) if h.flop_dealt else 0.0,
                raises=raises, xx=xx, committed=[h.wager[s] + h.common[s] for s in range(8)])


def reach_without_removal(by_path, terminals):
    """Exact terminal probabilities if hands were independent (no card removal)."""
    weight = COMBOS / COMBOS.sum()
    found = {}
    stack = [((), np.ones((8, 169)))]
    while stack:
        path, reach = stack.pop()
        node = by_path[path]
        probs = np.array(node['probabilities'])
        for a, label in enumerate(node['actions']):
            r = reach.copy()
            r[node['actor']] *= probs[:, a]
            cpath = path + (label,)
            if cpath in by_path:
                stack.append((cpath, r))
            else:
                found[(path, a)] = float(np.prod(r @ weight))
    return [found[(path, a)] for path, a, _ in terminals]


def reach_with_removal(by_path, terminals, deals, seed):
    """Monte Carlo of physical deals: each deal walks one sampled path."""
    index = {(path, a): i for i, (path, a, _) in enumerate(terminals)}
    rows = {path: (n['actor'], n['actions'], np.cumsum(np.array(n['probabilities']), axis=1))
            for path, n in by_path.items()}
    rng = random.Random(seed)
    counts = Counter()
    deck = list(range(52))
    for _ in range(deals):
        cards = rng.sample(deck, 16)
        cls = [class_of(cards[2 * s], cards[2 * s + 1]) for s in range(8)]
        path = ()
        while True:
            actor, actions, cum = rows[path]
            u = rng.random() * cum[cls[actor], -1]
            a = min(int(np.searchsorted(cum[cls[actor]], u, side='right')), len(actions) - 1)
            cpath = path + (actions[a],)
            if cpath in rows:
                path = cpath
                continue
            counts[index[(path, a)]] += 1
            break
    return counts


def fold_values(solvers, mwsol, by_path, paths, chunk=60):
    """Stored action values of fold at the given nodes versus -committed."""
    def selector(path):
        out, cur = [], ()
        for label in path:
            out.append(str(by_path[cur]['actions'].index(label)))
            cur += (label,)
        return '/'.join(out) or 'root'

    worst, rows, nodes = 0.0, 0, 0
    for i in range(0, len(paths), chunk):
        part = paths[i:i + chunk]
        args = [str(solvers), 'export', str(mwsol), 'ev']
        for p in part:
            args += ['--node', selector(p)]
        doc = json.loads(subprocess.run(args, capture_output=True, text=True, check=True).stdout)
        by_history = defaultdict(list)
        for r in doc:
            if r['action_ev']:
                by_history[r['history']].append(r)
        assert len(by_history) == len(part), (len(by_history), len(part))
        for p, (history, group) in zip(part, by_history.items()):
            h = Hand()
            for label in p:
                apply_label(h, label)
            node = by_path[p]
            assert SEATS[node['actor']] == group[0]['seat'] and len(group) == 169
            a = node['actions'].index('fold')
            loss = -(h.wager[h.actor] + h.common[h.actor])
            for r in group:
                worst = max(worst, abs(r['action_ev'][a] - loss))
                rows += 1
            nodes += 1
    return dict(nodes=nodes, rows=rows, max_abs_error=worst)


def main():
    p = ArgumentParser(description=__doc__)
    p.add_argument('solvers', type=Path)
    p.add_argument('run_dir', type=Path)
    p.add_argument('profile', type=Path)
    p.add_argument('out', type=Path)
    p.add_argument('--deals', type=int, default=200000)
    p.add_argument('--fold-nodes', type=int, default=600)
    p.add_argument('--seed', type=int, default=201)
    a = p.parse_args()
    mwsol = a.run_dir / 'solution.mwsol'
    listed = dict(reversed(line.split()) for line in (a.run_dir / 'hashes.sha256').read_text().splitlines())
    hashes = {name: checksum(a.run_dir / name) for name in ('run.toml', 'run.json', 'solution.mwsol')}
    assert all(listed[k] == v for k, v in hashes.items()), 'run directory differs from hashes.sha256'
    profile = json.loads(a.profile.read_text(encoding='utf8'))
    nodes = profile['nodes']

    # 1. profile = mwsol strategy (u16) at sampled nodes.
    rng = random.Random(a.seed)
    by_path, terminals = replay(nodes)
    sample = [()] + [tuple(n['path']) for n in rng.sample(nodes, 59)]
    args = [str(a.solvers), 'export', str(mwsol), 'strategy']
    for path in sample:
        cur, sel = (), []
        for label in path:
            sel.append(str(by_path[cur]['actions'].index(label)))
            cur += (label,)
        args += ['--node', '/'.join(sel) or 'root']
    rows = json.loads(subprocess.run(args, capture_output=True, text=True, check=True).stdout)
    strategy_error = 0.0
    for k, path in enumerate(sample):
        group = rows[k * 169:(k + 1) * 169]
        assert [r['class'] for r in group] == CLASSES
        diff = np.abs(np.array([r['probabilities'] for r in group]) - np.array(by_path[path]['probabilities']))
        strategy_error = max(strategy_error, float(diff.max()))

    # 2-3. Terminal rake and reach.
    records = [t for _, _, t in terminals]
    exact = reach_without_removal(by_path, terminals)
    counts = reach_with_removal(by_path, terminals, a.deals, a.seed)
    mc = [counts[i] / a.deals for i in range(len(terminals))]

    def expect(prob, key, select=lambda t: True):
        return math.fsum(p * t[key] for p, t in zip(prob, records) if select(t))

    def mc_se(key, select=lambda t: True):
        mean = expect(mc, key, select)
        second = math.fsum(q * t[key] ** 2 for q, t in zip(mc, records) if select(t))
        return math.sqrt(max(second - mean ** 2, 0) / a.deals)

    run = json.loads((a.run_dir / 'run.json').read_text(encoding='utf8'))
    seats = run['evaluation']['seats']
    solver_rake = {k: -math.fsum(s[k] for s in seats) for k in ('value', 'value_a', 'value_b')}
    kinds = sorted({t['kind'] for t in records})
    by_kind = {}
    for kind in kinds:
        sel = lambda t, kind=kind: t['kind'] == kind
        by_kind[kind] = dict(
            terminals=sum(1 for t in records if sel(t)),
            probability=dict(no_removal=math.fsum(q for q, t in zip(exact, records) if sel(t)),
                             with_removal=math.fsum(q for q, t in zip(mc, records) if sel(t))),
            floor=dict(no_removal=expect(exact, 'rake', sel), with_removal=expect(mc, 'rake', sel)),
            ceiling=dict(no_removal=expect(exact, 'ceiling', sel), with_removal=expect(mc, 'ceiling', sel)),
        )
    xx = lambda t: t['xx']
    rake_hist = Counter()
    for q, t in zip(mc, records):
        if t['kind'] != 'uncontested':
            rake_hist[t['rake']] += q
    boundary = {}
    for g in (20, 21, 40, 41, 60, 61, 80, 81):
        boundary[g] = dict(terminals=sum(1 for t in records if t['gross'] == g and t['kind'] != 'uncontested'),
                           with_removal=math.fsum(q for q, t in zip(mc, records)
                                                  if t['gross'] == g and t['kind'] != 'uncontested'))
    floor_mc, floor_se = expect(mc, 'rake'), mc_se('rake')
    ceil_mc, ceil_se = expect(mc, 'ceiling'), mc_se('ceiling')
    summary = dict(
        total_probability=dict(no_removal=math.fsum(exact), with_removal=math.fsum(mc)),
        solver_minus_sum_of_values=solver_rake,
        floor=dict(no_removal=expect(exact, 'rake'), with_removal=floor_mc, se=floor_se),
        ceiling=dict(no_removal=expect(exact, 'ceiling'), with_removal=ceil_mc, se=ceil_se),
        exact_5pct_no_rounding=dict(no_removal=expect(exact, 'exact_5pct'), with_removal=expect(mc, 'exact_5pct')),
        within_bounds=all(floor_mc - 4 * floor_se <= v <= ceil_mc + 4 * ceil_se for v in solver_rake.values()),
        postflop_added_rake=solver_rake['value'] - floor_mc,
        xx=dict(probability=math.fsum(q for q, t in zip(mc, records) if xx(t)),
                floor=expect(mc, 'rake', xx)),
    )

    # 4. Fold values. Every node on the open/3bet/4bet spine plus a random sample.
    fold_paths = [tuple(n['path']) for n in nodes if 'fold' in n['actions']]
    fold_paths.sort(key=len)
    pick = fold_paths[:a.fold_nodes // 2] + rng.sample(fold_paths[a.fold_nodes // 2:], a.fold_nodes // 2)
    folds = fold_values(a.solvers, mwsol, by_path, pick)

    doc = dict(
        inputs=dict(hashes=hashes, profile=checksum(a.profile), solvers=checksum(a.solvers)),
        profile_vs_mwsol=dict(nodes=len(sample), max_abs_probability_error=strategy_error),
        tree=dict(decision_nodes=len(nodes), terminals=len(terminals),
                  kinds={k: v['terminals'] for k, v in by_kind.items()}),
        deals=a.deals, seed=a.seed, summary=summary, by_kind=by_kind,
        flop_rake_distribution_with_removal={str(k): v for k, v in sorted(rake_hist.items())},
        boundary_pots=boundary, fold_values=folds,
    )
    with a.out.open('x', encoding='utf8') as f:
        json.dump(doc, f, indent=2, ensure_ascii=False)
        f.write('\n')
    print(json.dumps(dict(summary=summary, fold_values=folds, tree=doc['tree'],
                          profile_vs_mwsol=doc['profile_vs_mwsol']), indent=1))


if __name__ == '__main__':
    main()
