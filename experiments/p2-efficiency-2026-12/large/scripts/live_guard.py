"""Recheck a frozen refresh list using the new PF only, before solving any new table."""
from argparse import ArgumentParser
import json
from pathlib import Path
import time

import numpy as np

from screen import checksum


def weights(profile, wanted):
    doc = json.loads(profile.read_bytes())
    if doc['format'] != 'p2-class-profile' or doc['version'] != 1:
        raise ValueError('wrong PF format')
    nodes = {tuple(n['path']): n for n in doc['nodes']}
    seats = {n['actor'] for n in nodes.values()}
    if len(nodes) != len(doc['nodes']) or seats != set(range(len(seats))):
        raise ValueError('bad tree')
    i, j = np.divmod(np.arange(169), 13)
    prior = np.where(i == j, 6, np.where(i < j, 4, 12))/1326
    mass = {}
    order = {}
    rows = {}
    for node, (path, active) in wanted.items():
        if path in nodes or len(set(active)) != 3 or not set(active) <= seats:
            raise ValueError('invalid three-way leaf')
        reach = np.ones((len(seats), 169))
        for k, move in enumerate(path):
            prefix = path[:k]
            if prefix not in rows:
                row = nodes[prefix]
                actor, choices = row['actor'], tuple(row['actions'])
                probs = np.asarray(row['probabilities'], dtype=np.float64)
                if (probs.shape != (169, len(choices)) or np.any(probs < 0.) or np.any(probs > 1.)
                        or not np.all(np.abs(probs.sum(axis=1)-1.) < 1e-6)):
                    raise ValueError('bad action probabilities')
                rows[prefix] = probs
                order[prefix] = actor, choices
            actor, choices = order[prefix]
            reach[actor] *= rows[prefix][:, choices.index(move)]
        # Frequency alone will miss sites where one player can deviate.
        # No blockers: this is an alert, not a bound on actual play.
        means = reach @ prior
        total = 0.
        for actor in active:
            old = means[actor]
            means[actor] = 1.
            total += means.prod()
            means[actor] = old
        mass[node] = float(total)
    return mass, order


def guard(a):
    plan = json.loads(a.manifest.read_bytes())
    if plan['tables'] != checksum(a.tables) or plan['order'] != checksum(a.order):
        raise ValueError('incorrect prior files')
    keys = json.loads(a.order.read_bytes())
    n, = [r['prefix'] for r in plan['budgets'] if r['limit'] == a.limit]
    if not 0 < n <= len(keys) or len(set(keys)) != len(keys):
        raise ValueError('no eligible prefix')
    frozen = set(keys[:n])
    with a.tables.open('rb') as f:
        wanted = {r['node']: (tuple(r['path']), tuple(r['active'])) for r in map(json.loads, f)
                  if r['node'] in frozen and r['table'] is not None and not r['table'].get('excess')}
    if wanted.keys() != frozen:
        raise ValueError('expected absolute tables for the prior selection')
    start = time.perf_counter()
    before, p = weights(a.before, wanted)
    middle = time.perf_counter()
    now, q = weights(a.now, wanted)
    if p != q:
        raise ValueError('PF history or action mismatch')
    keep = [z for z in keys[:n] if now[z] <= a.factor*before[z]]
    after = time.perf_counter()
    # If every candidate grew, refresh every table and omit the replay.
    return keep, dict(prior=n, remaining=len(keep), limit=a.limit, factor=a.factor,
                      before=checksum(a.before), now=checksum(a.now), manifest=checksum(a.manifest),
                      source_seconds=middle-start, candidate_seconds=after-middle)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    for arg in ('before','now','tables','order','manifest','out'):
        parser.add_argument(arg, type=Path)
    parser.add_argument('--limit',type=float,default=1e-4)
    parser.add_argument('--factor',type=float,default=2.)
    a = parser.parse_args()
    if not np.isfinite(a.factor) or a.factor <= 0:
        parser.error('expected a positive finite growth factor')
    chosen, info = guard(a)
    with a.out.open('x', encoding='utf8') as f:
        json.dump(chosen, f)
    info['order'] = checksum(a.out)
    print(json.dumps(info, allow_nan=False))
