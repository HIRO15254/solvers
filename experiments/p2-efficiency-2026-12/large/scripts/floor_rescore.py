"""Re-score the preflop regret shrink on 4,096 boards: python -B .../floor_rescore.py [--grade-only]

sparse_confirm.py rejected `temper` (all preflop regrets x 0.25 once at 1,000
iterations) with 256 evaluation boards. floor_panel.py showed that 256 boards
cannot resolve even a doubling of the iterations. The same forks, training
boards and seeds are scored again here on 4,096 boards at 1,500 and 2,000.

Decided before these runs. Primary: nash at 2,000, temper minus native, 95%
interval over six seeds (mean of three trees each) below zero. Safety: the held
interval must not lie above zero. These seeds were already used to look at
temper, so a pass only earns a replication on new training seeds.
"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import subprocess
import sys

import numpy as np

import floor_panel as floor
from beta_panel import CACHE, save
from sparse_confirm import SEEDS
from sparse_panel import TEMPER
from switch_panel import GAMES, digest

DATES = (1500, 2000)
BOARDS = 4096
ARMS = {'native': 1., 'temper': TEMPER}


def base(game, seed, arm):
    return floor.RUN/f'rescore-{game}-{seed}-{arm}'


def read(game, seed, arm):
    with base(game, seed, arm).with_suffix('.jsonl').open('rb') as f:
        rows = list(map(json.loads, f))
    assert [(r['t'], r['judge'], r['game'], r['seed'], r['arm']) for r in rows] == [
        (t, 'native', game, seed, arm) for t in DATES]
    return rows


def launch(game, pair, arm):
    seed, ev = pair
    root = base(game, seed, arm)
    path, state = floor.RUN/f'{game}-{DATES[-1]}.toml', floor.STATES/f'{game}-{seed}.state'
    data, log, meta = (root.with_suffix(s) for s in ('.jsonl', '.log', '.json'))
    expect = dict(binary=digest(floor.BIN), config=digest(path), state=digest(state), ev=ev+floor.SHIFT, arm=arm)
    if meta.exists():
        prior = json.loads(meta.read_bytes())
        if prior['run'] == expect and prior['data'] == digest(data):
            return
    env = dict(os.environ, RANK_GAME=game, ORDERED_JUDGE='ordered', SPARSE_ARM=arm, SPARSE_TEMPER=str(ARMS[arm]),
               SPARSE_SHIFT=str(floor.SHIFT), SPARSE_DATES=' '.join(map(str, DATES)), SWITCH_STATE=str(state),
               FLOOR_BOARDS=str(BOARDS))
    env.pop('RANK_TRAIN', None)
    with data.open('wb') as out, log.open('wb') as err:
        code = subprocess.run([floor.BIN, path, CACHE, str(seed), str(ev)], env=env, stdout=out, stderr=err,
                              creationflags=getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0)).returncode
    if code:
        raise RuntimeError((root, log.read_text(errors='replace')[-1800:]))
    rows = read(game, seed, arm)
    meta.write_text(json.dumps(dict(run=expect, data=digest(data))), encoding='utf8')
    print(game, seed, arm, *(f"{r['t']} nash {r['nash']:+.5f} held {r['held']:+.5f}" for r in rows), flush=True)


def grade():
    seeds, v, scores = [s for s, _ in SEEDS], {}, []
    for game in GAMES:
        for seed in seeds:
            for arm in ARMS:
                for r in read(game, seed, arm):
                    v[game, seed, arm, r['t']] = r
                    scores.append({k: r[k] for k in ('game', 'seed', 'arm', 't', 'nash', 'held', 'seconds')})
            # Dates of evaluation must not touch training: 2,000 equals floor_panel's own run.
            again = floor.read(game, seed, BOARDS)[-1]
            assert all(again[k] == v[game, seed, 'native', DATES[-1]][k] for k in ('t', 'nash', 'held'))
    save(floor.OUT/'rescore-scores.csv', scores)
    summary = []
    for t in DATES:
        for group, games in [('ALL', list(GAMES))]+[(g, [g]) for g in GAMES]:
            for metric in ('nash', 'held', 'seconds'):
                a, b = ([np.mean([v[g, s, arm, t][metric] for g in games]) for s in seeds] for arm in ('temper', 'native'))
                d = np.subtract(a, b)
                m, lo, hi = floor.interval(d)
                summary.append(dict(t=t, game=group, metric=metric, native=np.mean(b), delta=m, low=lo, high=hi,
                                    lower_seeds=int((d < 0).sum())))
                print(f'{t} {group:6s} {metric:8s} native {np.mean(b):+.5f} delta {m:+.5f} [{lo:+.5f}, {hi:+.5f}] lower {(d < 0).sum()}/6')
    save(floor.OUT/'rescore-summary.csv', summary)
    pick = {r['metric']: r for r in summary if r['t'] == DATES[-1] and r['game'] == 'ALL'}
    print('PASS' if pick['nash']['high'] < 0 and pick['held']['low'] <= 0 else 'FAIL', '(primary nash at 2000)')


if __name__ == '__main__':
    if '--grade-only' not in sys.argv:
        with ThreadPoolExecutor(max_workers=2) as pool:
            # Alternate the order so neither arm always meets the same load.
            jobs = [pool.submit(launch, g, p, a) for i, (p, g) in enumerate((p, g) for p in SEEDS for g in GAMES)
                    for a in (list(ARMS) if i % 2 else list(ARMS)[::-1])]
            for job in jobs:
                job.result()
    grade()
