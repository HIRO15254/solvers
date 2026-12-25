"""Screen additive HU control variates without changing a trained strategy."""
import argparse
import json
from pathlib import Path

import numpy as np

from compare import COMBOS, RANKS
from paired_leaf import digest


def live(cards, n):
    # Count compatible hole pairs per class, accounting for the two suits
    # matching in a suited hand. A random board leaves (52-n choose 2) pairs.
    available = np.ones((len(cards), 13, 4), dtype=np.int16)
    for i, row in enumerate(cards):
        if len(row) != 5 or len(set(row)) != 5:
            raise ValueError('invalid board')
        for card in row[:n]:
            rank, suit = card
            available[i, RANKS.index(rank), 'cdhs'.index(suit)] = 0
    left = available.sum(axis=2)
    suited = available @ available.swapaxes(1, 2)
    all_pairs = left[:, :, None] * left[:, None, :] - suited
    i, j = np.divmod(np.arange(169), 13)
    counts = np.where(i < j, suited[:, i, j], all_pairs[:, i, j] // (1+(i == j).astype(int)))
    total = (52-n)*(51-n)//2
    if not (counts.sum(axis=1) == total).all() or (counts > COMBOS).any():
        raise ValueError('inconsistent blocked hands')
    return counts / COMBOS * (1326/total) - 1.


def contrasts(cards, x):
    i, j = np.divmod(np.arange(169), 13)
    flop, turn, river = [live(cards, n) for n in (3, 4, 5)]
    grid = x.reshape(-1, 13, 13)
    by_rank = grid.sum(axis=1) + grid.sum(axis=2)
    return {'twin': x[:, j*13+i], 'pockets': .5*(x[:, i*14]+x[:, j*14]),
            'peers': (by_rank[:,i]+by_rank[:,j])/52,
            'flop':flop, 'river':river, 'early':flop-river, 'late':turn-river}


def center(a):
    return a - a.mean(axis=0)


def slope(a, b, prior=0.):
    cov = (a*b).sum(axis=0)
    var = (a*a).sum(axis=0) + prior
    return np.divide(cov, var, where=var>0., out=np.zeros_like(cov))


def score_split(x, d, signals, k, weights):
    # The two interleaved halves use disjoint random evaluation draws.
    # Centering the held-out sample is only for scoring within-half variation.
    def split(a):
        return center(a[k::2]), center(a[1-k::2])
    a, b = split(x)
    r, s = split(d)
    beta = slope(a, r)
    train, test = r-a*beta, s-b*beta
    norm = (test*test).sum(axis=0) @ weights
    if norm <= 0.:
        raise ValueError('no residual variation')
    result = {}
    for name, values in signals.items():
        f, g = split(values)
        alpha = slope(a, f)
        coef = slope(f-a*alpha, train, .05*(f*f).sum(axis=0))
        y = test-(g-b*alpha)*coef
        result[name] = float((y*y).sum(axis=0) @ weights / norm)
    return result


def evaluate(raw, control, subset, previous):
    data, orig, cases, proof = (json.loads(p.read_bytes()) for p in (raw, control, subset, previous))
    previous_hash = digest(control)
    checked, = (v for v in proof['cases'] if v['report'] == previous_hash)
    if checked['target'] != cases['runs'][-1]['source']:
        raise ValueError('different PF for reach weighting')
    if any(data[k] != orig[k] for k in ('line','hero','seats','boards','eval_seed','sample','target','offset')):
        raise ValueError('unmatched spot or deal stream')
    before, = (m for m in orig['modes'] if m['mode'] == 'original')
    x, d = np.asarray(data['x']), np.asarray(data['residual'])
    if (x.shape != d.shape or x.shape != (data['boards'],169) or not np.isfinite(x).all()
            or not np.isfinite(d).all() or data['boards'] < 8 or data['boards']%2
            or len(data['cards']) != len(x) or not np.array_equal(d, before['residual'])):
        raise ValueError('incomplete contrast or altered baseline')
    target = cases['runs'][-1]
    row, = (r for r in target['decisions'] if r['line'] == data['line'])
    w = np.asarray(row['weight'])
    if (row['actor'] != data['hero'] or w.shape != (169,) or not np.isfinite(w).all()
            or w.min() < 0 or abs(w.sum()-1.) > 1e-10):
        raise ValueError('invalid decision weights')
    signals = contrasts(data['cards'], x)
    scores = [score_split(x,d,signals,k,w) for k in (0,1)]
    return dict(line=data['line'], seats=data['seats'], boards=len(x), eval_seed=data['eval_seed'],
                report=digest(raw), original=previous_hash, target=target['source'], halves=scores)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--case', action='append', nargs=4, type=Path, required=True,
                   metavar=('CONTRAST', 'PREDICTION', 'SUBSET', 'SCORES'))
    p.add_argument('--out', type=Path, required=True)
    args = p.parse_args()
    results = [evaluate(*case) for case in args.case]
    with args.out.open('x', encoding='utf8') as f:
        json.dump(dict(cases=results), f, indent=2, allow_nan=False)
        f.write('\n')
