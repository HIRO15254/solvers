"""Select solved three-way paths for precision studies in a full-range 8-seat game."""
from argparse import ArgumentParser
import json
from pathlib import Path

import numpy as np

from screen import checksum


def select(profile, tables, exclude=None):
    data = json.loads(profile.read_bytes())
    if data['format'] != 'p2-class-profile' or set(n['actor'] for n in data['nodes']) != set(range(8)):
        raise ValueError('expected an eight-handed profile')
    nodes = {tuple(n['path']): n for n in data['nodes']}
    if len(nodes) != len(data['nodes']):
        raise ValueError('duplicate path')
    row, col = np.divmod(np.arange(169), 13)
    combos = np.where(row == col, 6, np.where(row < col, 4, 12))
    # Independent starting hands are a ranking proxy, not a traffic estimate.
    groups = {1: [], 2: [], 3: []}
    omitted = set()
    if exclude:
        prior = json.loads(exclude.read_bytes())
        omitted = {tuple(item['path']) for item in prior['picks']}
        if len(omitted) != 4 or prior['tables'] != checksum(tables) or prior['profile'] == checksum(profile):
            raise ValueError('holdout requires four previous paths, the same eligibility list and a new profile')
    with tables.open(encoding='utf8') as f:
        for line in f:
            record = json.loads(line)
            table = record['table']
            actions = tuple(record['path'])
            depth = sum(x.startswith('raise-to:') for x in actions)
            if not table or table['excess'] or depth not in groups or actions in omitted:
                continue
            w = np.ones((8, 169))
            for i, label in enumerate(actions):
                n = nodes[actions[:i]]
                w[n['actor']] *= np.asarray(n['probabilities'])[:, n['actions'].index(label)]
            if not np.isfinite(w).all() or w.min() < 0 or w.max() > 1:
                raise ValueError('invalid weights')
            reach = np.prod((w @ combos) / 1326)
            if reach > 0:
                groups[depth].append((reach, record['node'], record['active'], actions, w))
    result = []
    for depth, group in groups.items():
        group.sort(key=lambda x: (-x[0], x[1]))
        for i in range(2 if depth == 1 else 1):
            _, node, seats, path, weights = group[i]
            if len(set(seats)) != 3:
                raise ValueError('not a three-player pot')
            result.append(dict(name=f'depth{depth}-{i + 1}', node=node, seats=seats, path=path,
                               ranges=weights[seats].tolist()))
    selection = dict(profile=checksum(profile), tables=checksum(tables), picks=result)
    if exclude:
        selection['excluded'] = checksum(exclude)
    return selection


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('profile', type=Path)
    p.add_argument('tables', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--exclude', type=Path, help='use a later profile, omitting all four paths from this earlier study')
    args = p.parse_args()
    data = select(args.profile, args.tables, args.exclude)
    with args.output.open('x', encoding='utf8') as out:
        json.dump(data, out, allow_nan=False)
        out.write('\n')
