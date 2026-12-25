"""Cross-fit HU leaf allocation on frozen solver states. This does not measure convergence.

For each of two independent board sets, estimate variance of the eight-board
control residual and allocate the next sample. Test that allocation only on
the other set. Never change the solver's evaluation to fit the allocation.
"""
from argparse import ArgumentParser
from collections import Counter
import heapq
import json
import math
import os
from pathlib import Path
import subprocess

from panel import gap
from screen import checksum


def sweep(binary, state, policy, seed):
    env = dict(os.environ, PILOT_HU='1', PANEL_PF=str(policy.resolve()), PANEL_VERIFY_FIRST='1')
    res = subprocess.run([binary, 'evaluate', state, '--seed', str(seed), '--eval-boards', '128'],
                         env=env, stderr=subprocess.PIPE, stdout=subprocess.DEVNULL)
    if res.returncode:
        raise ValueError(res.stderr.decode(errors='replace')[-700:])
    grades, current, copies = [], {}, []
    for line in res.stderr.splitlines():
        if line.startswith(b'PILOT '):
            _, z, actor, cost, pot, mass, noise = line.split()
            key = int(z), int(actor)
            row = int(cost), int(pot), float(mass), float(noise)
            if key in current or any(v < 0 or not math.isfinite(v) for v in row):
                raise ValueError('invalid sample')
            current[key] = row
        if line.startswith(b'PANEL '):
            grades.append(json.loads(line[6:])['evaluation'])
            copies.append(current)
            current = {}
    if len(grades) != 2 or not copies[0] or copies[0] != copies[1] or current or gap(*grades) != 0:
        raise ValueError('stored strategy did not reproduce the observations')
    data = {}
    for (z, p), (cost, pot, mass, noise) in sorted(copies[0].items()):
        item = data.setdefault(z, dict(cost=cost, weight=0, seats={}))
        if item['cost'] != cost:
            raise ValueError('inconsistent HU geometry')
        item['weight'] = max(item['weight'], pot * mass)
        item['seats'][p] = noise
    return data, grades[0]['nash_conv'] / len(grades[0]['seats'])


def allocation(data, mode, top):
    # Costs are in subtree node visits per eight-board block, per active seat.
    # Both seats always receive the same number of boards at a given leaf.
    costs = {z: x['cost'] * len(x['seats']) for z, x in data.items()}
    counts = {z: 2 if mode == 'uniform' else 1 for z in data}
    budget = 2 * sum(costs.values())
    used = counts[next(iter(data))] * sum(costs.values())
    scores = {z: sum(x['seats'].values()) if mode == 'pilot' else x['weight'] ** 2 for z, x in data.items()}
    heap = []

    def offer(z):
        n = counts[z]
        if n < top and scores[z] > 0:
            heapq.heappush(heap, (-scores[z] / (n * (n + 1) * costs[z]), z))

    if mode != 'uniform':
        for z in data:
            offer(z)
    while heap and used < budget:
        _, z = heapq.heappop(heap)
        if used + costs[z] <= budget:
            used += costs[z]
            counts[z] += 1
            offer(z)
    assert used == sum(counts[z] * costs[z] for z in data) <= budget
    return counts, used/budget


def test(pilot, other, mode, top):
    counts, work = allocation(pilot, mode, top)
    if pilot.keys() != other.keys() or any(pilot[z]['cost'] != r['cost'] or pilot[z]['weight'] != r['weight']
                                           or pilot[z]['seats'].keys() != r['seats'].keys() for z, r in other.items()):
        raise ValueError('underlying reach or game differs')
    values = [v / counts[z] for z, r in other.items() for v in r['seats'].values()]
    return dict(mode=mode, max_boards=top*8, work=work, total=sum(values), largest=max(values),
                counts=dict(sorted(Counter(8 * n for n in counts.values()).items())))


def main(a):
    checkpoint = a.bank/'run/checkpoint.mwckpt'
    policy = a.bank/f'2-{a.t}.json'
    seeds = [12411, 12412]
    report = dict(binary=checksum(a.binary), checkpoint=checksum(checkpoint), policy=checksum(policy),
                  boards=128, seeds=seeds, rows=[])
    samples = [sweep(a.binary, checkpoint, policy, seed) for seed in seeds]
    for i, (pilot, conv) in enumerate(samples):
        other = samples[1-i][0]
        results = [test(pilot, other, 'uniform', 2)]
        for top in (4, 8):
            for mode in ('exposure', 'pilot'):
                results.append(test(pilot, other, mode, top))
        report['rows'].append(dict(pilot=seeds[i], conv=conv, leaves=len(pilot), results=results))
        print('HU_BLOCKS', a.bank.name, seeds[i], len(pilot),
              [(r['mode'], r['max_boards'], round(r['work'], 4), round(r['total']/results[0]['total'], 4),
                round(r['largest']/results[0]['largest'], 4)) for r in results], flush=True)
    with a.out.open('x', encoding='utf8') as f:
        json.dump(report, f, indent=2, allow_nan=False)
        f.write('\n')


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('binary', type=Path)
    p.add_argument('bank', type=Path)
    p.add_argument('t', type=int)
    p.add_argument('out', type=Path)
    main(p.parse_args())
