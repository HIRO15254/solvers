"""Choose one pair of policy weights from several fixed-HU price panels.

The second panel in each pair is reserved for validation; no new HU passes here.
Validation of interior opponent mixtures is a forecast, not direct evaluation.
"""
import argparse
import json
from pathlib import Path

import numpy as np

from blind_prices import blend, grid_values, load


def choose(fit):
    # All quantities are in bb across all deals. A panel with a high noise
    # floor need not monopolize the budget: compare to its better pure endpoint.
    reference = np.minimum(fit[:,:,0,0], fit[:,:,-1,-1])
    excess = fit - reference[:,:,None,None]
    objectives = {'peak':fit.max(axis=(0,1)), 'mean':fit.mean(axis=(0,1)),
                  'excess':excess.max(axis=(0,1))}
    result = {}
    for key, obj in objectives.items():
        best = np.lexsort((objectives['mean'].ravel(), obj.ravel()))[0]
        result[key] = tuple(map(int, np.unravel_index(best, obj.shape)))
    return result


def inspect(paths, endpoints, grid, split):
    a,b = endpoints
    ids = []
    presentations = []
    train, test, pairs = [], [], []
    for left, right in paths:
        if split != (left == right):
            raise ValueError('use paired halves only inside one panel')
        doc, plans, banks, meta = load(left)
        fit = grid_values(plans, banks, endpoints, grid, 0 if split else None)
        if split:
            actual, check = doc, meta
        else:
            actual, other, banks, check = load(right)
            if doc['eval_seed'] == actual['eval_seed'] or any(plans[i] != other[i] for i in endpoints):
                raise ValueError('require the same plans and a new validation seed')
        score = grid_values(plans, banks, endpoints, grid, 1 if split else None)
        if not split:
            for panel, prices in ((doc, fit), (actual, score)):
                for j,i in ((0,a),(-1,b)):
                    observed = [v['gain'] for v in panel['scores'][i]['scores']]
                    np.testing.assert_allclose(prices[:,j,j], observed, rtol=0, atol=1.e-12)
        identity = (meta['source'],check['source'])
        if identity in ids:
            raise ValueError('repeated panel')
        ids.append(identity)
        presentations.append(dict(fit=identity[0],test=identity[1],seed=doc['eval_seed'],
                                  validation=actual['eval_seed'],boards=doc['boards']))
        train.append(fit)
        test.append(score)
        pairs.append((plans[a], plans[b]))
    return presentations, np.stack(train), np.stack(test), pairs


def study(fit, test, grid):
    selected = dict(left=(0,0), right=(-1,-1), **choose(fit))
    result = {}
    for key, (i,j) in selected.items():
        row = dict(shares=[grid[i],grid[j]],selection=fit[:,:,i,j].tolist(),
                   validation=test[:,:,i,j].tolist())
        print('POLICY', key, row['shares'], np.round(row['validation'], 6).tolist())
        result[key] = row
    return result


def proposals(folder, plans, rows):
    folder.mkdir()
    for name in ('peak', 'mean', 'excess'):
        plan = blend(*plans, rows[name]['shares'])
        with (folder/f'{name}.json').open('x', encoding='utf8') as f:
            json.dump(list(plan.values()), f, allow_nan=False)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--pair', type=Path, nargs=2, action='append', required=True)
    p.add_argument('--between', type=int, nargs=2, required=True)
    p.add_argument('--halves', action='store_true')
    p.add_argument('--proposals', type=Path, help='write the three common-weight plans per selection run')
    p.add_argument('--out', type=Path, required=True)
    args = p.parse_args()
    grid = np.linspace(0., 1., 33)
    panels, fit, test, pairs = inspect(args.pair, args.between, grid, args.halves)
    results = dict(endpoints=args.between, halves=args.halves, panels=panels,
                   results=study(fit, test, grid))
    if args.halves:
        results['reverse'] = study(test, fit, grid)
    if args.proposals:
        args.proposals.mkdir()
        for i, plans in enumerate(pairs):
            proposals(args.proposals/str(i), plans, results['results'])
            if args.halves:
                proposals(args.proposals/f'{i}-reverse', plans, results['reverse'])
    with args.out.open('x', encoding='utf8') as f:
        json.dump(results, f, indent=2, allow_nan=False)
        f.write('\n')
