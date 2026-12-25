"""Select a common PF step without rescoring the subgame at each trial point."""
import argparse
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import numpy as np

from anchored_panel import score
from compare import Document
from screen import checksum


def verify(record, reference):
    for key, endpoint in [('fast', 'naive'), ('slow', 'gain')]:
        data = record[key]
        scores = np.asarray(data['gain'])
        if scores.shape != (9, len(reference['gaps'])) or not np.isfinite(scores).all():
            raise ValueError('bad score grid')
        usable = scores.max(1) <= scores[0].max()
        best = int(np.where(usable, scores.sum(1), np.inf).argmin())
        if best != data['selected']:
            raise ValueError('different step selection')
        np.testing.assert_allclose(scores[0], reference['gaps'], rtol=0, atol=1e-10)
        np.testing.assert_allclose(scores[-1], reference['steps'][0][endpoint], rtol=0, atol=1e-10)


def verify_mix(base, end, result, index):
    # A saved profile may be pretty-printed or re-encoded from parsed
    # floating point rows. Check the tree and mixture, not its whitespace.
    worst = 0.
    with base.open(encoding='utf8') as f, end.open(encoding='utf8') as g, result.open(encoding='utf8') as h:
        for a, b, x in zip(*(Document(stream).nodes() for stream in (f, g, h)), strict=True):
            if any(a[k] != row[k] for row in (b, x) for k in ('actor', 'path', 'actions')):
                raise ValueError('different nodes in interpolation')
            left, right, actual = [np.asarray(row['probabilities']) for row in (a, b, x)]
            if any(p.shape != (169, len(a['actions'])) for p in (left, right, actual)):
                raise ValueError('different hand menus')
            expected = (1-index/8)*left + (index/8)*right
            error = np.abs(actual-expected).max()
            if not np.isfinite(error) or error > 8*np.finfo(float).eps:
                raise ValueError(f'different profile at {index}/8, max error {error}')
            worst = max(worst, float(error))
    return worst


def generate(a, source, case, prior, folder):
    root = source / case['arm']
    cfg, run, base = root / 'input.toml', root / 'run', root / '512.json'
    if (prior['arm'] != case['arm'] or prior['seed'] != case['seed'] or checksum(cfg) != prior['config']
            or checksum(run / 'solution.mwsol') != prior['solution'] or checksum(base) != prior['profiles']['base']):
        raise ValueError('different calibration point')
    folder.mkdir()
    env = dict(os.environ, GAME_FILE=str(cfg), EQUITY_DIR=str(a.cache), RUN_DIR=str(run),
               REFERENCE=str(base), FIT_OUT=str(folder), FIT_SEGMENT='1')
    subprocess.run([a.reader, 'local_refinement', '--ignored', '--nocapture'], env=env, check=True)
    record = json.loads((folder / 'segment.json').read_bytes())
    verify(record, prior['proof'])
    files = [base, folder / 'naive.json', folder / 'extra1.json']
    if any(checksum(p) != prior['profiles'][k] for k, p in zip(('base', 'naive', 'extra1'), files)):
        raise ValueError('endpoint changed')
    for mode, name, endpoint in [('fast', 'damped', 1), ('slow', 'refined', 2)]:
        idx = record[mode]['selected']
        path = folder / f'{name}.json'
        record[mode]['max_error'] = verify_mix(base, files[endpoint], path, idx)
        if idx in (0, 8):
            path = files[endpoint if idx else 0]
        files.append(path)
    return record, files, run / 'checkpoint.mwckpt'


def evaluate_prior(binary, checkpoint, base, groups, prior):
    known = {checksum(p): item for i, files in enumerate(groups)
             for p, item in zip(files[:3], prior['scores'][5*i:5*i+3], strict=True)}
    missing = {checksum(p): p for files in groups for p in files[3:] if checksum(p) not in known}
    if checksum(checkpoint) != prior['checkpoint']:
        raise ValueError('different checkpoint')
    if missing:
        fresh = score(binary, checkpoint, base, list(missing.values()), prior['seed'])
        if fresh['control'] != prior['control'] or fresh['boards'] != prior['boards']:
            raise ValueError('different evaluation')
        known.update(zip(missing, fresh['scores'], strict=True))
    return dict(fresh=len(missing), scores=[[known[checksum(p)] for p in files] for files in groups])


def main(a):
    os.environ.update(RAYON_NUM_THREADS='2', PANEL_VERIFY_FIRST='1')
    reference = json.loads(a.previous.read_bytes())
    if (checksum(a.binary) != reference['scorer'] or checksum(a.native) != reference['native_scorer']
            or 'PANEL_TRAINING_SEEDS' in os.environ or a.out.exists()):
        raise ValueError('different scorer, seed override or existing output')
    result = dict(reader=checksum(a.reader), previous=checksum(a.previous), fits=[], independent=[],
                  order=['base', 'naive', 'extra1', 'damped', 'refined'])
    with TemporaryDirectory(dir=a.out.parent) as tmp:
        groups = []
        for src in a.origins:
            for case in json.loads((src / 'result.json').read_bytes())['cases']:
                i = len(groups)
                prior = reference['fits'][i]
                record, files, checkpoint = generate(a, src, case, prior, Path(tmp)/str(i))
                groups.append(files)
                os.environ['PANEL_TRAINING_SEEDS'] = f"{case['seed']}:{case['eval_seed']}"
                try:
                    own = evaluate_prior(a.native, checkpoint, files[0], [files], prior['own'])
                finally:
                    del os.environ['PANEL_TRAINING_SEEDS']
                result['fits'].append(dict(record=record, profiles=[checksum(p) for p in files], own=own))
                print('SEGMENT', i, record['fast']['selected'], record['slow']['selected'], own['fresh'], flush=True)
        if len(groups) != len(reference['fits']):
            raise ValueError('missing fit')
        for bank, prior in zip(a.banks, reference['independent'], strict=True):
            result['independent'].append(evaluate_prior(a.binary, bank / 'run/checkpoint.mwckpt',
                                                         bank / '2-512.json', groups, prior))
    with a.out.open('x', encoding='utf8') as f:
        json.dump(result, f, indent=2, allow_nan=False)
        f.write('\n')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for key in ('binary', 'native', 'reader', 'cache', 'previous'):
        p.add_argument(key, type=Path)
    p.add_argument('origins', nargs=2, type=Path)
    p.add_argument('--banks', nargs=2, required=True, type=Path)
    p.add_argument('--out', required=True, type=Path)
    main(p.parse_args())
