"""Compare end-to-end solve throughput at a fixed worker-thread budget. Stdlib only."""
import argparse
import concurrent.futures
import hashlib
import itertools
import json
import platform
import statistics
import subprocess
import tempfile
import time
from pathlib import Path


# Same set and order in every arm. Each board is a separate complete P1 solve.
WORK = {
    'turn': ('experiments/p1-improve-2026-11/configs/turn_srp.toml',
             ['Ks 7h 2d 3c', 'Qh 9h 4s Tc', 'Ac 8d 8h 5s', 'Js Ts 9s 3d']),
    'flop': ('examples/hu-postflop/flop_4bp.toml',
             ['Ks 7h 2d', 'Qh 9h 4s', 'Ac 8d 8h', 'Js Ts 9s']),
}
QUALITY = ('iterations', 'evP0', 'evP1', 'explP0', 'explP1', 'nashConv')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def solve(binary, config, threads, dest):
    args = [binary, 'solve', config, '--threads', str(threads), '--out', dest]
    subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True)


def measure(binary, configs, dest, jobs, budget):
    per_job = budget // jobs
    # Rayon also has a global pool outside the per-solve pool (e.g. preflight).
    # Bound it in every process rather than claiming jobs * --threads alone is a cap.
    import os
    os.environ['RAYON_NUM_THREADS'] = str(per_job)
    start = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = [pool.submit(solve, binary, p, per_job, dest / p.stem) for p in configs]
        for future in futures:
            future.result()
    elapsed = time.perf_counter() - start
    rows = {}
    for p in configs:
        directory = dest / p.stem
        manifest = json.loads((directory / 'manifest.json').read_text())
        if (manifest['state'], manifest['completion']) != ('completed', 'target-reached'):
            raise RuntimeError((p.stem, manifest))
        data = json.loads((directory / 'run.json').read_text())
        rows[p.stem] = {key: data[key] for key in QUALITY}
    return elapsed, rows


def compare(binary, configs, reference, candidate):
    checks = {}
    for p in configs:
        paths = [d / p.stem / 'solution.sol' for d in (reference, candidate)]
        result = json.loads(subprocess.check_output([binary, 'compare', *paths]))
        for key in ('max_strategy_l1', 'max_ev_delta'):
            if result[key] != 0:
                raise RuntimeError((p.stem, key, result[key]))
        checks[p.stem] = {k: result[k] for k in ('nodes', 'max_strategy_l1', 'max_ev_delta',
                                                  'excluded_strategy_hands', 'excluded_ev_hands')}
    return checks


def run(args):
    binary = args.binary.resolve(strict=True)
    data = {'binarySha256': digest(binary), 'version': subprocess.check_output(
        [binary, '--version'], text=True).strip(), 'platform': platform.platform(),
        'driverSha256': digest(Path(__file__)), 'inputs': {}, 'trials': [], 'comparisons': []}
    args.out.mkdir(parents=True, exist_ok=False)
    for family, budget in itertools.product(args.family, args.budget):
        source, boards = WORK[family]
        text = (args.repo / source).read_text(encoding='utf-8')
        marker = f'board = "{boards[0]}"'
        if text.count(marker) != 1 or '[run]' in text:
            raise ValueError(f'Unexpected base config: {source}')
        with tempfile.TemporaryDirectory(dir=args.out) as d:
            work = Path(d)
            configs = []
            for i, board in enumerate(boards):
                p = work / f'{family}{i}.toml'
                # Keep the actual full strategy artifact. No restart/checkpoint I/O in this workload.
                p.write_bytes((text.replace(marker, f'board = "{board}"') +
                               '\n[run]\nfinal_checkpoint = false\n').encode())
                configs.append(p)
                data['inputs'][p.stem] = {'source': source, 'board': board, 'sha256': digest(p)}
            reference = work / 'reference'
            reference.mkdir()
            for r in range(args.rounds):
                order = args.jobs[r % len(args.jobs):] + args.jobs[:r % len(args.jobs)]
                for j in order:
                    # Only the first control must be retained. All comparisons are outside timing.
                    first = r == 0 and j == 1
                    with tempfile.TemporaryDirectory(dir=work) as temp:
                        dest = reference if first else Path(temp)
                        secs, rows = measure(binary, configs, dest, j, budget)
                        if first:
                            expected = rows
                        elif rows != expected:
                            raise RuntimeError(f'Root metrics/iterations changed: {family}/{budget}/{j}')
                        if r == 0 and j != 1:
                            data['comparisons'].append(dict(family=family, budget=budget, jobs=j,
                                                           boards=compare(binary, configs, reference, dest)))
                        data['trials'].append(dict(family=family, budget=budget, round=r, jobs=j,
                                                   seconds=secs, boards=rows))
                        print(f'{family} {budget} round {r} {j}x{budget // j}: {secs:.3f}s', flush=True)
                (args.out / 'results.json').write_text(json.dumps(data, indent=2) + '\n')
    return data


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path, default=Path.cwd())
    parser.add_argument('--binary', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True, help='new scratch directory')
    parser.add_argument('--family', choices=WORK, nargs='+', default=list(WORK))
    parser.add_argument('--rounds', type=int, default=3)
    parser.add_argument('--budget', type=int, nargs='+', default=[16, 32])
    parser.add_argument('--jobs', type=int, nargs='+', default=[1, 2, 4])
    a = parser.parse_args()
    if (a.rounds < 1 or a.jobs[0] != 1 or len(a.jobs) != len(set(a.jobs)) or
            any(j not in (1, 2, 4) or b < j or b % j for j in a.jobs for b in a.budget)):
        parser.error('first jobs must be 1, unique jobs in {1,2,4} must divide thread budget(s)')
    try:
        result = run(a)
    except subprocess.CalledProcessError as e:
        if e.stderr:
            print(e.stderr.decode(errors='replace'))
        raise
    for family, budget, jobs in itertools.product(a.family, a.budget, a.jobs):
        times = [r['seconds'] for r in result['trials'] if
                 (r['family'], r['budget'], r['jobs']) == (family, budget, jobs)]
        print(f'{family} {budget} {jobs} jobs median: {statistics.median(times):.3f}s')
