"""Interleave two test binaries. Only HU shape and folded-card traversal time count."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
from statistics import median
import subprocess

from screen import FIXTURES, checksum


def sample(binary, game):
    env = dict(os.environ, RUST_TEST_THREADS='1', RAYON_NUM_THREADS='1')
    if game == 'fold':
        name = 'fold_factor_replay'
    else:
        name = 'hu_shape_bench'
        env['GAME_FILE'] = str(FIXTURES / f'{game}.toml')
    output = subprocess.check_output([binary, name, '--ignored', '--nocapture'], env=env, text=True)
    if game == 'fold':
        rows = [json.loads(s.split('REPLAY_FACTORS ')[1]) for s in output.splitlines() if 'REPLAY_FACTORS ' in s]
        if len(rows) != 8:
            raise ValueError('expected four full and four partial support cases')
        return [r['hash'] for r in rows], 1000 * sum(r['seconds'] for r in rows)
    line, = [s.split('shapes ')[1].split() for s in output.splitlines() if 'shapes ' in s]
    if int(line[1]) != min(int(line[0]), 12) or not int(line[1]):
        raise ValueError('incomplete HU workload')
    return line[-1], float(line[-2])


def measure(paths, game):
    reference = None
    durations = [[], []]
    # Warm up each executable. Both start first in two measured blocks.
    for block in ['AB', 'ABBA', 'BAAB', 'BAAB', 'ABBA']:
        for letter in block:
            i = int(letter == 'B')
            fingerprint, ms = sample(paths[i], game)
            if reference is None:
                reference = fingerprint
            if fingerprint != reference or not ms > 0:
                raise ValueError('changed output or missing timer')
            if len(block) > 2:
                durations[i].append(ms)
    a, b = durations
    ratios = [sum(b[i:i+2]) / sum(a[i:i+2]) for i in range(0, len(a), 2)]
    print('NATIVE_PAIR', game, median(ratios), min(ratios), max(ratios), flush=True)
    return dict(hashes=reference, ms=durations, ratios=ratios, median=median(ratios),
                fixture=checksum(FIXTURES / f'{game}.toml') if game != 'fold' else None)


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('control', type=Path)
    p.add_argument('candidate', type=Path)
    p.add_argument('out', type=Path)
    args = p.parse_args()
    pair = [args.control, args.candidate]
    data = dict(binaries=list(map(checksum, pair)), games={})
    for key in ('g3', 'g4i', 'g4c', 'h2', 'fold'):
        data['games'][key] = measure(pair, key)
    with args.out.open('x', encoding='utf8') as f:
        json.dump(data, f, indent=2, allow_nan=False)
        f.write('\n')
