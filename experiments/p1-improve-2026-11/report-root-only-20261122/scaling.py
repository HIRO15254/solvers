"""Linux paired single-board scaling check for report (not a convergence comparison)."""
import argparse
import csv
import io
import json
import os
from pathlib import Path
import statistics
import subprocess
import tempfile

from acceptance import ROOT, sha

BOARD = 'Ks7h2d'
CASES = {
    'target-3bp': ROOT / 'examples/hu-postflop/flop_3bp.toml',
    'three-iteration-srp': ROOT / 'examples/hu-postflop/flop_srp.toml',
}


def config_text(source, name, threads):
    text = source.read_text(encoding='utf-8')
    target = 'target = "0.1%pot"'
    if text.count(target) != 1:
        raise ValueError(f'{source}: expected exactly one target')
    if name == 'three-iteration-srp':
        text = text.replace(target, 'max_iterations = 3\ncheck_every = 3')
    if text.count('[run]') == 1:
        text = text.replace('[run]', f'[run]\nthreads = {threads}', 1)
    elif '[run]' not in text:
        text += f'\n[run]\nthreads = {threads}\n'
    else:
        raise ValueError(f'{source}: multiple run sections')
    return text


def main(base, candidate, output, timeout, source_revision):
    if output.exists():
        raise FileExistsError(output)
    binaries = {'base': sha(base), 'candidate': sha(candidate)}
    if binaries['base'] == binaries['candidate']:
        raise ValueError('baseline and candidate binaries have identical SHA-256; refusing A/A benchmark')
    source_files = [ROOT / 'crates/hu-postflop/src' / name for name in ('run.rs', 'report.rs', 'index.rs')]
    data = {'source_revision': source_revision, 'source_sha256': {str(p.relative_to(ROOT)): sha(p) for p in source_files},
            'binaries': binaries, 'cases': {}}
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for name, source in CASES.items():
            reference = None
            for threads in (16, 32):
                config = tmp / 'config.toml'
                config.write_text(config_text(source, name, threads), encoding='utf-8')
                record = {'config_sha256': sha(config), 'source_config_sha256': sha(source),
                          'board': BOARD, 'pairs': []}
                env = dict(os.environ, RAYON_NUM_THREADS=str(threads))
                stderr_reference = None
                for rep in range(-1, 3):
                    pair = {}
                    order = [('base', base), ('candidate', candidate)]
                    for variant, binary in (order if rep % 2 == 0 else reversed(order)):
                        timing = tmp / 'time.txt'
                        command = ['/usr/bin/time', '-f', '%e %M', '-o', str(timing), str(binary),
                                   'report', str(config), '--boards', BOARD]
                        result = subprocess.run(command, capture_output=True, text=True, encoding='utf-8',
                                                env=env, timeout=timeout, check=True)
                        seconds, rss = timing.read_text().split()
                        rows = list(csv.DictReader(io.StringIO(result.stdout)))
                        if len(rows) != 1 or 'wall_s' not in rows[0]:
                            raise ValueError((name, 'unexpected CSV', result.stdout))
                        del rows[0]['wall_s']
                        row = rows[0]
                        if row.get('board', '').replace(' ', '') != BOARD or int(row['iterations']) < 1:
                            raise ValueError((name, 'unexpected board or iterations', row))
                        if name == 'three-iteration-srp' and int(row['iterations']) != 3:
                            raise ValueError((name, 'expected exactly three iterations', row))
                        if name == 'target-3bp' and not float(row['nash_conv']) <= 0.002 * 22.5:
                            raise ValueError((name, 'missed 0.1% pot target', row))
                        if reference is None:
                            reference = rows
                        if rows != reference:
                            raise ValueError((name, threads, variant, 'CSV differs', reference, rows))
                        if stderr_reference is None:
                            stderr_reference = result.stderr
                        if result.stderr != stderr_reference:
                            raise ValueError((name, threads, variant, 'stderr differs', stderr_reference, result.stderr))
                        pair[variant] = {'seconds': float(seconds), 'peak_rss_kib': int(rss)}
                    if rep >= 0:
                        record['pairs'].append(pair)
                record['rows'] = reference
                record['stderr'] = stderr_reference
                record['median_paired_ratio'] = statistics.median(
                    p['candidate']['seconds'] / p['base']['seconds'] for p in record['pairs'])
                data['cases'][f'{name}-{threads}'] = record
                output.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
                print(name, threads, record['median_paired_ratio'], flush=True)


def default_revision():
    try:
        return subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True, stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        return 'unavailable; supply --source-revision'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base', type=Path)
    parser.add_argument('candidate', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--timeout', type=int, default=1800, help='per-process seconds')
    parser.add_argument('--source-revision', default=default_revision(), help='candidate source base revision')
    args = parser.parse_args()
    main(args.base.resolve(strict=True), args.candidate.resolve(strict=True), args.output, args.timeout, args.source_revision)
