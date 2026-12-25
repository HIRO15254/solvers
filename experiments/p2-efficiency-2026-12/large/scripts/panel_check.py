"""Contrast ordered panels with the ordinary kernel on fixed PF profiles."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path


def check(path, reference):
    report = json.loads(path.read_bytes())
    if reference:
        old = json.loads(reference.read_bytes())
        for k in ('blake3', 'classes', 'nodes', 'seats', 'tables', 'covered', 'threads'):
            if old[k] != report[k]:
                raise ValueError(f'{path.name}: changed {k}')
    rows = report['rows']
    if [r['seat'] for r in rows] != list(range(report['seats'])):
        raise ValueError('seat mismatch')
    modes = sorted(set(rows[0]['order']))
    if 'A' not in modes or len(modes) < 2:
        raise ValueError('missing baseline or alternative')
    times = {k: [] for k in modes}
    for r in rows:
        order = r['order']
        if order != order[::-1] or Counter(order) != {k: 2 for k in modes}:
            raise ValueError('unbalanced order')
        if not 0 < r['checked'] <= len(report['classes'])*r['items']:
            raise ValueError('no supported terminals or duplicated results')
        for mode, t in zip(order, r['seconds'], strict=True):
            if not math.isfinite(t) or t <= 0:
                raise ValueError('unusable timer')
            times[mode].append(t)
    def pairs(xs):
        return [a+b for a,b in zip(xs[::2], xs[1::2], strict=True)]
    baseline = pairs(times['A'])
    for mode, xs in times.items():
        wins = sum(x < y for x,y in zip(pairs(xs), baseline, strict=True))
        print(path.stem, mode, f'{sum(xs):.6f}s', f'{sum(xs)/sum(baseline):.4f}', f'{wins}/{len(rows)}')
    return {k: (sum(xs)/sum(baseline), sum(x < y for x,y in zip(pairs(xs), baseline, strict=True)))
            for k, xs in times.items() if k != 'A'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--holdout', action='store_true')
    parser.add_argument('--auto', action='store_true', help='Use the compiler-vectorized 8/16-column comparison')
    args = parser.parse_args()
    prefix = 'auto-panel' if args.auto else 'panel'
    for tag in ('3', '4', '8'):
        path = args.root/f'{prefix}-{tag}.json'
        result = check(path, args.root/f'plane-replay-{tag}.json')
        if args.auto and tag != '8':
            solve = json.loads(path.read_bytes())['solve']
            if not solve['pf'] or len(solve['checkpoints']) != 3:
                raise ValueError('incomplete solve comparison')
    best = min(result, key=lambda k: result[k][0])
    print('selected by 8-player trial snapshot:', best)
    if args.holdout:
        file = args.root/f'{prefix}-std.json'
        other = check(file, args.root/'panel-std.json' if args.auto else None)
        if best not in other:
            raise ValueError('holdout did not test the selected layout')
        hold = json.loads(file.read_bytes())
        source = json.loads((args.root/f'{prefix}-8.json').read_bytes())
        if (hold['nodes'] != source['nodes'] or hold['tables'] != source['tables']
                or hold['covered'] == source['covered'] or hold['seats'] != 8):
            raise ValueError('missing second workload on the same tree')
        for label, numbers in (('trial', result), ('standard', other)):
            ratio, wins = numbers[best]
            print(label, best, 'beat baseline' if ratio < 1 else 'slower or tied', wins, 'seats faster')


if __name__ == '__main__':
    main()
