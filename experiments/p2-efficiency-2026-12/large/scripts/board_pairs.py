"""Balance complementary HU draws using only card or checkdown information."""
import argparse
import json
from pathlib import Path

import numpy as np

from board_contrast import live
from board_fit import estimates, inputs


def distribute(index, signals):
    # Each member of a random pair goes to a different side. Choose signs
    # together; either side then has the same inclusion probability per board.
    n = index.shape[1]
    a, b = index[::2], index[1::2]
    diff = signals[a] - signals[b]
    initial = diff.sum(axis=1)
    # Start from the random assignment; never accept an increase. A second
    # sweep can revisit a pair that was nearly neutral before the later swaps.
    current = initial.copy()
    flipped = np.zeros_like(a, dtype=bool)
    for _ in range(2):
        for i in range(n):
            step = diff[:, i]
            # ||u - 2v||² < ||u||² iff u·v > ||v||².
            swap = np.einsum('ij,ij->i', current-step, step) > 0.
            current[swap] -= 2.*step[swap]
            step[swap] *= -1.
            flipped[swap, i] ^= True
    parts = np.empty_like(index)
    parts[::2] = np.where(flipped, b, a)
    parts[1::2] = np.where(flipped, a, b)
    checked = (signals[parts[::2]] - signals[parts[1::2]]).sum(axis=1)
    if (not np.allclose(checked, current, rtol=1.e-11, atol=1.e-11)
            or np.any((checked**2).sum(axis=1) > (initial**2).sum(axis=1) + 1.e-9)
            or not np.array_equal(np.sort(parts, axis=None), np.arange(index.size))):
        raise ValueError('invalid board allocation')
    return parts


def compare(cards, x, d, weight, cd, size, repeats, seed):
    if len(x) % (2*size) or repeats < 1:
        raise ValueError('expected paired complete groups')
    mean_x, target = x.mean(axis=0), d.mean(axis=0)
    gap = target + cd
    # Only the last two need a preliminary checkdown computation per spot.
    features = {'random': None, 'flop': live(cards, 3), 'river': live(cards, 5),
                'check': x*np.sqrt(weight), 'square': (x-mean_x)**2*np.sqrt(weight)}
    rng = np.random.default_rng(seed)
    scores = {k: np.zeros((2, 2)) for k in features}
    for _ in range(repeats):
        ix = rng.permutation(len(x)).reshape(-1, size)
        for key, values in features.items():
            idx = ix if values is None else distribute(ix, values)
            pred = estimates(x[idx], d[idx], mean_x, weight, adaptive=True)
            for j, kind in enumerate(('fit', 'leverage')):
                estimated = pred[kind]
                scores[key][j, 0] += ((estimated-target)**2).mean(axis=0) @ weight
                wrong = ((estimated+cd > 0.) != (gap > 0.)).mean(axis=0)
                scores[key][j, 1] += (wrong * abs(gap)) @ weight
    results = {}
    for name, score in scores.items():
        score /= repeats
        score[:, 0] = np.sqrt(score[:, 0])
        results[name] = score.tolist()
    return results


def one(raw, subset, proof, control):
    meta, *data = inputs(raw, subset, proof)
    ref, = [r for r in control['cases'] if all(r[k] == v for k, v in meta.items())]
    results = {}
    for n in (8, 16, 32):
        run = compare(*data, n, control['repeats'], control['seed'])
        expected = ref['scores'][str(n)]
        np.testing.assert_allclose(run['random'], [[expected[k][m] for m in ('rmse', 'loss')]
                                                   for k in ('fit', 'leverage')], rtol=0, atol=1.e-12)
        results[n] = run
        print('PAIR_DRAW', n, {k: np.round(np.divide(v, run['random']), 4).tolist()
                               for k, v in run.items() if k != 'random'})
    return dict(meta, scores=results)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('proof', type=Path)
    parser.add_argument('control', type=Path)
    parser.add_argument('--case', nargs=2, type=Path, action='append', required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    proof, control = (json.loads(p.read_bytes()) for p in (args.proof, args.control))
    cases = [one(raw, subset, proof, control) for raw, subset in args.case]
    with args.out.open('x', encoding='utf8') as out:
        json.dump(dict(cases=cases, seed=control['seed'], repeats=control['repeats']),
                  out, allow_nan=False, indent=2)
        out.write('\n')
