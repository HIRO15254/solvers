"""Recover blind action sequences from quadratic DCFR averages within one pass."""
import argparse
import json
from math import comb
from pathlib import Path

import numpy as np

from blind_incentive import replies
from checked_blinds import check_oracle, draws, extract, joint, prepare
from reweight import mass
from screen import checksum


def plans(profile, n, actions):
    folds, labels = extract(profile, n)
    # This window diagnostic requires that an unchecked pot has only the
    # named raise. Additional raises at a later decision are fine.
    if any(set(row) != {'check', action} for row, action in zip(labels[-2:], actions, strict=True)):
        raise ValueError('expected only check or one raise at each blind')
    bb_fold, sb_fold = replies(profile, n, actions)
    return np.vstack((folds, bb_fold, folds[-2]*sb_fold))


def split(before, after, left, right):
    if not 0 <= left < right or before.shape != after.shape:
        raise ValueError('invalid snapshot pair')
    t = mass(left) / mass(right)
    window = (after-t*before)/(1.-t)
    if (not np.all(np.isfinite(window)) or window.min() < -1e-9 or window.max() > 1.+1e-9
            or np.max(window[-1]-window[-4]) > 1e-9):
        raise ValueError('inconsistent plans, phase or averaging weights')
    np.clip(window, 0., 1., out=window)
    window[-1] = np.minimum(window[-1], window[-4])
    np.testing.assert_allclose(t*before+(1.-t)*window, after, rtol=0, atol=1e-10)
    return window


def integrate(z, cards):
    live = np.ones((len(cards), 52))
    live[np.arange(len(cards))[:, None], cards] = 0
    prior, sb_check, bb_check = prepare(z[:-2], cards, live)
    _, sb_raise, bb_fold = prepare(np.stack((1.-z[-4], z[-2])), cards[:, :0], live)
    _, sb_fold, bb_raise = prepare(np.stack((z[-1], 1.-z[-3])), cards[:, :0], live)
    remain = 52-cards.shape[1]
    hands = comb(remain, 2)
    pair = hands*comb(remain-2, 2)
    w = prior.prod(1)
    at = w.sum()
    sr = w @ sb_raise[2] / hands
    facing = w @ sb_check[2] / hands
    xx = w @ joint(live, sb_check, bb_check) / pair
    bx = w @ joint(live, sb_check, bb_raise) / pair
    sf = w @ joint(live, sb_raise, bb_fold) / pair
    bf = w @ joint(live, sb_fold, bb_raise) / pair
    np.testing.assert_allclose([at, facing], [sr+facing, xx+bx], rtol=0, atol=1e-10)
    if sf > sr+1e-10 or bf > bx+1e-10:
        raise ValueError('more folds than raises')
    return np.array([at, sr, sf, facing, bx, bf, xx])/len(cards)


def measure(plan, cards):
    values = np.stack([integrate(plan, block) for block in np.array_split(cards, (len(cards)+1023)//1024)])
    counts = np.array([len(block) for block in np.array_split(cards, len(values))])
    raw = np.average(values, axis=0, weights=counts)
    at, sr, sf, facing, bx, bf, xx = raw
    def ratio(a,b):
        return float(a/b) if b > 1e-13 else None
    return dict(at=float(at), raise_sb=ratio(sr, at), fold_bb=ratio(sf, sr),
                raise_bb=ratio(bx, facing), fold_sb=ratio(bf, bx), xx=float(xx),
                uncontested=float(sf+bf), mass=raw.tolist())


def trial(n, seed, count, actions, snapshots):
    check_oracle()
    cards = draws(n, seed, count)
    old = np.zeros((n+2, 169))
    start = 0
    reports = []
    for t, path in snapshots:
        current = plans(path, n, actions)
        segment = split(old, current, start, t)
        whole = measure(current, cards)
        report = whole if start == 0 else measure(segment, cards)
        reports.append(dict(start=start+1, end=t, profile=checksum(path), whole=whole, segment=report))
        old, start = current, t
        print('BLIND_WINDOW', t, report['raise_sb'], report['fold_bb'], report['raise_bb'],
              report['fold_sb'], report['xx'], flush=True)
    return dict(seats=n, seed=None if n == 3 else seed, deals=len(cards), actions=actions, windows=reports)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--snapshot', action='append', nargs=2, required=True)
    p.add_argument('--n', type=int, choices=range(3,10), required=True)
    p.add_argument('--seed', type=int, default=62003)
    p.add_argument('--count', type=int, default=32768)
    p.add_argument('--actions', nargs=2, required=True)
    p.add_argument('--out', type=Path, required=True)
    args = p.parse_args()
    result = trial(args.n, args.seed, args.count, args.actions,
                   [(int(t), Path(path)) for t,path in args.snapshot])
    with args.out.open('x', encoding='utf8') as f:
        json.dump(result, f, allow_nan=False, indent=2)
        f.write('\n')
