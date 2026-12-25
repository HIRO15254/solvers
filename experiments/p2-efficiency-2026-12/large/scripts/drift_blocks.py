"""Estimate a single update-induced level change on a reduced number of boards."""
import argparse
import json
from pathlib import Path

import numpy as np

from paired_leaf import digest
from predict_calls import score


def blocks(cache, record, raw):
    first, last = json.loads(cache.read_bytes())['runs']
    case, = (c for c in json.loads(record.read_bytes())['cases'] if c['report'] == digest(raw))
    hu = json.loads(raw.read_bytes())
    if case['source'] != first['source'] or case['target'] != last['source'] or case['line'] != hu['line']:
        raise ValueError('different before/after pair')
    old, = (r for r in first['decisions'] if r['line'] == hu['line'])
    new, = (r for r in last['decisions'] if r['line'] == hu['line'])
    w, truth, baseline = (np.asarray(x) for x in (new['weight'], new['truth'], old['truth']))
    source = score(baseline, truth, w)
    if source != case['old']:
        raise ValueError('different evaluation')
    data = {m['mode']: np.asarray(m['residual']) for m in hu['modes']}
    levels = (data['short'] - data['original']) @ w
    if len(levels) % 64 or len(levels) == 0 or not np.isfinite(levels).all():
        raise ValueError('need complete 64-board blocks')
    ref = case['changes']['short'][0]
    np.testing.assert_allclose(levels.mean(), ref['level'], atol=1e-12, rtol=0)
    results = []
    for count in (8, 16, 32, 64):
        shift = levels.reshape(-1, count).mean(axis=1)
        outcomes = [score(baseline+s, truth, w) for s in shift]
        row = dict(boards=count, blocks=len(shift), low=float(shift.min()), high=float(shift.max()))
        for field in ('mae', 'loss'):
            v = np.array([x[field] for x in outcomes])
            row[field] = dict(mean=float(v.mean()), worst=float(v.max()),
                              better=int((v < source[field]).sum()), worse=int((v > source[field]).sum()))
        results.append(row)
    return dict(line=case['line'], seats=case['seats'], report=case['report'], before=source,
                full=ref['common'], level=ref['level'], groups=results)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--case', nargs=3, type=Path, action='append', required=True,
                   metavar=('SUBSET', 'DRIFT', 'REPORT'))
    p.add_argument('--out', type=Path, required=True)
    args = p.parse_args()
    results = [blocks(*args) for args in args.case]
    with args.out.open('x', encoding='utf8') as out:
        json.dump(dict(cases=results), out, indent=2, allow_nan=False)
        out.write('\n')
