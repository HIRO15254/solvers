"""Resample an observed finite population; the exact population X mean is known.

Only the final scoring step sees the population mean of the extra play D.
This is a draw-efficiency experiment, not PF exploitability or solver timing.
"""
import argparse
import json
from pathlib import Path

import numpy as np

from paired_leaf import digest


def ratio(num, denom, floor):
    return np.divide(num, denom, where=denom > floor, out=np.zeros_like(num))


def estimates(x, d, mean_x, weight, *, adaptive=False):
    n = x.shape[1]
    mx, md = x.mean(axis=1), d.mean(axis=1)
    a = x - mx[:, None, :]
    b = d - md[:, None, :]
    xx, xd = a*a, a*b
    ss, cov = xx.sum(axis=1), xd.sum(axis=1)
    floor = 1.e-12 * n * np.maximum(ss/n + mx*mx, mean_x*mean_x)
    beta = ratio(cov, ss, floor)
    shift = mx - mean_x
    # Estimate one slope per deal batch. Sharing costs only two dot products;
    # it does not assume that the adjustment's size is the same for each hand.
    pooled = ratio(cov @ weight, ss @ weight, floor @ weight)[:, None]
    result = {'plain': md, 'fit': md - beta*shift,
              'pool': md - pooled*shift,
              'blend': md - (beta*n + pooled*8.)/(n+8.)*shift}
    if adaptive:
        # One prior based on typical variance; another based on how far
        # the known mean lies outside the center of this hand's sample.
        scale = (ss @ weight)[:, None]/(n-1)
        ridge = ratio(ss, ss+4.*scale, floor)
        local = ratio(ss, (1.+4./n)*ss + 4.*shift*shift, floor)
        for name, share in [('ridge', ridge), ('leverage', local)]:
            result[name] = md - (pooled + share*(beta-pooled))*shift
        return result
    # Removing a sample changes the centers too. Exact downdate of both sums.
    left_ss = ss[:, None, :] - xx*(n/(n-1))
    left_mx = mx[:, None, :] - a/(n-1)
    left_floor = 1.e-12 * np.maximum(left_ss + (n-1)*left_mx**2, (n-1)*mean_x**2)
    leave = ratio(cov[:, None, :] - xd*(n/(n-1)), left_ss, left_floor)
    result['omit'] = md - (leave * (x-mean_x)).mean(axis=1)
    return result


def measure(x, d, weight, cd, size, repeats, seed, *, budget=False):
    # Each pass uses every card draw exactly once. The shuffled groups are
    # paired across the estimators and are NOT independent training seeds.
    if len(x) % size or not 3 <= size < len(x) or repeats < 1:
        raise ValueError('need complete nontrivial groups')
    rng = np.random.default_rng(seed)
    mean_x, target = x.mean(axis=0), d.mean(axis=0)
    gap = cd + target
    total = {}
    for _ in range(repeats):
        ix = rng.permutation(len(x)).reshape(-1, size)
        trials = estimates(x[ix], d[ix], mean_x, weight, adaptive=budget)
        if budget:
            for used in (size*7//8, size*3//4):
                # All shorter samples are prefixes of the very same draw.
                # Only the full-size plain estimate is exactly balanced.
                short = ix[:, :used]
                fit = estimates(x[short], d[short], mean_x, weight, adaptive=True)
                trials.update({f'{k}_{used}': v for k, v in fit.items()})
        for key, pred in trials.items():
            err = pred - target
            loss = np.maximum(gap, 0.) - (cd + pred > 0.) * gap
            if not np.isfinite(err).all() or (loss < 0.).any():
                raise ValueError('invalid predictions')
            if key not in total:
                total[key] = np.zeros((3, 169))
            total[key][0] += err.mean(axis=0)
            total[key][1] += (err*err).mean(axis=0)
            total[key][2] += loss.mean(axis=0)
    rows = {}
    for key, stats in total.items():
        bias, mse, loss = stats/repeats
        rows[key] = dict(rmse=float(np.sqrt(mse @ weight)),
                         bias_rms=float(np.sqrt((bias*bias) @ weight)),
                         loss=float(loss @ weight))
    if rows['plain']['bias_rms'] > 1.e-10:
        raise ValueError('unbalanced sample')
    return rows


def inputs(raw, subset, proof):
    doc = json.loads(raw.read_bytes())
    source = digest(raw)
    case, = [q for q in proof['cases'] if q['report'] == source]
    target = json.loads(subset.read_bytes())['runs'][-1]
    row, = [r for r in target['decisions'] if r['line'] == doc['line']]
    if (case['target'] != target['source'] or row['actor'] != doc['hero'] or
            any(doc[k] != case[k] for k in ('boards', 'line', 'seats', 'eval_seed'))):
        raise ValueError('unmatched samples and decision')
    x, d = (np.asarray(doc[k], dtype=float) for k in ('x', 'residual'))
    w, cd = (np.asarray(row[k], dtype=float) for k in ('weight', 'checkdown'))
    if (x.shape != d.shape or x.shape != (doc['boards'], 169) or w.shape != (169,)
            or cd.shape != w.shape or any(not np.isfinite(v).all() for v in (x, d, w, cd))
            or w.min() < 0. or abs(w.sum()-1.) > 1.e-10):
        raise ValueError('incomplete board or hand data')
    return dict(source=source, subset=digest(subset), boards=len(x)), doc['cards'], x, d, w, cd


def evaluate(raw, subset, proof, repeats, seed, *, budget=False):
    meta, _, x, d, w, cd = inputs(raw, subset, proof)
    scores = {n: measure(x, d, w, cd, n, repeats, seed, budget=budget) for n in (8, 16, 32, 64)}
    return dict(meta, scores=scores)


def main():
    cmd = argparse.ArgumentParser(description=__doc__)
    cmd.add_argument('proof', type=Path)
    cmd.add_argument('--case', nargs=2, type=Path, action='append', required=True)
    cmd.add_argument('--seed', type=int, default=61329)
    cmd.add_argument('--repeats', type=int, default=64)
    cmd.add_argument('--budget', action='store_true', help='compare 6/8 and 7/8 with the full draw')
    cmd.add_argument('--out', type=Path, required=True)
    args = cmd.parse_args()
    proof = json.loads(args.proof.read_bytes())
    cases = [evaluate(raw, subset, proof, args.repeats, args.seed, budget=args.budget)
             for raw, subset in args.case]
    with args.out.open('x', encoding='utf8') as out:
        json.dump(dict(seed=args.seed, repeats=args.repeats, cases=cases), out, indent=2, allow_nan=False)
        out.write('\n')
    for case in cases:
        for size, group in case['scores'].items():
            print('FIT', size, [(k, round(r['rmse'], 5), round(r['loss'], 5)) for k, r in group.items()])


if __name__ == '__main__':
    main()
