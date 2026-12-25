"""Reach-weighted probe/corrector diagnostics, independent marginal classes."""
from argparse import ArgumentParser
from contextlib import ExitStack
import json
from pathlib import Path

import numpy as np

from compare import COMBOS, Document
from implicit_step import implicit
from screen import checksum


def measure(paths, seats):
    if not 2 <= seats <= 9:
        raise ValueError('invalid number of players')
    initial = np.array(COMBOS, dtype=float)/sum(COMBOS)
    by_seat = np.zeros((seats, 8))
    by_stage = np.zeros((4, 8))
    stack = []
    visited = 0
    with ExitStack() as ctx:
        sets = [Document(ctx.enter_context(p.open(encoding='utf8'))).nodes() for p in paths]
        for x, y, z, dest in zip(*sets, strict=True):
            if any(q[k] != x[k] for q in (y, z, dest) for k in ('path', 'actor', 'actions')):
                raise ValueError('misaligned decisions')
            path, seat = x['path'], x['actor']
            while stack and len(stack) > len(path):
                stack.pop()
            if len(path) != len(stack) or (not path and visited):
                raise ValueError('expected a single tree in depth-first order')
            if path:
                prefix, actor, weights, actions, rows, taken = stack[-1]
                if prefix != path[:-1] or path[-1] in taken:
                    raise ValueError('expected each edge once, after its prefix')
                taken.add(path[-1])
                reach = weights.copy()
                reach[actor] = weights[actor] * rows[:, actions.index(path[-1])]
            else:
                reach = [initial]*seats
            current, probe, final, proposal = [np.array(r['probabilities']) for r in (x, y, z, dest)]
            predicted, _, t = implicit(current, probe, final)
            if not np.array_equal(predicted, proposal):
                raise ValueError('different implicit profile')
            stack.append((path, seat, reach, x['actions'], current, set()))
            mass = reach[seat]*np.prod([r.sum() for j, r in enumerate(reach) if j != seat])
            t = t[:, 0]
            def distance(a, b):
                return .5*np.abs(a-b).sum(1) @ mass
            row = [mass.sum(), t @ mass, mass[t == 0].sum(), mass[t == 1].sum(),
                   distance(current, probe), distance(current, final), distance(current, proposal),
                   distance(final, proposal)]
            by_seat[seat] += row
            by_stage[min(3, sum(a.startswith('raise-to:') for a in path))] += row
            visited += 1
    if not visited or not np.allclose(by_stage.sum(0), by_seat.sum(0), rtol=1e-12, atol=1e-14):
        raise ValueError('inconsistent decomposition')
    return dict(profiles=[checksum(p) for p in paths], nodes=visited, seats=by_seat.tolist(),
                stages=by_stage.tolist(), keys=['mass', 'step', 'zero', 'one', 'probe', 'corrector',
                                               'implicit', 'from_corrector'])


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('profiles', type=Path, nargs=4, help='base, probe, corrector, implicit')
    parser.add_argument('--seats', type=int, required=True)
    parser.add_argument('--out', type=Path, required=True)
    a = parser.parse_args()
    summary = measure(a.profiles, a.seats)
    with a.out.open('x', encoding='utf8') as out:
        json.dump(summary, out, allow_nan=False, indent=2)
        out.write('\n')
