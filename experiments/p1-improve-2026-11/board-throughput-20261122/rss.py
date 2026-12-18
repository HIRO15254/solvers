"""Linux-only, independent memory run. Sum VmRSS of solve children every 20 ms."""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

from bench import WORK


def sample(tasks):
    result = {}
    children = set()
    for p in tasks.glob('*/children'):
        try:
            children.update(p.read_text().split())
        except FileNotFoundError:
            continue
    for pid in children:
        proc = Path('/proc') / pid
        try:
            args = (proc / 'cmdline').read_bytes().split(b'\0')
            if args[1:2] != [b'solve']:
                continue
            name = Path(args[2].decode()).stem
            family = name.rstrip('0123456789')
            if family not in WORK:
                continue
            per_job = args[args.index(b'--threads') + 1].decode()
            line = next((s for s in (proc / 'status').read_text().splitlines() if s.startswith('VmRSS:')), None)
            if line:
                result.setdefault(f'{family}-{per_job}', []).append(int(line.split()[1]))
        except (FileNotFoundError, ProcessLookupError):
            continue
    return result


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('binary', type=Path)
    p.add_argument('out', type=Path)
    p.add_argument('--budget', type=int, required=True)
    a = p.parse_args()
    if not Path('/proc/self/task').is_dir():
        p.error('requires Linux procfs')
    proc = subprocess.Popen([sys.executable, Path(__file__).with_name('bench.py'), '--binary', a.binary,
                             '--out', a.out, '--budget', str(a.budget), '--rounds', '1'])
    peaks = {}
    while proc.poll() is None:
        for key, rss in sample(Path('/proc') / str(proc.pid) / 'task').items():
            stats = peaks.setdefault(key, {'samples': 0, 'maxActive': 0, 'maxSumRssKiB': 0})
            stats['samples'] += 1
            stats['maxActive'] = max(stats['maxActive'], len(rss))
            stats['maxSumRssKiB'] = max(stats['maxSumRssKiB'], sum(rss))
        time.sleep(.020)
    if proc.returncode:
        raise SystemExit(proc.returncode)
    for family in WORK:
        for jobs in (1, 2, 4):
            if peaks[f'{family}-{a.budget // jobs}']['maxActive'] != jobs:
                raise ValueError(f'Incomplete process samples: {family}/{jobs}')
    (a.out / 'rss.json').write_text(json.dumps(peaks, indent=2) + '\n')
