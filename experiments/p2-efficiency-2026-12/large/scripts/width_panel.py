"""Training boards per iteration at equal training time: python -B .../width_panel.py check|pilot|run|grade

Fresh solves with floor_build.sh's engine, scored on 4,096 boards. Everything
except solver.leaves.boards and the iteration count is the product default,
which is 32 boards. The iteration counts of each arm come from `pilot` and aim
at equal training seconds; `run` freezes them in plan.json before any score.

Decided before any scored run. Screen: 32, 16, 8 and 4 boards on three seeds;
the width with the lowest mean nash at the full budget goes on. If that is 32,
stop. Confirm: that width against 32 on six seeds not used in the screen. It
passes if the 95% interval of nash (width minus 32, full budget) lies below zero
and the interval of held does not lie above zero. One seed's mean over the three
trees is one observation. Half the budget is reported but decides nothing.
"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import subprocess
import sys

import numpy as np

import floor_panel as floor
from beta_panel import CACHE, save
from sparse_confirm import RUN as STATES, SEEDS
from sparse_panel import config
from switch_panel import GAMES, digest

RUN = floor.WORK/'width'
WIDTHS = (32, 16, 8, 4)
PILOT = (100, 200)
FULL = 3000  # iterations of the 4-board arm; the others get the same seconds
PANELS = {'screen': SEEDS[:3],
          'confirm': ((7841, 107033), (8969, 118043), (9973, 129049), (11071, 140053), (12289, 151057), (13499, 162061))}
T95 = {3: 4.302653, 6: 2.570582}


def setting(game, width, end):
    """The archived tree with `width` training boards per iteration."""
    path = config(game, end, RUN)
    text = path.read_text(encoding='utf8')
    assert text.count('\nboards = 4\n') == 1
    target = RUN/f'{game}-w{width}-{end}.toml'
    target.write_text(text.replace('\nboards = 4\n', f'\nboards = {width}\n'), encoding='utf8')
    return target


def solve(game, pair, width, dates, boards, shift, root, path=None, extra=None):
    seed, ev = pair
    env = dict(os.environ, RANK_GAME=game, ORDERED_JUDGE='ordered', SPARSE_ARM=f'w{width}', SPARSE_TEMPER='1',
               SPARSE_SHIFT=str(shift), SPARSE_DATES=' '.join(map(str, dates)), SWITCH_STATE='unused',
               FLOOR_FRESH='1', FLOOR_BOARDS=str(boards), **(extra or {}))
    env.pop('RANK_TRAIN', None)
    data, log = root.with_suffix('.jsonl'), root.with_suffix('.log')
    with data.open('wb') as out, log.open('wb') as err:
        code = subprocess.run([floor.BIN, path or setting(game, width, dates[-1]), CACHE, str(seed), str(ev)], env=env,
                              stdout=out, stderr=err,
                              creationflags=getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0)).returncode
    if code:
        raise RuntimeError((root, log.read_text(errors='replace')[-1800:]))
    with data.open('rb') as f:
        rows = list(map(json.loads, f))
    assert [(r['t'], r['game'], r['seed'], r['arm']) for r in rows] == [(t, game, seed, f'w{width}') for t in dates]
    return rows


def check():
    """A fresh 4-board solve must reproduce the archived 1,000-iteration policy and score."""
    for game, pair in zip(GAMES, SEEDS):
        row, = solve(game, pair, 4, (1000,), 256, 0, RUN/f'check-{game}')
        with (STATES/f'{game}-{pair[0]}.jsonl').open('rb') as f:
            prior = next(r for r in map(json.loads, f) if r['judge'] == 'native' and r['t'] == 1000)
        same = all(row[k] == prior[k] for k in ('eval_seed', 'nash', 'held', 'nodes'))
        print(game, pair[0], 'fresh solve matches archive', same, flush=True)
        assert same


def pilot():
    """Seconds per iteration, two runs at a time as in the real comparison."""
    def one(job):
        game, width = job
        rows = solve(game, SEEDS[0], width, PILOT, 2, floor.SHIFT, RUN/f'pilot-{game}-{width}')
        a, b = (r['seconds'] for r in rows)
        return game, width, b, (b-a)/(PILOT[1]-PILOT[0])
    with ThreadPoolExecutor(max_workers=2) as pool:
        rows = list(pool.map(one, [(g, w) for w in WIDTHS for g in GAMES]))
    (RUN/'pilot.json').write_text(json.dumps(rows), encoding='utf8')
    for game, width, total, step in rows:
        print(f'{game:6s} boards {width:2d}: {PILOT[1]} iterations {total:7.2f}s, late step {step*1000:7.1f} ms', flush=True)


def plan():
    """{game: {width: [half, full]}}, fixed by the pilot before any scored run."""
    path = RUN/'plan.json'
    if not path.exists():
        step = {(g, w): s for g, w, _, s in json.loads((RUN/'pilot.json').read_bytes())}
        counts = {g: {w: round(FULL*step[g, 4]/step[g, w]) for w in WIDTHS} for g in GAMES}
        path.write_text(json.dumps({g: {w: [n//2, n] for w, n in c.items()} for g, c in counts.items()}), encoding='utf8')
    return {g: {int(w): tuple(d) for w, d in c.items()} for g, c in json.loads(path.read_bytes()).items()}


def stem(game, seed, width):
    return RUN/f'{game}-{seed}-w{width}'


def launch(game, pair, width, dates, path):
    root = stem(game, pair[0], width)
    meta = root.with_suffix('.json')
    expect = dict(binary=digest(floor.BIN), config=digest(path), ev=pair[1]+floor.SHIFT, dates=list(dates))
    if meta.exists():
        prior = json.loads(meta.read_bytes())
        if prior['run'] == expect and prior['data'] == digest(root.with_suffix('.jsonl')):
            return
    rows = solve(game, pair, width, dates, 4096, floor.SHIFT, root, path)
    meta.write_text(json.dumps(dict(run=expect, data=digest(root.with_suffix('.jsonl')))), encoding='utf8')
    print(game, pair[0], f'w{width}', *(f"{r['t']} {r['seconds']:.0f}s nash {r['nash']:+.5f} held {r['held']:+.5f}" for r in rows),
          flush=True)


def panel(name, widths):
    dates = plan()
    paths = {(g, w): setting(g, w, dates[g][w][-1]) for g in GAMES for w in widths}
    with ThreadPoolExecutor(max_workers=2) as pool:
        # Rotate the arms so none always meets the same neighbour.
        jobs = [pool.submit(launch, g, p, w, dates[g][w], paths[g, w])
                for i, (p, g) in enumerate((p, g) for p in PANELS[name] for g in GAMES)
                for w in widths[i % len(widths):]+widths[:i % len(widths)]]
        for job in jobs:
            job.result()


def grade(name, widths):
    dates, seeds, v, scores = plan(), [s for s, _ in PANELS[name]], {}, []
    for game in GAMES:
        for seed in seeds:
            for w in widths:
                with stem(game, seed, w).with_suffix('.jsonl').open('rb') as f:
                    rows = list(map(json.loads, f))
                assert [r['t'] for r in rows] == list(dates[game][w])
                for budget, r in zip(('half', 'full'), rows, strict=True):
                    v[game, seed, w, budget] = r
                    scores.append(dict(panel=name, game=game, seed=seed, boards=w, budget=budget,
                                       **{k: r[k] for k in ('t', 'seconds', 'nash', 'held')}))
    save(floor.OUT/f'width-{name}-scores.csv', scores)
    summary = []
    for budget in ('half', 'full'):
        for group, games in [('ALL', list(GAMES))]+[(g, [g]) for g in GAMES]:
            for w in widths:
                for metric in ('nash', 'held', 'seconds'):
                    x, base = (np.array([np.mean([v[g, s, k, budget][metric] for g in games]) for s in seeds]) for k in (w, 32))
                    d = x-base
                    m, h = d.mean(), T95[len(d)]*d.std(ddof=1)/len(d)**.5
                    summary.append(dict(panel=name, budget=budget, game=group, boards=w, metric=metric, value=x.mean(),
                                        minus_32=m, low=m-h, high=m+h, lower_seeds=int((d < 0).sum()), seeds=len(d)))
                    if group == 'ALL':
                        print(f'{name} {budget} boards {w:2d} {metric:8s} {x.mean():+.5f} minus w32 {m:+.5f} [{m-h:+.5f}, {m+h:+.5f}] lower {(d < 0).sum()}/{len(d)}', flush=True)
    save(floor.OUT/f'width-{name}-summary.csv', summary)
    return {(r['boards'], r['metric']): r for r in summary if r['game'] == 'ALL' and r['budget'] == 'full'}


def run(solve_missing=True):
    widths = list(WIDTHS)
    if solve_missing:
        panel('screen', widths)
    pick = grade('screen', widths)
    best = min(widths, key=lambda w: pick[w, 'nash']['value'])
    print('screen picks', best, flush=True)
    if best == 32:
        return
    if solve_missing:
        panel('confirm', [32, best])
    result = grade('confirm', [32, best])
    passed = result[best, 'nash']['high'] < 0 and result[best, 'held']['low'] <= 0
    print('PASS' if passed else 'FAIL', f'{best} boards against 32, equal training time')


if __name__ == '__main__':
    RUN.mkdir(exist_ok=True, parents=True)
    for task in sys.argv[1:]:
        {'check': check, 'pilot': pilot, 'run': run, 'grade': lambda: run(False)}[task]()
