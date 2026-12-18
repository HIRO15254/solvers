"""Measure the full workflow, not just wallSecs in a run. Python stdlib only."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import tempfile
import time

HERE = Path(__file__).resolve().parent
PLAN = json.loads((HERE / 'plan.json').read_bytes())
QUALITY = ('iterations', 'evP0', 'evP1', 'explP0', 'explP1', 'nashConv')
POT = {'turn': 5.5, 'flop': 48.5}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def query(binary, sol, view, nodes, resolve=False):
    args = [binary, 'export', sol, view]
    for node in nodes:
        args += ['--node', node]
    if resolve:
        args += ['--resolve-rivers', '--river-iterations', str(PLAN['river_iterations'])]
    start = time.perf_counter()
    raw = subprocess.check_output(args)
    elapsed = time.perf_counter() - start
    return elapsed, json.loads(raw), sha(raw), len(raw)


def roots(binary, sol, family):
    def children(node, street):
        (row,) = query(binary, sol, 'tree', [node])[1]
        if row['kind'] != 'chance' or row['street'] != street or set(row['child_kinds']) != {'action'}:
            raise ValueError(('unexpected check-check chance node', node, row))
        return row['children']
    chance = 'xx'
    if family == 'flop':
        turns = children(chance, 'turn')
        chance = turns[len(turns) // 2] + 'xx'
    choices = children(chance, 'river')
    n = max(PLAN['river_roots_per_read'])
    if len(choices) < n:
        raise ValueError('not enough distinct river chance children')
    return [choices[j * len(choices) // n] for j in range(n)]


def collect(binary, path, config, family, mode, threads):
    args = [binary, 'solve', config, '--threads', str(threads), '--out', path]
    start = time.perf_counter()
    subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True)
    solve_s = time.perf_counter() - start
    manifest = json.loads((path / 'manifest.json').read_bytes())
    if (manifest['state'], manifest['completion']) != ('completed', 'target-reached'):
        raise ValueError(manifest)
    run = json.loads((path / 'run.json').read_bytes())
    quality = {k: run[k] for k in QUALITY}
    if quality['nashConv'] * 50 / POT[family] > PLAN['target_percent_pot']:
        raise ValueError(('solver missed the target', quality))
    sol = path / 'solution.sol'
    selected = roots(binary, sol, family)
    root_sha = query(binary, sol, 'decision', ['root'])[2]
    row = {'solveSeconds': solve_s, 'solverWallSecs': run['wallSecs'], 'solutionBytes': sol.stat().st_size,
           'quality': quality, 'rootDecisionSha256': root_sha, 'riverRoots': selected, 'reads': {}}
    for n in PLAN['river_roots_per_read']:
        elapsed, pages, digest, size = query(binary, sol, 'decision', selected[:n], mode == 'no-rivers')
        for key in ('actions', 'ev', 'strategy'):
            if {v['history'] for v in pages[key]} != set(selected[:n]):
                raise ValueError(('missing river results', mode, n, key))
        row['reads'][str(n)] = {'seconds': elapsed, 'bytes': size, 'decisionSha256': digest}
    return row, pages


def discrepancy(full, recomputed, nodes):
    def index(view, name, hist, fields):
        rows = [v for v in view[name] if v['history'] == hist]
        by_key = {tuple(v[k] for k in fields): v for v in rows}
        if len(rows) != len(by_key) or not rows:
            raise ValueError((name, hist, 'empty or repeated keys'))
        return by_key
    result = {}
    for history in nodes:
        action = [index(x, 'actions', history, ('actor', 'action')) for x in (full, recomputed)]
        # Probability arrays follow the corresponding action labels, not lexicographic order.
        if list(action[0]) != list(action[1]):
            raise ValueError(('mismatched actions', history))
        r = {'actions': [{ 'action': k[1], 'full': action[0][k]['frequency'],
                           'resolved': action[1][k]['frequency']} for k in action[0]]}
        for name, role in [('strategy', 'actor'), ('ev', 'seat')]:
            a, b = [index(x, name, history, (role, 'combo')) for x in (full, recomputed)]
            shared = sorted(a.keys() & b.keys())
            if not shared:
                raise ValueError(('no comparable combos', history, name))
            cells = {}
            for side in sorted({k[0] for k in shared}):
                common = [k for k in shared if k[0] == side]
                if name == 'strategy':
                    deltas = [sum(abs(i-j) for i,j in zip(a[k]['probabilities'], b[k]['probabilities'], strict=True)) for k in common]
                else:
                    deltas = [abs(a[k]['ev'] - b[k]['ev']) for k in common]
                weights = [a[k]['weight'] for k in common]
                cells[side] = {'matched': len(common), 'max': max(deltas),
                               'fullOwnReachWeightedMean': sum(w*v for w,v in zip(weights,deltas)) / sum(weights)}
            r[name] = {'fullOnly': len(a.keys() - b.keys()), 'resolvedOnly': len(b.keys() - a.keys()), 'bySeat': cells}
        result[history] = r
    return result


def main(args):
    binary = args.binary.resolve(strict=True)
    repo = HERE.parents[2]
    if args.out.exists() or args.pairs < 1 or args.warmup < 0 or any(t < 1 for t in args.threads):
        raise ValueError('fresh output and positive trial settings required')
    data = {'source': PLAN['source'], 'planSha256': sha((HERE/'plan.json').read_bytes()),
            'driverSha256': sha(Path(__file__).read_bytes()), 'binarySha256': sha(binary.read_bytes()),
            'version': subprocess.check_output([binary, '--version'], text=True).strip(), 'platform': platform.platform(),
            'warmupPairsPerCell': args.warmup, 'cases': {}}
    args.scratch.mkdir(parents=True, exist_ok=True)
    for case in args.case:
        source = (repo / PLAN['cases'][case]).read_text(encoding='utf-8')
        if '[output]' in source or '[run]' in source:
            raise ValueError(('fixture controls changed', case))
        for threads in args.threads:
            os.environ['RAYON_NUM_THREADS'] = str(threads)
            with tempfile.TemporaryDirectory(dir=args.scratch) as td:
                d = Path(td)
                cell = {'inputs': {}, 'pairs': []}
                for mode in PLAN['output']:
                    conf = d / (mode + '.toml')
                    conf.write_bytes((source + '\n[output]\nsolution_streets = "' + mode + '"\n[run]\nfinal_checkpoint = false\n').encode())
                    cell['inputs'][mode] = sha(conf.read_bytes())
                for i in range(-args.warmup, args.pairs):
                    order = PLAN['output'][::1 if i % 2 == 0 else -1]
                    pair, pages = {}, {}
                    with tempfile.TemporaryDirectory(dir=d) as one:
                        for mode in order:
                            pair[mode], pages[mode] = collect(binary, Path(one)/mode, d/(mode+'.toml'), case, mode, threads)
                    a, b = [pair[m] for m in PLAN['output']]
                    if any(a[k] != b[k] for k in ('quality', 'riverRoots', 'rootDecisionSha256')):
                        raise ValueError(('root mismatch', case, threads, a, b))
                    diff = discrepancy(pages['full'], pages['no-rivers'], a['riverRoots'])
                    if 'riverDifferences' in cell and diff != cell['riverDifferences']:
                        raise ValueError('same-mode repeated river output changed')
                    cell['riverDifferences'] = diff
                    if i >= 0:
                        cell['pairs'].append({'order': order, **pair})
                data['cases'][f'{case}-{threads}'] = cell
                args.out.write_bytes((json.dumps(data, indent=2, allow_nan=False) + '\n').encode())
                print(case, threads, 'full/no-rivers solve sec', [round(statistics.median(q[m]['solveSeconds'] for q in cell['pairs']), 3) for m in PLAN['output']], flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('binary', type=Path)
    p.add_argument('out', type=Path)
    p.add_argument('--scratch', type=Path, required=True)
    p.add_argument('--case', nargs='+', choices=tuple(PLAN['cases']), default=list(PLAN['cases']))
    p.add_argument('--threads', nargs='+', type=int, default=PLAN['threads'])
    p.add_argument('--pairs', type=int, default=PLAN['pairs'])
    p.add_argument('--warmup', type=int, default=PLAN['warmup_pairs'])
    main(p.parse_args())
