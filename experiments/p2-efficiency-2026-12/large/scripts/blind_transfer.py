"""Transfer complete hand plans that improve against all tested price scenarios.

Training uses existing native terminal prices, not a second PF solver. Verify
against new board draws with native opponent reaches before accepting a plan.
"""
import argparse
import json
from pathlib import Path

import numpy as np

from blind_cross import exchanged
from blind_prices import load, value


def realizations(plan, hero):
    # Opponent reach is already in the terminal prices. Use only hero's reach.
    weights = {(): np.ones(169)}
    for path, row in plan.items():
        prior = weights.pop(path)
        for action, p in zip(row['actions'], np.asarray(row['probabilities']).T, strict=True):
            weights[(*path, action)] = prior*p if row['actor'] == hero else prior
    return weights


def payoffs(plans, hero, scenarios):
    realized = [realizations(plan, hero) for plan in plans]
    paths = tuple(scenarios[0])
    if any(set(paths) != bank.keys() for bank in [*scenarios, *realized]):
        raise ValueError('incompatible terminal prices')
    # axes: source strategy, scenario, board half, hand class
    w = np.array([[r[k] for k in paths] for r in realized])
    x = np.array([[s[k] for k in paths] for s in scenarios])
    result = np.einsum('itc,jthc->ijhc', w, x)
    checks = np.array([[value(plan, hero, s) for s in scenarios] for plan in plans])
    np.testing.assert_allclose(result.sum(axis=-1), checks, atol=1e-12, rtol=0.)
    return result


def choose(pay):
    gain = pay - pay[:1]
    worst = gain.min(axis=(1, 2))
    # Preserve the original on ties, including hands with no reach.
    source = worst.argmax(axis=0)
    source[worst.max(axis=0) <= 1e-15] = 0
    improvement = gain[source, :, :, np.arange(len(source))].sum(axis=0)
    return source, improvement


def transfer(plans, banks, pool):
    if len(pool) < 2 or len(set(pool)) != len(pool) or min(pool) < 0 or max(pool) >= len(plans):
        raise ValueError('invalid source plans')
    available = [plans[i] for i in pool]
    result = available[0].copy()
    diagnostics = []
    for hero, scenarios in enumerate(banks, 1):
        pay = payoffs(available, hero, scenarios)
        source, gain = choose(pay)
        for path, row in result.items():
            if row['actor'] == hero:
                probs = [available[i][path]['probabilities'][c] for c,i in enumerate(source)]
                result[path] = dict(row, probabilities=probs)
        actual = np.stack([value(result, hero, s) - value(available[0], hero, s) for s in scenarios])
        np.testing.assert_allclose(actual, gain, atol=1e-12, rtol=0.)
        diagnostics.append(dict(hero=hero, counts=np.bincount(source, minlength=len(pool)).tolist(),
                                minimum=gain.min(), mean=gain.mean(), maximum=gain.max()))
    return result, diagnostics


def inspect(paths, opponents):
    plans = None
    banks = [[], []]
    metadata = []
    for path in paths:
        doc, other, current, info = load(path)
        if min(opponents) < 0 or max(opponents) >= len(other) or len(set(opponents)) != len(opponents):
            raise ValueError('invalid opponents')
        if plans is None:
            plans = other
        elif plans != other[:len(plans)]:
            raise ValueError('different source plans')
        for dst, src in zip(banks, current, strict=True):
            dst.extend(src[j] for j in opponents)
        metadata.append(dict(source=info['source'], seed=doc['eval_seed'], boards=doc['boards']))
    return plans, banks, metadata


def validate(path, plans, pool, proposal, index, opponents, fit):
    doc, test, _, info = load(path)
    if (doc['eval_seed'] in {m['seed'] for m in fit} or not 0 <= index < len(test) or
            proposal != test[index] or any(plans[i] != test[i] for i in set(opponents) | set(pool))):
        raise ValueError('expected matching source plans, transferred policy and a fresh evaluation seed')
    records = doc['scores']
    base = pool[0]
    effects = []
    for p in range(2):
        diffs = np.array([np.subtract(records[j]['scores'][p]['switch'][index],
                                      records[j]['scores'][p]['switch'][base]) for j in opponents])
        effects.append(dict(minimum=diffs.min(), mean=diffs.mean(), maximum=diffs.max()))
    matchups = [exchanged(records, i, j) for i,j in ((base,base),(index,base),(base,index),(index,index))]
    return dict(seed=doc['eval_seed'], boards=doc['boards'], source=info['source'],
                effects=effects, matchups=matchups)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('out', type=Path)
    p.add_argument('--fit', nargs='+', type=Path, required=True)
    p.add_argument('--opponents', nargs='+', type=int, required=True)
    p.add_argument('--pool', nargs='+', type=int, required=True, help='base first, then donors')
    p.add_argument('--test', type=Path)
    p.add_argument('--index', type=int)
    args = p.parse_args()
    if bool(args.test) != (args.index is not None):
        p.error('supply --test and --index together')
    plans, banks, fit = inspect(args.fit, args.opponents)
    plan, diag = transfer(plans, banks, args.pool)
    data = dict(fit=fit, opponents=args.opponents, pool=args.pool, training=diag)
    if args.test:
        data['validation'] = validate(args.test, plans, args.pool, plan, args.index, args.opponents, fit)
    args.out.mkdir()
    for name, content in [('plan', list(plan.values())), ('report', data)]:
        with (args.out/f'{name}.json').open('x', encoding='utf8') as stream:
            json.dump(content, stream, allow_nan=False)
            stream.write('\n')
    print('TRANSFER', [(r['counts'], float(r['minimum']), float(r['mean'])) for r in diag])
