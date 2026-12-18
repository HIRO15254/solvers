"""Sequential paired end-to-end stock solves: all labeled jobs vs orbit representatives."""
import argparse
import hashlib
import json
import os
import platform
import statistics
import subprocess
import sys
import time
from pathlib import Path

from build import BASELINE


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def write_json(path, data):
    with path.open('x', encoding='utf-8') as output:
        json.dump(data, output, indent=2, allow_nan=False)
        output.write('\n')


def windows_peak(proc):
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [('cb', wintypes.DWORD), ('PageFaultCount', wintypes.DWORD)] + [
            (name, ctypes.c_size_t) for name in (
                'PeakWorkingSetSize', 'WorkingSetSize', 'QuotaPeakPagedPoolUsage',
                'QuotaPagedPoolUsage', 'QuotaPeakNonPagedPoolUsage', 'QuotaNonPagedPoolUsage',
                'PagefileUsage', 'PeakPagefileUsage')]

    get = ctypes.WinDLL('psapi').GetProcessMemoryInfo
    get.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    count = Counters()
    count.cb = ctypes.sizeof(count)
    handle = wintypes.HANDLE(int(proc._handle))  # CPython's retained native process handle.
    peak = 0
    while True:
        if get(handle, ctypes.byref(count), count.cb):
            peak = max(peak, count.PeakWorkingSetSize)
        if proc.poll() is not None:
            return peak or None
        try:
            proc.wait(timeout=0.005)
        except subprocess.TimeoutExpired:
            pass


def run_measured(argv, log, rss):
    with log.open('wb') as output:
        if os.name == 'nt':
            with subprocess.Popen(argv, stdout=output, stderr=subprocess.STDOUT) as proc:
                peak = windows_peak(proc)
                code = proc.returncode
        elif sys.platform == 'linux':
            code = subprocess.run(['/usr/bin/time', '-o', rss, '-f', '%M', '--', *argv],
                                  stdout=output, stderr=subprocess.STDOUT).returncode
            peak = int(rss.read_text().strip()) * 1024 if code == 0 else None
        else:
            raise ValueError('memory measurement is supported on Windows and Linux only')
    if code:
        raise RuntimeError(f'CLI exit {code}; see {log}')
    if not peak:
        raise RuntimeError(f'no usable process RSS/working set for {log}')
    return peak


def make_plan(planner, arm, config, spec, output=None):
    args = [planner, arm, config, spec]
    if output is not None:
        args.append(output)
    return json.loads(subprocess.check_output(args))


def validate_run(dest, iterations):
    manifest = json.loads((dest / 'manifest.json').read_text(encoding='utf-8'))
    if (manifest['state'], manifest['completion']) != ('completed', 'max-iterations'):
        raise ValueError(f'unexpected stop in {dest}: {manifest}')
    with (dest / 'progress.jsonl').open(encoding='utf-8') as stream:
        steps = [json.loads(line)['iteration'] for line in stream]
    run = json.loads((dest / 'run.json').read_text(encoding='utf-8'))
    if not steps or steps[-1] != iterations or run['iterations'] != iterations:
        raise ValueError(f'unexpected final iteration in {dest}: {steps}, {run}')
    return (dest / 'solution.sol').stat().st_size


def measure(a, arm, directory):
    directory.mkdir()
    configs = directory / 'configs'
    start = time.perf_counter()
    plan = make_plan(a.planner, arm, a.config, a.boards, configs)
    prepared = time.perf_counter()
    solved = []
    for i, rep in enumerate(plan['representatives']):
        name = f'{i:05}'
        dest = directory / name
        board = plan['original'][rep['input_index']]['board']
        argv = [a.solver, 'solve', configs / f'{name}.toml', '--out', dest]
        started = time.perf_counter()
        peak = run_measured(argv, directory / f'{name}.log', directory / f'{name}.rss')
        solved.append({'input_index': rep['input_index'], 'board': board,
                       'multiplicity': rep['multiplicity'], 'seconds': time.perf_counter() - started,
                       'peak_child_working_set_bytes': peak})
    end = time.perf_counter()
    for i, row in enumerate(solved):
        row['solution_bytes'] = validate_run(directory / f'{i:05}', plan['iterations'])
    write_json(directory / 'plan.json', plan)
    return {
        'arm': arm,
        'elapsed_seconds': end - start,
        'planning_and_config_seconds': prepared - start,
        'solve_loop_seconds': end - prepared,
        'logical_boards': len(plan['original']),
        'measured_solves': len(solved),
        'iterations_per_measured_solve': plan['iterations'],
        'solver_threads': plan['threads'],
        'max_peak_child_working_set_bytes': max(row['peak_child_working_set_bytes'] for row in solved),
        'total_solution_bytes': sum(row['solution_bytes'] for row in solved),
        'solved': solved,
    }


def machine():
    name = platform.processor() or platform.machine()
    if sys.platform == 'linux':
        for line in Path('/proc/cpuinfo').read_text().splitlines():
            if line.startswith('model name'):
                name = line.split(':', 1)[1].strip()
                break
    return {'platform': platform.platform(), 'processor': name, 'logical_cpus': os.cpu_count()}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--solver', type=Path, required=True)
    p.add_argument('--planner', type=Path, required=True)
    p.add_argument('--config', type=Path, required=True)
    p.add_argument('--boards', required=True, help='strict board list or all-flops (expensive)')
    p.add_argument('--scratch', type=Path, required=True, help='nonexistent per-invocation directory')
    p.add_argument('--out', type=Path, required=True, help='nonexistent result JSON')
    p.add_argument('--rounds', type=int, default=3)
    a = p.parse_args()
    if not 1 <= a.rounds <= 10:
        p.error('expected 1 through 10 paired rounds')
    for field in ('solver', 'planner', 'config'):
        setattr(a, field, getattr(a, field).resolve(strict=True))
    if a.boards != 'all-flops':
        a.boards = Path(a.boards).resolve(strict=True)
    if a.out.exists():
        p.error('--out already exists')
    a.scratch.mkdir(parents=True)
    pairs = []
    for i in range(a.rounds):
        arms = ('raw', 'plan') if i % 2 == 0 else ('plan', 'raw')
        rows = {arm: measure(a, arm, a.scratch / f'{i + 1:02}-{arm}') for arm in arms}
        if rows['raw']['logical_boards'] != rows['plan']['logical_boards']:
            raise ValueError('arms used different logical board counts')
        if sum(r['multiplicity'] for r in rows['plan']['solved']) != rows['raw']['measured_solves']:
            raise ValueError('representative weights did not cover raw arm')
        pairs.append({'order': arms, 'arms': rows,
                      'paired_elapsed_ratio': rows['raw']['elapsed_seconds'] / rows['plan']['elapsed_seconds']})
    result = {'required_baseline': BASELINE, 'machine': machine(), 'solver_sha256': digest(a.solver),
              'planner_sha256': digest(a.planner), 'config_sha256': digest(a.config),
              'board_list_sha256': digest(a.boards) if a.boards != 'all-flops' else None,
              'memory_method': 'peak sampled Windows child working set' if os.name == 'nt'
                               else 'GNU time max RSS for each isolated child',
              'median_paired_elapsed_ratio': statistics.median(p['paired_elapsed_ratio'] for p in pairs),
              'rounds': pairs}
    write_json(a.out, result)
    print(json.dumps({'raw_solves': pairs[0]['arms']['raw']['measured_solves'],
                      'representative_solves': pairs[0]['arms']['plan']['measured_solves'],
                      'median_paired_elapsed_ratio': result['median_paired_elapsed_ratio']}))


if __name__ == '__main__':
    main()
