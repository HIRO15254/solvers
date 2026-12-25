"""Screen a larger probe and a budget of four model evaluations on a PF tree."""
import argparse
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import numpy as np

from anchored_panel import score
from screen import checksum
from segment_choice import verify_mix


def verify(doc, start):
    current = np.array(doc['gaps'])
    np.testing.assert_allclose(current, start, atol=1e-10, rtol=0)
    if not doc['steps'] or doc['error'] >= 1e-10:
        raise ValueError('missing trial or poor calibration')
    calls, eta, accepted = 0, .5, True
    for row in doc['steps']:
        if not accepted or calls >= 4 or row['eta'] != eta:
            raise ValueError('inconsistent search')
        grid = np.asarray(row['grid']['gain'])
        if grid.shape != (9, len(current)) or not np.isfinite(grid).all():
            raise ValueError('invalid interpolation')
        np.testing.assert_allclose(grid[0], current, atol=1e-10, rtol=0)
        i = np.where(grid.max(axis=1) <= grid[0].max(), grid.sum(axis=1), np.inf).argmin()
        if row['grid']['selected'] != i:
            raise ValueError('wrong point')
        calls += 1
        if 0 < i < 8 and calls < 4:
            calls += 1
            u = np.asarray(row['actual'])
            if u.shape != current.shape or not np.isfinite(u).all():
                raise ValueError('missing intermediate evaluation')
            accepted = u.sum() < current.sum() and u.max() <= current.max()
            if accepted:
                current = u
                eta *= i/8
        else:
            if row['actual'] is not None:
                raise ValueError('unexpected estimate')
            accepted = i == 8
            if accepted:
                current = grid[-1]
        np.testing.assert_allclose(current, row['gain'], atol=1e-10, rtol=0)
        if row['accepted'] != accepted or row['calls'] != calls:
            raise ValueError('different step or evaluation budget')
    if calls != doc['calls'] or calls < 4 and accepted:
        raise ValueError('incorrect stop')


def points(a, root, tmp, reference):
    cfg, base, run = root/'input.toml', root/'512.json', root/'run'
    if (checksum(cfg) != reference['config'] or checksum(run/'solution.mwsol') != reference['solution']
            or checksum(base) != reference['profiles']['base']):
        raise ValueError('different training source')
    tmp.mkdir()
    env = dict(os.environ, FIT_LINE='1', GAME_FILE=str(cfg), EQUITY_DIR=str(a.cache), REFERENCE=str(base),
               RUN_DIR=str(run), FIT_OUT=str(tmp))
    subprocess.run([a.reader, 'local_refinement', '--ignored', '--nocapture'], env=env, check=True)
    data = json.loads((tmp/'search.json').read_bytes())
    verify(data, reference['proof']['gaps'])
    files = [tmp/'wide.json', tmp/'line.json']
    for i, moved in enumerate((data['steps'][0]['grid']['selected'], any(r['accepted'] for r in data['steps']))):
        if not moved:
            verify_mix(base, base, files[i], 0)
            files[i] = base
    if checksum(files[0]) == checksum(files[1]):
        files[1] = files[0]
    return data, files, run/'checkpoint.mwckpt', base


def matched_scores(binary, checkpoint, origin, groups, ref):
    files = list(dict.fromkeys(p for base, pair in groups for p in pair if p != base))
    if checksum(checkpoint) != ref['checkpoint']:
        raise ValueError('different continuation')
    fresh = {}
    if files:
        scored = score(binary, checkpoint, origin, files, ref['seed'])
        if scored['control'] != ref['control'] or scored['boards'] != ref['boards']:
            raise ValueError('different control')
        fresh.update(zip(files, scored['scores'], strict=True))
    return [[fresh[p] if p != base else ref['scores'][5*i] for p in pair]
            for i, (base, pair) in enumerate(groups)]


def run(a):
    os.environ.update(RAYON_NUM_THREADS='2', PANEL_VERIFY_FIRST='1')
    prev = json.loads(a.previous.read_bytes())
    if (checksum(a.binary) != prev['scorer'] or checksum(a.native) != prev['native_scorer']
            or a.out.exists() or 'PANEL_TRAINING_SEEDS' in os.environ):
        raise ValueError('incompatible scorer, override or output exists')
    result = dict(previous=checksum(a.previous), reader=checksum(a.reader), fits=[], independent=[])
    groups = []
    with TemporaryDirectory(dir=a.out.parent) as work:
        for src in a.origins:
            for case in json.loads((src/'result.json').read_bytes())['cases']:
                prior = prev['fits'][len(groups)]
                data, files, checkpoint, base = points(a, src/case['arm'], Path(work)/str(len(groups)), prior)
                groups.append((base, files))
                os.environ['PANEL_TRAINING_SEEDS'] = f"{case['seed']}:{case['eval_seed']}"
                try:
                    own, = matched_scores(a.native, checkpoint, base, groups[-1:], prior['own'])
                finally:
                    del os.environ['PANEL_TRAINING_SEEDS']
                result['fits'].append(dict(proof=data, own=own, profiles=list(map(checksum, files))))
                print('LINE_STEP', case['seed'], case['arm'], [r['grid']['selected'] for r in data['steps']], flush=True)
        if len(groups) != len(prev['fits']):
            raise ValueError('incomplete panel')
        for bank, ref in zip(a.banks, prev['independent'], strict=True):
            result['independent'].append(matched_scores(a.binary, bank/'run/checkpoint.mwckpt',
                                                         bank/'2-512.json', groups, ref))
    with a.out.open('x', encoding='utf8') as f:
        json.dump(result, f, indent=2, allow_nan=False)
        f.write('\n')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for key in ('binary', 'native', 'reader', 'cache', 'previous'):
        p.add_argument(key, type=Path)
    p.add_argument('origins', nargs=2, type=Path)
    p.add_argument('--banks', nargs=2, type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    run(p.parse_args())
