"""Extract two closing calls, with exact forced-showdown controls, once per solution."""
import argparse
import json
from pathlib import Path

import numpy as np

from bunched_calls import adjustments, rank_slope
from call_transport import equity_table, read_blinds
from checked_blinds import extract
from paired_leaf import digest


def extract_pair(reader, run, pf, n, size, table, tilt, reraised_to):
    opts = adjustments(extract(pf, n)[0][:-2], table, tilt)
    lines, ids = read_blinds(reader, run, pf, n, 150, table, alternatives=opts)
    error = max(np.max(abs(x['gap'] - x['chips'])) for x in lines.values() if x['locked'])
    if error > 1e-4:
        raise ValueError('wrong all-in reference')
    result = []
    for defender in (1, 2):
        path = ('fold',) * (n - 2) + (('check',) if defender == 1 else ()) + (f'raise-to:{size}',)
        hero, cost = defender, size - 1
        if reraised_to is not None:
            path += (f'raise-to:{reraised_to}',)
            hero, cost = 3 - defender, reraised_to - size
        r = lines[path]
        if r['actor'] != hero or r['locked'] or r['cost'] != cost:
            raise ValueError('wrong closing call')
        fold = r['p'][:, r['menu'].index('fold')]
        call = r['p'][:, r['index']]
        result.append(dict(line='/'.join((*path, r['menu'][r['index']])), actor=hero,
                           fold=fold.tolist(), call=call.tolist(), checkdown=r['chips'].tolist(),
                           truth=r['gap'].tolist(), weight=(r['weight'] / r['weight'].sum()).tolist()))
    return dict(source=ids, locked_error=float(error), decisions=result)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('reader', type=Path)
    p.add_argument('cache', type=Path)
    p.add_argument('--pair', type=Path, nargs=2, action='append', required=True, metavar=('RUN', 'PROFILE'))
    p.add_argument('--seats', type=int, required=True)
    p.add_argument('--size', type=int, required=True)
    p.add_argument('--reraised-to', type=int, help='measure closing the reraise instead of the initial raise')
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    t2, rank = a.cache / 't2-v1.bin', a.cache / 't2-ranks-v1.bin'
    table, tilt = equity_table(t2), rank_slope(t2, rank)
    rows = [extract_pair(a.reader, run, pf, a.seats, a.size, table, tilt, a.reraised_to) for run, pf in a.pair]
    if len({r['source']['config'] for r in rows}) != 1:
        raise ValueError('different game inputs')
    with a.out.open('x', encoding='utf8') as out:
        json.dump(dict(seats=a.seats, size=a.size, t2=digest(t2), ranks=digest(rank),
                       reader=digest(a.reader), runs=rows), out, allow_nan=False)
        out.write('\n')
