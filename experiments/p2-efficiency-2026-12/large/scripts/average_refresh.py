"""Price short HU updates under transferred PF reach against one updated opponent."""
import argparse
import json
from pathlib import Path

import numpy as np

from continued_pool import summarize
from paired_leaf import digest, evaluate


def study(raw, probe, target):
    d = json.loads(raw.read_bytes())
    info, _ = evaluate(json.loads(probe.read_bytes()))
    keys = ('sample', 'offset', 'line', 'seats', 'early', 'batch')
    if (any(d[k] != info[k] for k in keys) or info['pool'] != 'full'
            or not 0 < d['short'] < d['late'] - d['early'] or d['eval_seed'] == info['eval_seed']
            or d['train_seed'] == d['eval_seed'] or not 0 < d['short_time'] <= d['train_time']):
        raise ValueError('inconsistent source or schedule')
    if [v['mode'] for v in d['trials']] != ['base', 'quarter', 'blend', 'short', 'eighth', 'recent']:
        raise ValueError('incomplete treatments')
    check = np.asarray(d['check'])
    if check.ndim != 2 or check.shape[1] != 3 or len(check) < 2 or not (check[:, 0] > 0.).all():
        raise ValueError('invalid deal weights')
    mass = check[:, :1]
    w = mass / mass.mean()

    def read(x, checkdown=False):
        a = np.asarray(x)
        if a.shape != check.shape or not np.isfinite(a).all() or np.max(abs(a[:, :1] / mass - 1)) > 1e-8:
            raise ValueError('different boards or masses')
        rake = -a[:, 1:].sum(axis=1) / mass[:, 0]
        if rake.min() < 1 - 1e-7 or rake.max() > (1 if checkdown else 4) + 1e-7:
            raise ValueError('cash payoffs out of bounds')
        return a[:, 1:] / mass.mean()

    read(check, True)
    reference = read(d['mm'])
    result = {k: d[k] for k in (*keys, 'late', 'short', 'short_time', 'train_time', 'train_seed', 'eval_seed')}
    result.update(probe=digest(probe), report=digest(raw), target=digest(target), boards=len(check), modes={})
    for row in d['trials']:
        key = row['mode']
        pay = np.column_stack([read(row['ym'])[:, 0], read(row['my'])[:, 1]])
        if key == 'base':
            base = pay
            result['extended'] = summarize(reference - base, w)
        else:
            result['modes'][key] = dict(gain=summarize(pay - base, w), vs_extended=summarize(pay - reference, w),
                                        time=row['time'])
        if key == 'short':
            short = pay
        if key in ('eighth', 'recent'):
            result['modes'][key]['vs_short'] = summarize(pay - short, w)
    return result


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--case', type=Path, nargs=3, action='append', required=True,
                   metavar=('REPORT', 'ARCHIVE_PROBE', 'TARGET_PF'))
    p.add_argument('--out', type=Path, required=True)
    args = p.parse_args()
    results = [study(*case) for case in args.case]
    with args.out.open('x', encoding='utf8') as f:
        json.dump({'cases': results}, f, allow_nan=False, indent=2)
        f.write('\n')
