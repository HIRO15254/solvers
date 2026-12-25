"""Project a candidate onto one policy's action marginals, in forward order."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np

from anchored_panel import fit, score
from compare import COMBOS
from screen import checksum, movement


def project(row, weights, target):
    """Exponential tilt, with the largest target column as the fixed gauge."""
    if np.any(row <= 0) or np.any(target <= 0) or not np.all(np.isfinite(row)):
        raise ValueError('only strictly positive profiles are supported')
    mask = np.arange(len(target)) != target.argmax()
    prob = row
    for it in range(51):
        achieved = weights @ prob
        grad = achieved - target
        error = np.max(np.abs(grad))
        if error < 1e-12:
            return prob, it, error
        # Hessian of the class-weighted log-partition, excluding one action.
        a = prob[:, mask]
        hessian = np.diag(achieved[mask]) - a.T @ (a * weights[:, None])
        direction = np.zeros_like(target)
        direction[mask] = np.linalg.solve(hessian, -grad[mask])
        step = 1. / max(1., np.max(np.abs(direction)) / 4.)
        for _ in range(30):
            trial = prob * np.exp(step * direction)
            trial /= trial.sum(axis=1)[:, None]
            if np.linalg.norm(weights @ trial - target) < np.linalg.norm(grad):
                prob = trial
                break
            step *= .5
        else:
            raise ValueError('no descending projection step')
    raise ValueError('unconverged column totals')


def balance(base, candidate, share, dest):
    """At each node transport the incoming class mix, not the old class mix."""
    started = perf_counter()
    original, other = [json.loads(p.read_bytes()) for p in (base, candidate)]
    seats = 1 + max(n['actor'] for n in original['nodes'])
    pairs = {}
    for x, y in zip(original['nodes'], other['nodes'], strict=True):
        if any(x[k] != y[k] for k in ('actor', 'actions', 'path')):
            raise ValueError('different action trees')
        pairs[tuple(x['path'])] = (x, y)
    if len(pairs) != len(original['nodes']) or not 0 <= share <= 1:
        raise ValueError('duplicate decision or invalid share')
    weights = np.array(COMBOS, dtype=float)/sum(COMBOS)
    old, new = [weights]*seats, [weights]*seats
    errors, iterations = [], []
    mass_error = []

    def visit(path):
        x, y = pairs.pop(path)
        s = x['actor']
        u, v = old[s], new[s]
        a, b = np.array(x['probabilities']), np.array(y['probabilities'])
        if a.shape != (169, len(x['actions'])) or a.shape != b.shape or np.any(a <= 0):
            raise ValueError('shape or support mismatch')
        if any(np.max(np.abs(t.sum(axis=1)-1)) > 1e-12 for t in (a, b)):
            raise ValueError('input row not normalized')
        keep, fresh = u/u.sum(), v/v.sum()
        target = (1-share)*(keep @ a) + share*(fresh @ b)
        q, steps, err = project(b, fresh, target)
        errors.append(err)
        iterations.append(steps)
        mass_error.append(np.abs(u @ a - v @ q).max())
        if np.max(np.abs(q.sum(axis=1)-1)) > 1e-12 or not np.all(q > 0):
            raise ValueError('invalid projected strategy')
        y['probabilities'] = q.tolist()
        for j, label in enumerate(x['actions']):
            child = path+(label,)
            if child in pairs:
                old[s], new[s] = u*a[:, j], v*q[:, j]
                visit(child)
        old[s], new[s] = u, v

    visit(())
    if pairs or (share == 0 and max(mass_error) > 1e-10):
        raise ValueError('incomplete walk or aggregate mismatch')
    with dest.open('x', encoding='utf8') as f:
        json.dump(other, f, allow_nan=False, separators=(',', ':'))
    return dict(share=share, nodes=len(errors), max_steps=max(iterations), error=float(max(errors)),
                flow_error=float(max(mass_error)), seconds=perf_counter()-started, profile=checksum(dest))


def main(a):
    os.environ.update(PANEL_VERIFY_FIRST='1', RAYON_NUM_THREADS='2')
    if 'PANEL_TRAINING_SEEDS' in os.environ or a.out.exists():
        raise ValueError('unexpected seed override or existing output')
    ref = json.loads(a.previous.read_bytes())
    report = dict(previous=checksum(a.previous), reader=checksum(a.reader), scorer=checksum(a.binary),
                  native_scorer=checksum(a.native), fits=[], independent=[])
    if any(ref[k] != report[k] for k in ('reader', 'scorer', 'native_scorer')):
        raise ValueError('unexpected reader, scorer or state format')
    a.first_turn = a.adaptive = a.subsets = False
    a.repair = True
    with TemporaryDirectory(dir=a.out.parent) as tmp:
        all_paths = []
        for src in a.origins:
            for case in json.loads((src/'result.json').read_bytes())['cases']:
                i = len(report['fits'])
                directory = Path(tmp)/str(i)
                row, paths, checkpoint = fit(a, src, case, directory)
                prior = ref['fits'][i]
                if any(row[k] != prior[k] for k in ('seed', 'arm', 'solution', 'config', 'profiles')):
                    raise ValueError('different anchor')
                profiles = [paths['base'], paths['extra1']]
                stats = []
                for share in (0, .5):
                    dst = directory/f'balanced-{share}.json'
                    item = balance(paths['base'], paths['extra1'], share, dst)
                    item['tv'] = movement(paths['base'], dst)['tv']
                    stats.append(item)
                    profiles.append(dst)
                os.environ['PANEL_TRAINING_SEEDS'] = f"{case['seed']}:{case['eval_seed']}"
                try:
                    own = score(a.native, checkpoint, profiles[0], profiles, prior['own']['seed'])
                finally:
                    del os.environ['PANEL_TRAINING_SEEDS']
                if own['scores'][:2] != prior['own']['scores'][:2]:
                    raise ValueError('different native scores')
                report['fits'].append(dict(seed=row['seed'], arm=row['arm'], projections=stats, own=own))
                all_paths.extend(profiles)
        if len(all_paths) != 16:
            raise ValueError('expected four anchors')
        for folder, prior in zip((a.original, a.second), ref['independent'], strict=True):
            bank = score(a.binary, folder/'run/checkpoint.mwckpt', folder/'2-512.json', all_paths, prior['seed'])
            if bank['checkpoint'] != prior['checkpoint'] or bank['control'] != prior['control']:
                raise ValueError('different common continuation')
            if any(bank['scores'][4*i:4*i+2] != prior['scores'][3*i:3*i+2] for i in range(4)):
                raise ValueError('different independent scores')
            report['independent'].append(bank)
    with a.out.open('x', encoding='utf8') as out:
        json.dump(report, out, indent=2, allow_nan=False)
        out.write('\n')


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    for key in ('binary', 'native', 'reader', 'cache', 'original', 'second', 'previous'):
        parser.add_argument(key, type=Path)
    parser.add_argument('origins', nargs=2, type=Path)
    parser.add_argument('--out', type=Path, required=True)
    main(parser.parse_args())
