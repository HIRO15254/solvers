"""Compare unilateral HU policy changes on identical runouts and check class scaling."""
import argparse
import json
from pathlib import Path

import numpy as np

from paired_leaf import digest, estimate, evaluate, standard_error


MODES = ('average', 'full', 'flop', 'turn', 'river', 'quarter', 'current', 'both')


def summarize(payoff, weight):
    ev, residual, halves = estimate(payoff, weight)
    return dict(ev=ev.tolist(), se=standard_error(residual), halves=halves.tolist())


def study(raw, archive):
    d = json.loads(raw.read_bytes())
    original = json.loads(archive.read_bytes())
    info, _ = evaluate(original)
    keys = ('sample', 'offset', 'line', 'seats', 'boards', 'eval_seed')
    if (any(d[k] != info[k] for k in keys) or d['iteration'] != info['early'] or info['pool'] != 'full'
            or [p['hero'] for p in d['players']] != [1, 2]):
        raise ValueError('different study')
    mass = np.asarray(original['yy'])[:, :1]
    weights = mass / mass.mean()
    control = np.asarray(original['yy'])[:, 1:]
    changed = np.column_stack([np.asarray(original[mode])[:, i] for i, mode in enumerate(('my', 'ym'), 1)])
    result = {k: d[k] for k in keys}
    result.update(probe=digest(archive), report=digest(raw), step=d['iteration'], modes={})
    values = {}
    for i, p in enumerate(d['players']):
        if [m['mode'] for m in p['modes']] != list(MODES):
            raise ValueError('missing treatment')
        coeff = np.asarray(p['coeff']) * np.asarray(p['denominator'])
        if coeff.shape != (169,) or not (coeff >= 0.).all() or not coeff.sum() > 0.:
            raise ValueError('invalid class mass')
        for m in p['modes']:
            k = m['mode']
            pay = np.asarray(m['payoff'])
            delta = np.asarray(m['delta'])
            if pay.shape != (len(mass),) or delta.shape != (169,) or not np.isfinite(pay).all():
                raise ValueError('invalid hand evaluation')
            if k in ('average', 'full'):
                expected = control if k == 'average' else changed
                np.testing.assert_allclose(pay / mass.mean(), expected[:, i] / mass.mean(), atol=1e-9, rtol=0)
            gain = (pay - control[:, i]) / mass.mean()
            np.testing.assert_allclose(delta @ coeff / mass.mean(), gain.mean(), atol=1e-9, rtol=0)
            values.setdefault(k, []).append(gain)
    result['modes'] = {k: summarize(np.column_stack(v), weights) for k, v in values.items() if k != 'average'}
    result['mix_minus_quarter'] = summarize(np.array(values['both']).T - np.array(values['quarter']).T,
                                            weights)
    return result


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--case', type=Path, nargs=2, action='append', required=True,
                   metavar=('REPORT', 'ARCHIVE_PROBE'))
    p.add_argument('--out', type=Path, required=True)
    args = p.parse_args()
    results = [study(*case) for case in args.case]
    with args.out.open('x', encoding='utf-8') as f:
        json.dump({'cases': results}, f, allow_nan=False, indent=2)
        f.write('\n')
