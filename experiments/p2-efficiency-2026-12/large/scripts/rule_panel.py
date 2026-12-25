"""DCFR discount exponents re-scored on 4,096 boards: python -B .../rule_panel.py check|run|grade

beta_panel.py and convergence_panel.py judged these exponents on 256 boards,
which floor_panel.py showed cannot resolve a doubling of the iterations. Fresh
solves here, 4 training boards, 3,000 iterations; every arm costs the same per
iteration, so equal iterations are equal time (seconds are reported).

  base     product: preflop beta 1, gamma 2, postflop beta 0
  beta05   preflop nonpositive-regret exponent 0.5
  gamma3   average weights t^3 instead of t^2, preflop and postflop
  post05   postflop nonpositive-regret exponent 0.5

Decided before any of these runs. Screen: three seeds; the arm with the lowest
mean nash at 3,000 goes on, and if that is base, stop. The base runs of the
screen are width_panel.py's 4-board runs. Confirm: that arm against base on six
seeds used nowhere else. It passes if the 95% interval of nash (arm minus base,
3,000 iterations) lies below zero and the interval of held does not lie above
zero. One seed's mean over three trees is one observation; 1,500 iterations are
reported but decide nothing.
"""
from concurrent.futures import ThreadPoolExecutor
import json
import sys

import numpy as np

import floor_panel as floor
import width_panel as width
from beta_panel import save
from switch_panel import GAMES, digest

RUN = floor.WORK/'rule'
DATES = (width.FULL//2, width.FULL)
ARMS = {'base': {}, 'beta05': {'FLOOR_BETA': '0.5'}, 'gamma3': {'FLOOR_GAMMA': '3'},
        'post05': {'FLOOR_POSTFLOP_BETA': '0.5'}}
PANELS = {'screen': width.PANELS['screen'],
          'confirm': ((14591, 173081), (15683, 184091), (16787, 195103), (17881, 206117), (18979, 217127), (20071, 228139))}


def stem(name, game, seed, arm):
    if name == 'screen' and arm == 'base':
        return width.stem(game, seed, 4)
    return RUN/f'{game}-{seed}-{arm}'


def check():
    """With nothing overridden the new binary must reproduce an archived 4-board run."""
    game, pair = '4x60', PANELS['screen'][0]
    rows = width.solve(game, pair, 4, DATES, 4096, floor.SHIFT, RUN/f'check-{game}')
    with stem('screen', game, pair[0], 'base').with_suffix('.jsonl').open('rb') as f:
        prior = list(map(json.loads, f))
    same = [all(a[k] == b[k] for k in ('t', 'eval_seed', 'nash', 'held', 'nodes')) for a, b in zip(rows, prior, strict=True)]
    print(game, pair[0], 'defaults match archive', same, flush=True)
    assert all(same)


def launch(name, game, pair, arm, path):
    root = stem(name, game, pair[0], arm)
    meta = root.with_suffix('.json')
    expect = dict(binary=digest(floor.BIN), config=digest(path), ev=pair[1]+floor.SHIFT, dates=list(DATES), extra=ARMS[arm])
    if meta.exists():
        prior = json.loads(meta.read_bytes())
        if prior['run'] == expect and prior['data'] == digest(root.with_suffix('.jsonl')):
            return
    rows = width.solve(game, pair, 4, DATES, 4096, floor.SHIFT, root, path, ARMS[arm])
    log = root.with_suffix('.log').read_text(encoding='utf8', errors='replace')
    assert all(f'{k}={float(v):g}' in log for k, v in ARMS[arm].items()), log[:600]
    meta.write_text(json.dumps(dict(run=expect, data=digest(root.with_suffix('.jsonl')))), encoding='utf8')
    print(game, pair[0], arm, *(f"{r['t']} {r['seconds']:.0f}s nash {r['nash']:+.5f} held {r['held']:+.5f}" for r in rows),
          flush=True)


def panel(name, arms):
    paths = {g: width.setting(g, 4, DATES[-1]) for g in GAMES}
    with ThreadPoolExecutor(max_workers=2) as pool:
        # Rotate the arms so none always meets the same neighbour.
        jobs = [pool.submit(launch, name, g, p, a, paths[g])
                for i, (p, g) in enumerate((p, g) for p in PANELS[name] for g in GAMES)
                for a in arms[i % len(arms):]+arms[:i % len(arms)]]
        for job in jobs:
            job.result()


def grade(name, arms):
    seeds, v, scores = [s for s, _ in PANELS[name]], {}, []
    for game in GAMES:
        for seed in seeds:
            for arm in arms:
                with stem(name, game, seed, arm).with_suffix('.jsonl').open('rb') as f:
                    rows = list(map(json.loads, f))
                assert [(r['t'], r['game'], r['seed']) for r in rows] == [(t, game, seed) for t in DATES]
                for r in rows:
                    v[game, seed, arm, r['t']] = r
                    scores.append(dict(panel=name, arm=arm, **{k: r[k] for k in ('game', 'seed', 't', 'seconds', 'nash', 'held')}))
    save(floor.OUT/f'rule-{name}-scores.csv', scores)
    summary = []
    for t in DATES:
        for group, games in [('ALL', list(GAMES))]+[(g, [g]) for g in GAMES]:
            for arm in arms:
                for metric in ('nash', 'held', 'seconds'):
                    x, base = (np.array([np.mean([v[g, s, a, t][metric] for g in games]) for s in seeds]) for a in (arm, 'base'))
                    d = x-base
                    m, h = d.mean(), width.T95[len(d)]*d.std(ddof=1)/len(d)**.5
                    summary.append(dict(panel=name, t=t, game=group, arm=arm, metric=metric, value=x.mean(), minus_base=m,
                                        low=m-h, high=m+h, lower_seeds=int((d < 0).sum()), seeds=len(d)))
                    if group == 'ALL' and arm != 'base':
                        print(f'{name} {t} {arm:7s} {metric:8s} {x.mean():+.5f} base {base.mean():+.5f} delta {m:+.5f} [{m-h:+.5f}, {m+h:+.5f}] lower {(d < 0).sum()}/{len(d)}', flush=True)
    save(floor.OUT/f'rule-{name}-summary.csv', summary)
    return {(r['arm'], r['metric']): r for r in summary if r['game'] == 'ALL' and r['t'] == DATES[-1]}


def run(solve_missing=True):
    arms = list(ARMS)
    if solve_missing:
        panel('screen', arms[1:])
    pick = grade('screen', arms)
    best = min(arms, key=lambda a: pick[a, 'nash']['value'])
    print('screen picks', best, flush=True)
    if best == 'base':
        return
    if solve_missing:
        panel('confirm', ['base', best])
    result = grade('confirm', ['base', best])
    passed = result[best, 'nash']['high'] < 0 and result[best, 'held']['low'] <= 0
    print('PASS' if passed else 'FAIL', f'{best} against base at {DATES[-1]} iterations')


if __name__ == '__main__':
    RUN.mkdir(exist_ok=True, parents=True)
    for task in sys.argv[1:]:
        {'check': check, 'run': run, 'grade': lambda: run(False)}[task]()
