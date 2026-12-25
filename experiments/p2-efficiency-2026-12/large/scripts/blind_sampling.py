"""Estimate the cost of picking a best response on a short evaluation sample.

The reference is a longer evaluation, not a known equilibrium or an oracle.
Never pool banks from different HU strategies, mappings, or upstream ranges.
"""
from argparse import ArgumentParser
import json
from pathlib import Path
import numpy as np
from blind_prices import branch, pooled, prices, value
from screen import checksum


METHODS = ('native', 'held', 'extrapolate', 'two_to_one', 'midpoint')


def estimate(plan, hero, bank):
    own = value(plan, hero, bank).mean()
    best = value(plan, hero, pooled(bank), mode='best').item() - own
    half = value(plan, hero, bank, mode='best').mean() - own
    held = value(plan, hero, bank, mode='held').mean() - own
    if half + 1e-10 < best or best + 1e-10 < max(0., held):
        raise ValueError('inconsistent sample choices')
    return np.array([best, held, 2*best-half, (2*best+held)/3, (best+held)/2])


def prepare(folder, indices):
    doc = json.loads((folder/'result.json').read_bytes())
    source = folder/'source.json'
    signature = json.loads(source.read_bytes())['leaves'] if source.exists() else None
    metadata = dict(boards=doc['boards'], seed=doc['eval_seed'], result=checksum(folder/'result.json'))
    plans, banks, scores, keys = [], [], [], []
    for i in indices:
        record = doc['scores'][i]
        path = folder/f'plan-{i}.json'
        plan = branch(json.loads(path.read_bytes()), doc['seats'])
        keys.append((checksum(path), record['fixed'], record['relative']))
        for hero, row in enumerate(record['scores'], 1):
            q = folder/f'prices-{i}-{hero}.json'
            bank = prices(json.loads(q.read_bytes()), hero, plan, doc['seats'])
            score = estimate(plan, hero, bank)
            np.testing.assert_allclose(score[:2], [row['gain'], np.mean(row['held'])], atol=1e-10, rtol=0)
            scores.append(score)
            banks.append(bank)
            plans.append((hero, plan))
    return (keys, signature, doc['seats']), metadata, plans, banks, np.stack(scores)


def run(folders, indices, reference=None):
    if len(set(indices)) != len(indices) or not indices or min(indices)<0:
        raise ValueError('expected distinct nonnegative plan indices')
    if reference is None and len(folders)<3:
        raise ValueError('leave-one-out needs at least three independent banks')
    runs = [prepare(p, indices) for p in folders+([reference] if reference else [])]
    identity, _, plans, _, _ = runs[0]
    if any(r[0]!=identity for r in runs):
        raise ValueError('different plans, source leaf hashes, mapping, or seat counts')
    if len({r[1]['seed'] for r in runs}) != len(runs):
        raise ValueError('repeated evaluation seed')
    if reference and any(r[1]['boards'] >= runs[-1][1]['boards'] for r in runs[:-1]):
        raise ValueError('reference must use more boards than each trial')
    if not reference and len({r[1]['boards'] for r in runs}) != 1:
        raise ValueError('leave-one-out assumes equal bank sizes')
    if not reference:
        totals = [{k:sum(r[3][j][k] for r in runs) for k in bank}
                  for j, bank in enumerate(runs[0][3])]
    tests = []
    for i in range(len(folders)):
        _, meta, _, _, obs = runs[i]
        if reference:
            truth = runs[-1][-1][:,0]
        else:
            truth = []
            for j,(hero,plan) in enumerate(plans):
                means = {k:(totals[j][k]-row).mean(axis=0, keepdims=True)/(len(runs)-1)
                         for k,row in runs[i][3][j].items()}
                truth.append((value(plan,hero,means,mode='best')-value(plan,hero,means)).item())
            truth = np.array(truth)
        tests.append(dict(**meta, estimates=obs.tolist(), reference=truth.tolist()))
    error = np.stack([np.asarray(t['estimates'])-np.array(t['reference'])[:,None] for t in tests])
    return dict(methods=METHODS, plans=identity[0], target=runs[-1][1] if reference else 'leave-one-out prices',
                bias=error.mean(axis=(0,1)).tolist(), mae=np.abs(error).mean(axis=(0,1)).tolist(), tests=tests)


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('folders', nargs='+', type=Path)
    p.add_argument('--indices', type=int, nargs='+', required=True)
    p.add_argument('--reference', type=Path)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    report = run(a.folders, a.indices, a.reference)
    with a.out.open('x',encoding='utf8') as f:
        json.dump(report,f,allow_nan=False,indent=2)
        f.write('\n')
    print('BOARD_SAMPLING', len(report['tests']), report['mae'])
