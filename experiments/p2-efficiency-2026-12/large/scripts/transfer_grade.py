"""Compare paired transfer runs on one independently trained HU and three-way state."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import tomllib

from launch_transfer import initial_arms
from panel import gap, grade
from screen import checksum


def collect(root, bank, arms):
    source = json.loads((root / 'transfer.json').read_bytes())
    config = tomllib.loads((bank / 'input.toml').read_text(encoding='utf8'))
    if config['solver']['stop']['check_every'] != 96:
        raise ValueError('expected an independent endpoint run')
    config['solver']['stop']['check_every'] = 16
    cases = {(c['seed'], c['arm']): c for c in source['cases']}
    seeds = sorted({seed for seed, _ in cases})
    start, warm = initial_arms(source['game'])
    # Suffixes extend the warm control; full arm names can replace the launch schedule.
    extra = [a if a.startswith('seed3+') else warm + '+' + a for a in arms]
    control_name = warm if extra else 'base'
    names = ['base', warm, *extra] if extra else ['base', start, warm]
    if len(seeds) != 2 or len(set(names)) != len(names) or start in extra:
        raise ValueError('expected two paired seeds and distinct extra variants')
    for arm in extra:
        data = json.loads((root / f'added-{arm}.json').read_bytes())
        if data['reference_binary'] != source['binary'] or data['threads'] != source['threads']:
            raise ValueError('different study')
        if sorted((c['seed'], c['arm']) for c in data['cases']) != sorted(
                (s, a) for s in seeds for a in ('base', arm)):
            raise ValueError('incomplete transfer pair')
        for case in data['cases']:
            key = case['seed'], case['arm']
            if cases.setdefault(key, case) != case:
                raise ValueError('different paired reference')
    for seed in seeds:
        control = cases[seed, control_name]
        budget = control['points'][-1]['seconds']
        for arm in names:
            case = cases[seed, arm]
            folder = root / f'{seed}-{arm}'
            cfg = folder / 'input.toml'
            if (any(case[k] != control[k] for k in ('prefix', 'config', 'eval_seed'))
                    or checksum(cfg) != case['config'] or tomllib.loads(cfg.read_text(encoding='utf8')) != config):
                raise ValueError('mismatched game, first pass or evaluation seed')
            points = case['points']
            if ([p['t'] for p in points] != list(range(16, 97, 16))
                    or any(x['seconds'] >= y['seconds'] for x, y in zip(points, points[1:]))):
                raise ValueError('incomplete or unordered trajectory')
            last = max(p['t'] for p in points if p['seconds'] <= budget)
            for point in points:
                if point['t'] not in (last, 96):
                    continue
                file = folder / f"{point['t']}.json"
                if checksum(file) != point['profile']:
                    raise ValueError('changed strategy')
                yield file, dict(seed=seed, arm=arm, t=point['t'], seconds=point['seconds'],
                                 profile=point['profile'], limit=budget, completed=point['t'] == last)


def main(a):
    os.environ['PANEL_VERIFY_FIRST'] = '1'
    picks = list(collect(a.study, a.bank, a.arms))
    checkpoint = a.bank / 'run/checkpoint.mwckpt'
    original = a.bank / '2-96.json'
    paths = [original, *(p for p, _ in picks)]
    output = grade(a.binary, checkpoint, paths, ['--seed', str(a.seed), '--eval-boards', '64'])
    if gap(*output[:2]) != 0:
        raise ValueError('checkpoint replay failed')
    n = tomllib.loads((a.bank / 'input.toml').read_text(encoding='utf8'))['table']['players']
    def measure(e):
        if len(e['seats']) != n:
            raise ValueError('different seat count')
        return dict(conv=e['nash_conv'] / n, held=e['held_nash_conv'] / n,
                    worst=max(s['gain'] for s in e['seats']), aux=e['auxiliary_nash_conv'] / n)
    rows = [dict(**meta, **measure(e)) for (_, meta), e in zip(picks, output[2:], strict=True)]
    report = dict(seed=a.seed, boards=64, binary=checksum(a.binary), checkpoint=checksum(checkpoint),
                  config=checksum(a.bank / 'input.toml'), reference=checksum(original),
                  stored=measure(output[0]), replay_error=0, rows=rows)
    with a.out.open('x', encoding='utf8') as f:
        json.dump(report, f, indent=2, allow_nan=False)
        f.write('\n')
    print('TRANSFER_GRADED', len(rows), a.out, flush=True)


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('binary', type=Path)
    p.add_argument('study', type=Path)
    p.add_argument('bank', type=Path)
    p.add_argument('arms', nargs='*', help='suffixes or full seed3+ arms; omit to compare the initial launch study')
    p.add_argument('--seed', type=int, default=12497)
    p.add_argument('--out', type=Path, required=True)
    main(p.parse_args())
