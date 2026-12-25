"""Spend the HU savings on further PF updates; freeze the same tables after t=96."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import tomllib

from screen import checksum


def measure(e, seats):
    if len(e['seats']) != seats:
        raise ValueError('unexpected player count')
    return dict(conv=e['nash_conv']/seats, held=e['held_nash_conv']/seats,
                worst=max(s['gain'] for s in e['seats']), aux=e['auxiliary_nash_conv']/seats)


def run(a):
    proof = json.loads(a.study.read_bytes())
    if a.transfer:
        # Use the existing unmodified run for input, prefix and common tables.
        # Run the alternating arm directly to 144, not to 96 and then again.
        case, = [r for r in proof['cases'] if r['seed'] == a.seed and r['arm'] == 'seed3+shallow+launch=8']
        name = case['arm'] + f'+reuse={a.transfer_mode}'
    else:
        case, = [r for r in proof['cases'] if r['seed'] == a.seed and r['arm'] != 'base']
        name = case['arm']
        if proof['binary'] != checksum(a.binary) or not proof['endpoint_only'] or not name.endswith('+reuse=1'):
            raise ValueError('requires the same endpoint-only alternate-turn build')
    source = a.study.parent / f"{a.seed}-{case['arm']}" / 'input.toml'
    if checksum(source) != case['config']:
        raise ValueError('input changed')
    text = source.read_text(encoding='utf8')
    if text.count('max_iterations = 96') != 1 or 'refresh_until = 96' not in text:
        raise ValueError('unexpected horizon')
    config = a.out / 'input.toml'
    log = a.out / 'training.log'
    extended = text.replace('max_iterations = 96', 'max_iterations = 144')
    if a.collect:
        if config.read_text(encoding='utf8') != extended:
            raise ValueError('different extension config')
        if checksum(a.out / 'prefix-16.json') != case['prefix']:
            raise ValueError('different saved first pass')
        return collect(a, case, name, config, log)
    a.out.mkdir()
    config.write_text(extended, encoding='utf8', newline='\n')
    with TemporaryDirectory(dir=a.out) as scratch, log.open('wb') as stream:
        folder = Path(scratch)
        for t in range(16, 145, 16):
            os.link(a.tables / f'refresh-{min(t,96)}.bin', folder / f'refresh-{t}.bin')
        root = folder / 'run'
        env = dict(os.environ, PROBE_ARM=name, PROBE_SEED=str(a.seed), PROBE_DIR=str(a.out),
                   FIRST_PROFILE=str(root / 'pass1.profile.json'), PROBE_ENDPOINT_ONLY='1',
                   PROBE_EVAL_SEED=str(case['eval_seed']), STANDARD_TABLES=str(folder),
                   RAYON_NUM_THREADS=str(proof['threads']))
        subprocess.run([a.binary, 'solve', config, '--out', root, '--threads', str(proof['threads'])],
                       env=env, stdout=stream, stderr=subprocess.STDOUT, check=True)
        if checksum(root / 'pass1.profile.json') != case['prefix']:
            raise ValueError('different first pass')
    return collect(a, case, name, config, log)


def collect(a, case, name, config, log):
    seats = tomllib.loads(config.read_text(encoding='utf8'))['table']['players']
    lines = log.read_text(encoding='utf8').splitlines()
    def events(tag):
        return [line[len(tag) + 1:] for line in lines if line.startswith(tag + ' ')]
    if [int(v.split()[1]) for v in events('TABLE') if v.startswith('2 ')] != [1,32,64,96]:
        raise ValueError('refresh schedule changed')
    initial, last = map(json.loads, events('PROBE'))
    common, = map(json.loads, events('COMMON'))
    final, = events('SOURCE')
    snaps = list(map(json.loads, events('SNAPSHOT')))
    if initial['iteration'] != 16 or common['iteration'] != 144 or last['iteration'] != 144:
        raise ValueError('unexpected evaluation schedule')
    snaps.append(dict(iteration=144, source=final, reference=common['hash'], seconds=last['seconds']))
    points = []
    for t, r in zip(range(16, 145, 16), snaps, strict=True):
        ref = case['points'][min(t,96)//16-1]
        h = checksum(a.out / f'{t}.json')
        match = t <= (16 if a.transfer else 96)
        if r['iteration'] != t or (match and h != ref['profile']):
            raise ValueError(f'PF mismatch at {t}')
        if ((match and ref['table'] != r['source']) or ref['common_table'] != r['reference']
                or (t > 96 and r['source'] != points[-1]['table'])):
            raise ValueError(f'table mismatch at {t}')
        if a.transfer and t == 32 and h == ref['profile']:
            raise ValueError('alternate training schedule did not run')
        points.append(dict(t=t, seconds=r['seconds']+initial['seconds'], profile=h, table=r['source']))
    return dict(seed=a.seed, arm=name, original=checksum(a.study), binary=checksum(a.binary),
                config=checksum(config), points=points,
                native=measure(last['evaluation'], seats), common=measure(common['evaluation'], seats))


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('binary', type=Path)
    p.add_argument('study', type=Path)
    p.add_argument('tables', type=Path)
    p.add_argument('seed', type=int)
    p.add_argument('out', type=Path)
    p.add_argument('--transfer', action='store_true', help='use a transfer.json control instead of a prior 96-step alternate run')
    p.add_argument('--transfer-mode', type=int, choices=(1,3,4,5), default=1,
                   help='1: last overlap, 3: pooled prices, 4: interleaved, 5: stagger only after first fold')
    p.add_argument('--collect', action='store_true', help='collect an already completed trial from its log and PF exports')
    a = p.parse_args()
    if not a.transfer and a.transfer_mode != 1:
        p.error('a different price method requires --transfer')
    result = run(a)
    with (a.out / 'result.json').open('x', encoding='utf8') as f:
        json.dump(result, f, indent=2, allow_nan=False)
        f.write('\n')
    print('TURN_EXTENSION', a.seed, result['points'][-1]['seconds'], result['native'], flush=True)
