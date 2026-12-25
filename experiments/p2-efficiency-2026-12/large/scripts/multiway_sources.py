"""Decompose switches.py --routes --open-split results, in points per 100 deals.

This is a policy comparison, not an argument for targeting an observed rate.
Within the open stage it averages the two directions, not all player orders.
"""
from argparse import ArgumentParser
from collections import defaultdict
import json
from math import isclose
from pathlib import Path

from switches import ROUTES, STAGES


def decompose(run):
    detail = run['open_parts']
    rows = run['rows']
    n = run['seats']
    if set(rows) != set(ROUTES) or detail['scale'] != 24 or run['deals'] <= 0:
        raise ValueError('need paired six-route attribution with scale 24')
    scale = 100 / (24 * run['deals'])
    changes = defaultdict(lambda: [0, 0])
    sums = [0] * 6
    for (opener, actor, prior, before, after), values in detail['changes']:
        if not (0 <= opener < n and 0 <= actor < n and opener != actor and 0 <= prior <= n-2
                and before in range(3) and after in range(3) and len(values) == 6):
            raise ValueError('invalid pair or amount of earlier calls')
        for i, amount in enumerate(values):
            sums[i] += amount
        changes[opener, actor][int(prior > 0)] += sum(values[3:])
    for total, route in zip(sums, ROUTES, strict=True):
        row = rows[route]
        if not isclose(total*scale, row['open']['value']*100, abs_tol=1e-10):
            raise ValueError(f'unreconciled open responses for {route}')
    multi = {k: 100*sum(rows[name][k]['value'] for name in ROUTES[3:])
             for k in ['from', 'to', 'gap', *STAGES]}
    pairs = [[opener, actor, a*scale, b*scale] for (opener, actor), (a,b) in sorted(changes.items())]
    by_seat = [[sum(v[j] for (_, actor), v in changes.items() if actor == seat)*scale
                for j in (0,1)] for seat in range(n)]
    stages = [multi['unopened'], *(sum(v) for v in zip(*by_seat, strict=True)), multi['3bet'], multi['4bet+']]
    for actual in [multi['gap'], multi['to']-multi['from']]:
        if not isclose(sum(stages), actual, abs_tol=1e-10):
            raise ValueError('multiway decomposition does not add up')
    return {**{k: run[k] for k in ('left','right','seats','deals','binary')},
            'rates': [multi['from'],multi['to']], 'stages':stages, 'by_seat':by_seat, 'pairs':pairs,
            'routes': [[100*rows[name][k]['value'] for k in ('from','to')] for name in ROUTES[3:]]}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('out', type=Path)
    parser.add_argument('runs', type=Path, nargs='+')
    args = parser.parse_args()
    cases = [decompose(json.loads(file.read_bytes())) for file in args.runs]
    result = dict(unit='percentage points', stages=['unopened','first','following','3bet','4bet+'],
                  routes=ROUTES[3:], pairs=['opener','actor','first','following'], cases=cases)
    args.out.write_text(json.dumps(result, indent=2, allow_nan=False)+'\n', encoding='utf8')


if __name__ == '__main__':
    main()
