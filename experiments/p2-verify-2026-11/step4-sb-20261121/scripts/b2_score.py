#!/usr/bin/env python3
"""Step B2: score S0, the present SB-n, SB-n with its own choice and SA against the new answers, at D1 and 128 boards.

usage: python b2_score.py PLAN.json OUT_DIR [--choice l-4x8] [--alt l-8x4 ...] [--jobs N]

Runs bench/eval_p1.py unchanged. Nothing is solved or trained. Writes OUT_DIR/b2-score.json and b2-score.md.

PLAN.json is the plan of b1_score.py with two differences: "results" is a list of run result folders
(<OUT_ROOT>/<NAME>/aws/results: the B1 run for the D1 stores of the choice, the B2 run, the SA runs), and the
"present" sources of each view also name the recorded 128-board variants (own-s0-b128, own-sbn-b128).

Variant names: own-s0, own-sbn (present, D1); own-s0-b128, own-sbn-b128 (present, 128 boards); own-sbn-CHOICE and
own-s0-CHOICE (B1, D1); own-sbn-CHOICE-b128 (B2); own-sa-d1, own-sa-b128 (SA). A diagnosis found twice is compared
byte by byte and the first copy is used (notes). own-sbn-own and own-sbn-own-b128 are SB-n with its own choice on
every line: the CHOICE diagnosis where the choice covers the line, the present one elsewhere.

Comparisons (each one evaluator run per view and per line, plus one over the lines of the view; a variant is left out
of a line where its diagnosis is missing; d = variant - base, paired by flop, jackknife SE):
  b128      base own-sbn-b128: own-s0-b128, own-sbn-CHOICE-b128, own-sa-b128
  d1        base own-sbn:      own-s0, own-sbn-CHOICE, own-sa-d1
  s0-b128   base own-s0-b128:  own-sbn-CHOICE-b128, own-sbn-own-b128, own-sa-b128  (the rules against S0, 128 boards)
  s0-d1     base own-s0:       own-sbn-own, own-sa-d1
  m3-RULE   base the D1 variant of the rule, variant its 128-board one (M3: worse with more resources fails)
  alt-ID-*  with --alt ID (another candidate run at 128 boards): ID against the choice (D1, 128 boards), against the
            present SB-n and S0 at 128 boards, and its M3
Pooled over the views with pool true as in b1_score.py: by lines and by conditions.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys


def read_lines(path):
    with open(path, encoding='utf-8', newline='') as f:
        return list(csv.DictReader(f, delimiter='\t'))


def copy_diags(source, target, notes, label):
    target.mkdir(parents=True, exist_ok=True)
    for diag in sorted(source.glob('diag*.txt')):
        there = target / diag.name
        if there.exists():
            if there.read_bytes() != diag.read_bytes():
                notes.append(f'{label}/{diag.name}: found twice and DIFFERENT (the first copy is used)')
        else:
            shutil.copyfile(diag, there)


def build_root(name, view, results, out, notes):
    root = out / 'roots' / name
    bands = sorted({r['band'] for r in view['rows']})
    for src, variants in view['present']:
        for band in bands:
            for variant in variants:
                source = Path(src) / band / variant
                if not source.is_dir():
                    raise SystemExit(f'missing recorded diagnostics: {source}')
                copy_diags(source, root / band / variant, notes, f'{name} {band}/{variant}')
    for folder in results:
        run = Path(folder) / view['cond'] / 'out'
        for band in bands:
            for source in sorted((run / band).glob('own-*')):
                copy_diags(source, root / band / source.name, notes, f'{name} {band}/{source.name}')
    return root


def compose_own(root, rows, choice, notes, name):
    """own-sbn-own[-b128]: the choice's diagnosis where it exists for the line, the present SB-n's elsewhere."""
    for suffix in ('', '-b128'):
        for r in rows:
            diag = f"diag{r['index']}.txt"
            for source in (f'own-sbn-{choice}{suffix}', f'own-sbn{suffix}'):
                path = root / r['band'] / source / diag
                if path.exists():
                    target = root / r['band'] / f'own-sbn-own{suffix}'
                    target.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(path, target / diag)
                    notes.append(f"{name} {r['id']} own-sbn-own{suffix} = {source}")
                    break


def evaluate(bench, view, root, base, variants, rows, stem):
    spec = {}
    for r in rows:
        spec.setdefault(r['band'], []).append(str(r['index']))
    cmd = [sys.executable, str(bench / 'eval_p1.py'), '--bands', f"{view['input']}/bands.txt", '--reach', f"{view['input']}/reach.json",
           '--tree', f"{view['input']}/eval-tree.toml", base, *variants, '--root', str(root), '--base', base,
           '--json', f'{stem}.json', '--markdown', f'{stem}.md']
    for band, idx in spec.items():
        cmd += ['--lines', f"{band}:{','.join(idx)}"]
    for folder in view['p1']:
        cmd += ['--p1', folder]
    for folder in view.get('multi') or ['none']:
        cmd += ['--multi', folder]
    Path(f'{stem}.cmd.txt').write_text(' '.join(cmd) + '\n', encoding='utf-8', newline='\n')
    done = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8')
    if done.returncode != 0:
        sys.stderr.write(done.stderr[-4000:])
        raise SystemExit(f'eval_p1.py failed: {stem}')
    result = json.loads(Path(f'{stem}.json').read_text(encoding='utf-8'))['all_bands']
    return result['A'], result.get('kpi') or {}


def verdict(d, se):
    return 'better' if d < -2 * se else ('worse' if d > 2 * se else 'within')


def cell(x):
    return '—' if not x or 'd' not in x else f"{x['d']:+.2f} ± {x['d_se']:.2f}"


def num(x):
    return '—' if x is None else f'{x:.2f}'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('plan', type=Path)
    ap.add_argument('out', type=Path)
    ap.add_argument('--choice', default='l-4x8')
    ap.add_argument('--alt', action='append', default=[],
                    help='another candidate id run at 128 boards (e.g. l-8x4): compared with the choice and with S0 and M3')
    ap.add_argument('--jobs', type=int, default=3)
    args = ap.parse_args()
    plan = json.loads(args.plan.read_text(encoding='utf-8'))
    bench = Path(plan['bench'])
    out = args.out
    if (out / 'roots').exists():
        shutil.rmtree(out / 'roots')
    (out / 'runs').mkdir(parents=True, exist_ok=True)
    all_rows = read_lines(plan['lines'])
    ch = args.choice
    comparisons = {
        'b128': ('own-sbn-b128', ['own-s0-b128', f'own-sbn-{ch}-b128', 'own-sa-b128']),
        'd1': ('own-sbn', ['own-s0', f'own-sbn-{ch}', 'own-sa-d1']),
        's0-b128': ('own-s0-b128', [f'own-sbn-{ch}-b128', 'own-sbn-own-b128', 'own-sa-b128']),
        's0-d1': ('own-s0', ['own-sbn-own', 'own-sa-d1']),
        'm3-s0': ('own-s0', ['own-s0-b128']),
        'm3-sbn': ('own-sbn', ['own-sbn-b128']),
        f'm3-sbn-{ch}': (f'own-sbn-{ch}', [f'own-sbn-{ch}-b128']),
        'm3-sbn-own': ('own-sbn-own', ['own-sbn-own-b128']),
        'm3-sa': ('own-sa-d1', ['own-sa-b128']),
    }
    for alt in args.alt:
        comparisons[f'alt-{alt}-b128'] = (f'own-sbn-{ch}-b128', [f'own-sbn-{alt}-b128'])
        comparisons[f'alt-{alt}-d1'] = (f'own-sbn-{ch}', [f'own-sbn-{alt}'])
        comparisons[f'alt-{alt}-present-b128'] = ('own-sbn-b128', [f'own-sbn-{alt}-b128'])
        comparisons[f'alt-{alt}-s0-b128'] = ('own-s0-b128', [f'own-sbn-{alt}-b128'])
        comparisons[f'm3-sbn-{alt}'] = (f'own-sbn-{alt}', [f'own-sbn-{alt}-b128'])
    notes, jobs = [], []
    views = plan['views']
    for name, view in views.items():
        view['rows'] = [r for r in all_rows if r['cond'] == view['cond']]
        view['root'] = build_root(name, view, plan['results'], out, notes)
        compose_own(view['root'], view['rows'], ch, notes, name)

    def has(view, variant, rows):
        return all((view['root'] / r['band'] / variant / f"diag{r['index']}.txt").exists() for r in rows)

    for comp, (base, wanted) in comparisons.items():
        for name, view in views.items():
            # The lines of a comparison: those where the base and at least one variant exist.
            rows = [r for r in view['rows'] if has(view, base, [r]) and any(has(view, v, [r]) for v in wanted)]
            if not rows:
                continue
            for r in rows:
                jobs.append((comp, name, r['id'], base, [v for v in wanted if has(view, v, [r])], [r]))
            # Pooled per variant over the lines that variant has (one run per distinct line set).
            sets = {}
            for v in wanted:
                vr = [r for r in rows if has(view, v, [r])]
                if vr:
                    sets.setdefault(tuple(r['id'] for r in vr), (vr, []))[1].append(v)
            for ids, (vr, vs) in sets.items():
                jobs.append((comp, name, 'pooled:' + '+'.join(ids), base, vs, vr))

    def run(job):
        comp, name, line, base, variants, rows = job
        stem = out / 'runs' / f"{comp}-{name}-{line.replace(':', '-').replace('+', '_')}"
        return evaluate(bench, views[name], views[name]['root'], base, variants, rows, stem)

    with ThreadPoolExecutor(args.jobs) as pool:
        results = list(pool.map(run, jobs))

    table = []
    for (comp, name, line, base, variants, rows), (a, kpi) in zip(jobs, results):
        for v in variants:
            if v not in a:
                continue
            table.append({'comparison': comp, 'view': name, 'line': line, 'n_lines': len(rows),
                          'pool': views[name].get('pool', True), 'base': base, 'variant': v,
                          'base_A': a[base]['A'], 'A': a[v]['A'], 'd': a[v]['d'], 'd_se': a[v]['d_se'],
                          'verdict': verdict(a[v]['d'], a[v]['d_se']),
                          'kpi_d': kpi.get(v, {}).get('d'), 'kpi_d_se': kpi.get(v, {}).get('d_se')})
    pooled = []
    for comp, (base, wanted) in comparisons.items():
        for v in wanted:
            cells = [t for t in table if t['comparison'] == comp and t['variant'] == v and t['line'].startswith('pooled:') and t['pool']]
            if len(cells) < 2:
                continue
            n = sum(t['n_lines'] for t in cells)
            by_lines = (sum(t['n_lines'] * t['d'] for t in cells) / n, math.sqrt(sum((t['n_lines'] * t['d_se']) ** 2 for t in cells)) / n)
            by_conds = (sum(t['d'] for t in cells) / len(cells), math.sqrt(sum(t['d_se'] ** 2 for t in cells)) / len(cells))
            pooled.append({'comparison': comp, 'base': base, 'variant': v, 'views': [t['view'] for t in cells], 'n_lines': n,
                           'by_lines': {'d': by_lines[0], 'd_se': by_lines[1], 'verdict': verdict(*by_lines)},
                           'by_conditions': {'d': by_conds[0], 'd_se': by_conds[1], 'verdict': verdict(*by_conds)}})
    (out / 'b2-score.json').write_text(json.dumps({'choice': ch, 'notes': notes, 'table': table, 'pooled': pooled}, indent=1) + '\n',
                                       encoding='utf-8', newline='\n')

    text = [f'# B2: S0, the present SB-n, SB-n {ch} and SA against the new answers', '',
            "A in the evaluator's unit (percent of the flop pot; tournament: percent of the hero's prize swing). d = A of the "
            'variant - A of the base, paired by flop, ± the jackknife SE. better: d < -2 SE; worse: d > 2 SE.', '',
            '## Pooled over the views', '',
            '|comparison|base|variant|views|lines|by lines: d|verdict|by conditions: d|verdict|',
            '|---|---|---|---|---:|---|---|---|---|']
    for p in pooled:
        text.append(f"|{p['comparison']}|{p['base']}|{p['variant']}|{', '.join(p['views'])}|{p['n_lines']}|{cell(p['by_lines'])}|"
                    f"{p['by_lines']['verdict']}|{cell(p['by_conditions'])}|{p['by_conditions']['verdict']}|")
    text += ['', '## Per view and line', '',
             '|comparison|view|line|base|base A|variant|variant A|d|verdict|KPI d|',
             '|---|---|---|---|---:|---|---:|---|---|---|']
    for t in table:
        kd = cell({'d': t['kpi_d'], 'd_se': t['kpi_d_se']}) if t['kpi_d'] is not None else '—'
        text.append(f"|{t['comparison']}|{t['view']}{'' if t['pool'] else ' (not pooled)'}|{t['line']}|{t['base']}|{num(t['base_A'])}|"
                    f"{t['variant']}|{num(t['A'])}|{cell(t)}|{t['verdict']}|{kd}|")
    if notes:
        text += ['', '## Notes', ''] + [f'- {n}' for n in notes]
    (out / 'b2-score.md').write_text('\n'.join(text) + '\n', encoding='utf-8', newline='\n')
    print('\n'.join(text))


if __name__ == '__main__':
    main()
