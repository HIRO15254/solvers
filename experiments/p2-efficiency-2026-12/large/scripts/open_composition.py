"""Decompose observed call rates after a non-blind open on paired physical deals.

Standardizes observed decisions, not strategy rows. Cards and callers' identities
within a matched cell may differ. No extrapolation is made for absent cells.
"""
import argparse
import json
import math
from pathlib import Path

import numpy as np

from screen import checksum


def summarize(counts):
    if not counts:
        return None
    n = np.stack(list(counts.values()))
    visits = n.sum(axis=1)
    calls = n[:, 1, :]
    total = visits.sum(axis=0)
    both = visits.min(axis=1) > 0
    support = visits[both].sum(axis=0)
    result = dict(cells=len(counts), matched=int(both.sum()), visits=total.tolist(),
                  calls=calls.sum(axis=0).tolist(), excluded=(total-support).tolist())
    if total.min() > 0:
        result['observed'] = (calls.sum(axis=0)/total).tolist()
    if not both.any():
        return result
    weights = visits[both]/support
    rates = calls[both]/visits[both]
    matched = calls[both].sum(axis=0)/support
    standardized = weights.mean(axis=1)@rates
    within = standardized[1]-standardized[0]
    composition = (weights[:, 1]-weights[:, 0])@rates.mean(axis=1)
    if not math.isclose(within+composition, matched[1]-matched[0], rel_tol=0., abs_tol=1e-12):
        raise ValueError('inconsistent call decomposition')
    result.update(common=matched.tolist(), standardized=standardized.tolist(),
                  within=within, composition=composition)
    return result


def analyze(doc):
    groups = [{}, {}, {}]
    seats = doc['seats']
    seen = set()
    for key, pair in doc['open_parts']['visits']:
        opener, actor, prior, move = key
        if (tuple(key) in seen or opener == actor or not 0 <= opener < seats or
                not 0 <= actor < seats or not 0 <= prior <= seats-2 or move not in (0,1,2) or
                len(pair) != 2 or any(type(x) is not int or not 0 <= x <= doc['deals'] for x in pair)):
            raise ValueError('invalid facing-open sample')
        seen.add(tuple(key))
        if opener in (1,2):
            continue
        for i in ((1,2) if prior else (0,)):
            cell = (opener, actor, prior if i == 2 else 0)
            if cell not in groups[i]:
                groups[i][cell] = np.zeros((3,2), dtype=np.int64)
            groups[i][cell][move] += pair
    return dict(deals=doc['deals'], left=doc['left'], right=doc['right'],
                first=summarize(groups[0]), following=summarize(groups[1]),
                by_count=summarize(groups[2]))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('out', type=Path)
    p.add_argument('input', type=Path, nargs='+', help='switches.py --open-split reports')
    args = p.parse_args()
    records = [dict(source=checksum(f), **analyze(json.loads(f.read_bytes()))) for f in args.input]
    with args.out.open('x', encoding='utf8') as out:
        json.dump(records, out, allow_nan=False, indent=2)
        out.write('\n')
    for row in records:
        print('CALLS', row['deals'], row['following'])
