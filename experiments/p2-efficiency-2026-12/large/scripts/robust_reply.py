"""Reprice the common BB response, allowing the other seats to best-respond."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from blind_price import extract, line, read_solution, reach
from compare import Document
from extend_pair import WARM, measure
from panel import grade, gap
from robust_blinds import certificate
from screen import checksum


def shared_reply(prices, weights, policies, fit):
    baseline = (prices*policies).sum(2, keepdims=True)
    loss = weights[:, :, None]*(baseline-prices)
    x, proof = certificate(loss[:fit])
    return x, proof, -np.einsum('bca,ca->b', loss, x)


def replace_bb(source, target, n, expected, actions, x, step):
    key = line(n)[1]
    count = 0
    replaced = False
    if x.shape != expected.shape or not 0 <= step <= 1 or not np.isfinite(x).all() or (x < 0).any():
        raise ValueError('invalid replacement')
    np.testing.assert_allclose(x.sum(1), 1., atol=1e-12, rtol=0)
    with source.open(encoding='utf8') as f, target.open('x', encoding='utf8') as out:
        out.write('{"format":"p2-class-profile","version":1,"nodes":[')
        for node in Document(f).nodes():
            if count:
                out.write(',')
            if tuple(node['path']) == key:
                if replaced or node['actor'] != 2 or node['actions'] != actions:
                    raise ValueError('BB menu mismatch')
                np.testing.assert_allclose(node['probabilities'], expected, atol=1e-12, rtol=0)
                node['probabilities'] = ((1.-step)*expected + step*x).tolist()
                replaced = True
            out.write(json.dumps(node, separators=(',', ':'), allow_nan=False))
            count += 1
        if not replaced:
            raise ValueError('missing BB decision')
        out.write(']}')
    return count


def compare(a):
    prior = json.loads(a.previous.read_bytes())
    panel = json.loads(a.panel.read_bytes())
    if (prior['reader'] != checksum(a.reader) or panel['native_scorer'] != checksum(a.native)
            or prior['n'] != 3 or prior['fit'] != 2 or a.out.exists()):
        raise ValueError('changed source or invalid output')
    bases = [folder/arm for folder in a.origins for arm in ('base', WARM)]
    profiles = [folder/'512.json' for folder in bases]
    ev, weights, policies = [], [], []
    actions = prior['BB']['actions']
    for folder, profile, check in zip(bases, profiles, prior['files'], strict=True):
        if [checksum(folder/'run/solution.mwsol'), checksum(profile)] != check:
            raise ValueError('unmatched anchor')
        src, q, _ = read_solution(a.reader, folder/'run', profile, 3)
        if src[1][0] != actions:
            raise ValueError('different BB options')
        weights.append(reach(extract(profile, 3)[0], 0, 1326).mean(0)[1])
        policies.append(src[1][1])
        ev.append(q[1])
    x, proof, gain = shared_reply(np.asarray(ev), np.asarray(weights), np.asarray(policies), 2)
    np.testing.assert_allclose(gain, prior['BB']['relative']['gain'], rtol=0, atol=1e-12)
    result = dict(previous=checksum(a.previous), panel=checksum(a.panel), certificate=proof, cases=[])
    os.environ.update(PANEL_VERIFY_FIRST='1', RAYON_NUM_THREADS='2')
    for folder, profile, old, advantage in zip(bases, profiles, policies, gain, strict=True):
        with TemporaryDirectory(dir=a.out.parent) as name:
            paths = [profile, Path(name)/'half.json', Path(name)/'common.json']
            for target, ratio in zip(paths[1:], (.5, 1.), strict=True):
                replace_bb(profile, target, 3, old, actions, x, ratio)
            checkpoint = folder/'run/checkpoint.mwckpt'
            origin, = [r for r in panel['fits'] if r['profiles']['base']==checksum(profile)]
            if checksum(checkpoint) != origin['own']['checkpoint']:
                raise ValueError('wrong checkpoint')
            case, = [c for c in json.loads((folder.parent/'result.json').read_bytes())['cases']
                     if c['arm'] == folder.name]
            os.environ['PANEL_TRAINING_SEEDS'] = f"{case['seed']}:{case['eval_seed']}"
            seed = origin['own']['seed']
            data = grade(a.native, checkpoint, paths, ['--seed', str(seed), '--eval-boards', '32'])
            if gap(*data[:2]) or measure(data[0]) != origin['own']['control']:
                raise ValueError('native score changed')
            scores = []
            for row in data[1:]:
                if [q['seat'] for q in row['seats']] != [0, 1, 2]:
                    raise ValueError('seat order changed')
                scores.append(dict(**measure(row), seats=[{k:q[k] for k in ('gain', 'held_gain', 'value')}
                                                            for q in row['seats']]))
            result['cases'].append(dict(seed=case['seed'], arm=case['arm'], evaluation=seed,
                                        profiles=[checksum(q) for q in paths], local=float(advantage),
                                        scores=scores))
            print('ROBUST_REPLY', case['seed'], case['arm'], [r['conv'] for r in scores], flush=True)
    with a.out.open('x', encoding='utf8') as f:
        json.dump(result, f, allow_nan=False, indent=2)
        f.write('\n')


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    for key in ('reader', 'native', 'previous', 'panel'):
        p.add_argument(key, type=Path)
    p.add_argument('origins', type=Path, nargs=2)
    p.add_argument('--out', type=Path, required=True)
    compare(p.parse_args())
