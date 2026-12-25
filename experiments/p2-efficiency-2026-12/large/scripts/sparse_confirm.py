"""Replicate sparse_panel.py on unseen training seeds: python -B .../sparse_confirm.py [--grade-only].

Six new seeds, three trees, 1,000 native iterations, then 500 more in five arms
on common training boards. Decided before any of these runs:

Primary (iteration 1500, arm minus native, lower is better)
  pulse   ordered_close_abs   gap of mixed calls facing a closing jam
  temper  ordered_rfi_abs     gap of mixed opens
Safety for both: ordered_nash and physical (response gain on real deals).
An arm passes if its primary interval lies below zero and no safety interval
lies above zero. The three trees of a seed share evaluation boards, so a seed's
mean over trees is one observation (n = 6, 5 df). Primary intervals are 97.5%
for the two tests; all others are 95% and descriptive. Mixed hands and weights
come from another seed's native 1,000-iteration average, never the graded run.
"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import subprocess
import sys

import numpy as np

import switch_panel as old
from beta_panel import WORK as BETA, CACHE, save
from deal_grade import T95, T975, Estimate
from sparse_grade import PhysicalLog, checkpoints
from sparse_panel import ARMS as FIRST, BIN, OUT, SHIFT, WORK, config, solve
from switch_grade import metrics, physical
from switch_panel import FORK, GAMES, digest
import rank_live_grade as live

RUN = WORK/'confirm'
SEEDS = ((1511, 41011), (2203, 52027), (3407, 63029), (4517, 74017), (5623, 85021), (6733, 96013))
DATES = (1250, 1500)
ARMS = {**FIRST, 'ordered': ('ordered', 1.)}
PRIMARY = {'pulse': 'ordered_close_abs', 'temper': 'ordered_rfi_abs'}
SAFETY = ('ordered_nash', 'physical')


def cached(root, expect, names):
    meta = root.with_suffix('.json')
    if meta.exists():
        prior = json.loads(meta.read_bytes())
        if prior['run'] == expect and all(digest(root.with_suffix(s)) == prior['files'][s] for s in names):
            return prior
    return None


def finish(root, expect, names, seconds):
    result = dict(run=expect, files={s: digest(root.with_suffix(s)) for s in names}, seconds=seconds)
    root.with_suffix('.json').write_text(json.dumps(result), encoding='utf8')
    return result


def warm(game, pair):
    seed, ev = pair
    root, names = RUN/f'{game}-{seed}', ('.jsonl', '.log', '.state')
    path = BETA/f'{game}.toml'
    expect = dict(binary=digest(old.BIN), config=digest(path), game=game, seed=seed, ev=ev, arm='warm')
    if prior := cached(root, expect, names):
        return prior
    state = root.with_suffix('.state')
    state.unlink(missing_ok=True)
    env = dict(os.environ, RANK_GAME=game, ORDERED_JUDGE='ordered', SWITCH_STATE=str(state))
    env.pop('RANK_TRAIN', None)
    with root.with_suffix('.jsonl').open('wb') as out, root.with_suffix('.log').open('wb') as err:
        subprocess.run([old.BIN, path, CACHE, str(seed), str(ev)], env=env, stdout=out, stderr=err, check=True,
                       creationflags=getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0))
    with root.with_suffix('.jsonl').open('rb') as f:
        rows = list(map(json.loads, f))
    assert [(r['t'], r['judge'], r['seed'], r['eval_seed']) for r in rows] == [
        (FORK, j, seed, ev) for j in ('native', 'ordered')]
    return finish(root, expect, names, rows[-1]['seconds'])


def branch(game, pair, arm, path, source):
    seed, ev = pair
    root, names = RUN/f'{game}-{seed}-{arm}', ('.jsonl', '.log')
    expect = dict(binary=digest(BIN), config=digest(path), state=source['files']['.state'],
                  game=game, seed=seed, ev=ev+SHIFT, arm=arm)
    if prior := cached(root, expect, names):
        return prior
    rows = solve(game, pair, arm, ARMS[arm], path, DATES, SHIFT, root, RUN/f'{game}-{seed}.state')
    result = finish(root, expect, names, rows[-1]['seconds'])
    print(game, seed, arm, round(rows[-1]['seconds'], 2), round(rows[-1]['nash'], 6), flush=True)
    return result


def chain(game, pair, order):
    source = warm(game, pair)
    path = RUN/f'{game}-{DATES[-1]}.toml'
    for arm in order:
        branch(game, pair, arm, path, source)


def run():
    RUN.mkdir(exist_ok=True, parents=True)
    for game in GAMES:
        config(game, DATES[-1], RUN)
    names = list(ARMS)
    with ThreadPoolExecutor(max_workers=2) as pool:
        # Rotate the order so no arm always runs next to the same load.
        jobs = [pool.submit(chain, game, pair, names[i % len(names):] + names[:i % len(names)])
                for i, (pair, game) in enumerate((p, g) for p in SEEDS for g in GAMES)]
        for job in jobs:
            job.result()


def distance(cohort, a, b, group):
    """Weighted mean absolute difference of the first action's frequency."""
    num = den = 0.
    for node_id, _, _, first, _, kind, classes, _, weights in cohort:
        if group not in ('all', kind):
            continue
        x, y = a[node_id], b[node_id]
        i, width = x.actions.index(first), len(x.actions)
        for c, w in zip(classes, weights, strict=True):
            num += w*abs(x.strategy[c*width+i]-y.strategy[c*width+i])
            den += w
    assert den > 0
    return num/den


def collect():
    scores = {}
    for game in GAMES:
        ids, paths, warms = {}, {}, {}
        for seed, ev in SEEDS:
            data = RUN/f'{game}-{seed}.jsonl'
            (_, judges), = checkpoints(data, game, seed, ev, 'native', (FORK,), ids, paths)
            warms[seed] = judges[0][1]
        for i, (seed, ev) in enumerate(SEEDS):
            other = SEEDS[(i+1) % len(SEEDS)][0]
            cohort = list(live.frozen_cohort(warms[other], paths))
            nodes, counts = {}, None
            for arm in ARMS:
                root = RUN/f'{game}-{seed}-{arm}'
                meta = json.loads(root.with_suffix('.json').read_bytes())
                assert meta['run']['binary'] == digest(BIN) and meta['run']['ev'] == ev+SHIFT
                assert cached(root, meta['run'], ('.jsonl', '.log')), root
                panels = physical(PhysicalLog(root.with_suffix('.log')), 'native')
                for t, judges in checkpoints(root.with_suffix('.jsonl'), game, seed, ev+SHIFT, arm, DATES, ids, paths):
                    x, n, _ = panels[t]
                    counts = n if counts is None else counts
                    np.testing.assert_array_equal(n, counts)
                    nodes[arm, t] = judges[0][1]
                    values = {k: float(np.mean(v)) for k, v in metrics(judges, x, cohort).items()}
                    scores[game, seed, arm, t] = dict(values, seconds=judges[0][0].seconds)
            for (arm, t), node in nodes.items():
                for name, group in (('close', 'call_vs_fold_facing_jam'), ('rfi', 'rfi'), ('all', 'all')):
                    scores[game, seed, arm, t][f'{name}_policy_distance_to_ordered'] = distance(
                        cohort, node, nodes['ordered', t], group)
    return scores


def report(scores):
    save(OUT/'confirm-scores.csv', [dict(game=g, seed=s, arm=a, t=t, **v) for (g, s, a, t), v in scores.items()])
    fields = list(next(iter(scores.values())))
    seeds = [s for s, _ in SEEDS]
    rows = []
    for games in (tuple(GAMES), *((g,) for g in GAMES)):
        for t in DATES:
            for arm, ref in [(a, 'native') for a in ARMS if a != 'native'] + [('pulse', 'ordered'), ('both', 'pulse')]:
                for field in fields:
                    x, y = (np.array([[scores[g, s, a, t][field] for g in games] for s in seeds]) for a in (arm, ref))
                    delta = x-y
                    e = Estimate.sample(delta.mean(1).tolist())
                    primary = ref == 'native' and t == DATES[-1] and len(games) > 1 and PRIMARY.get(arm) == field
                    low, high = e.bounds(T975 if primary else T95)
                    rows.append(dict(game='ALL' if len(games) > 1 else games[0], t=t, arm=arm, reference=ref,
                                     metric=field, primary=int(primary), level=97.5 if primary else 95,
                                     value=x.mean(), reference_value=y.mean(), delta=e.center, se=e.sem2**.5,
                                     low=low, high=high, lower_pairs=int((delta < 0).sum()), pairs=delta.size,
                                     lower_seeds=int((delta.mean(1) < 0).sum()), seeds=len(seeds)))
    save(OUT/'confirm-summary.csv', rows)
    final = {(r['arm'], r['metric']): r for r in rows
             if r['game'] == 'ALL' and r['t'] == DATES[-1] and r['reference'] == 'native'}
    verdicts = []
    for arm, field in PRIMARY.items():
        main = final[arm, field]
        unsafe = [k for k in SAFETY if final[arm, k]['low'] > 0]
        verdicts.append(dict(arm=arm, primary=field, delta=main['delta'], low=main['low'], high=main['high'],
                             improved=main['high'] < 0, worse_safety=' '.join(unsafe),
                             seconds_ratio=final[arm, 'seconds']['value']/final[arm, 'seconds']['reference_value'],
                             passed=main['high'] < 0 and not unsafe))
        print(verdicts[-1])
    save(OUT/'confirm-verdict.csv', verdicts)


if __name__ == '__main__':
    assert not set(sys.argv[1:]) - {'--grade-only'}
    if '--grade-only' not in sys.argv:
        run()
    report(collect())
