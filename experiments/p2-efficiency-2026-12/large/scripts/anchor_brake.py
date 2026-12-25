"""Replay the 1/4/16 policy ladder. Never inspect a future slope or grade to stop."""
from argparse import ArgumentParser
import json
from math import isfinite
from pathlib import Path
from statistics import mean

from screen import checksum


LADDER = (1, 4, 16)


def brake(gaps, steps, *, allow_recovery=False):
    if not gaps or not all(isfinite(x) and x >= 0 for x in gaps):
        raise ValueError('invalid starting gains')
    peak = max(gaps)
    previous = peak
    best = mean(gaps)
    chosen = 0
    misses = 0
    elapsed = 0.
    for i, s in enumerate(steps, 1):
        probe, corrected = s['naive'], s['gain']
        if (s['t'] != i or len(gaps) != len(probe) or len(gaps) != len(corrected)
                or not all(isfinite(x) and x >= 0 for x in probe+corrected)
                or not elapsed <= s['seconds'] < float('inf')):
            raise ValueError('invalid trajectory')
        elapsed = s['seconds']
        # Preserve the existing selection objective. A failure to beat the
        # last published candidate counts only if both directions fail.
        def better(gain):
            return mean(gain) < best and max(gain) <= peak
        misses = 0 if better(probe) or better(corrected) else misses+1
        if i in LADDER and better(corrected):
            chosen, best = i, mean(corrected)
        recovering = allow_recovery and max(corrected) < previous
        previous = max(corrected)
        if (misses >= 2 and not recovering) or i == LADDER[-1]:
            return dict(steps=i, pick=f'extra{chosen}' if chosen else 'base', seconds=elapsed)
    raise ValueError('missing observations before stop')


def replay(source, extended):
    out = []
    for path in (source, extended):
        doc = json.loads(path.read_bytes())
        for index, row in enumerate(doc['fits' if path == extended else 'cases']):
            model = row['proof' if path == extended else 'model']
            choice = brake(model['gaps'], iter(model['steps']))
            recovery = brake(model['gaps'], iter(model['steps']), allow_recovery=True)
            # Only now look at what the complete run would have done.
            if len(model['steps']) != 16:
                raise ValueError('need a full reference')
            viable = [(mean(model['gaps']), 'base')]
            for i in LADDER:
                v = model['steps'][i-1]['gain']
                if max(v) <= max(model['gaps']):
                    viable.append((mean(v), f'extra{i}'))
            full = min(viable, key=lambda item: item[0])[1]
            if path == source:
                if row['selection']['guarded'] != full:
                    raise ValueError('reference selection mismatch')
                name = row['name']
                bank = [b['scores'] for b in row['grades']]
            else:
                name = f"{row['arm']}-{row['seed']}"
                order = ['base', 'naive', 'extra1', 'extra4', 'extra16']
                if list(row['profiles']) != order:
                    raise ValueError('unexpected strategy order')
                bank = [dict(zip(order, row['own']['scores'], strict=True))]
                for other in doc['independent']:
                    if len(other['scores']) != len(order)*len(doc['fits']):
                        raise ValueError('unexpected bank size')
                    group = other['scores'][index*len(order):(index+1)*len(order)]
                    bank.append(dict(zip(order, group, strict=True)))
            grades = [[b[k] for k in ('base', choice['pick'], recovery['pick'], full)] for b in bank]
            out.append(dict(case=name, full=full, full_seconds=model['steps'][-1]['seconds'],
                            **choice, recovery=recovery, grades=grades))
    return dict(lightweight=checksum(source), regular=checksum(extended), cases=out)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    for key in ('lightweight', 'regular', 'out'):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    data = replay(args.lightweight, args.regular)
    with args.out.open('x', encoding='utf8') as f:
        json.dump(data, f, indent=2, allow_nan=False)
        f.write('\n')
