"""Grade saved-EV local refinements with the actual HU and three-way continuations."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from extend_pair import WARM, measure
from panel import gap, grade
from screen import checksum, movement
from time_panel import matched_short


PLANS = ('naive', 'extra1', 'extra4', 'extra16')


def fit(args, source, case, tmp):
    arm = case['arm']
    folder = source / arm
    cfg, root, base = folder / 'input.toml', folder / 'run', folder / '512.json'
    if (checksum(cfg) != case['config'] or not matched_short(cfg, args.original / 'input.toml')
            or case['points'][-1]['t'] != 512 or case['points'][-1]['profile'] != checksum(base)):
        raise ValueError('input or endpoint changed')
    tmp.mkdir()
    env = dict(os.environ, GAME_FILE=str(cfg), EQUITY_DIR=str(args.cache), RUN_DIR=str(root),
               REFERENCE=str(base), FIT_OUT=str(tmp))
    if args.first_turn or args.repair or args.adaptive or args.subsets:
        env['FIT_MULTIWAY'] = '1'
    start = time.perf_counter()
    subprocess.run([args.reader, 'local_refinement', '--ignored', '--nocapture'], env=env, check=True)
    seconds = time.perf_counter() - start
    proof = json.loads((tmp / 'audit.json').read_bytes())
    if (proof['error'] >= 1e-10 or
            abs(sum(proof['gaps']) / 3 - case['points'][-1]['native']['conv']) > 1e-5):
        raise ValueError('invalid calibration or different source')
    if args.first_turn or args.adaptive:
        from anchor_stop import adaptive_point, turning_point
        pick = adaptive_point(proof) if args.adaptive else turning_point(proof)
        if proof['kept'] != pick or (tmp/'picked.json').exists() != bool(pick):
            raise ValueError('incorrect early stop or missing profile')
        paths = {'base': base, 'picked': tmp/'picked.json' if pick else base}
    elif args.subsets:
        tested = proof['tested']
        before = proof['gaps']
        full = (1 << len(before)) - 1
        expected = [0, full, *(full ^ (1 << s) for s in range(len(before)))]
        if proof['guess']:
            expected.append(proof['guess'])
        if (tested[0][1] != before or [k for k, _ in tested] != expected
                or len(set(expected)) != len(expected)):
            raise ValueError('missing or duplicate seat subset')
        pick, _ = min(tested, key=lambda r: max(sum(r[1])/sum(before), max(r[1])/max(before)))
        if pick != proof['kept'] or (tmp/'picked.json').exists() != bool(pick):
            raise ValueError('selected a different or unscored subset')
        paths = {'base': base, 'picked': tmp/'picked.json' if pick else base}
    elif args.repair:
        for old, gain, share, fixed in zip(proof['gaps'], proof['gain'], proof['fraction'],
                                           proof['fixed'], strict=True):
            target = (gain-old)/gain if gain > old else 0
            if not 0 <= share <= 1 or abs(share-target) > 1e-12 or abs(fixed-min(gain, old)) > 1e-10:
                raise ValueError('incorrect whole-plan mixture')
        paths = {'base': base, 'extra1': tmp/'extra1.json', 'repaired': tmp/'repaired.json'}
    else:
        if len(proof['steps']) != 16:
            raise ValueError('incomplete trajectory')
        paths = {'base': base, **{name: tmp / f'{name}.json' for name in PLANS}}
    row = dict(arm=arm, seed=case['seed'], config=case['config'], proof=proof, seconds=seconds,
               training=case['points'][-1]['seconds'], solution=checksum(root / 'solution.mwsol'),
               profiles={k: checksum(p) for k, p in paths.items()},
               tv={k: movement(base, p)['tv'] for k, p in paths.items() if k != 'base'})
    print('ANCHOR', arm, row['seed'], round(seconds, 3), proof['error'], row['tv'], flush=True)
    return row, paths, root / 'checkpoint.mwckpt'


def score(binary, checkpoint, source, paths, seed):
    files = list(dict.fromkeys([source, *paths]))
    results = grade(binary, checkpoint, files, ['--seed', str(seed), '--eval-boards', '32'])
    if gap(*results[:2]) != 0 or len(results) != len(files) + 1:
        raise ValueError('incomplete replay')
    by_file = dict(zip(files, results[1:], strict=True))
    return dict(seed=seed, boards=32, checkpoint=checksum(checkpoint), control=measure(results[0]),
                scores=[measure(by_file[p]) for p in paths])


def main(a):
    os.environ['PANEL_VERIFY_FIRST'] = '1'
    if 'PANEL_TRAINING_SEEDS' in os.environ:
        raise ValueError('unset PANEL_TRAINING_SEEDS before grading')
    doc = dict(reader=checksum(a.reader), scorer=checksum(a.binary), native_scorer=checksum(a.native),
               fits=[], independent=[])
    original = json.loads((a.original / 'scores.json').read_bytes())
    second = json.loads((a.second / 'second.json').read_bytes())
    if second['original'] != original['checkpoint'] or second['reference'] == original['rows'][0]['profile']:
        raise ValueError('unmatched continuation banks')
    with tempfile.TemporaryDirectory(dir=a.out.parent) as tmp:
        all_paths = []
        for source in a.origins:
            cases = json.loads((source / 'result.json').read_bytes())['cases']
            if len(cases) != 2 or {c['arm'] for c in cases} != {'base', WARM}:
                raise ValueError('missing training pair')
            for case in cases:
                row, paths, checkpoint = fit(a, source, case, Path(tmp) / str(len(doc['fits'])))
                # The accelerated study saved a residual flag in each three-way
                # table and included both original seeds in its identity.
                os.environ['PANEL_TRAINING_SEEDS'] = f"{case['seed']}:{case['eval_seed']}"
                try:
                    own = score(a.native, checkpoint, paths['base'], list(paths.values()), 12811 + len(doc['fits']))
                finally:
                    del os.environ['PANEL_TRAINING_SEEDS']
                if own['scores'][0] != own['control']:
                    raise ValueError('source did not replay')
                row['own'] = own
                print('OWN', [round(r['conv'], 6) for r in own['scores']], flush=True)
                all_paths.extend(paths.values())
                doc['fits'].append(row)
        if len({r['seed'] for r in doc['fits']}) != 2:
            raise ValueError('duplicate training seed')
        for i, (folder, meta, sha) in enumerate([(a.original, original, original['rows'][0]['profile']),
                                                 (a.second, second, second['reference'])]):
            state, source = folder / 'run/checkpoint.mwckpt', folder / '2-512.json'
            if (checksum(state) != meta['checkpoint'] or checksum(source) != sha or
                    checksum(folder / 'input.toml') != meta['input']):
                raise ValueError('continuation changed')
            result = score(a.binary, state, source, all_paths, 12461 + i)
            doc['independent'].append(result)
            print('ANCHOR_HOLDOUT', i, [round(r['conv'], 6) for r in result['scores']], flush=True)
    with a.out.open('x', encoding='utf8') as f:
        json.dump(doc, f, indent=2, allow_nan=False)
        f.write('\n')


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    for key in ('binary', 'native', 'reader', 'cache', 'original', 'second'):
        p.add_argument(key, type=Path)
    p.add_argument('origins', nargs=2, type=Path)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--first-turn', action='store_true', help='use the lightweight reader with first-reversal stopping')
    mode.add_argument('--repair', action='store_true', help='mix a whole response into seats harmed by one step')
    mode.add_argument('--adaptive', action='store_true', help='one evaluation per trial with backtracking')
    mode.add_argument('--subsets', action='store_true', help='withhold one seat and recheck a predicted subset')
    p.add_argument('--out', type=Path, required=True)
    main(p.parse_args())
