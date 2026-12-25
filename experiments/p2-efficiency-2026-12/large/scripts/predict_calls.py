"""Can an earlier HU strategy predict Call versus Fold after the ranges change?"""
import argparse
from hashlib import file_digest
import json
from pathlib import Path

from blake3 import blake3
import numpy as np

from bunched_calls import adjustments, rank_slope
from call_transport import equity_table, read_blinds
from checked_blinds import extract
from paired_leaf import digest, evaluate


def score(estimate, truth, weights):
    error = estimate - truth
    best = np.maximum(0., truth)
    return dict(mae=float(weights @ np.abs(error)), bias=float(weights @ error),
                wrong=float(weights @ ((truth > 0.) != (estimate > 0.))),
                loss=float(weights @ (best - truth * (estimate > 0.))))


def validate(raw, probe, target):
    data = json.loads(raw.read_bytes())
    src, _ = evaluate(json.loads(probe.read_bytes()))
    with target.open('rb') as f:
        target_hash = file_digest(f, blake3).hexdigest()
    if (data['target'] != target_hash or src['early'] != data['iteration']
            or any(src[k] != data[k] for k in ('line', 'sample', 'offset', 'seats'))
            or data['extra'] <= 0 or data['boards'] < 4 or data['boards'] % 2
            or data['train_seed'] == data['eval_seed']
            or [x['mode'] for x in data['modes']] != ['original', 'quarter', 'mixed', 'short', 'eighth']):
        raise ValueError('different probe, PF or method')
    for x in data['modes']:
        v = np.asarray(x['residual'])
        if v.shape != (data['boards'], 169) or not np.isfinite(v).all():
            raise ValueError('invalid conditional estimates')
    return data


def decision(reader, table, tilt, report, probe, target, run):
    d = validate(report, probe, target)
    n = d['seats']
    folds = extract(target, n)[0][:-2]
    alternatives = adjustments(folds, table, tilt)
    lines, ids = read_blinds(reader, run, target, n, 150, table, alternatives=alternatives)
    max_err = max(abs(r['chips'] - r['gap']).max() for r in lines.values() if r['locked'])
    if max_err >= 1e-4:
        raise ValueError('locked-pot calibration failed')
    *history, close = d['line'].split('/')
    row = lines[tuple(history)]
    if row['actor'] != d['hero'] or row['locked'] or row['menu'][row['index']] != close:
        raise ValueError('different closing call')
    # Measure every hand at the choice, not just the hands the target calls.
    weights = row['weight'] / row['weight'].sum()
    truth = row['gap']
    cd = row['chips']
    return d, ids, float(max_err), weights, truth, cd


def study(reader, table, tilt, report, probe, target, run, *, shrink=False):
    d, ids, max_err, weights, truth, cd = decision(reader, table, tilt, report, probe, target, run)
    result = {k: d[k] for k in ('line', 'seats', 'iteration', 'extra', 'train_seed', 'eval_seed', 'boards',
                                  'hero', 'sample', 'extra_time')}
    result.update(probe=digest(probe), report=digest(report), target=ids, locked_error=float(max_err),
                  checkdown=score(cd, truth, weights), methods={})
    if shrink:
        from shrink_calls import design, predict
        matrix = design(cd, weights)
        result['shrink'] = {}
    for x in d['modes']:
        v = np.asarray(x['residual'])
        if shrink:
            projections = []
            for sample in (v, v[::2], v[1::2]):
                estimates, keep = predict(*matrix, weights, sample)
                projections.append(dict(keep=keep, **{k: score(cd + estimate, truth, weights)
                                                       for k, estimate in estimates.items()}))
            result['shrink'][x['mode']] = projections
        result['methods'][x['mode']] = dict(**score(cd + v.mean(axis=0), truth, weights),
                                            halves=[score(cd + half.mean(axis=0), truth, weights)
                                                    for half in (v[::2], v[1::2])])
    return result


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('reader', type=Path)
    p.add_argument('cache', type=Path)
    p.add_argument('--case', type=Path, nargs=4, action='append', required=True,
                   metavar=('REPORT', 'PROBE', 'TARGET_PF', 'TARGET_RUN'))
    p.add_argument('--shrink', action='store_true')
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    t2, rank = a.cache / 't2-v1.bin', a.cache / 't2-ranks-v1.bin'
    table, tilt = equity_table(t2), rank_slope(t2, rank)
    results = [study(a.reader, table, tilt, *case, shrink=a.shrink) for case in a.case]
    with a.out.open('x', encoding='utf8') as out:
        json.dump(dict(reader=digest(a.reader), t2=digest(t2), ranks=digest(rank), cases=results),
                  out, indent=2, allow_nan=False)
        out.write('\n')
