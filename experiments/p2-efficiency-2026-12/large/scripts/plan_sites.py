"""Select unchanged three-way locations before seeing the next refresh or its strategy."""
from argparse import ArgumentParser
import json
import math
from pathlib import Path

from screen import checksum


def plan(scores, tables, limit):
    if not math.isfinite(limit) or limit <= 0:
        raise ValueError('positive finite budget required')
    n = scores['total']
    weights = {}
    for z, risk, ordinary in scores['scores']:
        if z in weights or not all(math.isfinite(x) and x >= 0 for x in (risk, ordinary)):
            raise ValueError('invalid prior score')
        weights[z] = (risk, ordinary)
    work = {}
    seen = set()
    with tables.open(encoding='utf8') as f:
        for r in map(json.loads, f):
            z = r['node']
            if z in seen:
                raise ValueError('duplicate table')
            seen.add(z)
            t = r['table']
            if t is None or any(None in row for row in t['active']):
                continue
            if t.get('excess') or t['infosets'] < 0:
                raise ValueError('expected absolute table and nonnegative workload')
            work[z] = t['infosets']
    if len(seen) != n or not weights or weights.keys() != work.keys():
        raise ValueError('different table set')
    chosen, totals = [], {}
    for key in ('count', 'work', 'reach'):
        def priority(z):
            risk, ordinary = weights[z]
            if key == 'reach':
                return ordinary, z
            return risk / max(1, work[z]) if key == 'work' else risk, z
        ids = []
        cost = 0.
        for z in sorted(weights, key=priority):
            risk = weights[z][0]
            if key == 'reach':
                if len(ids) == len(chosen[0][1]):
                    break
            elif cost + risk > limit:
                if key == 'count':
                    break
                continue
            cost += risk
            ids.append(z)
        label = 'prior-' + key
        chosen.append((label, ids))
        totals[label] = dict(risk=cost, nodes=len(ids), infosets=sum(work[z] for z in ids))
    return chosen, totals


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('scores', type=Path)
    p.add_argument('tables', type=Path)
    p.add_argument('out', type=Path)
    p.add_argument('--limit', default=.001, type=float)
    a = p.parse_args()
    selection, metrics = plan(json.loads(a.scores.read_bytes()), a.tables, a.limit)
    with a.out.open('x', encoding='utf8') as f:
        json.dump(selection, f, separators=(',', ':'))
        f.write('\n')
    print(json.dumps(dict(scores=checksum(a.scores), tables=checksum(a.tables), limit=a.limit,
                          plan=checksum(a.out), totals=metrics), allow_nan=False))
