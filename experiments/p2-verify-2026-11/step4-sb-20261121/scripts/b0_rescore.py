#!/usr/bin/env python3
"""Step B0: score the existing diagnostics against the recorded (old) and the re-solved (new) one-size answers.

usage: python b0_rescore.py PLAN.json OUT_DIR [--only old|new] [--jobs N]

Runs bench/per_line.py (and through it bench/eval_p1.py) unchanged, once per condition, answer set and base
variant, then writes OUT_DIR/rescore.json and OUT_DIR/rescore.md. Nothing is solved or trained.

PLAN.json (local data; paths and line choices are not in this script):
  {"bench": "<worktree>/experiments/p2-abstraction-2026-11/bench",
   "conditions": {
     "K1": {"input": DIR,                       # bands.txt, lines files, reach.json, eval-tree.toml
            "lines": {"L13": "3bet:8", ...},    # name -> BAND:INDEX
            "roots": [[SRC_ROOT, [VARIANT, ...]], ...],   # diag<i>.txt are copied from SRC_ROOT/BAND/VARIANT
            "old": [P1_DIR, ...], "new": [P1_DIR, ...],   # folders with TASK/FLOP.json of the answers
            "d1": ["own-s0", "own-sbn"], "b128": ["own-s0-b128", "own-sbn-b128"],
            "x16": "own-s0-b128-i8k" | null}}}

The diagnostics of the listed bands and variants are first copied into OUT_DIR/roots/COND (one root per
condition, so that variants recorded in different folders can be paired). Per condition and answer set:
  base S0 at D1:        SB-n at D1, S0 at 128 boards, S0 at the sixteen-fold tier (where given)
  base S0 at 128:       SB-n at 128 boards, S0 at the sixteen-fold tier
  base SB-n at D1:      SB-n at 128 boards
Each cell is the evaluator's own A, paired difference d and its SE d_se (jackknife over the flops).
Status of a difference: "worse" when d > 2 d_se, "better" when d < -2 d_se, else "within".
M3 (per_line.py's rule): a resource step fails when d > max(2 d_se, 0.1).
"""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys


def status(cell):
    if cell is None or 'd' not in cell:
        return None
    if cell['d'] > 2 * cell['d_se']:
        return 'worse'
    if cell['d'] < -2 * cell['d_se']:
        return 'better'
    return 'within'


def m3(cell):
    if cell is None or 'd' not in cell:
        return None
    return 'fail' if cell['d'] > max(2 * cell['d_se'], 0.1) else 'pass'


def build_root(cond, spec, out):
    root = out / 'roots' / cond
    bands = sorted({s.split(':')[0] for s in spec['lines'].values()})
    for src, variants in spec['roots']:
        for band in bands:
            for variant in variants:
                source = Path(src) / band / variant
                if not source.is_dir():
                    raise SystemExit(f'missing diagnostics folder: {source}')
                target = root / band / variant
                if target.exists():
                    raise SystemExit(f'variant given twice for {cond}: {band}/{variant}')
                target.mkdir(parents=True)
                for diag in sorted(source.glob('diag*.txt')):
                    shutil.copyfile(diag, target / diag.name)
    return root


def per_line(bench, spec, root, base, others, p1, stem, jobs):
    cmd = [sys.executable, str(bench / 'per_line.py'), base, *others, '--input', spec['input'], '--root', str(root),
           '--base', base, '--jobs', str(jobs), '--json', f'{stem}.json', '--markdown', f'{stem}.md']
    for spec_line in spec['lines'].values():
        cmd += ['--lines', spec_line]
    for folder in p1:
        cmd += ['--p1', folder]
    Path(f'{stem}.cmd.txt').write_text(' '.join(cmd) + '\n', encoding='utf-8', newline='\n')
    done = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8')
    if done.returncode != 0:
        sys.stderr.write(done.stderr[-4000:])
        raise SystemExit(f'per_line.py failed: {stem}')
    rows = json.loads(Path(f'{stem}.json').read_text(encoding='utf-8'))['rows']
    return {f"{row['band']}:{row['diag']}": row['variants'] for row in rows}


def fmt(x, digits=2, sign=False):
    if x is None:
        return '—'
    return f'{x:+.{digits}f}' if sign else f'{x:.{digits}f}'


def diff(cell):
    if cell is None or 'd' not in cell:
        return '—'
    return f"{cell['d']:+.2f} ± {cell['d_se']:.2f}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('plan', type=Path)
    ap.add_argument('out', type=Path)
    ap.add_argument('--only', choices=['old', 'new'])
    ap.add_argument('--jobs', type=int, default=2)
    args = ap.parse_args()
    plan = json.loads(args.plan.read_text(encoding='utf-8'))
    bench = Path(plan['bench'])
    out = args.out
    if (out / 'roots').exists():
        shutil.rmtree(out / 'roots')
    (out / 'runs').mkdir(parents=True, exist_ok=True)
    sets = [args.only] if args.only else ['old', 'new']
    result = {}
    for cond, spec in plan['conditions'].items():
        root = build_root(cond, spec, out)
        s0, sbn = spec['d1']
        s0b, sbnb = spec['b128']
        x16 = spec.get('x16')
        for answers in sets:
            stem = out / 'runs' / f'{cond}-{answers}'
            a = per_line(bench, spec, root, s0, [sbn, s0b] + ([x16] if x16 else []), spec[answers], f'{stem}-base-s0', args.jobs)
            b = per_line(bench, spec, root, s0b, [sbnb] + ([x16] if x16 else []), spec[answers], f'{stem}-base-s0b128', args.jobs)
            c = per_line(bench, spec, root, sbn, [sbnb], spec[answers], f'{stem}-base-sbn', args.jobs)
            for name, key in spec['lines'].items():
                va, vb, vc = a.get(key, {}), b.get(key, {}), c.get(key, {})
                get = lambda table, variant: table.get(variant) if variant else None
                A = lambda cell: cell.get('A') if cell else None
                result.setdefault(f'{cond} {name}', {'line': key})[answers] = {
                    'A': {'s0_d1': A(get(va, s0)), 'sbn_d1': A(get(va, sbn)), 's0_b128': A(get(va, s0b)),
                          'sbn_b128': A(get(vb, sbnb)), 's0_x16': A(get(va, x16))},
                    'sbn_minus_s0_d1': get(va, sbn), 'sbn_minus_s0_b128': get(vb, sbnb),
                    'm3_s0_d1_to_b128': get(va, s0b), 'm3_sbn_d1_to_b128': get(vc, sbnb),
                    'm3_s0_d1_to_x16': get(va, x16), 'm3_s0_b128_to_x16': get(vb, x16)}
    (out / 'rescore.json').write_text(json.dumps(result, indent=1) + '\n', encoding='utf-8', newline='\n')
    text = ['# B0: the existing diagnostics against the old and the new answers', '',
            'A in the evaluator\'s unit (percent of the flop pot; tournament: percent of the hero\'s prize swing). '
            'Differences are paired by flop, ± the jackknife SE. Status: worse / better = beyond twice the SE.', '']
    names = [('s0_d1', 'S0 D1'), ('sbn_d1', 'SB-n D1'), ('s0_b128', 'S0 128'), ('sbn_b128', 'SB-n 128'), ('s0_x16', 'S0 x16')]
    text += ['## A', '', '|line|answers|' + '|'.join(n for _, n in names) + '|', '|---|---|' + '---:|' * len(names)]
    for line, row in result.items():
        for answers in sets:
            text.append(f'|{line}|{answers}|' + '|'.join(fmt(row[answers]['A'][k]) for k, _ in names) + '|')
        if len(sets) == 2:
            moves = [None if row['old']['A'][k] is None or row['new']['A'][k] is None else row['new']['A'][k] - row['old']['A'][k]
                     for k, _ in names]
            text.append(f'|{line}|new − old|' + '|'.join(fmt(m, 3, True) for m in moves) + '|')
    pairs = [('sbn_minus_s0_d1', 'SB-n − S0 at D1', status), ('sbn_minus_s0_b128', 'SB-n − S0 at 128', status),
             ('m3_s0_d1_to_b128', 'M3 S0: 128 − D1', m3), ('m3_sbn_d1_to_b128', 'M3 SB-n: 128 − D1', m3),
             ('m3_s0_d1_to_x16', 'M3 S0: x16 − D1', m3), ('m3_s0_b128_to_x16', 'M3 S0: x16 − 128', m3)]
    text += ['', '## Paired differences and verdicts', '', '|line|quantity|' + '|'.join(sets) + '|' + ('same verdict|' if len(sets) == 2 else ''),
             '|---|---|' + '---|' * (len(sets) + (len(sets) == 2))]
    for line, row in result.items():
        for key, label, verdict in pairs:
            cells = [row[s][key] for s in sets]
            if all(c is None or 'd' not in c for c in cells):
                continue
            shown = [f'{diff(c)} ({verdict(c)})' for c in cells]
            same = ''
            if len(sets) == 2:
                same = ('yes' if verdict(cells[0]) == verdict(cells[1]) else '**no**') + '|'
            text.append(f'|{line}|{label}|' + '|'.join(shown) + '|' + same)
    (out / 'rescore.md').write_text('\n'.join(text) + '\n', encoding='utf-8', newline='\n')
    print('\n'.join(text))


if __name__ == '__main__':
    main()
