"""Reprice fixed-HU blind strategies using both halves of native terminal values.

Only the hero's change is exact. Mixing the opponent's terminal prices is a
surrogate: in particular, native regression slopes may change with reach.
"""
import argparse
import json
from pathlib import Path

import numpy as np

from blind_cross import compare
from blind_focus import branch, match
from screen import checksum


def blend(left, right, shares):
    # Choose a plan once per seat. Only that seat's past actions inform the
    # posterior probability of the chosen plan when a later decision is reached.
    match(left, right)
    if len(shares) != 2 or not all(0 <= x <= 1 for x in shares):
        raise ValueError('invalid plan weights')
    reach = {(): np.ones((2, 2, 169))}
    result = {}
    for path, row in left.items():
        prior = reach.pop(path)
        p = row['actor'] - 1
        probs = np.asarray([row['probabilities'], right[path]['probabilities']])
        joint = prior[:, p, :, None] * probs
        t = shares[p]
        mix = joint[0]*(1.-t) + joint[1]*t
        total = mix.sum(axis=1, keepdims=True)
        value = np.divide(mix, total, where=total > 0., out=probs[0].copy())
        result[path] = dict(row, probabilities=value.tolist())
        for i, action in enumerate(row['actions']):
            child = (*path, action)
            if child in left:
                nxt = prior.copy()
                nxt[:, p] = joint[:, :, i]
                reach[child] = nxt
    if reach:
        raise ValueError('incomplete realization plan')
    return result


def prices(doc, hero, plan, seats):
    prefix = ('fold',)*(seats-2)
    expected = {(*key, a) for key, row in plan.items() for a in row['actions']} - plan.keys()
    weights = np.asarray(doc['weight'])
    if doc['hero'] != hero or weights.shape != (169,) or not np.all(weights > 0.):
        raise ValueError('wrong hero or weights')
    result = {}
    for terminal in doc['terminals']:
        full = tuple(terminal['path'])
        key = full[len(prefix):]
        v = np.asarray(terminal['values'])
        if (full[:len(prefix)] != prefix or key not in expected or key in result or
                v.shape != (2,169) or not np.isfinite(v).all()):
            raise ValueError('unexpected terminal')
        result[key] = v * weights
    if result.keys() != expected:
        raise ValueError('missing terminal')
    return result


def value(plan, hero, leaves, *, mode='policy'):
    # Arrays end in [half, class]. In held mode output half h is scored
    # on h and follows the best action chosen by 1-h, at every own decision.
    if mode not in ('policy', 'best', 'root', 'held'):
        raise ValueError('invalid response')
    q = leaves.copy()
    advice = leaves.copy() if mode == 'held' else None
    for key, row in reversed(plan.items()):
        kids = [(*key,a) for a in row['actions']]
        x = np.stack([q.pop(k) for k in kids], axis=-1)
        own = row['actor'] == hero
        if not own:
            q[key] = x.sum(axis=-1)
        elif mode == 'best' or (mode == 'root' and not key):
            q[key] = x.max(axis=-1)
        elif mode == 'held':
            y = np.stack([advice.pop(k) for k in kids], axis=-1)
            advice[key] = y.max(axis=-1)
            pick = y[..., ::-1, :, :].argmax(axis=-1, keepdims=True)
            q[key] = np.take_along_axis(x, pick, axis=-1)[..., 0]
        else:
            q[key] = (x*np.asarray(row['probabilities'])).sum(axis=-1)
        if not own and advice is not None:
            advice[key] = sum(advice.pop(k) for k in kids)
    return q[()].sum(axis=-1)


def pooled(leaves):
    return {k: x.mean(axis=-2, keepdims=True) for k,x in leaves.items()}


def load(folder):
    doc = json.loads((folder/'result.json').read_bytes())
    compare(doc)
    seats = doc['seats']
    plans = []
    banks = [[], []]
    worst = 0.
    for i, record in enumerate(doc['scores']):
        plan = branch(json.loads((folder/f'plan-{i}.json').read_bytes()), seats)
        if plans:
            match(plans[0], plan)
        plans.append(plan)
        for p in (1, 2):
            data = json.loads((folder/f'prices-{i}-{p}.json').read_bytes())
            bank = prices(data, p, plan, seats)
            banks[p-1].append(bank)
    first = []
    for i, record in enumerate(doc['scores']):
        for p, native in enumerate(record['scores'], 1):
            leaves = banks[p-1][i]
            means = pooled(leaves)
            switches = np.stack([value(plan, p, leaves) for plan in plans])
            best = value(plans[i], p, means, mode='best').item()
            held = value(plans[i], p, leaves, mode='held')
            gain = best - switches[i].mean()
            if p == 1:
                first.append(value(plans[i], p, means, mode='root').item() - switches[i].mean())
            worst = max(worst, np.max(abs(switches-native['switch'])), abs(gain-native['gain']),
                        np.max(abs((held-switches[i])[::-1] - native['held'])))
    if not np.isfinite(worst) or worst > 1.e-10:
        raise ValueError(f'native reconstruction mismatch: {worst}')
    return doc, plans, banks, dict(root=first, error=worst, source=checksum(folder/'result.json'))


def interpolate(a, b, share):
    t = np.asarray(share)[..., None, None]
    return {k: x*(1.-t) + b[k]*t for k,x in a.items()}


def opening(plans, banks, left, right):
    # Four combinations of SB's first and subsequent decisions against each
    # fixed BB. Off-path continuations can be poor if the opener rarely raises.
    moves = []
    a, b = plans[left], plans[right]
    for index, leaves in enumerate(banks[0]):
        original = value(a, 1, leaves)
        changed = value(b, 1, leaves) - original
        initial = value({**a, (): b[()]}, 1, leaves) - original
        later = value({**b, (): a[()]}, 1, leaves) - original
        # Interaction quantifies how much the value of the initial swap depends
        # on the plan for the following raises. Board halves retain their signs.
        moves.append(dict(opponent=index, initial=initial.tolist(), later=later.tolist(),
                          both=changed.tolist(), interaction=(changed-initial-later).tolist()))
    return moves


def validate_choice(plans, banks, left, right, selected, shares):
    # Check the actual selected plan, not an arbitrary same-named row.
    expected = blend(plans[left], plans[right], shares)
    actual = plans[selected]
    for k, row in actual.items():
        np.testing.assert_allclose(row['probabilities'], expected[k]['probabilities'], rtol=0, atol=1.e-14)
    result = []
    for p, bank in enumerate(banks, 1):
        x = interpolate(bank[left], bank[right], shares[2-p])
        def gains(leaves):
            q = pooled(leaves)
            return (value(actual, p, q, mode='best')-value(actual, p, q)).item()
        result.append([gains(x), gains(bank[selected])])
    return result


def grid_values(plans, banks, endpoints, grid, half=None):
    left, right = endpoints
    if not 0 <= min(endpoints) < max(endpoints) < len(plans):
        raise ValueError('invalid endpoints')
    gains = []
    for p, bank in enumerate(banks, 1):
        # Each column holds a different opponent. Only the hero's value is
        # linear in their own weight; recompute all best responses by class.
        x = interpolate(bank[left], bank[right], grid)
        x = pooled(x) if half is None else {k: v[:, half:half+1] for k,v in x.items()}
        first, last = [value(plans[j], p, x)[:, 0] for j in (left, right)]
        best = value(plans[left], p, x, mode='best')[:, 0]
        g = best - (first + grid[:, None]*(last-first))
        gains.append(g if p == 1 else g.T)
    gain = np.stack(gains)
    if not np.isfinite(gain).all() or gain.min() < -1.e-11:
        raise ValueError('invalid deviation')
    return gain


def segment(plans, banks, left, right, divisions):
    if divisions < 2:
        raise ValueError('invalid grid')
    grid = np.linspace(0., 1., divisions+1)
    gain = grid_values(plans, banks, (left, right), grid)
    peak = gain.max(axis=0)
    ij = np.unravel_index(np.lexsort((gain.sum(axis=0).ravel(), peak.ravel()))[0], peak.shape)
    shares = [grid[i] for i in ij]
    plan = blend(plans[left], plans[right], shares)
    recommended = gain[:, ij[0], ij[1]]
    for p, bank in enumerate(banks, 1):
        x = pooled(interpolate(bank[left], bank[right], shares[2-p]))
        check = (value(plan, p, x, mode='best') - value(plan, p, x)).item()
        np.testing.assert_allclose(check, recommended[p-1], rtol=0, atol=1.e-12)
    return plan, dict(endpoints=[left, right], divisions=divisions, shares=shares,
                      gains=recommended.tolist(), first=gain[:,0,0].tolist(), last=gain[:,-1,-1].tolist())


def main():
    cmd = argparse.ArgumentParser(description=__doc__)
    cmd.add_argument('folder', type=Path)
    cmd.add_argument('out', type=Path)
    cmd.add_argument('--between', type=int, nargs=2, required=True)
    cmd.add_argument('--divisions', type=int, default=32)
    cmd.add_argument('--plan', type=Path, required=True)
    cmd.add_argument('--verify', type=Path, help='a second native panel with the proposed plan appended')
    args = cmd.parse_args()
    doc, plans, banks, report = load(args.folder)
    plan, summary = segment(plans, banks, *args.between, args.divisions)
    if args.verify:
        if json.loads(args.plan.read_bytes()) != list(plan.values()):
            raise ValueError('verification must use the original proposal')
    else:
        with args.plan.open('x', encoding='utf8') as f:
            json.dump(list(plan.values()), f, allow_nan=False)
    report.update(summary, plan=checksum(args.plan), seed=doc['eval_seed'], boards=doc['boards'])
    report['opening'] = opening(plans, banks, *args.between)
    if args.verify:
        other, alt, test, check = load(args.verify)
        if len(alt) != len(plans)+1 or other['seats'] != doc['seats']:
            raise ValueError('incompatible verification panel')
        for old, new in zip(plans, alt[:-1], strict=True):
            if old != new:
                raise ValueError('candidate order or strategies changed')
        check['forecast_actual'] = validate_choice(alt, test, *args.between, -1, summary['shares'])
        check['opening'] = opening(alt, test, *args.between)
        report['verification'] = dict(check, seed=other['eval_seed'], boards=other['boards'])
        print('FORECAST_ACTUAL', check['forecast_actual'])
    with args.out.open('x', encoding='utf8') as f:
        json.dump(report, f, indent=2, allow_nan=False)
        f.write('\n')
    print('REBUILT', report['error'], 'SB_FIRST', report['root'])
    print('BLEND', summary)


if __name__ == '__main__':
    main()
