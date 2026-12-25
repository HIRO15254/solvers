"""Fit to saved action values; change every PF seat for an independent evaluation."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from ensemble import mix
from extend_pair import WARM, measure
from panel import gap, grade
from screen import checksum
from time_panel import matched_short


RULES = ('pooled', 'dominant', 'overlap')


def fit(a, root, out):
    cases = json.loads((root / 'result.json').read_bytes())['cases']
    by_arm = {r['arm']: r for r in cases}
    if len(cases) != 2 or set(by_arm) != {'base', WARM} or len({r['seed'] for r in cases}) != 1:
        raise ValueError('expected one paired training seed')
    for arm, r in by_arm.items():
        cfg = root / arm / 'input.toml'
        if (checksum(cfg) != r['config'] or not matched_short(cfg, a.original / 'input.toml')
                or r['points'][-1]['t'] != 512 or r['points'][-1]['profile'] != checksum(root / arm / '512.json')):
            raise ValueError('incompatible or changed training output')
    source = root / WARM / '512.json'
    report = out / 'reports.json'
    env = dict(os.environ, GAME_FILE=str(root / WARM / 'input.toml'), EQUITY_DIR=str(a.cache),
               RUN_DIR=str(root / 'base/run'), REFERENCE=str(root / 'base/512.json'),
               SECOND_RUN=str(root / WARM / 'run'), SECOND_REFERENCE=str(source),
               START_PROFILE=str(source), FIT_OUT=str(out), REPORT=str(report),
               HELD_RUN=str(a.original / 'run'), HELD_REFERENCE=str(a.original / '2-512.json'))
    start = time.perf_counter()
    subprocess.run([a.reader, 'consensus_transfer', '--ignored'], env=env, check=True)
    rows = json.loads(report.read_bytes())
    if len(rows) != 3 or any(rows[1]['start']['total']):
        raise ValueError('source is not the second donor')
    paths = {'start': source}
    for rule in RULES:
        plan = out / f'{rule}.json'
        part = out / f'{rule}-16.json'
        mix(source, plan, part, right_weight=1/16)
        paths[rule] = plan
        paths[rule + '_16'] = part
    elapsed = time.perf_counter() - start
    # Check the serialized plans on a forward replay, not just the fit's in-memory policy.
    actual = out / 'actual.json'
    env.update(RUN_DIR=env['HELD_RUN'], REFERENCE=env['HELD_REFERENCE'], REPORT=str(actual),
               ALTERNATIVES=os.pathsep.join(map(str, paths.values())))
    del env['SECOND_RUN'], env['SECOND_REFERENCE']
    subprocess.run([a.reader, 'seat_replay', '--ignored'], env=env, check=True)
    scores = json.loads(actual.read_bytes())
    if scores['checks'] != rows[2]['checks']:
        raise ValueError('reference mismatch')
    first = rows[2]['start']['total']
    error = 0.
    for name, result in zip(paths, scores['rows'], strict=True):
        rule = name.removesuffix('_16')
        weight = 1/16 if rule != name else 1.
        for x, y, z in zip(first, rows[2][rule]['total'], result['total'], strict=True):
            error = max(error, abs(z - (x + weight * (y - x))))
    if error > 1e-8:
        raise ValueError('wrong sequence mixture or exported policy')
    return paths, dict(seed=cases[0]['seed'], times=elapsed, error=error,
                       profiles={name: checksum(p) for name, p in paths.items()},
                       sources=[checksum(root / arm / 'run/solution.mwsol') for arm in ('base', WARM)],
                       fit=rows)


def main(a):
    os.environ['PANEL_VERIFY_FIRST'] = '1'
    doc = dict(reader=checksum(a.reader), scorer=checksum(a.binary), fits=[], banks=[])
    original = json.loads((a.original / 'scores.json').read_bytes())
    second = json.loads((a.second / 'second.json').read_bytes())
    if original['checkpoint'] != second['original'] or second['reference'] == original['rows'][0]['profile']:
        raise ValueError('unmatched banks')
    with tempfile.TemporaryDirectory(dir=a.out.parent) as tmp:
        paths = []
        for i, root in enumerate(a.origins):
            out = Path(tmp) / str(i)
            out.mkdir()
            files, record = fit(a, root, out)
            doc['fits'].append(record)
            paths.extend(files.values())
            print('SERIALIZED', record['seed'], record['error'], round(record['times'], 3), flush=True)
        if len({r['seed'] for r in doc['fits']}) != 2:
            raise ValueError('duplicate learning seed')
        for i, (folder, manifest, sha) in enumerate([(a.original, original, original['rows'][0]['profile']),
                                                       (a.second, second, second['reference'])]):
            state = folder / 'run/checkpoint.mwckpt'
            source = folder / '2-512.json'
            if (checksum(state) != manifest['checkpoint'] or checksum(source) != sha
                    or checksum(folder / 'input.toml') != manifest['input']):
                raise ValueError('changed continuation input')
            seed = 12675 + i
            results = grade(a.binary, state, [source, *paths], ['--seed', str(seed), '--eval-boards', '32'])
            if gap(*results[:2]) != 0:
                raise ValueError('source replay failed')
            scores = iter(results[2:])
            bank = dict(seed=seed, boards=32, checkpoint=manifest['checkpoint'], source=measure(results[0]), rows=[])
            for fit_record in doc['fits']:
                evaluated = {k: measure(next(scores)) for k in fit_record['profiles']}
                bank['rows'].append(dict(seed=fit_record['seed'], values=evaluated))
                print('ALL_SEATS', seed, fit_record['seed'], [round(e['conv'], 6) for e in evaluated.values()], flush=True)
            doc['banks'].append(bank)
    with a.out.open('x', encoding='utf8') as f:
        json.dump(doc, f, indent=2, allow_nan=False)
        f.write('\n')


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    for key in ('binary', 'reader', 'cache', 'original', 'second'):
        p.add_argument(key, type=Path)
    p.add_argument('origins', nargs=2, type=Path)
    p.add_argument('--out', type=Path, required=True)
    main(p.parse_args())
