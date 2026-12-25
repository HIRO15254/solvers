"""Measure the cost of producing the first two PF candidates, not selecting one."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from screen import checksum


def run(binary, cache, folder, source, preview):
    reference = folder/'512.json'
    game, state = folder/'input.toml', folder/'run'
    if (checksum(reference) != source['profiles']['base'] or checksum(game) != source['config']
            or checksum(state/'solution.mwsol') != source['solution']):
        raise ValueError('different preflop snapshot')
    with tempfile.TemporaryDirectory(dir=folder) as name:
        out = Path(name)
        env = dict(os.environ, RAYON_NUM_THREADS='2', GAME_FILE=str(game), REFERENCE=str(reference),
                   RUN_DIR=str(state), FIT_OUT=str(out), EQUITY_DIR=str(cache))
        for key in ('FIT_MULTIWAY', 'PREDICT_PF', 'FIT_PREVIEW'):
            env.pop(key, None)
        if preview:
            env['FIT_PREVIEW'] = '1'
        start = time.perf_counter()
        subprocess.run([binary, 'local_refinement', '--ignored', '--nocapture'], check=True, env=env,
                       stdout=subprocess.DEVNULL)
        elapsed = time.perf_counter()-start
        tag = 'preview' if preview else 'audit'
        audit = json.loads((out/f'{tag}.json').read_bytes())
        proof = source['proof']
        for k in ('eta', 'error', 'checks', 'gaps'):
            if audit[k] != proof[k]:
                raise ValueError(f'calibration changed: {k}')
        names = ['naive', 'extra1'] if preview else ['naive', 'extra1', 'extra4', 'extra16']
        if {f.stem for f in out.glob('*.json')} != {tag, *names}:
            raise ValueError('unexpected preview outputs')
        for k in names:
            if checksum(out/f'{k}.json') != source['profiles'][k]:
                raise ValueError(f'different {k} strategy')
        if preview:
            if audit['naive'] != proof['steps'][0]['naive'] or not 0 < audit['ready'] <= audit['seconds']:
                raise ValueError('different probe or invalid clock')
            seconds = audit['seconds']
        else:
            if (len(audit['steps']) != 16 or any(s[k] != t[k]
                    for s, t in zip(audit['steps'], proof['steps'], strict=True)
                    for k in ('gain', 'naive', 't'))):
                raise ValueError('reference drift')
            seconds = audit['steps'][0]['seconds']
        if not 0 < seconds <= elapsed:
            raise ValueError('invalid timing')
        return dict(preview=preview, first_saved=seconds, wall=elapsed)


def compare(args):
    ref = json.loads(args.panel.read_bytes())
    cases = []
    for i, source in enumerate(ref['fits']):
        folder = args.folders[source['seed']-140]/source['arm']
        if args.out.exists():
            raise FileExistsError(args.out)
        runs = [run(args.binary, args.cache, folder, source, mode) for mode in (bool(i % 2), not i % 2)]
        print('PREVIEW_MATCH', source['seed'], source['arm'], runs, flush=True)
        cases.append(dict(seed=source['seed'], arm=source['arm'], profiles=source['profiles'], runs=runs))
    return dict(binary=checksum(args.binary), reference=checksum(args.panel), threads=2, cases=cases)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    for key in ('binary', 'cache', 'panel'):
        parser.add_argument(key, type=Path)
    parser.add_argument('folders', type=Path, nargs=2)
    parser.add_argument('--out', type=Path, required=True)
    a = parser.parse_args()
    doc = compare(a)
    with a.out.open('x', encoding='utf8') as file:
        json.dump(doc, file, indent=2, allow_nan=False)
        file.write('\n')
