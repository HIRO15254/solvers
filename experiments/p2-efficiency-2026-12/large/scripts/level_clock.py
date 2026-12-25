"""Hold the HU traversal fixed except for bucket arithmetic. Compare PFs under a clock."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import tomllib

from packed_clock import CASES, PLANS, checksum, endpoint, inputs, load, measure, replay, report, trial, write


MODES = ('packed', 'index')


def training(a, g, reference, start, steps, budget, draw):
    old = a.study / 'study138' / a.case / f'{g}-packed'
    saved = reference['training']['ab'.index(g)]
    source = old / 'input.toml'
    cfg = source.read_text(encoding='utf8')
    levels = tomllib.loads(cfg)['solver']['leaves']
    if (levels['opponent_levels'] != 'flop,turn,river' or levels['levels'] != 4 or levels['buckets'] != 16
            or saved['endpoint']['sha256']['input.toml'] != checksum(source)
            or saved['binaries']['packed'] != checksum(a.packed) or saved['seed'] != start + 'ab'.index(g)):
        raise ValueError('unexpected baseline')
    result = {}
    for mode in MODES if g == 'a' else reversed(MODES):
        binary = getattr(a, mode)
        key = f'{g}-{mode}'
        dest = a.home / key
        if a.action == 'learn' and not (dest / 'trial.json').exists():
            a.home.mkdir(parents=True, exist_ok=True)
            os.environ.update(ACTIVE_ROWS='full', SYNC_PLANES='1')
            for var in ('SYNC_MATCH', 'SYNC_INITIAL', 'SIBLING'):
                os.environ.pop(var, None)
            trial(binary, a.home, key, int(a.case[1]), steps, 32, 16, 2, saved['seed'], 4, 'single',
                  eval_seed=draw+4, seconds=budget, make_fixture=lambda *_: cfg)
        rec = load(dest / 'trial.json')
        if (rec['binary'] != checksum(binary) or rec['seed'] != saved['seed'] or rec['steps'] != steps
                or rec['threads'] != 3 or rec['eval_seed'] != draw+4 or endpoint(dest, rec) != saved['endpoint']):
            raise ValueError(('changed full endpoint', a.case, key))
        result[mode] = dict(**measure(dest, rec, budget), trial=checksum(dest / 'trial.json'))
        print('EQUAL', a.case, key, result[mode]['step'], round(result[mode]['final'], 4), round(rec['wall'], 3), flush=True)
    return dict(seed=saved['seed'], runs=result, endpoint=saved['endpoint']['sha256'])


def main(a):
    c = a.case
    a.home = a.study / 'study199' / c
    src = a.records / f'packed-clock-{c}.json'
    reference = load(src)
    limit, steps, seed, draw = PLANS[c]
    records = [training(a, g, reference, seed, steps, limit, draw) for g in 'ab']
    if a.action == 'learn':
        return
    k = 'N' + c[1]
    bank = a.study / 'study131' / k / 'bank'
    fixed = bank / 'pf-all.json'
    if checksum(fixed) != load(a.records / f'packed-sign-{c}.json')['source'] or load(bank / 'trial.json')['seed'] in (seed, seed+1):
        raise ValueError('wrong fixed cohort')
    paths = [a.home / f'{g}-{m}' / 'pf-clock.json' for g in 'ab' for m in MODES]
    if any(inputs(p.parent) != inputs(bank) for p in paths):
        raise ValueError('different game')
    out = a.home / 'prices'
    if a.action == 'grade':
        write(out / 'prices.json', replay(a.reader, a.cache, bank, out, paths, seed=draw))
    prices = load(out / 'prices.json')
    ref = reference['bank']
    if (prices['profiles'] != [checksum(p) for p in paths] or checksum(a.reader) != prices['binary']
            or any(checksum(bank / f) != digest for f, digest in ref['sha256'].items())
            or any(prices[q] != ref[q] for q in ('binary', 'sha256', 'eval_seed', 'eval_boards', 'threads'))):
        raise ValueError('different evaluation')
    scores = report(a.home, CASES[k][0], prices, modes=MODES, prices_dir=out, fixed_paths=[fixed, fixed])
    for i, t in enumerate(records):
        by_step = {}
        for groups, profile in [(reference['paired'], reference['training'][i]), (scores['paired'], t)]:
            for mode, run in profile['runs'].items():
                value = (run['strategy'], json.dumps(groups[mode][2*i:2*i+2], sort_keys=True))
                if by_step.setdefault(run['step'], value) != value:
                    raise ValueError(('same step changed', i, mode))
    prices.pop('scores')
    data = dict(source=checksum(src), patch=checksum(a.records/'scripts/level-clock.patch'),
                binaries={m:checksum(getattr(a,m)) for m in MODES}, case=c, budget=limit, steps=steps,
                training=records, bank=prices, cohort=checksum(fixed), **scores)
    path = a.records / f'level-clock-{c}.json'
    if a.action == 'check':
        if load(path) != json.loads(json.dumps(data, allow_nan=False)):
            raise ValueError('receipt changed')
    else:
        write(path, data)
    print('PRICES', c, scores['summary'])


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    for name in ('packed', 'index', 'reader', 'cache', 'study', 'records'):
        p.add_argument(name, type=Path)
    p.add_argument('action', choices=('learn', 'grade', 'collect', 'check'))
    p.add_argument('case', choices=PLANS)
    main(p.parse_args())
