"""Forecast the next saved preflop strategy without using it to set the step.

All inputs are unrestricted cash class profiles from the same ordered tree.
Use four equally spaced snapshots of one run and two of another. The latter
must be available at the second and third times, never after the cutoff.
Weights use compare.py's independent-seat marginals, not actual card removal.
"""
from argparse import ArgumentParser
from collections import defaultdict
from contextlib import ExitStack
import json
from pathlib import Path

import numpy as np

from compare import COMBOS, Document, family, kind
from screen import checksum


PRIOR = np.asarray(COMBOS, dtype=float) / sum(COMBOS)


def aligned(files, seats):
    """Stream ordered exports; keep only the active ancestry of the middle file."""
    stack = []
    with ExitStack() as context:
        docs = [Document(context.enter_context(p.open(encoding='utf8'))).nodes() for p in files]
        for nodes in zip(*docs, strict=True):
            node = nodes[1]
            path, actor, actions = (node[k] for k in ('path', 'actor', 'actions'))
            if not 0 <= actor < seats or not actions or len(set(actions)) != len(actions):
                raise ValueError('invalid actor or actions')
            for r in nodes:
                if (r['path'], r['actor'], r['actions']) != (path, actor, actions):
                    raise ValueError('ordered tree changed')
            rows = np.asarray([r['probabilities'] for r in nodes], dtype=float)
            sums = rows.sum(axis=2, keepdims=True)
            if (rows.shape != (4, 169, len(actions)) or not np.isfinite(rows).all()
                    or rows.min() < 0 or np.max(abs(sums - 1)) > 1e-6):
                raise ValueError('invalid class rows')
            rows /= sums
            if not path:
                if stack:
                    raise ValueError('second root')
                own, raises, calls, invested = [PRIOR] * seats, 0, 0, 0
            else:
                del stack[len(path):]
                if len(stack) != len(path) or stack[-1][0] != path[:-1]:
                    raise ValueError('exports must be in preorder')
                _, parent, labels, probs, past, raises, calls, invested = stack[-1]
                col = labels.index(path[-1])
                own = past.copy()
                own[parent] = past[parent] * probs[:, col]
                act = kind(path[-1])
                if act in ('raise', 'all_in_raise'):
                    raises += 1
                    calls = 0
                if act == 'call':
                    calls += 1
                if act in ('call', 'raise', 'all_in_raise'):
                    invested |= 1 << parent
            stack.append((path, actor, actions, rows[1], own, raises, calls, invested))
            group = family(raises, calls, invested, actor, list(map(kind, actions)))
            reach = own[actor]
            for p, mass in enumerate(own):
                if p != actor:
                    reach = reach * mass.sum()
            yield group, node, rows, reach[:, None]
    if not stack:
        raise ValueError('no decisions')


def fit(g):
    """Two-variable box-constrained least squares: optimum inside or on an edge."""
    h, b = g[:2, :2], g[:2, 2]
    def edge(i, fixed):
        return float(np.clip((b[i] - h[i, 1-i] * fixed) / h[i, i], 0, 1)) if h[i, i] else 0.
    choices = [(edge(0, a), a) for a in (0., 1.)] + [(a, edge(1, a)) for a in (0., 1.)]
    if np.linalg.matrix_rank(h) == 2:
        x = np.linalg.solve(h, b)
        if np.all((0 <= x) & (x <= 1)):
            choices.append(tuple(map(float, x)))
    def objective(v):
        x = np.asarray(v)
        return x @ h @ x - 2 * x @ b
    return dict(unchanged=(0., 0.), trend=(edge(0, 0.), 0.), peer=(0., edge(1, 0.)),
                both=min(choices, key=objective))


def predict(rows, step):
    older, now, _, peer = rows
    a, b = step
    if not a and not b:
        return now
    # All rows sum to one before clipping, so at least one entry stays positive.
    out = np.maximum(now + a * (now - older) + b * (peer - now), 0.)
    out /= out.sum(axis=1, keepdims=True)
    return out


def run(series, peer, seats, dest):
    moments = defaultdict(lambda: np.zeros((3, 3)))
    for group, _, rows, w in aligned([*series[:3], peer[0]], seats):
        prev, now, target, other = rows
        v = np.stack([now-prev, other-now, target-now]).reshape(3, -1)
        moments[group] += (v.reshape(3, 169, -1) * w).reshape(3, -1) @ v.T
    models = {g: fit(m) for g, m in moments.items()}
    losses = defaultdict(lambda: defaultdict(lambda: np.zeros(3)))
    names = next(iter(models.values())).keys()
    with ExitStack() as context:
        streams = {}
        if dest:
            dest.mkdir()
            for name in names:
                if name != 'unchanged':
                    f = context.enter_context((dest / f'{name}.json').open('x', encoding='utf8'))
                    f.write('{"format":"p2-class-profile","version":1,"nodes":[')
                    streams[name] = f
        for i, (group, node, rows, w) in enumerate(aligned([*series[1:], peer[1]], seats)):
            for name, step in models[group].items():
                forecast = predict(rows, step)
                error = forecast - rows[2]
                result = [w.sum(), (w * abs(error)).sum() / 2, (w * error * error).sum()]
                for label in ('overall', group):
                    losses[label][name] += result
                if name in streams:
                    if i:
                        streams[name].write(',')
                    streams[name].write(json.dumps(dict(node, probabilities=forecast.tolist()),
                                                   separators=(',', ':'), allow_nan=False))
        for f in streams.values():
            f.write(']}')
    scores = {g: {k: dict(mass=m, tv=t/m if m else None, square=s/m if m else None)
                  for k, (m, t, s) in group.items()} for g, group in losses.items()}
    return dict(series=list(map(checksum, series)), peer=list(map(checksum, peer)), seats=seats,
                decisions=i+1, models=models, test=scores,
                outputs={k: checksum(dest/f'{k}.json') for k in streams})


def main():
    p = ArgumentParser(description=__doc__)
    p.add_argument('series', nargs=4, type=Path)
    p.add_argument('--peer', nargs=2, type=Path, required=True)
    p.add_argument('--seats', type=int, required=True, choices=range(2, 10))
    p.add_argument('--profiles', type=Path)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    result = run(a.series, a.peer, a.seats, a.profiles)
    with a.out.open('x', encoding='utf8') as f:
        json.dump(result, f, indent=2, allow_nan=False)
        f.write('\n')
    print('LEAD_SCORE', a.seats, result['decisions'], result['test']['overall'], flush=True)


if __name__ == '__main__':
    main()
