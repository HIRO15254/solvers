"""Reproduce stock solution/checkpoint pairs and run a read-only conditional river audit."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = '4d15a79a628056db579bec0f926b005070a9b4da'
CASES = {
    'flop': ('examples/hu-postflop/flop_4bp.toml', 'xx[8h]xx[4d]', 'oop', 'AdKh', 106),
    'turn': ('experiments/p1-improve-2026-11/configs/turn_srp.toml', 'xx[3h]', 'ip', 'Kd3d', 376),
}
QUALITY = ('iterations', 'evP0', 'evP1', 'explP0', 'explP1', 'nashConv')


def git_data(name):
    return subprocess.check_output(['git', 'show', f'{BASE}:{name}'], cwd=ROOT)


def digest(path):
    with path.open('rb') as fp:
        return hashlib.file_digest(fp, 'sha256').hexdigest()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def emit(path, data):
    with path.open('x', encoding='utf-8', newline='\n') as out:
        json.dump(data, out, indent=2, allow_nan=False)
        out.write('\n')


def read(path):
    return json.loads(path.read_bytes())


def generate(binary, directory):
    directory.mkdir(parents=True, exist_ok=False)
    env = {**os.environ, 'RAYON_NUM_THREADS': '2'}
    for case, (source, _, _, _, iterations) in CASES.items():
        for mode in ('full', 'no-rivers'):
            run_name = f'{case}-{mode}'
            config = (directory / run_name).with_suffix('.toml')
            original = git_data(source)
            if b'[output]' in original or b'[run]' in original:
                raise ValueError('fixture changed')
            config.write_bytes(original + (f'\n[output]\nsolution_streets = "{mode}"\n[run]\n'
                f'final_checkpoint = {str(mode == "full").lower()}\nmemory = "2GiB"\n').encode())
            out = directory / run_name
            with (directory / f'{run_name}.log').open('wb') as log:
                subprocess.run([binary, 'solve', config, '--threads', '2', '--out', out],
                               stdout=log, stderr=subprocess.STDOUT, check=True, env=env, timeout=600)
            run = read(out / 'run.json')
            manifest = read(out / 'manifest.json')
            print(run_name, {k: run[k] for k in QUALITY}, flush=True)
            if (run['iterations'], manifest['completion']) != (iterations, 'target-reached'):
                raise ValueError('different stop boundary')
        a, b = (read(directory / f'{case}-{m}' / 'run.json') for m in ('full', 'no-rivers'))
        if any(a[k] != b[k] for k in QUALITY):
            raise ValueError('root quality differs by output mode')


def build(scratch):
    scratch.mkdir(parents=True, exist_ok=False)
    archive = scratch / 'source.tar'
    source = scratch / 'source'
    subprocess.run(['git', 'archive', '--format=tar', '--output', str(archive), BASE], check=True, cwd=ROOT)
    with tarfile.open(archive) as packed:
        packed.extractall(source, filter='data')
    archive.unlink()
    probe = source / 'crates/hu-postflop/examples/p1_river_value_audit.rs'
    with probe.open('xb') as dst:
        dst.write((HERE / 'probe.rs').read_bytes().replace(b'\r\n', b'\n'))
    env = {k: v for k, v in os.environ.items() if k not in ('CARGO_TARGET_DIR', 'RUSTFLAGS', 'CARGO_ENCODED_RUSTFLAGS')}
    env['CARGO_BUILD_JOBS'] = '2'
    try:
        subprocess.run(['cargo', 'build', '--locked', '--release', '-p', 'cli', '--bin', 'solvers',
                        '-p', 'hu-postflop', '--example', 'p1_river_value_audit'], cwd=source, check=True, env=env, timeout=600)
    finally:
        probe.unlink()


def audit(binary, probe, directory, out):
    reference_path = HERE.with_name('river-output-cost-20261122') / 'extremes-windows.json'
    reference = read(reference_path)
    env = {**os.environ, 'RAYON_NUM_THREADS': '2'}
    cases = {}
    for case, (_, history, seat, combo, _) in CASES.items():
        full, missing = (directory / f'{case}-{m}' for m in ('full', 'no-rivers'))
        cmd = [probe, full / 'run.toml', full / 'checkpoint.ckpt', full / 'solution.sol', missing / 'solution.sol',
               history, seat, combo]
        value = json.loads(subprocess.check_output(cmd, env=env, timeout=600))
        value['root_run_json_full'] = {k: read(full / 'run.json')[k] for k in QUALITY}
        value['root_run_json_missing'] = {k: read(missing / 'run.json')[k] for k in QUALITY}
        if value['root_run_json_full'] != value['root_run_json_missing']:
            raise ValueError('full/missing root mismatch')
        value['cli_rows'] = {}
        for label, path, extra in [('full', full / 'solution.sol', []), *[(str(n), missing / 'solution.sol',
                   ['--resolve-rivers', '--river-iterations', str(n)]) for n in (500, 2000)]]:
            rows = json.loads(subprocess.check_output([binary, 'export', path, 'ev', '--node', history, *extra],
                                                       env=env, timeout=120))
            (row,) = (r for r in rows if (r['history'], r['seat'], r['combo']) == (history, seat, combo))
            value['cli_rows'][label] = row
        observed = reference['cases'][case]
        old = [observed['measurements']['full']['evBB'], observed['measurements']['no-rivers']['evBB'], observed['resolved2000EVBB']]
        value['prior_minus_current_cli_ev_bb'] = [v - value['cli_rows'][key]['ev'] for key, v in zip(('full', '500', '2000'), old, strict=True)]
        if max(map(abs, value['prior_minus_current_cli_ev_bb'])) > 3e-4:
            raise ValueError(f'prior observation differs: {case}')
        if abs(value['cli_rows']['full']['ev'] - value['stored_hand_value_bb']) > 1e-5:
            raise ValueError('stored value differs from original CLI row')
        for row in value['resolved']:
            label = str(row['iterations'])
            if label in value['cli_rows'] and abs(value['cli_rows'][label]['ev'] - row['provider_hand_value_bb']) > 1e-5:
                raise ValueError('resolver value differs from CLI')
        cases[case] = value
        print(case, 'same live/checkpoint/reload/resolver hand audited', flush=True)
    emit(out, {'baseline': BASE, 'cases': cases})
    manifest = {
        'baseline': BASE, 'cli_sha256': digest(binary), 'probe_sha256': digest(probe),
        'reference_lf_sha256': sha(reference_path.read_bytes().replace(b'\r\n', b'\n')),
        'source_lf_sha256': {name: sha((HERE / name).read_bytes().replace(b'\r\n', b'\n')) for name in ('probe.rs', 'run.py')},
        'fixtures_archive_sha256': {spec[0]: sha(git_data(spec[0])) for spec in CASES.values()},
        'generated_config_sha256': {f'{c}-{m}': digest(directory / f'{c}-{m}.toml') for c in CASES for m in ('full', 'no-rivers')},
        'artifacts': {f'{c}-{m}/{f}': {'sha256': digest(directory / f'{c}-{m}' / f),
                        'bytes': (directory / f'{c}-{m}' / f).stat().st_size}
                      for c in CASES for m in ('full', 'no-rivers')
                      for f in (('solution.sol', 'checkpoint.ckpt') if m == 'full' else ('solution.sol',))},
        'results_sha256': digest(out), 'argv': ['python', '-B', *sys.argv], 'threads': 2,
        'stock_memory_limit_bytes': 2 << 30, 'stock_solve_timeout_seconds': 600,
        'platform': platform.platform(), 'rustc': subprocess.check_output(['rustc', '-Vv'], text=True).strip(),
    }
    p = out.with_name('manifest.json')
    emit(p, manifest)
    print('manifest sha256', digest(p))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='mode', required=True)
    sub.add_parser('build').add_argument('scratch', type=Path)
    gen = sub.add_parser('generate')
    gen.add_argument('binary', type=Path)
    gen.add_argument('directory', type=Path)
    au = sub.add_parser('audit')
    for arg in ('binary', 'probe', 'directory', 'out'):
        au.add_argument(arg, type=Path)
    args = parser.parse_args()
    if args.mode == 'build':
        build(args.scratch.resolve())
    elif args.mode == 'generate':
        generate(args.binary.resolve(strict=True), args.directory.resolve())
    else:
        audit(args.binary.resolve(strict=True), args.probe.resolve(strict=True), args.directory.resolve(), args.out.resolve())
