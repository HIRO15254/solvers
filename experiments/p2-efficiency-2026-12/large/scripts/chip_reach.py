"""Physical-deal exposure to the half-chip policy. Full ranges, 1/1/1, equal stacks.

Report both actual play and the largest possible reach of a single seat
changing any of its PF decisions. Only the two covering players have a
postflop decision. Neither result bounds a retrained PF strategy.
"""
from argparse import ArgumentParser
import json
from pathlib import Path

import numpy as np

from absent_reach import PRIOR, append, maximum, pair_masses
from compare import COMBOS, index, rows_at
from coverage import deal_bounds
from exclusive import conditional_bound, first_opponent
from played import terminal
from screen import checksum


def branches(nodes, seats, stack):
    actors = {h: r[0] for h, r in nodes.items()}
    if not 3 <= seats <= 9 or set(actors.values()) != set(range(seats)) or stack < 40:
        raise ValueError('expected 3-9 seats and stack >= 40')
    live = [0, 1, 1] + [0]*(seats-3)
    ante = [0, 0, 1] + [0]*(seats-3)
    for h, (_, actions, _) in nodes.items():
        for action in actions:
            path = h+(action,)
            if path in nodes or path.count('fold') != seats-3:
                continue
            if f'raise-to:{stack-1}:all-in' not in path and f'raise-to:{stack-1}' not in path:
                continue
            pot, k, _, locked = terminal(path, actors, live, ante, stack)
            folded = {actors[path[:i]] for i, move in enumerate(path) if move == 'fold'}
            if locked or 2 in folded or f'raise-to:{stack}:all-in' in path:
                continue
            if k != 3 or pot < 3*(stack-1)+1 or not any(
                    actors[path[:i]] == 2 and a.endswith(':all-in') for i, a in enumerate(path)):
                raise ValueError('ambiguous one-chip terminal')
            yield path, sorted(set(range(seats))-folded-{2})


def exposure(profile, seats, stack):
    parents = [{} for _ in range(seats)]
    frontier = [{} for _ in range(seats)]
    pairs = []
    queries = []
    with index(profile) as (nodes, data):
        for path, covers in branches(nodes, seats, stack):
            own = np.ones((seats, 169))
            last = [None]*seats
            for i, a in enumerate(path):
                h = path[:i]
                s, actions, offset = nodes[h]
                slot = actions.index(a)
                own[s] *= rows_at(data, offset, len(actions))[slot::len(actions)]
                if s in covers:
                    parents[s][h] = last[s]
                    last[s] = (h, slot)
            weights = own * COMBOS
            subsets = deal_bounds(weights)
            first = first_opponent(weights)
            remaining = subsets[-1 - sum(1 << s for s in [*covers, 2])]
            for seat, other in [covers, covers[::-1]]:
                bound = conditional_bound(seat, first, subsets, subsets[-1-(1 << seat)])
                pairs.append((own[other], own[2]))
                queries.append((seat, own[seat], last[seat], remaining, bound))
    fixed = np.zeros(seats)
    joint = 0.
    if pairs:
        masses = pair_masses(*(np.stack(v) for v in zip(*pairs)))
        for j, (pair, (seat, current, edge, folded, upper)) in enumerate(zip(masses, queries, strict=True)):
            bound = np.minimum(upper, pair * folded * (1+1e-12))
            value = float(PRIOR @ (current*bound))
            fixed[seat] += value
            if j % 2:
                joint += min(previous, value)
            else:
                previous = value
            append(frontier[seat], *edge, bound)
    rows = []
    for s in range(seats):
        any_play = maximum(frontier[s], parents[s])
        on_path = min(1., float(fixed[s]))
        if not 0. <= on_path <= any_play + 1e-12 or any_play > 1+1e-12:
            raise ValueError('invalid exposure bound')
        rows.append(dict(seat=s, fixed=on_path, any=any_play, post_gain=on_path*.5,
                         with_pf_change=any_play*.5))
    return dict(profile=checksum(profile), seats=seats, stack=stack, count=len(queries)//2,
                joint_upper=min(1., joint), rows=rows)


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('profile', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--seats', type=int, required=True)
    p.add_argument('--stack', type=int, default=150)
    args = p.parse_args()
    answer = exposure(args.profile, args.seats, args.stack)
    with args.output.open('x', encoding='utf8') as f:
        json.dump(answer, f, indent=2, allow_nan=False)
        f.write('\n')
    print('CHIP_EXPOSURE', args.output.name, answer['count'], answer['joint_upper'],
          max(row['with_pf_change'] for row in answer['rows']))
