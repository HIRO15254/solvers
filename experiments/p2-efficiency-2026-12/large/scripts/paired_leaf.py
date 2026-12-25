"""Cash values conditional on one heads-up pot; same random boards across policies."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np


POLICIES = ('yy', 'my', 'ym', 'mm', 'check')  # first letter SB, second BB


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def standard_error(residual):
    return (residual.std(axis=0, ddof=1) / np.sqrt(len(residual))).tolist()


def estimate(payoff, w):
    # Ratio of sums, not the unweighted mean of board-wise conditional EVs.
    ev = payoff.mean(axis=0)
    halves = np.array([p.sum(axis=0) / m.sum()
                       for p, m in zip(np.array_split(payoff, 2), np.array_split(w, 2))])
    return ev, payoff - w * ev, halves


def evaluate(doc):
    rows = np.asarray([doc[k] for k in POLICIES], dtype=np.float64)
    if (rows.ndim != 3 or rows.shape[1] < 2 or rows.shape[2] != 3
            or not np.isfinite(rows).all() or (rows[:, :, 0] <= 0).any()):
        raise ValueError('expected positive mass and two cash outcomes per board')
    if 'pool' in doc:
        fractions = {'empty': 0, 'weak': 0.125, 'full': 1}
        if (doc['pool'] not in fractions or doc['fraction'] != fractions[doc['pool']]
                or doc['early'] != doc['late'] or doc['early'] <= 0 or doc['batch'] <= 0):
            raise ValueError('invalid pool')
    elif 'order' in doc:
        if (doc['order'] not in ('same', 'shared', 'own', 'pack') or doc['other_batch'] <= 0
                or (doc['order'] == 'pack' and doc['window'] <= 0)
                or doc['early'] != doc['late'] or doc['early'] <= 0 or doc['batch'] <= 0):
            raise ValueError('invalid ordering comparison')
    elif not (0 < doc['early'] < doc['late'] and doc['batch'] > 0):
        raise ValueError('invalid training interval')
    weight = rows[-1, :, 0]
    if np.max(abs(rows[:, :, 0] / weight - 1)) > 1e-8:
        raise ValueError('different deal masses across policies')
    rake = -rows[:, :, 1:].sum(axis=2) / weight
    if np.max(abs(rake[-1] - 1)) > 1e-8 or rake.min() < 1 - 1e-7 or rake.max() > 4 + 1e-7:
        raise ValueError('invalid cash totals')
    # The mean and its paired influence function share the same denominator.
    # Include mass fluctuations in the SE; no independence assumption across seats.
    x = rows[:, :, 1:] / weight.mean()
    w = weight[:, None] / weight.mean()

    def report(payoff):
        ev, residual, halves = estimate(payoff, w)
        return {'ev': ev.tolist(), 'se': standard_error(residual), 'halves': halves.tolist()}

    yy, my, ym, mm, check = x
    early_opponent = np.column_stack((my[:, 0] - yy[:, 0], ym[:, 1] - yy[:, 1]))
    late_opponent = np.column_stack((mm[:, 0] - ym[:, 0], mm[:, 1] - my[:, 1]))
    stats = {k: report(v) for k, v in zip(POLICIES, x)}
    stats.update(vs_early=report(early_opponent), vs_late=report(late_opponent),
                 move=report(mm - yy), early_edge=report(yy - check), late_edge=report(mm - check))
    # Exact additive split, averaging the two possible orders of replacement.
    own = (early_opponent + late_opponent) / 2
    stats.update(own=report(own), response=report(mm - yy - own))
    return {**{k: v for k, v in doc.items() if k not in POLICIES},
            'boards': len(weight), 'stats': stats}, (mm - check, w)


def paired(a, b):
    # Compare the change from checkdown between two ranges. Board masses differ.
    ea, ra, ha = estimate(*a)
    eb, rb, hb = estimate(*b)
    return {'ev': (eb - ea).tolist(), 'se': standard_error(rb - ra), 'halves': (hb - ha).tolist()}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--case', nargs=3, action='append', type=Path, required=True,
                    metavar=('REPORT', 'BASIS', 'PROFILE'))
    ap.add_argument('--out', type=Path, required=True)
    args = ap.parse_args()
    cases, streams = [], []
    for raw, basis, profile in args.case:
        info, contributions = evaluate(json.loads(raw.read_bytes()))
        info.update(report=digest(raw), basis=digest(basis), profile=digest(profile))
        cases.append(info)
        streams.append(contributions)
    result = {'cases': cases}
    if len(cases) == 2:
        keys = ('seats', 'line', 'early', 'late', 'batch', 'train_seed', 'boards', 'eval_seed')
        if any(cases[0].get(k) != cases[1].get(k) for k in (*keys, 'order', 'other_batch', 'window', 'pool')):
            raise ValueError('different study designs')
        result['late_edge_difference'] = paired(*streams)
    with args.out.open('x', encoding='utf-8') as f:
        json.dump(result, f, indent=2, allow_nan=False)
        f.write('\n')


if __name__ == '__main__':
    main()
