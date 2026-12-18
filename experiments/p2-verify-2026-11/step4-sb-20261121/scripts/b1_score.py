#!/usr/bin/env python3
"""Step B1: score the candidates for SB-n against the present SB-n, per line and over the lines each one changes.

usage: python b1_score.py PLAN.json OUT_DIR [--jobs N]

Runs bench/eval_p1.py unchanged. Nothing is solved or trained. Writes OUT_DIR/b1-score.json and b1-score.md.

PLAN.json (local data; paths are not in this script):
  {"bench": "<worktree>/experiments/p2-abstraction-2026-11/bench",
   "lines": "<scripts>/lines.tsv", "candidates": "<scripts>/candidates.json", "stage": "b1",
   "results": "<OUT_ROOT>/<NAME>/aws/results",         # COND/out/BAND/own-VARIANT/diag<i>.txt of the B1 run
   "views": {
     "K1": {"cond": "K1", "input": DIR,                # bands.txt, lines files, flops files, reach.json, eval-tree.toml
            "present": [[SRC_ROOT, [VARIANT, ...]], ...],   # recorded diagnostics of the present setting (own-s0, own-sbn)
            "p1": [DIR, ...], "multi": [DIR, ...] | null,   # one-size answers; multi-size answers for the KPI
            "pool": true}, ...}}                       # pool false: reported, but left out of the pooled figures

A view is one condition with one evaluation input, so a condition can be scored on two flop sets (two views, one of
them with pool false). Variant names: the present SB-n is own-sbn and the present S0 own-s0; candidate ID gives
own-sbn-ID and, where it changes the layout, own-s0-ID. A diagnosis of the run that has the same name as a recorded
one (the present S0 trained again) is compared byte by byte and the recorded file is used.

Per view and group of candidates with the same lines (eval_p1.py's own pooling over lines and bands, flop jackknife):
A of the present SB-n, A of the candidate, the paired difference d and its SE. Over the views with pool true:
  by lines:      sum(n_v d_v) / sum(n_v), SE sqrt(sum((n_v se_v)^2)) / sum(n_v)     (n_v = lines of the view)
  by conditions: mean of d_v, SE sqrt(sum(se_v^2)) / number of views
The rule of the choice: a candidate passes when d < -2 SE. The script prints the verdict under both poolings and
marks a candidate whose verdicts differ.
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


def lines_of(cand, rows):
    want = cand['lines']
    if want == 'all':
        return rows
    if want in ('high', 'low'):
        return [r for r in rows if r['group'] == want]
    return [r for r in rows if r['id'] in want]


def build_root(name, view, results, out, notes):
    root = out / 'roots' / name
    bands = sorted({r['band'] for r in view['rows']})
    for src, variants in view['present']:
        for band in bands:
            for variant in variants:
                source = Path(src) / band / variant
                if not source.is_dir():
                    raise SystemExit(f'missing recorded diagnostics: {source}')
                target = root / band / variant
                target.mkdir(parents=True, exist_ok=True)
                for diag in sorted(source.glob('diag*.txt')):
                    shutil.copyfile(diag, target / diag.name)
    run = Path(results) / view['cond'] / 'out'
    for band in bands:
        for source in sorted((run / band).glob('own-*')):
            target = root / band / source.name
            target.mkdir(parents=True, exist_ok=True)
            for diag in sorted(source.glob('diag*.txt')):
                there = target / diag.name
                if there.exists():
                    same = there.read_bytes() == diag.read_bytes()
                    notes.append(f"{name} {band}/{source.name}/{diag.name}: trained again in the run, "
                                 f"{'byte-identical to' if same else 'DIFFERENT from'} the record (the record is used)")
                else:
                    shutil.copyfile(diag, there)
    return root


def evaluate(bench, view, root, base, variants, rows, stem):
    """eval_p1.py on these lines; returns (pooled A cells, pooled KPI cells) of base and variants."""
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
    if d is None:
        return None
    return 'pass' if d < -2 * se else ('worse' if d > 2 * se else 'no')


def cell(x, key='d'):
    if not x or key not in x:
        return '—'
    return f"{x[key]:+.2f} ± {x[key + '_se']:.2f}"


def num(x, digits=2):
    return '—' if x is None else f'{x:.{digits}f}'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('plan', type=Path)
    ap.add_argument('out', type=Path)
    ap.add_argument('--jobs', type=int, default=3)
    args = ap.parse_args()
    plan = json.loads(args.plan.read_text(encoding='utf-8'))
    bench = Path(plan['bench'])
    out = args.out
    if (out / 'roots').exists():
        shutil.rmtree(out / 'roots')
    (out / 'runs').mkdir(parents=True, exist_ok=True)
    all_rows = read_lines(plan['lines'])
    cands = [c for c in json.loads(Path(plan['candidates']).read_text(encoding='utf-8'))['candidates']
             if c.get('enabled', True) and c['stage'] == plan.get('stage', 'b1')]
    notes, jobs = [], []
    views = plan['views']
    for name, view in views.items():
        view['rows'] = [r for r in all_rows if r['cond'] == view['cond']]
        view['root'] = build_root(name, view, plan['results'], out, notes)
    # Groups of candidates with the same lines, so that one evaluator run pools them on the same lines.
    groups = {}
    for c in cands:
        key = c['lines'] if isinstance(c['lines'], str) else ','.join(c['lines'])
        groups.setdefault(key, []).append(c)

    def names(c):
        return f"own-sbn-{c['id']}", (f"own-s0-{c['id']}" if 'layout' in c else 'own-s0')

    def has(view, variant, rows):
        return all((view['root'] / r['band'] / variant / f"diag{r['index']}.txt").exists() for r in rows)

    for name, view in views.items():
        for key, members in groups.items():
            rows = lines_of(members[0], view['rows'])
            if not rows:
                continue
            variants = []
            for c in members:
                for v in names(c):
                    if v not in variants and v != 'own-sbn' and has(view, v, rows):
                        variants.append(v)
            if 'own-s0' not in variants and has(view, 'own-s0', rows):
                variants.append('own-s0')
            jobs.append((name, key, None, rows, variants))
            for r in rows:
                jobs.append((name, key, r['id'], [r], [v for v in variants if has(view, v, [r])]))

    def run(job):
        name, key, line, rows, variants = job
        stem = out / 'runs' / f"{name}-{key.replace(',', '+')}-{line or 'pooled'}"
        return evaluate(bench, views[name], views[name]['root'], 'own-sbn', variants, rows, stem)

    with ThreadPoolExecutor(args.jobs) as pool:
        done = dict(zip([(j[0], j[1], j[2]) for j in jobs], pool.map(run, jobs)))

    result = {'notes': notes, 'candidates': {}}
    for key, members in groups.items():
        for c in members:
            sbn, s0 = names(c)
            entry = {'title': c['title'], 'lines': key, 'views': {}, 'per_line': {}}
            for name, view in views.items():
                rows = lines_of(c, view['rows'])
                if not rows or (name, key, None) not in done:
                    continue
                a, kpi = done[(name, key, None)]
                if sbn not in a:
                    continue
                entry['views'][name] = {'n_lines': len(rows), 'pool': view.get('pool', True), 'present_sbn_A': a['own-sbn']['A'],
                                        'cand': a[sbn], 's0_present_A': a.get('own-s0', {}).get('A'), 's0_cand': a.get(s0),
                                        'kpi_present': kpi.get('own-sbn', {}).get('A'), 'kpi_cand': kpi.get(sbn)}
                for r in rows:
                    la, lk = done[(name, key, r['id'])]
                    if sbn not in la:
                        continue
                    entry['per_line'][f"{name} {r['name']}"] = {
                        'spr': float(r['spr']), 'present_sbn_A': la['own-sbn']['A'], 'cand': la[sbn],
                        's0_present_A': la.get('own-s0', {}).get('A'), 's0_cand': la.get(s0),
                        'kpi_present': lk.get('own-sbn', {}).get('A'), 'kpi_cand': lk.get(sbn)}
            pooled = [v for v in entry['views'].values() if v['pool']]
            if pooled:
                n = sum(v['n_lines'] for v in pooled)
                by_lines = (sum(v['n_lines'] * v['cand']['d'] for v in pooled) / n,
                            math.sqrt(sum((v['n_lines'] * v['cand']['d_se']) ** 2 for v in pooled)) / n)
                by_conds = (sum(v['cand']['d'] for v in pooled) / len(pooled),
                            math.sqrt(sum(v['cand']['d_se'] ** 2 for v in pooled)) / len(pooled))
                entry['pooled'] = {'by_lines': {'d': by_lines[0], 'd_se': by_lines[1], 'verdict': verdict(*by_lines)},
                                   'by_conditions': {'d': by_conds[0], 'd_se': by_conds[1], 'verdict': verdict(*by_conds)}}
                entry['mechanical'] = entry['pooled']['by_lines']['verdict'] == entry['pooled']['by_conditions']['verdict']
            result['candidates'][c['id']] = entry
    (out / 'b1-score.json').write_text(json.dumps(result, indent=1) + '\n', encoding='utf-8', newline='\n')

    text = ['# B1: the candidates for SB-n against the present SB-n (D1)', '',
            'A in the evaluator\'s unit (percent of the flop pot; tournament: percent of the hero\'s prize swing). d = A of the '
            'candidate - A of the present SB-n, paired by flop, ± the jackknife SE. pass: d < -2 SE; worse: d > 2 SE.', '',
            '## Over the lines each candidate changes', '',
            '|candidate|lines|by lines: d|verdict|by conditions: d|verdict|same|' + '|'.join(views) + '|',
            '|---|---|---|---|---|---|---|' + '---|' * len(views)]
    for cid, e in result['candidates'].items():
        p = e.get('pooled')
        per_view = [cell(e['views'][v]['cand']) + (f" ({verdict(e['views'][v]['cand']['d'], e['views'][v]['cand']['d_se'])})") if v in e['views'] else '—'
                    for v in views]
        if p:
            text.append(f"|{cid}|{e['lines']}|{cell(p['by_lines'])}|{p['by_lines']['verdict']}|{cell(p['by_conditions'])}|"
                        f"{p['by_conditions']['verdict']}|{'yes' if e['mechanical'] else '**no**'}|" + '|'.join(per_view) + '|')
        else:
            text.append(f"|{cid}|{e['lines']}|—|—|—|—|—|" + '|'.join(per_view) + '|')
    text += ['', '## Per line', '',
             '|candidate|line|SPR|present SB-n A|candidate A|d|verdict|S0 A (present)|S0 A (candidate layout)|KPI present|KPI candidate|KPI d|',
             '|---|---|---:|---:|---:|---|---|---:|---:|---:|---:|---|']
    for cid, e in result['candidates'].items():
        for line, x in e['per_line'].items():
            s0c = x['s0_cand']['A'] if x.get('s0_cand') else None
            kc = x.get('kpi_cand')
            text.append(f"|{cid}|{line}|{x['spr']:.2f}|{num(x['present_sbn_A'])}|{num(x['cand']['A'])}|{cell(x['cand'])}|"
                        f"{verdict(x['cand']['d'], x['cand']['d_se'])}|{num(x['s0_present_A'])}|{num(s0c)}|{num(x['kpi_present'])}|"
                        f"{num(kc['A'] if kc else None)}|{cell(kc)}|")
    if notes:
        text += ['', '## Notes', ''] + [f'- {n}' for n in notes]
    (out / 'b1-score.md').write_text('\n'.join(text) + '\n', encoding='utf-8', newline='\n')
    print('\n'.join(text))


if __name__ == '__main__':
    main()
