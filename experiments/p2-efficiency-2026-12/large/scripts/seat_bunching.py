"""Measure 8-seat card removal lost by dropping 1–3 opening seats. No new solves."""
from argparse import ArgumentParser
from hashlib import file_digest
from itertools import combinations
from math import comb, sqrt
import json
import os
from pathlib import Path
import sys

import psutil

os.environ['OPENBLAS_NUM_THREADS'] = '1'
sys.dont_write_bytecode = True
import numpy as np

from compare import CLASSES, COMBOS, Document, RANKS, seat_names

FIRST = 'fold'
OPEN = 'raise-to:3'
PROFILES = ('shelter', 'steady')
SEATS = seat_names(8)
ACTORS = (*range(3, 8), 0, 1)
X, Y = np.triu_indices(52, 1)
CARDS = np.arange(52)
HAND = {h: j for j, h in enumerate(CLASSES)}
CLASS = np.array([HAND[RANKS[x // 4] + RANKS[y // 4] +
                       ('' if x // 4 == y // 4 else 's' if x % 4 == y % 4 else 'o')]
                  for x, y in zip(X, Y, strict=True)])
FRESH = np.array(COMBOS) / len(CLASS)
PREMIUM = np.array([h in {'QQ', 'KK', 'AA', 'AKs', 'AKo'} for h in CLASSES])


def extract(path):
    rows = {}
    with path.open(encoding='utf8') as f:
        for node in Document(f).nodes():
            actor = node['actor']
            side = node['path']
            if actor not in ACTORS[:-1] or side != [FIRST] * ACTORS.index(actor):
                continue
            actions = node['actions']
            policy = np.asarray(node['probabilities'])
            if (actor in rows or actions != [FIRST, OPEN] or policy.shape != (169, 2)
                    or not np.all((0 <= policy) & (policy <= 1))
                    or not np.allclose(policy.sum(1), 1, atol=1e-12, rtol=0)):
                raise ValueError(f'different 3bb RFI policy at {path} / {side}')
            rows[actor] = policy.T
    return np.array([rows[actor] for actor in ACTORS[:-1]])


def matrix(policy):
    m = np.zeros((52, 52))
    m[X, Y] = m[Y, X] = policy[CLASS]
    return m


def live_after(dead):
    live = np.ones((len(dead), 52))
    live[np.arange(len(dead))[:, None], dead] = 0
    return live


def live_joint(live, weights, last):
    """Sum each target combo's disjoint mass, integrating the last event exactly.

    With candidate target x,y live, last-seat mass is total - card[x] - card[y]
    + last[x,y]. Compute all overlaps via 52x52 cross-products, not trial x combo arrays.
    """
    weighted = live * weights[:, None]
    card_sums = live @ last
    card_sums *= live
    shared = card_sums.T @ weighted
    total = (0.5 * card_sums.sum(1))[:, None]
    joint = (live * total).T @ weighted - shared - shared.T + last * (live.T @ weighted)
    return joint[X, Y]


def class_mass(combo_mass, remaining):
    total_deals = comb(remaining, 2) * comb(remaining - 2, 2)
    return np.bincount(CLASS, weights=combo_mass, minlength=169) / total_deals


def exact(events):
    if not len(events):
        return FRESH[None, :]
    if len(events) == 1:
        return class_mass(live_joint(np.ones((1, 52)), np.ones(1), events[-1]), 52)[None, :]
    dead = np.column_stack((X, Y))
    return class_mass(live_joint(live_after(dead), events[0, X, Y], events[-1]), 50)[None, :] / len(dead)


def uniform_deals(rng, size):
    """Five uniform ordered hands, sampled without replacement in every row."""
    out = rng.integers(52, size=(size, 10))
    for i in range(1, out.shape[1]):
        repeat = (out[:, :i] == out[:, i, None]).any(1)
        while repeat.any():
            out[repeat, i] = rng.integers(52, size=repeat.sum())
            repeat = (out[:, :i] == out[:, i, None]).any(1)
    return out.reshape(size, 5, 2)


def sampled(events, dealt):
    """Integrate the final event and target; use uniform head-event control variates."""
    n = len(events) - 1
    live = live_after(dealt.reshape(len(dealt), 2 * n))
    weights = events[np.arange(n), dealt[:, :, 0], dealt[:, :, 1]].prod(1)
    uniform = events[:-1, X, Y].mean(1).prod()
    residual = live_joint(live, weights - uniform, events[-1]) / len(dealt)
    # The expected raw mass with uniform head events is the fresh-deck mass
    # times the probability all four distinct cards survive the head deals.
    return class_mass(residual, 52 - 2 * n) + uniform * exact(events[-1:])[0]


def check_math():
    np.testing.assert_array_equal(np.bincount(CLASS), COMBOS)
    active = {0, 1, 4, 5, 8, 9}
    fold = matrix(np.linspace(0, 1, len(CLASSES)))
    live = np.isin(CARDS, list(active))[None, :].astype(float)
    want = [sum(fold[a, b] for a, b in combinations(active - {x, y}, 2))
            if x in active and y in active else 0 for x, y in zip(X, Y, strict=True)]
    np.testing.assert_allclose(live_joint(live, np.ones(1), fold), want, rtol=0, atol=1e-13)
    first, last = np.zeros((2, 52, 52))
    first[0, 1] = first[1, 0] = 0.4
    last[1, 2] = last[2, 1] = 0.75  # Cannot both be dealt.
    last[2, 3] = last[3, 2] = 0.25
    target = (X >= 4)
    reference = np.bincount(CLASS[target], minlength=169) * (0.4 * 0.25)
    den = comb(52, 2) * comb(50, 2) * comb(48, 2)
    np.testing.assert_allclose(exact(np.stack((first, last)))[0], reference / den, rtol=0, atol=1e-18)
    flat = matrix(np.full(169, 0.75))
    np.testing.assert_allclose(exact(np.stack((flat, fold))), 0.75 * exact(fold[None, :]), atol=1e-13)
    deal = uniform_deals(np.random.default_rng(42), 256)[:, :2]
    if not np.all(np.diff(np.sort(deal.reshape(-1, 4), axis=1), axis=1) > 0):
        raise ValueError('overlapping samples')
    np.testing.assert_allclose(sampled(np.stack((flat, flat, fold)), deal),
                               0.75**2 * exact(fold[None, :])[0], atol=1e-13)


def estimate(mass, observable):
    """Probability and batch influence values for a ratio of paired means."""
    den = mass.sum(1)
    num = mass @ observable
    prob = num.mean(axis=0) / den.mean()
    shape = (len(den),) + (1,) * prob.ndim
    return prob, (num - den.reshape(shape) * prob) / den.mean()


def se(influence):
    batches = len(influence)
    return influence.std(axis=0, ddof=1) / sqrt(batches) if batches > 1 else np.zeros_like(influence[0])


def comparison(factual, shorter, observable):
    p, p_inf = estimate(factual, observable)
    q, q_inf = estimate(shorter, observable)
    return dict(eight=float(p), shorter=float(q), delta_pp=float(100 * (q - p)),
                eight_se_pp=float(100 * se(p_inf)), shorter_se_pp=float(100 * se(q_inf)),
                delta_se_pp=float(100 * se(q_inf - p_inf)))


def posterior(mass):
    p, influence = estimate(mass, np.eye(len(CLASSES)))
    reaches = mass.sum(axis=1)
    diff = p - FRESH
    return dict(fold_line_probability=float(reaches.mean()), fold_line_se=float(se(reaches)),
                tv_vs_fresh=float(0.5 * abs(diff).sum()),
                tv_delta_method_se=float(se(influence @ (0.5 * np.sign(diff)))),
                premium_delta_pp=float(100 * diff[PREMIUM].sum()),
                premium_se_pp=float(100 * se(influence[:, PREMIUM].sum(1))),
                class_probability=p.tolist(), class_se=se(influence).tolist())


def run_profile(path, seed, batches, size):
    policy = extract(path)
    fold = [matrix(row) for row in policy[:, 0]]
    opens = [matrix(row) for row in policy[:, 1]]
    cases = [(start, end) for end in range(1, 6) for start in range(min(3, end) + 1)]
    # An RFI case integrates only folds. An immediate-response case also
    # conditions on the opener's actual 3bb action (no response range applied).
    events = {(start, end, facing): np.array(fold[start:end] + ([opens[end]] if facing else []))
              for start, end in cases for facing in (False, True)}
    exact_mass = {key: exact(value) for key, value in events.items() if len(value) <= 2}
    mc = {key: value for key, value in events.items() if len(value) > 2}
    masses = {key: np.empty((batches, len(CLASSES))) for key in mc}
    rng = np.random.default_rng(seed)
    for b in range(batches):
        deals = uniform_deals(rng, size)
        for (start, end, facing), value in mc.items():
            head = deals[:, start:end + int(facing) - 1]
            masses[start, end, facing][b] = sampled(value, head)
    masses.update(exact_mass)
    out = {'first_folds': {str(n): posterior(masses[0, n, False]) for n in (1, 2, 3)}, 'matched': {}}
    for end in range(1, 6):
        target = SEATS[ACTORS[end]]
        responder = SEATS[ACTORS[end + 1]]
        for shorter in (7, 6, 5):
            start = 8 - shorter
            if end < start:
                continue
            # Match action order/back position, not the shorter table's label.
            # E.g. the 8-seat LJ is first to act at 6 seats, where it is named UTG.
            actor = ACTORS[end]
            shorter_actor = seat_names(shorter)[actor - start if actor >= 3 else actor]
            out['matched'].setdefault(str(shorter), {})[target] = dict(
                shorter_actor=shorter_actor,
                omitted_folds=[SEATS[a] for a in ACTORS[:start]],
                retained_folds=[SEATS[a] for a in ACTORS[start:end]],
                fixed_rfi=comparison(masses[0, end, False], masses[start, end, False], policy[end, 1]),
                immediate_responder=responder,
                premium_facing_open=comparison(masses[0, end, True], masses[start, end, True], PREMIUM))
    with path.open('rb') as f:
        out['source_sha256'] = file_digest(f, 'sha256').hexdigest()
    return out


def main():
    p = ArgumentParser(description=__doc__)
    p.add_argument('study', type=Path)
    p.add_argument('out', type=Path)
    p.add_argument('--batches', type=int, default=32)
    p.add_argument('--batch-size', type=int, default=4096)
    p.add_argument('--seed', type=int, default=211605)
    args = p.parse_args()
    if args.batches < 2 or args.batch_size < 1:
        p.error('need at least two nonempty batches')
    process = psutil.Process()
    if sys.platform == 'win32':
        process.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    else:
        process.nice(5)
    process.cpu_affinity([5])
    check_math()
    out = dict(seed=args.seed, batches=args.batches, batch_size=args.batch_size,
               classes=CLASSES, fresh_probability=FRESH.tolist(),
               method='All deals with up to two observed actions are exactly integrated. For longer lines, uniform disjoint draws of all but the last observed action, with exact integration of the last action and target hand. First-fold TV is a plug-in estimate with a local delta-method SE; per-class standard errors are marginal, not simultaneous. Match seats by action order from the blinds (6-seat UTG is 8-seat LJ). Matched deltas are paired (shorter minus eight), with a fixed 8-seat policy and no re-equilibration.',
               premium_definition='QQ+, AKs, AKo',
               profiles={name: run_profile(args.study / name / '2-1000.json', args.seed,
                                           args.batches, args.batch_size) for name in PROFILES})
    args.out.write_text(json.dumps(out, indent=1) + '\n', encoding='utf8')


if __name__ == '__main__':
    main()
