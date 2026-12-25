"""Cash-only full training comparison, for the observe + whole-pack scratch build."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import tomllib

import psutil
from rank_pairs import case_text
from screen import checksum


def fixture(length):
    text = (case_text('deep').replace('boards = 24', 'boards = 32')
            .replace('max_iterations = 24', f'max_iterations = {length}')
            .replace('check_every = 24', f'check_every = {length // 2}')
            .replace('refresh_every = 2', 'refresh_every = 16')
            .replace('refresh_until = 2', 'refresh_until = 32'))
    spec = tomllib.loads(text)
    if (spec['solver']['leaves']['boards'] != 32 or spec['table']['players'] != 3
            or spec['solver']['stop']['max_iterations'] != length
            or spec['solver']['leaves']['eval_boards'] != 64
            or spec['tree'] != tomllib.loads(case_text('deep'))['tree']):
        raise ValueError('wrong calibration fixture')
    return text


def train(binary, folder, config, seed, eval_seed, width, length, threads):
    folder.mkdir()
    env = dict(os.environ, RAYON_NUM_THREADS=str(threads), PACK_WIDTH=str(width),
               PROBE_SEED=str(seed), PROBE_EVAL_SEED=str(eval_seed), LARGE_TELEMETRY=str(folder))
    compute, quality = {}, {}
    peak = 0
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(dir=folder) as tmp, (folder / 'train.log').open('wb') as log:
        with subprocess.Popen([binary, 'solve', config, '--out', Path(tmp) / 'run',
                               '--threads', str(threads)], env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT) as child:
            watch = psutil.Process(child.pid)
            for line in child.stdout:
                log.write(line)
                if line.startswith(b'COMPUTE '):
                    row = json.loads(line[8:])
                    compute[row['phase'], row['t']] = row
                    try:
                        peak = max(peak, watch.memory_info().peak_wset)
                    except psutil.NoSuchProcess:
                        pass
                elif line.startswith(b'QUALITY '):
                    row = json.loads(line[8:])
                    quality[row['phase'], row['t']] = row['eval']
                elif line.startswith(b'Error:') or b'panicked' in line:
                    print(line.decode(errors='replace').rstrip(), flush=True)
            if child.wait():
                raise RuntimeError(f'failed: {folder}')
    elapsed = time.perf_counter() - started
    points = []
    for t in (length // 2, length):
        q = quality[2, t]
        c = compute[2, t]
        pts = dict(iteration=t, seconds=c['s'], hu_seconds=c['times']['postflop'],
                   preparation=c['times']['board_preparation'], mean=q['nash_conv'] / 3,
                   peak=max(s['gain'] for s in q['seats']), held=q['held_nash_conv'] / 3,
                   aux=q['auxiliary_nash_conv'] / 3)
        points.append(pts)
    first = checksum(folder / '1-8.json')
    last = checksum(folder / f'2-{length}.json')
    if len(compute) != length + 8 or len(quality[2, length]['seats']) != 3 or not peak:
        raise ValueError('missing iterations or resources')
    return dict(width=width, seconds=elapsed, peak_bytes=peak, first=first, last=last, points=points)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('binary', type=Path)
    ap.add_argument('folder', type=Path)
    ap.add_argument('--length', type=int, default=64)
    ap.add_argument('--threads', type=int, default=3)
    ap.add_argument('--seeds', type=int, nargs='+', default=[484, 485])
    ap.add_argument('--width', type=int, default=8, choices=[2, 4, 8])
    args = ap.parse_args()
    if args.length < 32 or args.length % 16:
        ap.error('length must be a multiple of 16, at least 32')
    args.folder.mkdir()
    cfg = args.folder / 'input.toml'
    cfg.write_text(fixture(args.length), encoding='utf8', newline='\n')
    result = dict(binary=checksum(args.binary), config=checksum(cfg), threads=args.threads, cases=[])
    for i, seed in enumerate(args.seeds):
        case = dict(seed=seed, eval_seed=39000 + seed, arms=[])
        result['cases'].append(case)
        for width in ([1, args.width] if i % 2 == 0 else [args.width, 1]):
            if psutil.virtual_memory().available < 5600 * 2**20:
                raise MemoryError('not enough headroom')
            if (args.folder / 'STOP').exists():
                raise SystemExit('stop requested')
            record = train(args.binary, args.folder / f'{seed}-{width}', cfg, seed, case['eval_seed'],
                           width, args.length, args.threads)
            case['arms'].append(record)
            if len(case['arms']) == 2:
                a, b = case['arms']
                if a['first'] != b['first'] or a['last'] == b['last']:
                    raise ValueError('first-pass mismatch or no change in final PF')
            partial = args.folder / 'result.tmp'
            partial.write_text(json.dumps(result, allow_nan=False, indent=2) + '\n', encoding='utf8')
            partial.replace(args.folder / 'result.json')
            print('GAME_ARM', seed, width, record['points'][-1], flush=True)


if __name__ == '__main__':
    main()
