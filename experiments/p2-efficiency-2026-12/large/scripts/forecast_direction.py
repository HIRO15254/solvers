"""What share of one proposed move matches subsequent training? Not an EV test."""
from argparse import ArgumentParser
from contextlib import ExitStack
import json
from pathlib import Path

import numpy as np

from compare import COMBOS, Document, seat_names
from screen import checksum


KEYS = ('mass', 'before', 'after', 'same', 'overshoot', 'opposed', 'stationary')


def signed(weights, later, base, candidate):
    delta = candidate-base
    target = later-base
    aligned = delta*target > 0
    # Count only movement up to the target as useful. Beyond it, even a
    # directionally right update starts increasing the remaining distance.
    x, y = abs(delta), abs(target)
    def total(values):
        return .5*float(weights @ values.sum(1))
    return np.array([weights.sum(), total(y), total(abs(target-delta)),
                     total(np.where(aligned, np.minimum(x, y), 0)),
                     total(np.where(aligned, np.maximum(x-y, 0), 0)),
                     total(np.where(delta*target < 0, x, 0)),
                     total(np.where(target == 0, x, 0))])


def compare(later, base, proposals, seats):
    names = seat_names(seats)
    initial = np.array(COMBOS, dtype=float)/sum(COMBOS)
    groups = np.zeros((len(proposals), seats, 4, len(KEYS)))
    stack = []
    n = 0
    with ExitStack() as ctx:
        docs = [Document(ctx.enter_context(p.open(encoding='utf8'))).nodes()
                for p in [later, base, *proposals]]
        for first, current, *alts in zip(*docs, strict=True):
            path, actor, actions = first['path'], first['actor'], first['actions']
            if any((r['path'], r['actor'], r['actions']) != (path, actor, actions)
                   for r in [current, *alts]):
                raise ValueError('different decision trees')
            while len(stack) > len(path):
                stack.pop()
            if len(stack) != len(path) or (not path and n):
                raise ValueError('expected one decision tree in pre-order')
            if not path:
                reach = [initial]*seats
            else:
                prefix, player, parent, menu, probabilities, taken = stack[-1]
                if path[:-1] != prefix or path[-1] in taken:
                    raise ValueError('detached or duplicate action')
                taken.add(path[-1])
                reach = parent.copy()
                reach[player] = parent[player]*probabilities[:, menu.index(path[-1])]
            future = np.asarray(first['probabilities'])
            old = np.asarray(current['probabilities'])
            stack.append((path, actor, reach, actions, future, set()))
            w = reach[actor]*np.prod([r.sum() for seat, r in enumerate(reach) if seat != actor])
            stage = min(3, sum(label.startswith('raise-to:') for label in path))
            for target, group in zip(alts, groups, strict=True):
                group[actor, stage] += signed(w, future, old, np.asarray(target['probabilities']))
            n += 1
    if not n or not np.allclose(groups[..., 1]-groups[..., 2],
                                 groups[..., 3]-groups[..., 4:].sum(-1), rtol=1e-10, atol=1e-14):
        raise ValueError('movement does not balance')
    return dict(future=checksum(later), base=checksum(base), rows=n, seats=names, keys=KEYS,
                proposals=[dict(profile=checksum(p), stages=g.sum(0).tolist(), seats=g.sum(1).tolist())
                           for p, g in zip(proposals, groups, strict=True)])


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('later', type=Path)
    parser.add_argument('base', type=Path)
    parser.add_argument('proposals', type=Path, nargs='+')
    parser.add_argument('--seats', type=int, required=True, choices=range(2, 10))
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    doc = compare(args.later, args.base, args.proposals, args.seats)
    with args.out.open('x', encoding='utf8') as f:
        json.dump(doc, f, allow_nan=False, indent=2)
        f.write('\n')
