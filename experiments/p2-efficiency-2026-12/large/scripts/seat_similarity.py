"""Seat substitution inside saved 8-max strategies. Never solve or modify an input."""
from argparse import ArgumentParser
from itertools import combinations
from pathlib import Path
import numpy as np

from compare import Document, COMBOS, CLASSES
from id_persistence import checksum, load, write


SEATS = ('UTG', 'UTG+1', 'LJ', 'HJ', 'CO', 'BTN', 'SB', 'BB')
ACTORS = (3, 4, 5, 6, 7, 0, 1, 2)
W = np.array(COMBOS) / sum(COMBOS)


def read_nodes(path):
    wanted = {}
    for i in range(6):
        before = ('fold',) * i
        wanted[before] = ('open', i, i)
        for j in range(i + 1, 8):
            reply = before + ('raise-to:3',) + ('fold',) * (j - i - 1)
            wanted[reply] = ('vsOpen', i, j)
            size = (16 if j == 6 else 17 if j == 7 else 12)
            back = reply + (f'raise-to:{size}',) + ('fold',) * (7 - j)
            wanted[back] = ('vsThree', i, j)
    tables = {}
    with path.open(encoding='utf8') as stream:
        for row in Document(stream).nodes():
            key = wanted.pop(tuple(row['path']), None)
            if key is None:
                continue
            kind, i, j = key
            actions = row['actions']
            x = np.array(row['probabilities'])
            if (row['actor'] != ACTORS[j if kind == 'vsOpen' else i] or x.shape != (169, len(actions))
                    or np.any(x < 0) or not np.isfinite(x).all() or abs(x.sum(1) - 1).max() > 1e-9
                    or actions[0] != 'fold' or (kind == 'open' and actions != ['fold', 'raise-to:3'])):
                raise ValueError((path, key, actions))
            tables[key] = actions, x
    if wanted:
        raise ValueError(('missing paths', wanted))
    return tables


def distance(x, y, weights=W):
    return float(weights @ (abs(x - y).sum(axis=1) / 2))


def evaluate(profiles, gap):
    opens = np.array([profiles['open', i, i][1][:, 1] for i in range(6)])
    pairs = []
    for a, b in combinations(range(6), 2):
        x, y = opens[a], opens[b]
        delta = y - x
        overlap = np.minimum(x, y)
        tv = float(W @ abs(delta))
        more = float(W @ np.maximum(delta, 0))
        less = float(W @ np.maximum(-delta, 0))
        if abs(tv - more - less) > 1e-12 or abs(more - less - W @ delta) > 1e-12:
            raise ValueError('inconsistent mass')
        common = W * overlap / (W @ overlap)
        row = dict(left=a, right=b, tv=tv, more=more, less=less, coverage=float(W @ overlap / (W @ x)),
                   jaccard=float(W @ overlap / (W @ np.maximum(x, y))),
                   different=int(np.count_nonzero((x >= .5) != (y >= .5))),
                   big=int(np.count_nonzero(abs(delta) >= .25)), reactions=[])
        if gap is not None:
            # Swap only the initial action. No subsequent response is changed or reoptimized.
            change = delta * gap[a]
            row.update(net=float(W @ change), downside=float(W @ np.maximum(-change, 0)),
                       reverse=float(W @ (-delta * gap[b])))
        for j in range(b + 1, 8):
            for kind in ('vsOpen', 'vsThree'):
                actions, u = profiles[kind, a, j]
                other, v = profiles[kind, b, j]
                if actions != other:
                    raise ValueError(('unmatched actions', a, b, j, actions, other))
                # Responders have not acted. The opener has already opened; condition on shared opens.
                weights = W if kind == 'vsOpen' else common
                row['reactions'].append(dict(kind=kind, seat=j, actions=actions, tv=distance(u, v, weights),
                                             a=(weights @ u).tolist(), b=(weights @ v).tolist()))
        pairs.append(row)
    return dict(rates=(opens @ W).tolist(), opens=opens.tolist(), pairs=pairs)


def run(a):
    sources = load(a.records / 'split-eight.json')['source']
    parents = load(a.records / 'split-eight-risk.json')['profiles']
    out = dict(seats=SEATS, hands=CLASSES, profiles={})
    for key, folder in [('public', 'shelter'), ('standard', 'steady')]:
        path = a.study / folder / '2-1000.json'
        prices = a.study / 'study172' / key / 'predicted.json'
        if checksum(path) != sources[key]['end'] or checksum(prices) != parents[key]['source']:
            raise ValueError('unexpected source')
        tables = read_nodes(path)
        gaps = np.empty((6, 169))
        stored = load(prices)['stored']
        if sorted(s[0] for s in stored) != sorted(ACTORS[:6]):
            raise ValueError('wrong open seats')
        for actor, prob, values in stored:
            i = ACTORS.index(actor)
            if abs(tables['open', i, i][1][:, 1] - prob).max() > 1e-10:
                raise ValueError('price does not match strategy')
            gaps[i] = values
        data = evaluate(tables, gaps)
        data.update(source=sources[key]['end'], prices=parents[key]['source'], gaps=gaps.tolist())
        out['profiles'][key] = data
        print(key, 'Open %', np.round(np.array(data['rates']) * 100, 3))
        for p in data['pairs']:
            i, j = p['left'], p['right']
            if j - i == 1 or i == 0:
                print(SEATS[i], SEATS[j], 'TV/coverage/Jaccard %, cost of substituting later (mbb)',
                      *(round(100*p[k], 3) for k in ('tv', 'coverage', 'jaccard')), round(-1000*p['net'], 3),
                      'downside', round(1000*p['downside'], 3), 'flip', p['different'])
            if (i, j) in [(0, 1), (0, 2)]:
                print('  matched responses TV %', [(SEATS[r['seat']], r['kind'], round(100*r['tv'], 2)) for r in p['reactions']])
                x, y = map(np.array, (data['opens'][i], data['opens'][j]))
                print('  main differences by combo', [(CLASSES[c], round(100*x[c]), round(100*y[c])) for c in np.argsort(-W*abs(y-x))[:8]])
    out['between'] = [float(W @ abs(np.array(x)-np.array(y))) for x, y in zip(*(z['opens'] for z in out['profiles'].values()), strict=True)]
    print('same seat, two methods TV %', np.round(np.array(out['between'])*100, 3))
    dest = a.records / 'seat-similarity.json'
    if a.check:
        if load(dest) != dict(out, seats=list(SEATS)):
            raise ValueError('mismatch with published result')
    else:
        write(dest, out)


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('study', type=Path)
    p.add_argument('records', type=Path)
    p.add_argument('--check', action='store_true')
    run(p.parse_args())
