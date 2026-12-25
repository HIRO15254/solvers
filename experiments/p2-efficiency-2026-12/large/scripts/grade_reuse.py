"""Measure extra PF steps with four players on a single frozen continuation."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import tomllib

from extend_reuse import measure
from panel import gap, grade
from screen import checksum


def choose(points, budget):
    if ([p['t'] for p in points] != list(range(16, 145, 16)) or
            any(b['seconds'] <= a['seconds'] for a, b in zip(points, points[1:]))):
        raise ValueError('incomplete or unordered PF trajectory')
    last = max(p['t'] for p in points if p['seconds'] <= budget)
    return last, {96, last, min(144, last + 16), 144}


def paired(study, bank, seed, control, extra, mode):
    original = json.loads(study.read_bytes())
    log = json.loads(control.read_bytes())
    extension = json.loads((extra / 'result.json').read_bytes())
    base = 'seed3+shallow+launch=8'
    check, = [r for r in original['cases'] if r['arm'] == base and r['seed'] == seed]
    _, normal = log['cases']
    if (original['game'] != 'g4deep' or not log['endpoint_only'] or normal['seed'] != seed or
            normal['arm'] != base + '+reuse=0' or extension['arm'] != base + f'+reuse={mode}' or
            extension['seed'] != seed or extension['original'] != checksum(study) or
            log['threads'] != original['threads'] or log['binary'] != extension['binary'] or
            any(normal[k] != check[k] for k in ('config', 'eval_seed', 'prefix')) or
            any(any(a[k] != b[k] for k in ('profile', 'table', 'common_table', 't'))
                for a, b in zip(normal['points'], check['points'], strict=True))):
        raise ValueError('different control, training or game')
    ctrl = control.parent / f"{seed}-{normal['arm']}"
    cfg = tomllib.loads((bank / 'input.toml').read_text(encoding='utf8'))
    if cfg['table']['players'] != 4 or cfg['solver']['stop']['check_every'] != 96:
        raise ValueError('need the independent 4-player bank')
    cfg['solver']['stop']['check_every'] = 16
    for folder, record, end in ((ctrl, normal, 96), (extra, extension, 144)):
        cfg['solver']['stop']['max_iterations'] = end
        file = folder / 'input.toml'
        if checksum(file) != record['config'] or tomllib.loads(file.read_text(encoding='utf8')) != cfg:
            raise ValueError('input not matched to bank')
    if any(normal['points'][0][k] != extension['points'][0][k] for k in ('profile','table')):
        raise ValueError('first interval differs')
    budget = normal['points'][-1]['seconds']
    last, stops = choose(extension['points'], budget)
    for folder, record in ((ctrl, normal), (extra, extension)):
        for p in record['points']:
            control_row = folder == ctrl
            if p['t'] not in ({96} if control_row else stops):
                continue
            file = folder / f"{p['t']}.json"
            if checksum(file) != p['profile']:
                raise ValueError('changed PF data')
            yield file, dict(seed=seed, control=control_row, limit=budget, t=p['t'],
                             matched=control_row or p['t'] == last, seconds=p['seconds'],
                             profile=p['profile'], updates=96 if control_row else p['t']//2 + 8)


def run(a):
    picks = [pair for seed, ctrl, ext in zip((148,149), a.controls, a.extensions, strict=True)
             for pair in paired(a.study, a.bank, seed, ctrl, ext, a.mode)]
    ref = a.bank / '2-96.json'
    ckpt = a.bank / 'run/checkpoint.mwckpt'
    os.environ['PANEL_VERIFY_FIRST'] = '1'
    result = grade(a.binary, ckpt, [ref, *(file for file, _ in picks)],
                   ['--seed', str(a.seed), '--eval-boards', '64'])
    if gap(*result[:2]) != 0:
        raise ValueError('reference replay differs')
    rows = [dict(**meta, **measure(score, 4)) for (_, meta), score in zip(picks, result[2:], strict=True)]
    return dict(binary=checksum(a.binary), checkpoint=checksum(ckpt), reference=checksum(ref),
                seed=a.seed, boards=64, stored=measure(result[0], 4), rows=rows,
                controls=[json.loads(f.read_bytes())['cases'][1] for f in a.controls],
                extensions=[json.loads((f/'result.json').read_bytes()) for f in a.extensions])


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('binary', type=Path)
    p.add_argument('study', type=Path)
    p.add_argument('bank', type=Path)
    p.add_argument('--controls', type=Path, nargs=2, required=True)
    p.add_argument('--extensions', type=Path, nargs=2, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--seed', type=int, default=12875)
    p.add_argument('--mode', type=int, choices=(1,3,4,5), default=1)
    args = p.parse_args()
    report = run(args)
    with args.out.open('x', encoding='utf8') as f:
        json.dump(report, f, indent=2, allow_nan=False)
        f.write('\n')
    print('FOUR_GRADED', [(r['seed'], r['t'], r['conv']) for r in report['rows']])
