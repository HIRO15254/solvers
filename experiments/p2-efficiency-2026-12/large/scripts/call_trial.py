"""One response change for repricing on the entire four-live-player subtree."""
from argparse import ArgumentParser
import json
from pathlib import Path

import numpy as np

from call_frontier import COMBOS, checksum, frontier, load, stream


def trial(args):
    key = ('fold',)*(args.seats-4)+(f'raise-to:{args.amount}',)
    def get(path):
        return next(n for n in stream(path) if tuple(n['path']) == key)
    first, second = get(args.base), get(args.donor)
    if first['actions'] != second['actions'] or first['actor'] != 0 or second['actor'] != 0:
        raise ValueError('different menu or position')
    col, = [i for i, a in enumerate(first['actions']) if a.startswith('call:')]
    a, b = (np.asarray(n['probabilities']) for n in (first, second))
    if args.banks:
        prices, ids = load(args.banks, args.seats, args.amount)
        choices = {}
        row = frontier(first, second, prices[key], choices)
        doc = json.loads(args.receipt.read_bytes())
        if (doc['banks'] != ids or doc['base'] != checksum(args.base) or
                doc['donor'] != checksum(args.donor) or row not in doc['rows']):
            raise ValueError('not the original selection')
        # Dividing a saturated combo bound by 6 or 12 may move one
        # extra ulp. Reconstruct the executed debit in probability units.
        debit = np.clip(a - choices[args.share], 0., (a-b).clip(min=0))
        debit[:, col] = 0.
        revised = a - debit
        revised[:, col] += debit.sum(1)
        if not np.allclose(revised, choices[args.share], atol=1e-12, rtol=0):
            raise ValueError('allocation does not reproduce selection')
    else:
        if args.receipt:
            raise ValueError('selection needs the original banks')
        # Control for the four-player full calculation. Only transfer excess
        # actions, proportionally, until the same share of the gap is filled.
        inc = b[:, col]-a[:, col]
        size = args.share * (inc @ COMBOS)
        if size <= 0:
            raise ValueError('no call deficit')
        supply = (a-b).clip(min=0)
        supply[:, col] = 0.
        volume = inc.clip(min=0)
        volume *= size / (volume @ COMBOS)
        moved = np.divide(volume, supply.sum(1), out=np.zeros_like(volume), where=volume>0)
        revised = a - moved[:, None]*supply
        revised[:, col] += volume
    difference = revised-a
    if (revised.min() < 0 or abs(revised.sum(1)-1).max() > 1e-10 or
            np.delete(difference, col, axis=1).max() > 0 or difference[:, col].min() < 0 or
            abs((difference[:, col]-args.share*(b[:, col]-a[:, col])) @ COMBOS) > 1e-8):
        raise ValueError('unexpected transfer')
    if args.out.exists():
        raise FileExistsError(args.out)
    tmp = args.out.with_suffix('.part')
    with tmp.open('x', encoding='utf8') as f:
        f.write('{"format":"p2-class-profile","version":1,"nodes":[')
        for i, n in enumerate(stream(args.base)):
            if i:
                f.write(',')
            if tuple(n['path']) == key:
                n['probabilities'] = revised.tolist()
            f.write(json.dumps(n, separators=(',', ':'), allow_nan=False))
        f.write(']}\n')
    count = 0
    for x, y, z in zip(stream(args.base), stream(args.donor), stream(tmp), strict=True):
        if any(x[t] != y[t] for t in ('path','actions','actor')):
            raise ValueError('different tree')
        if tuple(x['path']) == key:
            x['probabilities'] = revised.tolist()
            count += 1
        if x != z:
            raise ValueError('unrequested change')
    if count != 1:
        raise ValueError('bad node count')
    tmp.rename(args.out)
    print('CALL_EXPORT', args.out, checksum(args.out), i+1, (revised[:, col] @ COMBOS)/13.26)


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    for key in ('base', 'donor', 'out'):
        p.add_argument(key, type=Path)
    p.add_argument('--amount', type=int, required=True)
    p.add_argument('--seats', type=int, required=True)
    p.add_argument('--share', type=float, choices=[0.25,0.5,1.], required=True)
    p.add_argument('--banks', type=Path, nargs=4)
    p.add_argument('--receipt', type=Path)
    trial(p.parse_args())
