"""Measure independent process selected reads on Windows logical CPU 7."""
import hashlib
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import time
import psutil

ROOT = Path(__file__).resolve().parents[3]
os.chdir(ROOT)
STOP = ROOT / 'runs/p1-continuation/stop'
SCRATCH = ROOT / 'runs/p1-wave8-terra-selected'
READER = Path(__file__).with_name('reader.py')
SOURCES = {'flat': (ROOT / 'runs/p1-wave7-shared/initial/32-pair1-full.bin', '0872d1ae60c0c7cc3abb6c00dc0ea3f383833a781215837292c05863f52b5d21'), 'shared': (ROOT / 'runs/p1-wave7-shared/initial/32-pair1-compact.bin', 'a5669a813dfd624a9cb54ba9fa1358c2a20e5abe5475928df8a4b7a68ce708c6')}

def guard():
    if STOP.exists():
        raise SystemExit('stop sentinel')

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def run(arm, scope, label, source=None):
    guard()
    path, digest = SOURCES[arm]
    if source is not None:
        path = source
    out = SCRATCH / f'{scope}-{label}-{arm}.json'
    if out.exists():
        out.unlink()
    argv = [sys.executable, '-B', str(READER), str(path), digest, scope, str(out)]
    start = time.perf_counter()
    child = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    while child.poll() is None:
        if STOP.exists():
            child.kill()
            child.communicate()
            raise SystemExit('stop sentinel during child')
        time.sleep(0.001)
    stdout, stderr = child.communicate()
    wall = time.perf_counter() - start
    if source is not None:
        if child.returncode == 0 or out.exists() or b'SHA-256 mismatch' not in stderr:
            raise ValueError('modified input was not refused before output')
        return {'exit_code': child.returncode, 'output_exists': out.exists(), 'stderr_last_line': stderr.decode().splitlines()[-1]}
    if child.returncode:
        raise RuntimeError(stderr.decode())
    result = json.loads(stdout)
    result.update(wall_s=wall, argv=argv)
    if sha(out) != result['output_sha256']:
        raise ValueError('output digest mismatch')
    return result

def main():
    guard()
    SCRATCH.mkdir(parents=True, exist_ok=True)
    psutil.Process().cpu_affinity([7])
    report = {'protocol': 'cap-vector-sweep-20261122 item 2', 'source_revision': '90e79271 (protocol start; prior producer archived source as documented in wave-7 report)', 'machine': platform.platform(), 'cpu': platform.processor(), 'python': sys.version, 'affinity': psutil.Process().cpu_affinity(), 'reader_sha256': sha(READER), 'runner_sha256': sha(Path(__file__)), 'inputs': {}, 'scopes': {}, 'corruption': {}}
    for arm, (path, digest) in SOURCES.items():
        guard()
        actual = sha(path)
        if actual != digest:
            raise ValueError('input digest mismatch')
        report['inputs'][arm] = {'path': str(path.relative_to(ROOT)), 'sha256': actual, 'bytes': path.stat().st_size}
        altered = bytearray(path.read_bytes())
        altered[-1] ^= 1
        bad = SCRATCH / f'corrupt-{arm}.bin'
        bad.write_bytes(altered)
        report['corruption'][arm] = run(arm, 'last', 'corrupt', bad)
    for scope in ('last', 'reverse'):
        warm = {arm: run(arm, scope, 'warmup') for arm in ('flat', 'shared')}
        if warm['flat']['output_sha256'] != warm['shared']['output_sha256']:
            raise ValueError('warmup output mismatch')
        pairs = []
        for i in range(3):
            order = ('flat', 'shared') if i % 2 == 0 else ('shared', 'flat')
            arms = {arm: run(arm, scope, f'pair{i+1}') for arm in order}
            if arms['flat']['output_sha256'] != arms['shared']['output_sha256']:
                raise ValueError('paired canonical answer mismatch')
            pairs.append({'order': order, 'arms': arms, 'wall_ratio': arms['shared']['wall_s'] / arms['flat']['wall_s'], 'peak_ratio': arms['shared']['peak_bytes'] / arms['flat']['peak_bytes']})
        median = statistics.median(p['wall_ratio'] for p in pairs)
        maximum = max(p['peak_ratio'] for p in pairs)
        report['scopes'][scope] = {'warmup': warm, 'pairs': pairs, 'median_paired_wall_ratio': median, 'maximum_paired_peak_ratio': maximum, 'gate_pass': median <= .90 and maximum <= 1.10}
    guard()
    destination = Path(__file__).with_name('results-windows.json')
    destination.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: {'median': v['median_paired_wall_ratio'], 'peak': v['maximum_paired_peak_ratio'], 'pass': v['gate_pass']} for k, v in report['scopes'].items()}))

if __name__ == '__main__':
    main()
