"""Paired report process timings; fail on any non-time CSV difference (Linux)."""
import argparse
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import statistics
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[3]
PREVIOUS = ROOT / 'experiments/p1-improve-2026-11/report-equity-20261122'
CASES = {
    'narrow-flop': (PREVIOUS / 'flop.toml', 'Ks7h2d,Kh8d3s,Kc7c2d'),
    'narrow-turn': (PREVIOUS / 'turn.toml', 'Ks7h2d3c,Kh8d3s4c,Kc7c2d9h'),
    'dense-flop': (PREVIOUS / 'flop.toml', 'Ks7h2d,Kh8d3s,Kc7c2d'),
    'dense-turn': (PREVIOUS / 'turn.toml', 'Ks7h2d3c,Kh8d3s4c,Kc7c2d9h'),
    'target-flop': (ROOT / 'examples/hu-postflop/flop_4bp.toml', 'Ks7h2d,Kh8d3s,Kc7c2d'),
    'target-turn': (ROOT / 'experiments/p1-improve-2026-11/configs/turn_srp.toml', 'Ks7h2d3c,Kh8d3s4c,Kc7c2d9h'),
}

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def main(base, candidate, output, timeout):
    if output.exists():
        raise FileExistsError(output)
    data = {'binaries': {'base': sha(base), 'candidate': sha(candidate)}, 'cases': {}}
    if data['binaries']['base'] == data['binaries']['candidate']:
        raise ValueError('baseline and candidate binaries have identical SHA-256; refusing A/A benchmark')
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        for name, (source, boards) in CASES.items():
            reference = None
            for threads in (16, 32):
                text = source.read_text(encoding='utf-8')
                if name.startswith('dense-'):
                    for old in ('AA,KK,QQ,AKs,AQs,KQs,76s', 'JJ,TT,99,AJs,KJs,QJs,T9s,98s'):
                        if text.count(old) != 1:
                            raise ValueError((name, old))
                        text = text.replace(old, 'random')
                if '[run]' in text:
                    if text.count('threads = 1\n') != 1:
                        raise ValueError(source)
                    text = text.replace('threads = 1\n', f'threads = {threads}\n')
                else:
                    text += f'\n[run]\nthreads = {threads}\n'
                config = d / 'case.toml'
                config.write_text(text, encoding='utf-8')
                record = {'config_sha256': sha(config), 'boards': boards, 'pairs': []}
                env = dict(os.environ, RAYON_NUM_THREADS=str(threads))
                reference_stderr = None
                for rep in range(-1, 5):
                    pair = {}
                    order = [('base', base), ('candidate', candidate)]
                    for variant, binary in (order if rep % 2 == 0 else reversed(order)):
                        rss = d / 'rss.txt'
                        command = ['/usr/bin/time', '-f', '%M', '-o', str(rss), str(binary), 'report', str(config), '--boards', boards]
                        start = time.perf_counter()
                        proc = subprocess.run(command, capture_output=True, text=True, encoding='utf-8', env=env, timeout=timeout, check=True)
                        elapsed = time.perf_counter() - start
                        rows = list(csv.DictReader(io.StringIO(proc.stdout)))
                        if len(rows) != len(boards.split(',')) or not rows or 'wall_s' not in rows[0]:
                            raise ValueError((name, proc.stdout, proc.stderr))
                        for row in rows:
                            del row['wall_s']
                        if reference is None:
                            reference = rows
                        stderr = proc.stderr.strip()
                        if reference_stderr is None:
                            reference_stderr = stderr
                        if stderr != reference_stderr:
                            raise ValueError((name, threads, variant, 'stderr differs', reference_stderr, stderr))
                        if rows != reference:
                            raise ValueError((name, threads, variant, reference, rows))
                        if name.startswith('target-'):
                            pot = {'target-flop': 48.5, 'target-turn': 5.5}[name]
                            if any(float(row['nash_conv']) > 0.002 * pot for row in rows):
                                raise ValueError(('target not reached', rows))
                        pair[variant] = {'seconds': elapsed, 'peak_rss_kib': int(rss.read_text())}
                    if rep >= 0:
                        record['pairs'].append(pair)
                record['rows'] = reference
                record['median_paired_ratio'] = statistics.median(p['candidate']['seconds'] / p['base']['seconds'] for p in record['pairs'])
                record['stderr'] = reference_stderr
                data['cases'][f'{name}-{threads}'] = record
                output.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
                print(name, threads, record['median_paired_ratio'], flush=True)

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base', type=Path)
    parser.add_argument('candidate', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--timeout', type=int, default=600, help='per-process seconds')
    args = parser.parse_args()
    main(args.base.resolve(strict=True), args.candidate.resolve(strict=True), args.output, args.timeout)
