"""Cancel stale HU levels by evaluating source and target ranges on identical boards."""
import argparse
from hashlib import file_digest
import json
from pathlib import Path

from blake3 import blake3
import numpy as np

from paired_leaf import digest
from predict_calls import score


def matched(data, before, after, pf0, pf1):
    a, b = (json.loads(p.read_bytes()) for p in (before, after))
    if any(a[k] != b[k] for k in ('line', 'hero', 'sample', 'iteration', 'seats', 'train_seed', 'eval_seed',
                                   'boards', 'offset', 'extra')) or a['seats'] != data['seats']:
        raise ValueError('different design, HU archive or boards')
    rows, values = [], []
    for run, raw, pf in zip(data['runs'], (a, b), (pf0, pf1), strict=True):
        with pf.open('rb') as f:
            if file_digest(f, blake3).hexdigest() != raw['target'] or digest(pf) != run['source']['profile']:
                raise ValueError('PF, outcome and sample do not match')
        row, = (v for v in run['decisions'] if v['line'] == a['line'])
        if row['actor'] != raw['hero']:
            raise ValueError('different caller')
        rows.append(row)
        v = {x['mode']: np.asarray(x['residual']) for x in raw['modes']}
        if any(x.shape != (a['boards'], 169) or not np.isfinite(x).all() for x in v.values()):
            raise ValueError('invalid HU residual')
        values.append(v)
    return rows, values


def estimate(weights, first, check_change, changes):
    values = changes.mean(axis=0) + check_change
    mean = float(weights @ values)
    return dict(change=mean, paired_se=float(np.std(changes @ weights, ddof=1)/np.sqrt(len(changes))),
                by_hand=first + values, level=first + mean)


def study(cache, before, after, pf0, pf1):
    data = json.loads(cache.read_bytes())
    (old, new), (a, b) = matched(data, before, after, pf0, pf1)
    weights = np.asarray(new['weight'])
    old_ev = np.asarray(old['truth'])
    check_change = np.asarray(new['checkdown']) - old['checkdown']
    # Either keep both continuations fixed, adapt each to its own PF, or
    # update just the target. No action values from the target enter the fit.
    predicted = {}
    for method, x, y in [('fixed', 'original', 'original'), ('adapt', 'short', 'short'),
                         ('forward', 'original', 'short'), ('discount', 'original', 'eighth')]:
        paired = b[y] - a[x]
        predicted[method] = [estimate(weights, old_ev, check_change, subset)
                             for subset in (paired, paired[::2], paired[1::2])]
    truth = np.asarray(new['truth'])
    for tests in predicted.values():
        for result in tests:
            for method in ('by_hand', 'level'):
                result[method] = score(result[method], truth, weights)
    return dict(seats=data['seats'], cache=digest(cache), before=digest(before), after=digest(after),
                line=new['line'], old=score(old_ev, truth, weights),
                showdown_change=score(old_ev + check_change, truth, weights), estimates=predicted)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--case', nargs=5, action='append', required=True, type=Path,
                   metavar=('SUBSET', 'EARLY_HU', 'LATER_HU', 'EARLY_PF', 'LATER_PF'))
    p.add_argument('--out', type=Path, required=True)
    args = p.parse_args()
    results = [study(*case) for case in args.case]
    with args.out.open('x', encoding='utf8') as out:
        json.dump(dict(cases=results), out, indent=2, allow_nan=False)
        out.write('\n')
