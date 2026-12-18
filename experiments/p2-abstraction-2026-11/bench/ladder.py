"""Phase 2 resource ladder (G2): accuracy, paired differences, M3 per line and resources per variant.

The config (JSON) names every variant with its family, step, line set ("all" or "subset"), whole-tree L1 slots and,
for fixed-reference variants, the S0 variant whose training is its reference (its cost counts, M5):

  {"subset": ["srp:1", ...],
   "variants": {"s0": {"family": "s0", "step": "D1", "lines": "all", "slots": 324673216},
                "sbn-b128": {"family": "sbn", "step": "board 4x", "lines": "subset", "slots": 324673216,
                             "reference": "s0"}, ...}}

Each family's base is its variant with step "D1". Diagnoses and training outputs are read from ROOT/<band>/own-<v>/
(diag<i>.txt, train<i>/train.time with GNU time output).

Usage (repo root):
  python ladder.py --config CFG --input RUN/input --root DIAGS --p1 P1_OUT --json OUT.json --markdown OUT.md
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def selected(inp, subset):
    """[(band, i)] of all lines in bands.txt order, or of the subset."""
    rows = []
    for row in (inp / 'bands.txt').read_text(encoding='utf-8').splitlines():
        if row.strip():
            band, linefile, _ = row.split()
            count = len((inp / linefile).read_text(encoding='utf-8').strip().split(';'))
            rows += [(band, i) for i in range(1, count + 1)]
    if subset is None:
        return rows
    keep = set(subset)
    return [(b, i) for b, i in rows if f'{b}:{i}' in keep]


def lines_args(lines):
    by_band = {}
    for band, i in lines:
        by_band.setdefault(band, []).append(str(i))
    return [x for band, ii in by_band.items() for x in ('--lines', f'{band}:{",".join(ii)}')]


def evaluate(args, variants, base, lines, tmp, tag):
    """({variant: {A, d, d_se}} over these lines (all bands together), {band: {variant: ...}})."""
    stem = Path(tmp) / tag
    cmd = [sys.executable, str(HERE / 'eval_p1.py'), '--bands', str(args.input / 'bands.txt'),
           '--reach', str(args.input / 'reach.json'), '--tree', str(args.input / 'eval-tree.toml'),
           *(f'own-{v}' for v in variants), '--root', str(args.root), '--multi', 'none', '--base', f'own-{base}',
           *lines_args(lines), '--json', f'{stem}.json', '--markdown', f'{stem}.md']
    for p1 in args.p1:
        cmd += ['--p1', str(p1)]
    run = subprocess.run(cmd, capture_output=True, text=True)
    if run.returncode:
        raise RuntimeError(f'{tag}: eval_p1 failed\n{run.stderr[-2000:]}')
    result = json.loads(Path(f'{stem}.json').read_text(encoding='utf-8'))
    bare = lambda d: {k.removeprefix('own-'): v for k, v in d.items()}
    return bare(result['all_bands']['A']), {band: bare(d) for band, d in result['bands'].items()}


def time_of(path):
    """(core seconds, max RSS GiB) from a GNU time -v file, or None when it has no totals (an interrupted step)."""
    text = path.read_text(encoding='utf-8', errors='replace')
    user = re.search(r'User time \(seconds\): ([\d.]+)', text)
    system = re.search(r'System time \(seconds\): ([\d.]+)', text)
    rss = re.search(r'Maximum resident set size \(kbytes\): (\d+)', text)
    if not (user and system and rss):
        return None
    return float(user.group(1)) + float(system.group(1)), int(rss.group(1)) / 2**20


def resources(args, variant, lines):
    seconds, rss, missing = 0.0, 0.0, 0
    for band, i in lines:
        path = args.root / band / f'own-{variant}' / f'train{i}' / 'train.time'
        measured = time_of(path) if path.exists() else None
        if measured is None:
            missing += 1
            continue
        seconds, rss = seconds + measured[0], max(rss, measured[1])
    return seconds / 3600, rss, missing


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--config', type=Path, required=True)
    ap.add_argument('--input', type=Path, required=True)
    ap.add_argument('--root', type=Path, required=True)
    ap.add_argument('--p1', type=Path, action='append', required=True)
    ap.add_argument('--json', type=Path, required=True)
    ap.add_argument('--markdown', type=Path, required=True)
    args = ap.parse_args()
    cfg = json.loads(args.config.read_text(encoding='utf-8'))
    variants = cfg['variants']
    sets = {'all': selected(args.input, None), 'subset': selected(args.input, cfg['subset'])}
    bases = {v['family']: name for name, v in variants.items() if v['step'] == 'D1'}
    jobs = []  # (tag, variants, base, line set)
    for family, base in bases.items():
        for scope in ('all', 'subset'):
            if scope == 'all' and variants[base]['lines'] != 'all':
                continue
            names = [n for n, v in variants.items() if v['family'] == family
                     and (v['lines'] == scope or (scope == 'subset' and v['lines'] == 'all'))]
            jobs.append((f'{family}-{scope}', [base] + [n for n in names if n != base], base, scope))
    steps = sorted({v['step'] for v in variants.values()})
    s0 = bases.get('s0')
    for step in steps:
        names = [n for n, v in variants.items() if v['step'] == step]
        ref = next((n for n in names if variants[n]['family'] == 's0'), None)
        if ref and len(names) > 1:
            scope = 'all' if all(variants[n]['lines'] == 'all' for n in names) else 'subset'
            jobs.append((f'step-{step}', [ref] + [n for n in names if n != ref], ref, scope))
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(8) as pool:
        done = list(pool.map(lambda j: evaluate(args, j[1], j[2], sets[j[3]], tmp, j[0].replace(' ', '_')), jobs))
    results = {job[0]: dict(variants=job[1], base=job[2], scope=job[3], all=res[0], bands=res[1])
               for job, res in zip(jobs, done)}
    rows = []
    for name, v in variants.items():
        # Resources are summed over the subset, which every variant trains, so they compare across line sets.
        hours, rss, missing = resources(args, name, sets['subset'])
        ref_hours = 0.0
        if v.get('reference'):
            ref_hours, _, ref_missing = resources(args, v['reference'], sets['subset'])
            missing += ref_missing
        fam = results[f"{v['family']}-{v['lines']}"]['all'].get(name, {})
        fam_sub = results[f"{v['family']}-subset"]['all'].get(name, {})
        rows.append(dict(variant=name, family=v['family'], step=v['step'], lines=v['lines'], slots=v['slots'],
                         core_hours=hours, reference_core_hours=ref_hours, max_rss_gib=rss, missing_times=missing,
                         A=fam.get('A'), d=fam.get('d'), d_se=fam.get('d_se'),
                         A_subset=fam_sub.get('A'), d_subset=fam_sub.get('d'), d_se_subset=fam_sub.get('d_se')))
    args.json.write_text(json.dumps(dict(rows=rows, evaluations=results), indent=1) + '\n', encoding='utf-8',
                         newline='\n')
    base_slots = variants[s0]['slots'] if s0 else 1
    out = ['|案|族|段|line|slot（全体の木）|倍|学習core時間（12本、参照を含む）|記憶の山 GiB|A|D1との差（± SE）|'
           '12本のA|12本でD1との差|',
           '|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    fmt = lambda x, f='{:.2f}': '—' if x is None else f.format(x)
    for r in sorted(rows, key=lambda r: (r['family'], r['step'])):
        diff = '基準' if r['step'] == 'D1' else (f"{r['d']:+.2f} ± {r['d_se']:.2f}" if r['d'] is not None else '—')
        diff_sub = '基準' if r['step'] == 'D1' else (f"{r['d_subset']:+.2f} ± {r['d_se_subset']:.2f}"
                                                   if r['d_subset'] is not None else '—')
        hours = r['core_hours'] + r['reference_core_hours']
        out.append(f"|{r['variant']}|{r['family']}|{r['step']}|{r['lines']}|{r['slots'] / 1e6:,.1f}M|"
                   f"{r['slots'] / base_slots:.2f}|{hours:.1f}{'*' if r['missing_times'] else ''}|"
                   f"{r['max_rss_gib']:.1f}|{fmt(r['A'])}|{diff}|{fmt(r['A_subset'])}|{diff_sub}|")
    out += ['', '同じ段の族の対の差（S0が基準）：', '', '|段|line|案|A|S0との差（± SE）|', '|---|---|---|---:|---:|']
    for tag, res in results.items():
        if tag.startswith('step-'):
            for name in res['variants']:
                x = res['all'].get(name)
                if x:
                    diff = '基準' if name == res['base'] else f"{x['d']:+.2f} ± {x['d_se']:.2f}"
                    out.append(f"|{tag[5:]}|{res['scope']}|{name}|{x['A']:.2f}|{diff}|")
    if any(r['missing_times'] for r in rows):
        out += ['', '*：一部のlineで学習の時間の記録が無い。']
    args.markdown.write_text('\n'.join(out) + '\n', encoding='utf-8', newline='\n')
    print('\n'.join(out))


if __name__ == '__main__':
    main()
