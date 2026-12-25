"""Screen on two trees, then test selected schedules with unseen train/eval seeds.

Requires a separate build with search.patch. No state is ever resumed. All
reported equal-time estimates interpolate baseline observations, not policies.
"""
import argparse
import json
import math
import os
from pathlib import Path
import statistics

from screen import run, movement, checksum

CANDIDATES = ('gamma=3', 'gamma=4', 'gamma=6', 'alpha=1', 'beta=0.7', 'warm',
              'predict=0.5', 'predict=1', 'gamma=3+beta=0.7', 'gamma=3+predict=0.5')


def interpolate(points, seconds, key):
    for a, b in zip(points, points[1:]):
        if a['seconds'] <= seconds <= b['seconds']:
            f = (seconds-a['seconds']) / (b['seconds']-a['seconds'])
            return a[key] + f * (b[key]-a[key])
    return None


def assess(base, root, candidate, dest):
    point = candidate['points'][-1]
    t = point['t']
    matched = next(p for p in base['points'] if p['t'] == t)
    reference = base['points'][-1]
    other = dest / f'{t}.json'
    def distance(p):
        return movement(root / f"{reference['t']}.json", p)['tv']
    conv = interpolate(base['points'], point['seconds'], 'conv')
    held = interpolate(base['points'], point['seconds'], 'held')
    return dict(conv_ratio=point['conv']/conv if conv else None,
                held_delta=point['held']-held if held is not None else None,
                time_ratio=point['seconds']/matched['seconds'],
                conv_same_iteration=point['conv']/matched['conv'],
                distance_ratio=distance(other)/distance(root / f'{t}.json'),
                ev_delta=max(abs(u-v) for u, v in zip(point['values'], matched['values'], strict=True)),
                **movement(root / f'{t}.json', other))


def ranking(records):
    # Protect against an apparent gain on only one game. No threshold on
    # movement relative to the same (early) iteration. Held gain can be negative.
    scores = {}
    for rec in records:
        for arm, row in rec['arms'].items():
            m = row['comparison']
            if m['conv_ratio'] is None:
                continue
            value = math.log(m['conv_ratio']) + 0.25 * math.log(m['distance_ratio'])
            scores.setdefault(arm, []).append(value)
    scores = {arm: (statistics.mean(x)+max(x))/2 for arm,x in scores.items() if len(x) == len(records)}
    return sorted(scores, key=lambda name: (scores[name], name))


def save(root, report):
    temp = root / 'race.part'
    temp.write_text(json.dumps(report, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    temp.replace(root / 'race.json')


def play(binary, root, report, stage, seed, eval_seed, t, arms):
    os.environ['PROBE_EVAL_SEED'] = str(eval_seed)
    for game in ('h2', 'g3'):
        case = dict(game=game, seed=seed, eval_seed=eval_seed, t=t, stage=stage, arms={})
        report['cases'].append(case)
        for arm in ['base'] + list(arms):
            if (root / 'STOP').exists():
                raise SystemExit('stopped before next trial')
            if arm == 'base':
                baseline, source = run(binary, root, game, seed, 'base', t+96)
                case['base'] = baseline
                save(root, report)
                print('CONTROL', stage, game, seed, baseline['points'][-1]['conv'], flush=True)
            else:
                row, dest = run(binary, root, game, seed, arm, t)
                row['comparison'] = assess(baseline, source, row, dest)
                case['arms'][arm] = row
                save(root, report)
                print('TRIAL', stage, game, seed, arm, row['comparison'], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('binary', type=Path)
    parser.add_argument('root', type=Path)
    parser.add_argument('--arms', nargs='+', default=CANDIDATES)
    parser.add_argument('--seed', type=int, default=2)
    args = parser.parse_args()
    args.root.mkdir(parents=True, exist_ok=False)
    report = {'binary': checksum(args.binary), 'candidates': args.arms, 'cases': []}
    play(args.binary, args.root, report, 'screen', args.seed, 0, 64, args.arms)
    leaders = ranking(report['cases'])[:2]
    if not leaders:
        raise RuntimeError('no bracketed equal-time comparisons')
    report['selected'] = leaders
    save(args.root, report)
    print('SELECTED', leaders, flush=True)
    for i in (1, 2):
        play(args.binary, args.root, report, 'holdout', args.seed+i, args.seed+i+1000, 128,
             leaders if i == 1 else leaders[::-1])
    print('FINISHED', leaders, flush=True)


if __name__ == '__main__':
    main()
