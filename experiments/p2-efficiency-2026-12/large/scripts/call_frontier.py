"""Price additional flat calls by hand against two training and two held-out opponents."""
from argparse import ArgumentParser
import json
from pathlib import Path

import numpy as np
from scipy.optimize import linprog

from compare import COMBOS
from hand_exchange import checksum, load, stream


def frontier(old, donor, bank, output=None):
    acts, q = bank
    col, = [i for i, a in enumerate(acts) if a.startswith('call:')]
    if any(n['actions'] != acts for n in (old, donor)):
        raise ValueError('changed menu')
    a, b = (np.asarray(n['probabilities']) for n in (old, donor))
    if any(v.shape != q.shape[1:] or (v < 0).any() or not np.allclose(
            v.sum(axis=1), 1, rtol=0, atol=1e-10) for v in (a, b)):
        raise ValueError('invalid profile')
    # Each variable moves a fixed number of combos out of that same class's
    # surplus non-call action. We never exceed the donor's call probability.
    inc = b[:, col] - a[:, col]
    short = float(inc @ COMBOS)
    if short <= 0:
        return None
    rows, actions = np.nonzero((a > b) & (inc[:, None] > 0))
    unique, indices = np.unique(rows, return_inverse=True)
    weight = np.asarray(COMBOS, dtype=float)
    cap = (a - b)[rows, actions] * weight[rows]
    max_call = inc[unique] * weight[unique]
    groups = (np.arange(len(unique))[:, None] == indices).astype(float)
    gain = (q[:, rows, col] - q[:, rows, actions]) / weight[rows] * 1000
    # Per 1,000 deals, not per arrival. Shift neither bank by its mean value.
    scaled = gain[:2] / max(abs(gain[:2]).max(), 1e-20)
    aub = np.vstack([np.c_[groups, np.zeros(len(groups))], np.c_[-scaled, np.ones(2)]])
    bub = np.r_[max_call, np.zeros(2)]
    bounds = [*(zip(np.zeros(len(cap)), cap)), (None, None)]
    points = []
    for share in (0.25, 0.5, 1.):
        size = share * short
        obj = np.r_[np.zeros(len(rows)), -1.]
        eq = np.r_[np.ones(len(rows)), 0.][None, :]
        fit = linprog(obj, aub, bub, eq, [size], bounds, method='highs-ds',
                      options={'primal_feasibility_tolerance': 1e-10,
                               'dual_feasibility_tolerance': 1e-10})
        if not fit.success:
            raise ValueError(fit.message)
        x = fit.x[:-1].clip(0., cap)
        revised = a.copy()
        revised[rows, actions] -= x / weight[rows]
        np.add.at(revised[:, col], rows, x / weight[rows])
        direct = ((revised-a) * (q-q[:, :, [col]])).sum(axis=(1, 2)) * 1000
        # Weak duality: mix the two adversaries and price each class bound.
        dual = -fit.ineqlin.marginals
        price = -fit.eqlin.marginals[0]
        upper = (dual[:-2] @ max_call + price * size +
                 cap @ (dual[-2:] @ scaled - dual[:-2] @ groups - price).clip(min=0))
        lower = (scaled @ x).min()
        if (abs(x.sum()-size) > 1e-8 or (groups @ x-max_call).max() > 1e-8 or
                abs(upper-lower) > 1e-7 or min(dual) < -1e-9 or
                abs(dual[-2:].sum()-1) > 1e-8 or revised.min() < -1e-10 or
                abs(revised.sum(axis=1)-1).max() > 1e-9 or
                abs(direct-gain @ x).max() > 1e-9):
            raise ValueError('allocation, payment or dual bound mismatch')
        # Feasible control: remove proportional surpluses for each class,
        # then scale all call additions together to the same combo count.
        control = cap * (max_call / (groups @ cap))[indices] * (size / max_call.sum())
        if (abs(control.sum()-size) > 1e-8 or (control-cap).max() > 1e-8 or
                (gain[:2] @ control).min() > direct[:2].min()+1e-8):
            raise ValueError('control outside feasible set or beaten optimum')
        if output is not None:
            output[share] = revised
        points.append(dict(fraction=share, moved=float(x.sum()), gain=direct.tolist(),
                           proportional=(gain @ control).tolist(), dual_gap=float(upper-lower)))
    return dict(path=old['path'], actor=old['actor'], base=float(a[:, col] @ weight),
                goal=float(b[:, col] @ weight), frontier=points)


def run(args):
    prices, identity = load(args.banks, args.seats, args.amount)
    records, seen = [], set()
    for old, donor in zip(stream(args.base), stream(args.donor), strict=True):
        key = tuple(old['path'])
        if any(old[k] != donor[k] for k in ('actor', 'actions', 'path')):
            raise ValueError('different tree')
        if key not in prices:
            continue
        if key in seen or old['actor'] != (3+len(key)) % args.seats:
            raise ValueError('duplicate or unexpected seat')
        seen.add(key)
        if any(a.startswith('call:') for a in old['actions']):
            record = frontier(old, donor, prices[key])
            if record:
                records.append(record)
    if seen != prices.keys():
        raise ValueError('missing prices')
    report = dict(base=checksum(args.base), donor=checksum(args.donor), banks=identity,
                  seats=args.seats, amount=args.amount, examined=len(seen), rows=records)
    with args.out.open('x', encoding='utf8') as f:
        json.dump(report, f, allow_nan=False, indent=2)
        f.write('\n')
    print('CALL_CURVE', len(seen), len(records))


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    for name in ('base', 'donor', 'out'):
        p.add_argument(name, type=Path)
    p.add_argument('banks', type=Path, nargs=4)
    p.add_argument('--seats', type=int, required=True)
    p.add_argument('--amount', type=int, required=True)
    run(p.parse_args())
