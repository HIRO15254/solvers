"""Same-boot Linux paired report A/B."""
import argparse
import csv
import importlib.util
import io
import json
import os
from pathlib import Path
import statistics
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[3]
PREVIOUS = ROOT / 'experiments/p1-improve-2026-11/report-root-only-20261122'
spec = importlib.util.spec_from_file_location('previous_acceptance', PREVIOUS / 'acceptance.py')
previous = importlib.util.module_from_spec(spec)
spec.loader.exec_module(previous)
sha = previous.sha

CASES = {
    'converged-4bp': (ROOT / 'examples/hu-postflop/flop_4bp.toml', 'Ks7h2d', 'target'),
    'wide-srp-startup': (ROOT / 'examples/hu-postflop/flop_srp.toml', 'Ks7h2d', 'short'),
    'normal-turn': (ROOT / 'experiments/p1-improve-2026-11/configs/turn_srp.toml', 'Ks7h2d3c', 'target'),
    'independent-3bp': (ROOT / 'examples/hu-postflop/flop_3bp.toml', 'Ks7h2d', 'short'),
    'profile-control': (Path(__file__).with_name('profile.toml'), '2s7sKs4h3d', 'profile'),
}


def config_text(source, mode, threads):
    text = source.read_text(encoding='utf-8')
    if mode == 'short':
        target = 'target = "0.1%pot"'
        if text.count(target) != 1:
            raise ValueError(source)
        text = text.replace(target, 'max_iterations = 3\ncheck_every = 3')
    if '[run]' in text:
        if 'threads = 1\n' in text:
            text = text.replace('threads = 1\n', f'threads = {threads}\n')
        else:
            text = text.replace('[run]', f'[run]\nthreads = {threads}', 1)
    else:
        text += f'\n[run]\nthreads = {threads}\n'
    return text


def main(base, candidate, output, timeout, revision):
    if output.exists():
        raise FileExistsError(output)
    binaries = {'base': sha(base), 'candidate': sha(candidate)}
    if binaries['base'] == binaries['candidate']:
        raise ValueError('identical binaries; refusing A/A benchmark')
    source_files = [ROOT / 'crates/hu-postflop/src' / name
                    for name in ('postflop.rs', 'run.rs', 'report.rs', 'index.rs')]
    data = {'base_revision': revision, 'binaries': binaries,
            'candidate_postflop_sha256': sha(source_files[0]),
            'source_sha256': {str(p.relative_to(ROOT)): sha(p) for p in source_files},
            'cases': {}}
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for name, (source, board, mode) in CASES.items():
            reference = None
            for threads in (16, 32):
                config = tmp / 'config.toml'
                config.write_text(config_text(source, mode, threads), encoding='utf-8')
                record = {'config_sha256': sha(config), 'source_config_sha256': sha(source),
                          'board': board, 'pairs': []}
                env = dict(os.environ, RAYON_NUM_THREADS=str(threads))
                stderr_reference = None
                for rep in range(-1, 3):
                    pair = {}
                    order = [('base', base), ('candidate', candidate)]
                    for variant, binary in (order if rep % 2 == 0 else reversed(order)):
                        timing = tmp / 'time.txt'
                        command = ['/usr/bin/time', '-f', '%M', '-o', str(timing), str(binary),
                                   'report', str(config), '--boards', board]
                        start = time.perf_counter()
                        result = subprocess.run(command, capture_output=True, text=True, encoding='utf-8',
                                                env=env, timeout=timeout, check=True)
                        seconds = time.perf_counter() - start
                        rss = int(timing.read_text().strip())
                        rows = list(csv.DictReader(io.StringIO(result.stdout)))
                        if len(rows) != 1 or 'wall_s' not in rows[0]:
                            raise ValueError((name, 'unexpected CSV', result.stdout))
                        del rows[0]['wall_s']
                        row = rows[0]
                        if row.get('board', '').replace(' ', '') != board or int(row['iterations']) < 1:
                            raise ValueError((name, 'unexpected board or iterations', row))
                        if mode == 'short' and int(row['iterations']) != 3:
                            raise ValueError((name, 'expected three iterations', row))
                        if mode == 'target':
                            pot = 48.5 if name == 'converged-4bp' else 5.5
                            if not float(row['nash_conv']) <= 0.002 * pot:
                                raise ValueError((name, 'target not reached', row))
                        if reference is None:
                            reference = rows
                        if rows != reference:
                            raise ValueError((name, threads, variant, 'CSV differs', reference, rows))
                        if stderr_reference is None:
                            stderr_reference = result.stderr
                        if result.stderr != stderr_reference:
                            raise ValueError((name, threads, variant, 'stderr differs', stderr_reference, result.stderr))
                        pair[variant] = {'seconds': seconds, 'peak_rss_kib': rss}
                    if rep >= 0:
                        record['pairs'].append(pair)
                record['rows'] = reference
                record['stderr'] = stderr_reference
                record['median_paired_ratio'] = statistics.median(
                    p['candidate']['seconds'] / p['base']['seconds'] for p in record['pairs'])
                data['cases'][f'{name}-{threads}'] = record
                output.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
                print(name, threads, record['median_paired_ratio'], flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base', type=Path)
    parser.add_argument('candidate', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--timeout', type=int, default=600)
    parser.add_argument('--source-revision', required=True)
    args = parser.parse_args()
    main(args.base.resolve(strict=True), args.candidate.resolve(strict=True), args.output, args.timeout, args.source_revision)
