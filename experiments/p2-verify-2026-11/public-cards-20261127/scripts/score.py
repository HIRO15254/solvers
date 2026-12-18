#!/usr/bin/env python3
"""Score S0 with public-cards buckets against the recorded S0, at D1 and 128 boards, on the 12 lines of Step 4.

usage: python score.py PLAN.json RESULTS_ROOT OUT_DIR [--jobs N]

PLAN.json is the plan of ../../step4-sb-20261121/scripts/b2_score.py (its views name the recorded S0 diagnostics
and the answers). RESULTS_ROOT holds d1/, b128/ and b128t/ written by run_local.sh (b128t: the 128-board steps run
one at a time). Runs bench/eval_p1.py unchanged through the helpers of b2_score.py. Nothing is solved or trained.
Writes OUT_DIR/score.json and score.md.

Comparisons (d = variant - base in A, paired by flop, jackknife SE; one evaluator run per view and line and one
over the lines of the view; pooled over the views with pool true, by lines and by conditions, as b2_score.py):
  d1       base own-s0       variant own-s0-pub
  b128     base own-s0-b128  variant own-s0-pub-b128
  m3-s0    base own-s0       variant own-s0-b128       (M3: worse with four times the boards fails)
  m3-pub   base own-s0-pub   variant own-s0-pub-b128
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import math
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'step4-sb-20261121' / 'scripts'))
import b2_score  # noqa: E402

COMPARISONS = {
    'd1': ('own-s0', 'own-s0-pub'),
    'b128': ('own-s0-b128', 'own-s0-pub-b128'),
    'm3-s0': ('own-s0', 'own-s0-b128'),
    'm3-pub': ('own-s0-pub', 'own-s0-pub-b128'),
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('plan', type=Path)
    ap.add_argument('results', type=Path)
    ap.add_argument('out', type=Path)
    ap.add_argument('--jobs', type=int, default=3)
    args = ap.parse_args()
    plan = json.loads(args.plan.read_text(encoding='utf-8'))
    bench = Path(plan['bench'])
    out = args.out
    if (out / 'roots').exists():
        shutil.rmtree(out / 'roots')
    (out / 'runs').mkdir(parents=True, exist_ok=True)
    all_rows = b2_score.read_lines(plan['lines'])
    folders = [str(args.results / stage) for stage in ('d1', 'b128', 'b128t') if (args.results / stage).is_dir()]
    notes, jobs = [], []
    views = plan['views']
    for name, view in views.items():
        view['rows'] = [r for r in all_rows if r['cond'] == view['cond']]
        # Only the recorded S0 is a base here.
        view['present'] = [(src, [v for v in variants if v in ('own-s0', 'own-s0-b128')]) for src, variants in view['present']]
        view['root'] = b2_score.build_root(name, view, folders, out, notes)

    def has(view, variant, r):
        return (view['root'] / r['band'] / variant / f"diag{r['index']}.txt").exists()

    for comp, (base, variant) in COMPARISONS.items():
        for name, view in views.items():
            rows = [r for r in view['rows'] if has(view, base, r) and has(view, variant, r)]
            for r in rows:
                jobs.append((comp, name, r['id'], base, variant, [r]))
            if rows:
                jobs.append((comp, name, 'pooled:' + '+'.join(r['id'] for r in rows), base, variant, rows))

    def run(job):
        comp, name, line, base, variant, rows = job
        stem = out / 'runs' / f"{comp}-{name}-{line.replace(':', '-').replace('+', '_')}"
        return b2_score.evaluate(bench, views[name], views[name]['root'], base, [variant], rows, stem)

    with ThreadPoolExecutor(args.jobs) as pool:
        results = list(pool.map(run, jobs))

    table = []
    for (comp, name, line, base, variant, rows), (a, kpi) in zip(jobs, results):
        d, se = a[variant]['d'], a[variant]['d_se']
        # M3 fails only beyond max(2 SE, 0.1); the other comparisons read 2 SE.
        bar = max(2 * se, 0.1) if comp.startswith('m3') else 2 * se
        table.append({'comparison': comp, 'view': name, 'line': line, 'n_lines': len(rows),
                      'pool': views[name].get('pool', True), 'base': base, 'variant': variant,
                      'base_A': a[base]['A'], 'A': a[variant]['A'], 'd': d, 'd_se': se,
                      'verdict': 'better' if d < -bar else ('worse' if d > bar else 'within'),
                      'kpi_d': kpi.get(variant, {}).get('d'), 'kpi_d_se': kpi.get(variant, {}).get('d_se')})
    pooled = []
    for comp, (base, variant) in COMPARISONS.items():
        cells = [t for t in table if t['comparison'] == comp and t['line'].startswith('pooled:') and t['pool']]
        if len(cells) < 2:
            continue
        n = sum(t['n_lines'] for t in cells)
        by_lines = (sum(t['n_lines'] * t['d'] for t in cells) / n, math.sqrt(sum((t['n_lines'] * t['d_se']) ** 2 for t in cells)) / n)
        by_conds = (sum(t['d'] for t in cells) / len(cells), math.sqrt(sum(t['d_se'] ** 2 for t in cells)) / len(cells))
        pooled.append({'comparison': comp, 'base': base, 'variant': variant, 'views': [t['view'] for t in cells], 'n_lines': n,
                       'by_lines': {'d': by_lines[0], 'd_se': by_lines[1], 'verdict': b2_score.verdict(*by_lines)},
                       'by_conditions': {'d': by_conds[0], 'd_se': by_conds[1], 'verdict': b2_score.verdict(*by_conds)}})
    (out / 'score.json').write_text(json.dumps({'notes': notes, 'table': table, 'pooled': pooled}, indent=1) + '\n',
                                    encoding='utf-8', newline='\n')
    cell, num = b2_score.cell, b2_score.num
    text = ['# S0 with public-cards buckets against the recorded S0', '',
            "A in the evaluator's unit (percent of the flop pot; tournament: percent of the hero's prize swing). d = A of the "
            'variant - A of the base, paired by flop, ± the jackknife SE. better: d < -2 SE; worse: d > 2 SE '
            '(m3: beyond max(2 SE, 0.1)).', '',
            '## Pooled over the views', '',
            '|comparison|base|variant|views|lines|by lines: d|verdict|by conditions: d|verdict|',
            '|---|---|---|---|---:|---|---|---|---|']
    for p in pooled:
        text.append(f"|{p['comparison']}|{p['base']}|{p['variant']}|{', '.join(p['views'])}|{p['n_lines']}|{cell(p['by_lines'])}|"
                    f"{p['by_lines']['verdict']}|{cell(p['by_conditions'])}|{p['by_conditions']['verdict']}|")
    text += ['', '## Per view and line', '',
             '|comparison|view|line|base A|variant A|d|verdict|KPI d|',
             '|---|---|---|---:|---:|---|---|---|']
    for t in table:
        kd = cell({'d': t['kpi_d'], 'd_se': t['kpi_d_se']}) if t['kpi_d'] is not None else '—'
        text.append(f"|{t['comparison']}|{t['view']}{'' if t['pool'] else ' (not pooled)'}|{t['line']}|{num(t['base_A'])}|"
                    f"{num(t['A'])}|{cell(t)}|{t['verdict']}|{kd}|")
    if notes:
        text += ['', '## Notes', ''] + [f'- {n}' for n in notes]
    (out / 'score.md').write_text('\n'.join(text) + '\n', encoding='utf-8', newline='\n')
    print('\n'.join(text))


if __name__ == '__main__':
    main()
