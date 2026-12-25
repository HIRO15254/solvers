"""Replay the lightweight fit until mean/peak relative regret stops improving."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from anchor_select import summarize
from panel import gap, grade
from screen import checksum


def turning_point(proof):
    before = proof['gaps']
    previous = 1.0
    for i, step in enumerate(proof['steps'], 1):
        after = step['gain']
        ratio = max(sum(after)/sum(before), max(after)/max(before))
        if step['t'] != i or abs(ratio-step['ratio']) > 1e-12:
            raise ValueError('inconsistent score')
        if ratio >= previous:
            if i != len(proof['steps']):
                raise ValueError('evaluations past first reversal')
            return i-1
        previous = ratio
    if len(proof['steps']) != 16:
        raise ValueError('missing update')
    return 16


def adaptive_point(proof):
    before = proof['gaps']
    if not 1 <= len(proof['steps']) <= 16 or min(before) < 0 or max(before) <= 0:
        raise ValueError('invalid initial score or trial count')
    previous, eta, kept = 1.0, 0.125, 0
    for i, step in enumerate(proof['steps'], 1):
        after = step['gain']
        ratio = max(sum(after)/sum(before), max(after)/max(before))
        if (step['t'] != i or eta != step['eta'] or len(after) != len(before)
                or not abs(ratio-step['ratio']) <= 1e-12 or step['accepted'] != (ratio < previous)):
            raise ValueError('inconsistent adaptive update')
        if ratio < previous:
            previous, kept = ratio, i
            eta = min(1.0, eta * 2)
        elif eta > 0.03125:
            eta *= 0.5
        elif i == len(proof['steps']):
            return kept
        else:
            raise ValueError('retried below minimum')
    if len(proof['steps']) != 16:
        raise ValueError('unfinished adaptive trace')
    return kept


def run(a, old, prior, seed, tmp):
    folder = a.study / old['name']
    src = folder / f"2-{old['t']}.json"
    root = folder / 'run'
    state = root / 'checkpoint.mwckpt'
    cfg = folder / 'input.toml'
    if (old['name'] != prior['name'] or checksum(src) != old['profiles']['base']
            or checksum(cfg) != old['config'] or checksum(root/'solution.mwsol') != old['solution']
            or checksum(state) != old['checkpoint'] or prior['banks'][0]['checkpoint'] != old['checkpoint']):
        raise ValueError('mismatched saved game')
    env = dict(os.environ, FIT_MULTIWAY='1', GAME_FILE=str(cfg), REFERENCE=str(src),
               FIT_OUT=str(tmp), EQUITY_DIR=str(a.cache), RUN_DIR=str(root))
    start = time.perf_counter()
    subprocess.run([a.reader, 'local_refinement', '--ignored', '--nocapture'], env=env, check=True)
    elapsed = time.perf_counter()-start
    proof = json.loads((tmp/'audit.json').read_bytes())
    pick = adaptive_point(proof) if a.adaptive else turning_point(proof)
    if pick != proof['kept'] or proof['gaps'] != old['model']['gaps']:
        raise ValueError('wrong stopping point or initial score')
    if a.scaled:
        if not proof['loss'] > 0 or not abs(proof['eta'] * proof['loss'] - 16) < 1e-12:
            raise ValueError('mismatched cash loss scale')
    elif a.adaptive:
        if proof['steps'][0]['gain'] != old['model']['steps'][0]['naive']:
            raise ValueError('initial trial differs from predictor')
    else:
        for x, y in zip(proof['steps'], old['model']['steps']):
            if x['gain'] != y['gain'] or x['naive'] != y['naive']:
                raise ValueError('trajectory mismatch')
    path = tmp/'picked.json' if pick else src
    sha = checksum(path)
    original = prior['banks'][0]['scores']
    reused = next((k for k in ('base', 'fit') if prior['profiles'][k] == sha), None)
    if reused:
        score = original[reused]
    else:
        results = grade(a.binary, state, [src, path], ['--seed', str(seed), '--eval-boards', '32'])
        if gap(*results[:2]) != 0 or summarize(results[0]) != original['base']:
            raise ValueError('changed reference evaluation')
        score = summarize(results[2])
    print('TURN', old['name'], pick, round(elapsed, 2), reused, score['conv'], flush=True)
    return dict(name=old['name'], selected=pick, profile=sha, elapsed=elapsed,
                proof=proof, reused=reused, score=score, previous=original)


def main(a):
    os.environ.update(PANEL_VERIFY_FIRST='1', RAYON_NUM_THREADS='2')
    fit = json.loads(a.fit.read_bytes())
    paid = json.loads(a.paid.read_bytes())
    if (a.out.exists() or paid['origin'] != checksum(a.fit) or paid['scorer'] != checksum(a.binary)
            or paid['boards'] != 32):
        raise ValueError('incompatible paid study')
    report = dict(reader=checksum(a.reader), source=checksum(a.paid), seed=paid['seed'], cases=[])
    for old, prior in zip(fit['cases'], paid['cases'], strict=True):
        with tempfile.TemporaryDirectory(dir=a.out.parent) as tmp:
            report['cases'].append(run(a, old, prior, paid['seed'], Path(tmp)))
    with a.out.open('x', encoding='utf8') as out:
        json.dump(report, out, indent=2, allow_nan=False)
        out.write('\n')


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    for key in ('binary', 'reader', 'cache', 'study', 'fit', 'paid', 'out'):
        parser.add_argument(key, type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--adaptive', action='store_true', help='one evaluation per trial with backtracking')
    mode.add_argument('--scaled', action='store_true', help='two evaluations with loss-scaled step size')
    main(parser.parse_args())
