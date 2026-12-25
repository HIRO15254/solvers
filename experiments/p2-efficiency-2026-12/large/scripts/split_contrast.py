"""Compare two trained strategies against the common opponent on identical runouts."""
import argparse
import json
from pathlib import Path

import numpy as np

from paired_leaf import digest, evaluate, estimate, standard_error


def contrast(left, right):
    a, b = [json.loads(p.read_bytes()) for p in (left, right)]
    for key in ('seats', 'line', 'early', 'late', 'batch', 'train_seed', 'eval_seed', 'nodes', 'slots', 'yy', 'check'):
        if a[key] != b[key]:
            raise ValueError(f'different control: {key}')
    if a['visit'] != b['visit'] or not a['visit'] or a['other_batch'] != a['batch']:
        raise ValueError('expected the same clock and unsplit reference')
    if b['other_updates'] * b['other_batch'] != a['late'] * a['batch'] or b['pieces'] <= 1:
        raise ValueError('not a matched split')
    first, second = [evaluate(x)[0] for x in (a, b)]
    w = np.asarray(a['yy'])[:, :1]
    change = np.column_stack([np.asarray(b[k])[:, i] - np.asarray(a[k])[:, i]
                              for i, k in enumerate(('my', 'ym'), start=1)])
    ev, errors, halves = estimate(change/w.mean(), w/w.mean())
    expected = np.array(second['stats']['vs_early']['ev']) - first['stats']['vs_early']['ev']
    np.testing.assert_allclose(ev, expected, rtol=0., atol=1e-12)
    return dict(seats=a['seats'], line=a['line'], before=digest(left), after=digest(right),
                pieces=b['pieces'], boards=len(w), ev=ev.tolist(), halves=halves.tolist(),
                se=standard_error(errors), train_ratio=b['train_time']/b['control_time'])


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--pair', nargs=2, type=Path, action='append', required=True)
    p.add_argument('--out', type=Path, required=True)
    args = p.parse_args()
    cases = [contrast(*row) for row in args.pair]
    with args.out.open('x', encoding='utf8') as f:
        json.dump(dict(cases=cases), f, indent=2, allow_nan=False)
        f.write('\n')
