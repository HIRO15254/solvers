"""Paired, longer visit-clock comparison with the last affordable PF snapshot."""
import argparse
import json
import os
from pathlib import Path

import psutil

from clock_game import save
from extend_pair import measure
from panel import grade, gap
from screen import checksum
from window_game import fixture, train
from window_panel import game


def snapshots(folder, t):
    points = {}
    with (folder / 'train.log').open('rb') as f:
        for line in f:
            if line.startswith(b'COMPUTE '):
                x = json.loads(line[8:])
                if x['phase'] == 2 and x['save']:
                    points[x['t']] = x['s']
    if t not in points or any(b <= a for a, b in zip(points.values(), list(points.values())[1:])):
        raise ValueError('incomplete or unordered telemetry')
    return points


def run(a):
    if a.length < 64 or a.length % 16:
        raise ValueError('expected at least 64 iterations, divisible by 16')
    a.folder.mkdir()
    cfg = a.folder / 'input.toml'
    cfg.write_text(fixture(a.length), encoding='utf8', newline='\n')
    checkpoint = a.bank / 'run/checkpoint.mwckpt'
    ref = a.bank / '2-512.json'
    bank = json.loads((a.bank / 'second.json').read_bytes())
    if game(cfg) != game(a.bank / 'input.toml') or any(checksum(p) != bank[k] for p, k in
            [(ref, 'reference'), (checkpoint, 'checkpoint'), (a.bank / 'input.toml', 'input')]):
        raise ValueError('different bank')
    result = dict(seed=a.seed, eval_seed=a.seed + 39000, threads=3, config=checksum(cfg),
                  checkpoint=bank['checkpoint'], panel=checksum(a.panel), panel_seed=40139,
                  length=a.length, arms={})
    clocks = {}
    out = a.folder / 'result.json'
    for key, binary in [('candidate', a.candidate), ('base', a.control)]:
        if psutil.virtual_memory().available < 6300 * 2**20 or (a.folder / 'STOP').exists():
            raise SystemExit('stopped before next arm')
        folder = a.folder / key
        arm = train(binary, folder, cfg, a.seed, result['eval_seed'], 1, a.length, 3)
        clocks[key] = snapshots(folder, a.length)
        arm.update(binary=checksum(binary), clock=clocks[key])
        result['arms'][key] = arm
        save(out, result)
        print('HOLD_CLOCK', key, arm['points'][-1], flush=True)
    left, right = result['arms'].values()
    if left['first'] != right['first'] or left['last'] == right['last']:
        raise ValueError('unpaired first pass or ineffective change')
    budget = clocks['base'][a.length]
    result['budget'] = budget
    # Use the two surrounding snapshots: no linear interpolation of strategies.
    entries, paths = [], []
    for key, clock in clocks.items():
        before = max(t for t, seconds in clock.items() if seconds <= budget)
        after = min((t for t, seconds in clock.items() if seconds >= budget), default=None)
        for t in sorted({before, after, a.length} - {None}):
            path = a.folder / key / f'2-{t}.json'
            paths.append(path)
            entries.append(dict(method=key, iteration=t, profile=checksum(path), seconds=clock[t],
                                affordable=t == before, endpoint=t == a.length))
    os.environ['PANEL_VERIFY_FIRST'] = '1'
    x, y, *scores = grade(a.panel, checkpoint, [ref, *paths], ['--seed', '40139', '--eval-boards', '64'])
    if gap(x, y) != 0.:
        raise ValueError('failed reference replay')
    result.update(reference=measure(x), scores=entries)
    for entry, score in zip(entries, scores, strict=True):
        entry.update(measure(score))
    save(out, result)
    print('HOLD_COMPLETE', entries, flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for key in ('control', 'candidate', 'panel', 'bank', 'folder'):
        p.add_argument(key, type=Path)
    p.add_argument('--seed', type=int, default=486)
    p.add_argument('--length', type=int, default=128)
    run(p.parse_args())
