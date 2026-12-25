"""From repo root: bash .../sparse_build.sh, then python -B .../sparse_panel.py [--check] [GAME ...].

Fork the archived 1,000-iteration states into four arms sharing training boards:
native, pulse (Ordered residual refreshed every 64 steps on top of current native
prices), temper (preflop regrets x 0.25 once at the fork) and both. Scores use
evaluation and deal seeds not read by the earlier late-switch study.
--check replays archived arms bit for bit instead, on the archived seeds.
"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import subprocess
import sys

import switch_panel as old
from beta_panel import CACHE, SEEDS, save
from switch_panel import FORK, GAMES, digest

WORK = old.WORK.parent/'sparse-refresh'
BIN = WORK/'bin/rank_live.exe'
RUN = WORK/'forks'
OUT = old.PUBLIC/'sparse-refresh'
SHIFT = 47000
DATES = (1064, 1128)
TEMPER = 0.25
# arm: (Ordered training mode, factor on the preflop regrets at the fork)
ARMS = {'native': (None, 1.), 'pulse': ('pulse', 1.), 'temper': (None, TEMPER), 'both': ('pulse', TEMPER)}


def config(game, end, dest):
    source = (old.RUN/f'{game}.toml').read_text(encoding='utf8')
    line = f'max_iterations = {old.DATES[-1]}'
    assert source.count(line) == 1
    path = dest/f'{game}-{end}.toml'
    path.write_text(source.replace(line, f'max_iterations = {end}'), encoding='utf8')
    return path


def solve(game, pair, arm, setting, path, dates, shift, root, state=None):
    seed, ev = pair
    mode, temper = setting
    env = dict(os.environ, RANK_GAME=game, ORDERED_JUDGE='ordered', SPARSE_ARM=arm, SPARSE_SHIFT=str(shift),
               SPARSE_TEMPER=str(temper), SPARSE_DATES=' '.join(map(str, dates)),
               SWITCH_STATE=str(state or old.RUN/f'{game}-{seed}.state'))
    env.pop('RANK_TRAIN', None)
    if mode:
        env['RANK_TRAIN'] = mode
    data, log = root.with_suffix('.jsonl'), root.with_suffix('.log')
    with data.open('wb') as out, log.open('wb') as err:
        code = subprocess.run([BIN, path, CACHE, str(seed), str(ev)], env=env, stdout=out, stderr=err,
                              creationflags=getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0)).returncode
    if code:
        raise RuntimeError((root, log.read_text(errors='replace')[-1800:]))
    with data.open('rb') as f:
        rows = list(map(json.loads, f))
    assert [(r['t'], r['judge']) for r in rows] == [(t, j) for t in dates for j in ('native', 'ordered')]
    assert all((r['game'], r['seed'], r['eval_seed'], r['arm']) == (game, seed, ev+shift, arm) for r in rows)
    return rows


def launch(game, pair, arm, path, identity):
    seed, ev = pair
    root = RUN/f'{game}-{seed}-{arm}'
    meta = root.with_suffix('.json')
    state = digest(old.RUN/f'{game}-{seed}.state')
    expect = dict(binary=identity, config=digest(path), game=game, seed=seed, ev=ev+SHIFT, arm=arm)
    if meta.exists():
        prior = json.loads(meta.read_bytes())
        if (prior['run'] == expect and prior['state'] == state and
                all(digest(root.with_suffix(s)) == prior[k] for k, s in (('data', '.jsonl'), ('log', '.log')))):
            return prior
    warm = json.loads((old.RUN/f'{game}-{seed}-warm.json').read_bytes())
    assert warm['state'] == state, 'fork state changed since the warm run'
    rows = solve(game, pair, arm, ARMS[arm], path, DATES, SHIFT, root)
    result = dict(run=expect, state=state, data=digest(root.with_suffix('.jsonl')),
                  log=digest(root.with_suffix('.log')), seconds=rows[-1]['seconds'])
    meta.write_text(json.dumps(result), encoding='utf8')
    print(game, seed, arm, round(result['seconds'], 3), round(rows[-2]['nash'], 6), round(rows[-1]['nash'], 6), flush=True)
    return result


def check(games):
    """The patched binary must reproduce the archived branches exactly."""
    dest = WORK/'check'
    dest.mkdir(exist_ok=True)
    end = old.DATES[0]
    for game in games:
        path = config(game, end, dest)
        pair = SEEDS[0]
        got = {}
        for arm, archived in (('native', 'native'), ('ordered', 'ordered'), ('delta1', 'ordered')):
            mode = None if arm == 'native' else arm
            rows = solve(game, pair, arm, (mode, 1.), path, (end,), 0, dest/f'{game}-{arm}')
            with (old.RUN/f'{game}-{pair[0]}-{archived}.jsonl').open('rb') as f:
                prior = [r for r in map(json.loads, f) if r['t'] == end]
            got[arm] = [all(a[k] == b[k] for k in ('nash', 'held', 'nodes')) for a, b in zip(rows, prior, strict=True)]
        print(game, 'matches archive', got, flush=True)
        assert all(map(all, got.values()))


def run(games):
    RUN.mkdir(exist_ok=True, parents=True)
    OUT.mkdir(exist_ok=True)
    identity = digest(BIN)
    progress = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        for game in games:
            path = config(game, DATES[-1], RUN)
            for arms in zip(ARMS, reversed(ARMS)):
                jobs = [pool.submit(launch, game, pair, arm, path, identity)
                        for pair, arm in zip(SEEDS, arms, strict=True)]
                for r in (job.result() for job in jobs):
                    progress.append(dict(game=game, seed=r['run']['seed'], arm=r['run']['arm'],
                                         seconds=r['seconds'], state_sha256=r['state']))
                save(OUT/'sparse-progress.csv', progress)


if __name__ == '__main__':
    args = sys.argv[1:]
    task = check if '--check' in args else run
    games = [a for a in args if a != '--check'] or list(GAMES)
    assert set(games) <= set(GAMES)
    task(games)
