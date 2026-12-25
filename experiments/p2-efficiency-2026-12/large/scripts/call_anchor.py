"""Conditional Call vs Fold diagnostics, not a replacement for independent evaluation."""
import argparse
import json
from pathlib import Path

import numpy as np

from paired_leaf import digest
from predict_calls import score
from shrink_calls import design, predict


def offset(prediction, weight, call, fold, method):
    # Exclude raises from the binary frequency. Locations where both actions
    # are mixed are potential indifference anchors, not independent EV labels.
    if method == 'mixed':
        mass = weight * call * fold
        if mass.sum() == 0.:
            raise ValueError('no mixed actions')
        return -float(mass @ prediction / mass.sum())
    if method != 'quantile':
        raise ValueError('unknown anchor')
    mass = weight * (call + fold)
    target = weight @ fold
    if not 0 < target < mass.sum():
        raise ValueError('one-sided action distribution')
    order = np.argsort(prediction, kind='stable')
    index = np.searchsorted(np.cumsum(mass[order]), target)
    return -float(prediction[order[index]])


def shifts(prediction, weight, call, fold, method):
    # A class's own Call/Fold behavior cannot set its own zero. Exclude all
    # other hands containing its higher rank, including offsuit and pairs.
    i, j = np.divmod(np.arange(169), 13)
    high = np.minimum(i, j)
    group = np.empty(13)
    for rank in range(13):
        train = (i != rank) & (j != rank)
        group[rank] = offset(prediction[train], weight[train], call[train], fold[train], method)
    return group[high]


def study(cache, probe, raw):
    d = json.loads(cache.read_bytes())
    doc = json.loads(raw.read_bytes())
    measured = json.loads(probe.read_bytes())
    old, new = d['runs']
    row, = (r for r in measured['cases'] if r['report'] == digest(raw))
    if (row['target'] != new['source'] or row['line'] != doc['line'] or d['seats'] != doc['seats']
            or any(d[k] != measured[k] for k in ('reader', 'ranks', 't2'))):
        raise ValueError('mismatched source')
    early, = (r for r in old['decisions'] if r['line'] == doc['line'])
    late, = (r for r in new['decisions'] if r['line'] == doc['line'])
    weight, call, fold, cd = (np.asarray(late[k]) for k in ('weight', 'call', 'fold', 'checkdown'))
    if (any(v.shape != (169,) or not np.isfinite(v).all() for v in (weight, call, fold, cd))
            or np.min(weight) < 0. or abs(weight.sum()-1.) > 1e-10 or min(call.min(),fold.min()) < 0.
            or np.max(call+fold) > 1.+1e-10):
        raise ValueError('invalid conditional ranges')
    values = dict(old=np.asarray(early['truth']), transport=cd+(np.asarray(early['truth'])-early['checkdown']),
                  checkdown=cd)
    matrix = design(cd, weight)
    for candidate in doc['modes']:
        k = candidate['mode']
        if k not in ('original', 'eighth'):
            continue
        runs = np.asarray(candidate['residual'])
        fit, _ = predict(*matrix, weight, runs)
        values[k] = cd+fit['raw']
        values[k+'_smooth'] = cd+fit['adjusted']
    estimates = {k: {method: v+shifts(v, weight, call, fold, method) for method in ('mixed', 'quantile')}
                 for k, v in values.items()}
    truth = np.asarray(late['truth'])
    if score(cd, truth, weight) != row['checkdown']:
        raise ValueError('different checkdown values')
    # Comparing signs only: using Call more often than Fold as a binary guess.
    policy = score(call - fold, truth, weight)
    result = dict(cache=digest(cache), profile=new['source']['profile'], report=row['report'],
                  seats=d['seats'], line=doc['line'], policy={k:policy[k] for k in ('wrong','loss')}, methods={})
    for k, v in values.items():
        result['methods'][k] = dict(raw=score(v, truth, weight),
                                    **{key:score(vv, truth, weight) for key,vv in estimates[k].items()})
    return result


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--case', nargs=3, type=Path, action='append', required=True,
                   metavar=('SUBSET', 'SCORES', 'HU_REPORT'))
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    cases = [study(*args) for args in a.case]
    with a.out.open('x', encoding='utf8') as f:
        json.dump(dict(cases=cases), f, indent=2, allow_nan=False)
        f.write('\n')
