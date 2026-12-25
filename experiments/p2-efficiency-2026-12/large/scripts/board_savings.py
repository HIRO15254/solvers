"""Screen reduced HU traversal counts, charging for candidate checkdowns separately."""
import argparse
import json
import subprocess
from pathlib import Path

import numpy as np

from board_contrast import live
from board_fit import estimates, inputs
from board_pairs import distribute
from compare import COMBOS


def measurements(x, d, weight, cd, mean_x, target, groups):
    predicted = estimates(x[groups], d[groups], mean_x, weight, adaptive=True)
    gap = target + cd
    result = []
    for name in ('fit', 'leverage'):
        v = predicted[name]
        loss = np.maximum(gap, 0.) - gap*(cd + v > 0.)
        result.append([((v-target)**2).mean(axis=0) @ weight, loss.mean(axis=0) @ weight])
    return np.asarray(result)


def margins(executable, cards):
    source = ''.join(' '.join(row)+'\n' for row in cards)
    output = subprocess.run([str(executable.resolve())], input=source, capture_output=True,
                            text=True, check=True).stdout
    counts, differences = np.asarray([json.loads(line) for line in output.splitlines()]).transpose(1, 0, 2)
    np.testing.assert_allclose(live(cards, 5), counts / COMBOS * (1326/1081) - 1., rtol=0, atol=1.e-14)
    if np.any(abs(differences) > 990*counts) or np.any(differences.sum(axis=1)):
        raise ValueError('inconsistent showdown')
    return differences / COMBOS / 990.


def trial(data, size, seed, repeats, proxy=None):
    cards, x, d, weight, cd = data
    if len(x) % (2*size) or repeats < 1:
        raise ValueError('require complete paired draws')
    mean_x, target = x.mean(axis=0), d.mean(axis=0)
    signals = {'river': live(cards, 5)}
    if proxy is None:
        signals['square'] = (x-mean_x)**2*np.sqrt(weight)
    rng = np.random.default_rng(seed)
    rows = {}
    budgets = sorted({size, size*15//16, size*7//8, size*3//4})
    for _ in range(repeats):
        ix = rng.permutation(len(x)).reshape(-1, size)
        for used in budgets:
            cut = ix[:, :used]
            # Retain the identical candidate pool in both partition tests.
            # Remap to local indices for the exact two-way coverage check.
            ids = np.arange(cut.size).reshape(cut.shape)
            base = cut.ravel()
            if proxy is None:
                features = {name: values[base] for name, values in signals.items()}
            else:
                # No other boards, PF, reach or opponent-specific payoffs.
                hands = proxy[base].reshape(-1, 2*used, 169)
                centered = (hands - hands.mean(axis=1, keepdims=True)).reshape(-1, 169)
                features = {'river': signals['river'][base], 'strength': hands.reshape(-1, 169),
                            'spread': centered**2, 'absolute': abs(centered)}
            for mode, signal in [('random', None), *features.items()]:
                deal = cut if signal is None else base[distribute(ids, signal)]
                score = measurements(x, d, weight, cd, mean_x, target, deal)
                key = f'{mode}_{used}'
                if key not in rows:
                    rows[key] = np.zeros_like(score)
                rows[key] += score
    for key, item in rows.items():
        item /= repeats
        item[:, 0] = np.sqrt(item[:, 0])
        rows[key] = item.tolist()
    return rows


def screen(raw, subset, proof, control, executable=None):
    meta, *data = inputs(raw, subset, proof)
    ref, = [r for r in control['cases'] if all(r[k] == v for k, v in meta.items())]
    result = {}
    proxy = margins(executable, data[0]) if executable else None
    for n in (8, 16, 32):
        scores = trial(data, n, control['seed'], control['repeats'], proxy)
        expected = ref['scores'][str(n)]
        if executable:
            for key, value in scores.items():
                if key.startswith(('random_', 'river_')):
                    np.testing.assert_allclose(value, expected[key], atol=1.e-12, rtol=0)
        else:
            for mode in ('random', 'river', 'square'):
                np.testing.assert_allclose(scores[f'{mode}_{n}'], expected[mode], atol=1.e-12, rtol=0)
        result[n] = scores
        baseline = scores[f'random_{n}'][0]
        print('DRAW_COST', n, {k: np.round(np.divide(v[1], baseline), 4).tolist()
                                for k, v in scores.items() if k.startswith('spread_' if executable else 'square_')})
    return dict(meta, scores=result)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('proof', type=Path)
    parser.add_argument('control', type=Path)
    parser.add_argument('--proxy', type=Path, help='board_proxy executable; use savings output as control')
    parser.add_argument('--case', nargs=2, type=Path, action='append', required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    proof, control = (json.loads(p.read_bytes()) for p in (args.proof, args.control))
    cases = [screen(raw, subset, proof, control, args.proxy) for raw, subset in args.case]
    with args.out.open('x', encoding='utf8') as out:
        json.dump(dict(cases=cases, seed=control['seed'], repeats=control['repeats']),
                  out, allow_nan=False, indent=2)
        out.write('\n')
