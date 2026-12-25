"""Compare a second-pass training change with completed width-one controls."""
import argparse
import json
import os
from pathlib import Path

import psutil

from extend_pair import measure
from panel import grade, gap
from screen import checksum
from window_game import train
from window_panel import game


def save(path, result):
    tmp = path.with_suffix('.part')
    tmp.write_text(json.dumps(result, indent=2, allow_nan=False) + '\n', encoding='utf8')
    tmp.replace(path)


def run(a):
    cfg = a.control / 'input.toml'
    source = a.control / 'result.json'
    control = json.loads(source.read_bytes())
    bank = json.loads((a.bank / 'second.json').read_bytes())
    prev = json.loads(a.graded.read_bytes())
    ref = a.bank / '2-512.json'
    checkpoint = a.bank / 'run/checkpoint.mwckpt'
    files = [(cfg, control['config']), (source, prev['source']), (a.panel, prev['binary']),
             (ref, bank['reference']), (checkpoint, bank['checkpoint']), (a.bank / 'input.toml', bank['input'])]
    if (any(checksum(p) != h for p, h in files) or prev['checkpoint'] != bank['checkpoint']
            or game(cfg) != game(a.bank / 'input.toml')):
        raise ValueError('control or bank changed')
    result = dict(control=checksum(source), graded=checksum(a.graded), binary=checksum(a.binary),
                  threads=control['threads'], seed=prev['seed'], boards=prev['boards'], cases=[])
    out = a.folder / 'result.json'
    a.folder.mkdir(exist_ok=True)
    completed = json.loads(out.read_bytes()) if out.exists() else None
    if completed:
        if 'reference' in completed or any(completed[k] != v for k, v in result.items() if k != 'cases'):
            raise ValueError('already complete or inputs changed')
    paths = []
    for i, case in enumerate(control['cases']):
        seed = case['seed']
        base, = (p for p in case['arms'] if p['width'] == 1)
        old, = (p for p in prev['cases'] if p['training_seed'] == seed and p['width'] == 1)
        t = base['points'][-1]['iteration']
        if old['profile'] != base['last'] or old['t'] != t:
            raise ValueError('unmatched control')
        folder = a.folder / str(seed)
        if completed and i < len(completed['cases']):
            row = completed['cases'][i]
            if row['seed'] != seed:
                raise ValueError('mismatched seed')
            arm = row['candidate']
        else:
            if psutil.virtual_memory().available < 6100 * 2**20 or (a.folder / 'STOP').exists():
                raise SystemExit('stopped before next pair')
            arm = train(a.binary, folder, cfg, seed, case['eval_seed'], 1, t, control['threads'])
        path = folder / f'2-{t}.json'
        if (base['first'] != arm['first'] or base['last'] == arm['last']
                or checksum(folder / '1-8.json') != base['first'] or checksum(path) != arm['last']):
            raise ValueError('changed first pass or missing treatment')
        result['cases'].append(dict(seed=seed, baseline=base, candidate=arm, common_control=old))
        paths.append(path)
        save(out, result)
        print('CLOCK_ARM', seed, arm['points'][-1], flush=True)
    os.environ['PANEL_VERIFY_FIRST'] = '1'
    x, y, *scores = grade(a.panel, checkpoint, [ref, *paths],
                          ['--seed', str(prev['seed']), '--eval-boards', str(prev['boards'])])
    if gap(x, y) != 0 or prev['reference'] != measure(x):
        raise ValueError('reference differed on repeat')
    result['reference'] = measure(x)
    for case, score in zip(result['cases'], scores, strict=True):
        case['common_candidate'] = measure(score)
    save(out, result)
    print('CLOCK_COMPLETE', flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('binary', 'panel', 'control', 'graded', 'bank', 'folder'):
        p.add_argument(name, type=Path)
    run(p.parse_args())
