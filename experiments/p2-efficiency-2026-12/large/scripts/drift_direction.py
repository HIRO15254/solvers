"""Screen a paired HU value change against the observed direction of PF play."""
import argparse
import json
from pathlib import Path

import numpy as np

from paired_leaf import digest
from predict_calls import score


def directions(old, new, w):
    # Compare both strategies at exactly the same reach. Never infer the sign
    # for a hand from its own decisions, or other hands sharing its high rank.
    a, b, x, y = [np.asarray(r[k]) for r in (old, new) for k in ('call', 'fold')]
    if (any(z.shape != (169,) or not np.isfinite(z).all() or z.min() < 0 for z in (a,b,x,y,w))
            or max((a+b).max(), (x+y).max()) > 1+1e-10 or abs(w.sum()-1) > 1e-10):
        raise ValueError('bad PF distribution')
    i, j = np.divmod(np.arange(169), 13)
    high = np.minimum(i, j)
    keep = (i != np.arange(13)[:, None]) & (j != np.arange(13)[:, None])
    mass = keep * w
    # The second rule ignores overall transfers to and from raises.
    return {name: np.sign(mass @ diff)[high] for name, diff in
            [('call', x-a), ('pair', x*b-a*y)]}


def screen(cache, record, raw):
    first, last = json.loads(cache.read_bytes())['runs']
    case, = (c for c in json.loads(record.read_bytes())['cases'] if c['report'] == digest(raw))
    hu = json.loads(raw.read_bytes())
    if case['source'] != first['source'] or case['target'] != last['source'] or case['line'] != hu['line']:
        raise ValueError('different before/after pair')
    old, new = [next(r for r in x['decisions'] if r['line'] == hu['line']) for x in (first,last)]
    base, w = np.asarray(old['truth']), np.asarray(new['weight'])
    gates = directions(old, new, w)
    data = {m['mode']: np.asarray(m['residual']) for m in hu['modes']}
    movement = (data['short'] - data['original']) @ w
    if len(movement) != hu['boards'] or not len(movement) or len(movement)%8 or not np.isfinite(movement).all():
        raise ValueError('invalid paired samples')
    ref = case['changes']['short'][0]
    np.testing.assert_allclose(movement.mean(), ref['level'], atol=1e-12, rtol=0)
    truth = np.asarray(new['truth'])
    source = score(base, truth, w)
    if source != case['old'] or score(base+ref['level'], truth, w) != ref['common']:
        raise ValueError('changed control')

    def inspect(steps, gate):
        items = []
        for s in steps:
            permit = (s*gate > 0) if gate is not None else np.ones(169, dtype=bool)
            items.append(dict(accepted=float(w @ permit), **score(base+s*permit, truth, w)))
        losses = np.asarray([r['loss'] for r in items])
        return dict(**{k:float(np.mean([r[k] for r in items])) for k in items[0]},
                    better=int((losses < source['loss']).sum()), worse=int((losses > source['loss']).sum()),
                    worst=float(losses.max()))

    records = []
    for n in (len(movement), 8):
        steps = movement.reshape(-1,n).mean(axis=1)
        records.append(dict(boards=n, blocks=len(steps), direct=inspect(steps,None),
                            **{k:inspect(steps,g) for k,g in gates.items()}))
    return dict(cache=digest(cache), report=case['report'], seats=case['seats'], line=case['line'],
                before=source, records=records)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--case', nargs=3, type=Path, action='append', required=True,
                   metavar=('SUBSET', 'DRIFT', 'REPORT'))
    p.add_argument('--out', type=Path, required=True)
    args = p.parse_args()
    results = [screen(*row) for row in args.case]
    with args.out.open('x', encoding='utf8') as out:
        json.dump(dict(cases=results), out, indent=2, allow_nan=False)
        out.write('\n')
