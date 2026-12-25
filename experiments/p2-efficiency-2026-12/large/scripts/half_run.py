"""Compare HU deal counts or discount schedules with an intact first pass."""
import argparse
import json
import os
from pathlib import Path

import psutil

from clock_game import save
from clock_hold import snapshots
from extend_pair import measure
from panel import grade, gap
from screen import checksum
from window_game import fixture, train
from window_panel import game


def run(a):
    reference = json.loads((a.previous / 'result.json').read_bytes())
    base = reference['arms']['base']
    length = a.length
    if reference['length'] != 128 or length % 16 or length < 128:
        raise ValueError('expected 128 update control and a multiple of 16')
    if set(a.arms) & {'coverage', 'internal'} and (len(a.arms) != 1 or length != reference['length']):
        raise ValueError('separate build with unchanged PF schedule required')
    cfg = a.previous / 'input.toml'
    bank, pf = a.bank / 'run/checkpoint.mwckpt', a.bank / '2-512.json'
    if (checksum(a.panel) != reference['panel'] or checksum(cfg) != reference['config']
            or checksum(bank) != reference['checkpoint'] or reference['threads'] != 3
            or checksum(a.previous / 'base/2-128.json') != base['last']):
        raise ValueError('different control, input or continuation')
    a.out.mkdir()
    new = a.out / 'input.toml'
    new.write_text(fixture(length), encoding='utf8', newline='\n')
    if game(new) != game(cfg) or game(new) != game(a.bank / 'input.toml'):
        raise ValueError('different tree')
    doc = dict(previous=checksum(a.previous / 'result.json'), binary=checksum(a.binary),
               config=checksum(new), seed=reference['seed'], eval_seed=reference['eval_seed'],
               threads=3, length=length, arms={}, control=base['points'][-1], budget=reference['budget'])
    out = a.out / 'result.json'
    files = [pf, a.previous / 'base/2-128.json']
    entries = []
    for label in a.arms:
        if psutil.virtual_memory().available < 6500*2**20 or (a.out / 'STOP').exists():
            raise SystemExit('stopped before next arm')
        folder = a.out / label
        os.environ['RETAIN_NEGATIVE'] = {'clock': 'true', 'plain': 'false'}.get(label, label)
        arm = train(a.binary, folder, new, reference['seed'], reference['eval_seed'], 1, length, 3)
        if arm['first'] != base['first'] or arm['last'] == base['last']:
            raise ValueError('first pass changed or no new strategy')
        arm['clock'] = clock = snapshots(folder, length)
        t = max(t for t in clock if clock[t] <= doc['budget'])
        for iteration in sorted({t, length}):
            files.append(folder / f'2-{iteration}.json')
            entries.append(dict(method=label, iteration=iteration, seconds=clock[iteration],
                                affordable=t == iteration, profile=checksum(files[-1])))
        doc['arms'][label] = arm
        save(out, doc)
        print('HALF_ARM', label, arm['points'][-1], flush=True)
    os.environ['PANEL_VERIFY_FIRST'] = '1'
    x, y, old, *scores = grade(a.panel, bank, files, ['--seed', str(reference['panel_seed']), '--eval-boards', '64'])
    baseline, = (s for s in reference['scores'] if s['method'] == 'base')
    if (gap(x, y) or measure(x) != reference['reference']
            or any(baseline[k] != v for k, v in measure(old).items())):
        raise ValueError('failed reference or control replay')
    for row, e in zip(entries, scores, strict=True):
        row.update(measure(e))
    doc.update(scores=entries, common=measure(old))
    save(out, doc)
    print('HALF_READY', entries, flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('binary', 'panel', 'bank', 'previous', 'out'):
        p.add_argument(name, type=Path)
    p.add_argument('--length', type=int, default=160)
    p.add_argument('--arms', choices=['clock', 'plain', 'coverage', 'internal'], nargs='+', default=['clock', 'plain'])
    run(p.parse_args())
