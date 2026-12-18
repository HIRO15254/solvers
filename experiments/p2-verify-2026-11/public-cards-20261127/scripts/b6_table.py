#!/usr/bin/env python3
"""B6 solved under both populations and several seeds: how far the Preflop strategy and the values move.

usage: python b6_table.py B6_DIR [--json OUT]

B6_DIR holds {board,public}-sSEED.{json,profile.json} of run_b6.sh. For every pair of solves it runs
../../n6-crossplay-20261119/scripts/l0_distance.py (unchanged) and reads the row seat all, group all: the mean total
variation of the Preflop strategies in percent, weighted by how often the first solve reaches each decision, and the
total variation per 100 hands. Pairs are grouped as
  seeds       the same population, different seeds (the seed noise)
  population  different populations, the same seed
  both        different populations, different seeds (to compare with `seeds`: neither pair shares boards)
Each solve's last checkpoint gives the in-model NashConv and the seats' values (bb per hand).
"""
import argparse
import itertools
import json
from pathlib import Path
import re
import statistics
import subprocess
import sys
import tempfile

DISTANCE = Path(__file__).resolve().parents[2] / 'n6-crossplay-20261119' / 'scripts' / 'l0_distance.py'


def distance(a, b):
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / 'd.json'
        subprocess.run([sys.executable, str(DISTANCE), str(a), str(b), '--seats', 'BTN,BB', '--json', str(out)],
                       check=True, capture_output=True)
        rows = json.loads(out.read_text(encoding='utf-8'))['rows']
    row = next(r for r in rows if r['seat'] == 'all' and r['group'] == 'all')
    return row['mean_tv_percent'], row['tv_per_100']


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('dir', type=Path)
    ap.add_argument('--json', type=Path)
    args = ap.parse_args()
    runs = {}
    for path in sorted(args.dir.glob('*-s*.profile.json')):
        m = re.fullmatch(r'(board|public)-s(\d+)\.profile\.json', path.name)
        if m and path.with_name(path.name.replace('.profile.json', '.json')).exists():
            runs[(m.group(1), int(m.group(2)))] = path
    solves = []
    for (population, seed), path in sorted(runs.items()):
        last = json.loads(path.with_name(f'{population}-s{seed}.json').read_text(encoding='utf-8'))['checkpoints'][-1]
        solves.append({'population': population, 'seed': seed, 'iteration': last['iteration'], 'nash_conv': last['nash_conv'],
                       'values': [s['value'] for s in last['seats']]})
    pairs = []
    for (a, pa), (b, pb) in itertools.combinations(sorted(runs.items()), 2):
        kind = 'seeds' if a[0] == b[0] else ('population' if a[1] == b[1] else 'both')
        mean_tv, per_100 = distance(pa, pb)
        pairs.append({'kind': kind, 'a': f'{a[0]}-s{a[1]}', 'b': f'{b[0]}-s{b[1]}', 'mean_tv_percent': mean_tv, 'tv_per_100': per_100})
    summary = {}
    for kind in ('seeds', 'population', 'both'):
        values = [p['mean_tv_percent'] for p in pairs if p['kind'] == kind]
        if values:
            summary[kind] = {'pairs': len(values), 'mean_tv_percent': statistics.mean(values), 'min': min(values), 'max': max(values)}
    if args.json:
        args.json.write_text(json.dumps({'solves': solves, 'pairs': pairs, 'summary': summary}, indent=1) + '\n',
                             encoding='utf-8', newline='\n')
    print('|solve|iteration|NashConv (bb/hand)|value BTN|value BB|')
    print('|---|---:|---:|---:|---:|')
    for s in solves:
        print(f"|{s['population']}-s{s['seed']}|{s['iteration']}|{s['nash_conv']:.5f}|{s['values'][0]:+.5f}|{s['values'][1]:+.5f}|")
    print()
    print('|pair|kind|mean TV (%)|TV per 100 hands|')
    print('|---|---|---:|---:|')
    for p in pairs:
        print(f"|{p['a']} / {p['b']}|{p['kind']}|{p['mean_tv_percent']:.2f}|{p['tv_per_100']:.3f}|")
    print()
    print('|kind|pairs|mean TV (%): mean|min|max|')
    print('|---|---:|---:|---:|---:|')
    for kind, s in summary.items():
        print(f"|{kind}|{s['pairs']}|{s['mean_tv_percent']:.2f}|{s['min']:.2f}|{s['max']:.2f}|")


if __name__ == '__main__':
    main()
