"""Select unilateral changes on pilot deals and bound them on independent deals.

The other covering player cannot observe the backraiser's cards. Charge one
chip over the whole selected shallow line even for classes left unchanged.
"""
from argparse import ArgumentParser
import json
from pathlib import Path
import subprocess

import numpy as np

from closing_showdown import estimate
from raise_ledger import allocation, prepare
from screen import checksum


def sample(binary, items, index, n, seed):
    if n < 40 or n % 40:
        raise ValueError('expected a positive multiple of 40')
    counts = allocation(items, n)
    # Last axis: played reach, checkdown profit, gain before call coverage, coverage cost.
    table = np.zeros((len(index), 169, 40, 4))
    with subprocess.Popen([binary], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as job:
        try:
            for j, (root, _, _, trial, cost, win, unresolved, _, extra, shallow) in enumerate(items):
                count = int(counts[j])
                request = dict(trial, reaches=trial['reaches'].tolist(), samples=count, seed=seed+j)
                request['by_class'] = request.pop('live')
                print(json.dumps(request, allow_nan=False), file=job.stdin, flush=True)
                scale, rows = json.loads(job.stdout.readline())
                if not rows:
                    continue
                block, hand, hits, gross = np.asarray(rows).T
                block = block.astype(int)
                hand = hand.astype(int)
                weight = scale * (40000 / count)
                reach = hits * weight
                net = trial['main'] + trial['side']
                profit = (net * reach if win else gross * weight) - cost * reach
                gain = -(net + extra - cost) * reach if unresolved and not shallow else -profit
                # Each class/block appears at most once per terminal in the replay protocol.
                table[index[root], hand, block] += np.column_stack((reach, profit, gain, reach * shallow))
        finally:
            job.stdin.close()
        if job.wait() or not np.isfinite(table).all():
            raise ValueError('failed to price 4bet decisions')
    return table


def select(pilot):
    means = pilot.mean(axis=2)
    gain = means[:, :, 2]
    fee = means[:, :, 3].sum(axis=1, keepdims=True)
    line = gain.sum(axis=1, keepdims=True) > fee
    hand = (gain > 0) & (gain.clip(min=0).sum(axis=1, keepdims=True) > fee)
    return {'all': np.ones_like(hand), 'line': np.broadcast_to(line, hand.shape), 'hand': hand}


def report(data, mask):
    lines = mask.any(axis=1)
    chosen = data[mask].sum(axis=0)
    fee = data[lines, :, :, 3].sum(axis=(0, 1))
    return dict(lines=int(lines.sum()), cells=int(mask.sum()), reach=estimate(chosen[:, 0]),
                checkdown_profit=estimate(chosen[:, 1]), fee=estimate(fee),
                deviation_floor=estimate(chosen[:, 2]-fee))


def screen(binary, profile, seats, stack, pilot, holdout, seed, independent, selections=None):
    items = list(prepare(profile, None, seats, stack))
    if min(seed, independent) < 0 or abs(seed-independent) < len(items):
        raise ValueError('overlapping or invalid seed ranges')
    keys = list(dict.fromkeys(row[0] for row in items))
    index = {root: i for i, root in enumerate(keys)}
    masks = select(sample(binary, items, index, pilot, seed))
    data = sample(binary, items, index, holdout, independent)
    result = {key: report(data, mask) for key, mask in masks.items()}
    if selections is not None:
        decisions = [dict(path=path, action=action, classes=np.flatnonzero(mask).tolist(),
                          **report(data[i:i+1], mask[None, :]))
                     for i, ((path, action), mask) in enumerate(zip(keys, masks['hand'], strict=True))]
        with selections.open('x', encoding='utf8') as out:
            json.dump(dict(profile=checksum(profile), decisions=decisions), out, allow_nan=False)
    return dict(profile=checksum(profile), binary=checksum(binary), seats=seats, stack=stack,
                pilot=pilot, holdout=holdout, seed=seed, independent=independent,
                terminals=len(items), results=result)


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    for name in ['binary', 'profile', 'output']:
        p.add_argument(name, type=Path)
    p.add_argument('--seats', type=int, required=True)
    p.add_argument('--stack', type=int, default=150)
    p.add_argument('--pilot', type=int, default=1480)
    p.add_argument('--holdout', type=int, default=12000)
    p.add_argument('--seed', type=int, required=True)
    p.add_argument('--independent', type=int, required=True)
    p.add_argument('--selections', type=Path)
    args = vars(p.parse_args())
    output = args.pop('output')
    record = screen(**args)
    with output.open('x', encoding='utf8') as f:
        json.dump(record, f, indent=2, allow_nan=False)
        f.write('\n')
    print('SCREENED', output.name, record['results'])
