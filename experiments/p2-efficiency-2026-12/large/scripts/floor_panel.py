"""Is the NashConv plateau in training or in the evaluator? python -B .../floor_panel.py [--grade-only]

Resume the 18 archived native 1,000-iteration states of sparse_confirm.py (three
trees, six seeds) and score the same averages on 256, 1,024 and 4,096 evaluation
boards. No product or solver change; only the number of held-out boards differs.
NashConv picks and scores a response on the same boards, so it is biased upward;
Held picks on one half and scores on the other, so it is biased downward. Both
approach the exploitability of the preflop policy as boards increase.

At 4,096 boards the run also continues to 2,000 iterations, to see whether
progress that 256 boards cannot resolve becomes visible.
The three trees of a seed share boards: a seed's mean over trees is one
observation (n = 6, 5 df, 95% intervals).
"""
from concurrent.futures import ThreadPoolExecutor
import csv
import json
import os
from pathlib import Path
import subprocess
import sys

import numpy as np

from beta_panel import CACHE, save
from sparse_confirm import RUN as STATES, SEEDS
from sparse_panel import config
from switch_panel import GAMES, PUBLIC, digest

WORK = Path('E:/Solvers/floor')
BIN = WORK/'bin/rank_live.exe'
RUN = WORK/'runs'
OUT = PUBLIC/'eval-floor'
SHIFT = 147000
END = 2000
# evaluation boards: iterations scored. 1,001 is one common step past the fork.
PLAN = {256: (1001, END), 1024: (1001,), 4096: (1001, END)}
T95 = 2.570582


def launch(game, pair, boards):
    seed, ev = pair
    dates = PLAN[boards]
    root = RUN/f'{game}-{seed}-{boards}'
    path, state = RUN/f'{game}-{dates[-1]}.toml', STATES/f'{game}-{seed}.state'
    data, log, meta = (root.with_suffix(s) for s in ('.jsonl', '.log', '.json'))
    expect = dict(binary=digest(BIN), config=digest(path), state=digest(state), ev=ev+SHIFT, dates=list(dates))
    if meta.exists():
        prior = json.loads(meta.read_bytes())
        if prior['run'] == expect and prior['data'] == digest(data):
            return
    env = dict(os.environ, RANK_GAME=game, ORDERED_JUDGE='ordered', SPARSE_ARM='native', SPARSE_TEMPER='1',
               SPARSE_SHIFT=str(SHIFT), SPARSE_DATES=' '.join(map(str, dates)), SWITCH_STATE=str(state),
               FLOOR_BOARDS=str(boards))
    env.pop('RANK_TRAIN', None)
    with data.open('wb') as out, log.open('wb') as err:
        code = subprocess.run([BIN, path, CACHE, str(seed), str(ev)], env=env, stdout=out, stderr=err,
                              creationflags=getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0)).returncode
    if code:
        raise RuntimeError((root, log.read_text(errors='replace')[-1800:]))
    rows = read(game, seed, boards)
    meta.write_text(json.dumps(dict(run=expect, data=digest(data))), encoding='utf8')
    print(game, seed, boards, *(f"{r['t']} nash {r['nash']:+.5f} held {r['held']:+.5f} ({r['evaluation_seconds']:.0f}s)"
                                for r in rows), flush=True)


def read(game, seed, boards):
    with (RUN/f'{game}-{seed}-{boards}.jsonl').open('rb') as f:
        rows = list(map(json.loads, f))
    assert [(r['t'], r['judge'], r['game'], r['seed']) for r in rows] == [
        (t, 'native', game, seed) for t in PLAN[boards]]
    return rows


def run():
    OUT.mkdir(exist_ok=True)
    for game in GAMES:
        for end in {d[-1] for d in PLAN.values()}:
            config(game, end, RUN)
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(launch, g, p, n) for n in PLAN for p in SEEDS for g in GAMES]
        for job in jobs:
            job.result()


def interval(d):
    m, h = np.mean(d), T95*np.std(d, ddof=1)/len(d)**.5
    return m, m-h, m+h


def grade():
    v, scores = {}, []
    for n, dates in PLAN.items():
        for game in GAMES:
            for seed, _ in SEEDS:
                rows = read(game, seed, n)
                # The same states: only the evaluator may differ at 1,001.
                policy = [x['strategy'] for x in rows[0]['nodes']]
                assert policy == v.setdefault((game, seed), policy)
                for r in rows:
                    row = dict(game=game, seed=seed, boards=n, t=r['t'], nash=r['nash'], held=r['held'],
                               seconds=r['seconds'], evaluation_seconds=r['evaluation_seconds'])
                    scores.append(row)
                    v[game, seed, n, r['t']] = row
    save(OUT/'floor-scores.csv', scores)
    summary = []
    seeds = [s for s, _ in SEEDS]
    contrasts = [(f'level {n}', (n, 1001), None) for n in PLAN]
    contrasts += [('4096 - 256 boards', (4096, 1001), (256, 1001)), ('1024 - 256 boards', (1024, 1001), (256, 1001))]
    contrasts += [(f'2000 - 1001 iterations at {n}', (n, END), (n, 1001)) for n in PLAN if len(PLAN[n]) == 2]
    for name, a, b in contrasts:
        for group, games in [('ALL', list(GAMES))]+[(g, [g]) for g in GAMES]:
            for metric in ('nash', 'held'):
                d = [np.mean([v[(g, s)+a][metric]-(v[(g, s)+b][metric] if b else 0.) for g in games]) for s in seeds]
                m, lo, hi = interval(d)
                summary.append(dict(contrast=name, game=group, metric=metric, value=m, low=lo, high=hi,
                                    seed_sd=np.std(d, ddof=1), lower_seeds=sum(x < 0 for x in d)))
                if group == 'ALL':
                    print(f'{name:32s} {metric:5s} {m:+.5f} [{lo:+.5f}, {hi:+.5f}] below zero {summary[-1]["lower_seeds"]}/6')
    save(OUT/'floor-summary.csv', summary)


if __name__ == '__main__':
    if '--grade-only' not in sys.argv:
        run()
    grade()
