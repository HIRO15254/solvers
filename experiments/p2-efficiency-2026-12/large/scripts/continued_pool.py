"""Compare post-processed and raw averages against one extra-trained opponent."""
import argparse
import json
from pathlib import Path

import numpy as np

from paired_leaf import digest, estimate, evaluate, standard_error


def summarize(x, w):
    ev, residual, halves = estimate(x, w)
    return dict(ev=ev.tolist(), se=standard_error(residual), halves=halves.tolist())


def study(prefix, archive):
    original = json.loads(archive.read_bytes())
    info, _ = evaluate(original)
    keys = ('sample', 'offset', 'line', 'seats', 'batch', 'early', 'slots', 'nodes')
    result = {k: info[k] for k in keys}
    result['archive_probe'] = digest(archive)
    result['modes'] = {}
    for key, fraction in [('base', 0), ('weak', 0.125), ('full', 1)]:
        path = prefix.with_suffix(f'.{key}.json')
        d = json.loads(path.read_bytes())
        evaluate(d)
        if (d['start_policy'] != key or d['fraction'] != fraction
                or any(d[k] != result[k] for k in keys) or d['eval_seed'] == info['eval_seed']):
            raise ValueError('mismatched checkpoint, policy or held-out boards')
        if key == 'base':
            base = d
            result.update({k: d[k] for k in ('late', 'train_seed', 'eval_seed', 'train_time')})
            result['eval_boards'] = len(d['mm'])
            mass = np.asarray(d['mm'])[:, :1]
            w = mass / mass.mean()
            both = np.asarray(d['mm'])[:, 1:] / mass.mean()
        elif any(d[k] != base[k] for k in ('train_seed', 'eval_seed', 'late', 'mm', 'check')):
            raise ValueError('different opponent or runouts')
        # ym: the original/pooled SB faces the extended BB. Conversely my
        # keeps the BB at the start and uses the extended SB as its opponent.
        pay = np.column_stack((np.asarray(d['ym'])[:, 1], np.asarray(d['my'])[:, 2])) / mass.mean()
        if key == 'base':
            control = pay
            result['training_gain'] = summarize(both - control, w)
        else:
            result['modes'][key] = dict(pool_time=d['pool_time'], gain=summarize(pay - control, w),
                                        vs_training=summarize(pay - both, w))
        result[key + '_hash'] = digest(path)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--case', type=Path, nargs=2, action='append', required=True,
                   metavar=('PREFIX', 'ARCHIVE_PROBE'))
    p.add_argument('--out', type=Path, required=True)
    args = p.parse_args()
    results = [study(*case) for case in args.case]
    with args.out.open('x', encoding='utf-8') as f:
        json.dump({'cases': results}, f, allow_nan=False, indent=2)
        f.write('\n')


if __name__ == '__main__':
    main()
