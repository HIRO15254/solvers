#!/usr/bin/env python3
"""Generate the matrix-variants.json files, step tables and reference manifests of Step 4 (B1, B2, SA).

Data files (next to this script): lines.tsv (the lines and their recorded per-line times) and candidates.json
(the candidates for the choice of SB-n). Nothing is started: the specs are for matrix_run.py (through
matrix_keep.py) on the cloud job, and the command lines are composed by the real matrix_run code in a dry run.

Stages
  b1             every enabled candidate with "stage": "b1" at D1 (32 boards x 2000 iterations), one factor at a time.
  b1c            the same for the later combination candidates ("stage": "b1c").
  b2             SB-n with its own choice (--choice ID[,ID...] or present) at 128 boards x 2000 iterations, the
                 references being the D1 stores of B1 (uploaded). --choice present trains nothing.
  sa-trial       SA at D1 on K6 L06 only.
  sa             SA at D1 and at 128 boards on the lines marked sa in lines.tsv (use --exclude sa-d1@K6-L06 when
                 the trial already ran).
  repro          the reproduction step before B1: the present S0 and SB-n at D1 on K1 L13 and K6 L08, trained by
                 today's build (their diagnostics are compared byte by byte with the records), and on K1 L13 a
                 second SB-n whose reference is the recorded S0 store (needs --sources).
  present-check  the present S0 and SB-n at D1 on K1 only: a check of the generator against the recorded command
                 lines (never launched).

The layout arguments of a candidate are built ONCE (layout_args) and the same list goes into the S0 reference and
into the SB-n variant; the script prints both full command lines for one line of each candidate and stops if they
differ in anything but the reach mode, the reference and the entry profile.

Usage: python make_b1_specs.py --stage b1 --out DIR [--inputs-root DIR] [--sources sources.json] ...
"""
import argparse
import csv
import json
import math
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

SBN_TRAIN = ['--l1-relative-reach', 'reference', '--l1-relative-reference', '{REFERENCE}']
SBN_DIAG = SBN_TRAIN + ['--l1-relative-entry-profile', '{PROFILE}']
# The argument set of SA (stage-a A3): fixed buckets without any strategy. The low-SPR rule needs the opponent
# levels (trunk_solve.rs), so it is switched off with them.
SA_FLAGS = ['--l1-relative-prior', '1e12', '--l1-relative-opponent-levels', 'none', '--l1-relative-low-spr-levels', 'none']
CONDS = ['K1', 'K3', 'K6']


def num(x):
    x = float(x)
    return str(int(x)) if x == int(x) else repr(x)


def load_lines(path):
    rows = []
    with open(path, encoding='utf-8', newline='') as f:
        for r in csv.DictReader(f, delimiter='\t'):
            r['index'] = int(r['index'])
            r['spr'] = float(r['spr'])
            r['sa'] = r['sa'] == '1'
            for k in ('s0_d1_s', 'sbn_d1_s', 's0_b128_s', 'sbn_b128_s'):
                r[k] = float(r[k])
            for k in ('s0_d1_gib', 'sbn_d1_gib', 's0_b128_gib', 'sbn_b128_gib'):
                r[k] = float(r[k]) if r[k] else None
            r['key'] = f"{r['band']}:{r['index']}"
            rows.append(r)
    ids = [r['id'] for r in rows]
    if len(set(ids)) != len(ids):
        raise SystemExit('duplicate line ids in lines.tsv')
    return rows


def load_candidates(path):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    cands = {}
    for c in data['candidates']:
        if c['id'] in cands or c['id'] in ('present', 's0', 'sbn'):
            raise SystemExit(f"duplicate or reserved candidate id {c['id']}")
        cands[c['id']] = c
    return data['defaults'], cands


def select(lines, selector):
    if selector == 'all':
        return list(lines)
    if selector in ('high', 'low'):
        return [r for r in lines if r['group'] == selector]
    wanted = set(selector)
    unknown = wanted - {r['id'] for r in lines}
    if unknown:
        raise SystemExit(f'unknown line ids in candidate: {sorted(unknown)}')
    return [r for r in lines if r['id'] in wanted]


def layout_args(c, defaults):
    """The arguments that change the Postflop store layout. Built once per candidate; the S0 reference and the
    SB-n variant both take this very list."""
    out = []
    lay = c.get('layout') or {}
    if 'relative' in lay:
        out += ['--l1-relative', f"{lay['relative']}:{defaults['table']}"]
    if 'low_spr' in lay:
        out += ['--l1-relative-low-spr-levels', lay['low_spr']]
    return out


def prior_args(c):
    pr = c.get('prior') or {}
    out = []
    if 'prior' in pr:
        out += ['--l1-relative-prior', num(pr['prior'])]
    if 'fraction' in pr:
        out += ['--l1-relative-prior-fraction', num(pr['fraction'])]
    return out


def variant(name, kind, tier, threads, train, diag, lines, cand=None, dep=None, existing=False, keep=False, factor=1.0):
    return {'name': name, 'kind': kind, 'tier': tier, 'threads': threads, 'train_flags': list(train),
            'diag_flags': list(diag), 'depends_on': dep, 'lines': list(lines), 'cand': cand, 'existing': existing,
            'keep': keep, 'factor': factor}


def build_plan(stage, args, lines, defaults, cands):
    th = defaults['threads']
    plan = []
    if stage in ('b1', 'b1c'):
        chosen = [c for c in cands.values() if c.get('stage') == stage and c.get('enabled', True)]
        if not chosen:
            raise SystemExit(f'no enabled candidate with stage {stage}')
        need_present = []
        for c in chosen:
            cl = select(lines, c['lines'])
            lay, pri = layout_args(c, defaults), prior_args(c)
            mapping = lay + pri
            f = c.get('time_factor', 1.0)
            if lay:
                ref_flags = lay + (pri if c.get('ref_includes_prior', True) else [])
                ref = 's0-' + c['id']
                plan.append(variant(ref, 's0', 'd1', th, ref_flags, ref_flags, [r['id'] for r in cl], c['id'], keep=True, factor=f))
            else:
                ref = 's0'
                need_present += [r['id'] for r in cl]
            plan.append(variant('sbn-' + c['id'], 'sbn', 'd1', th, mapping + SBN_TRAIN, mapping + SBN_DIAG,
                                [r['id'] for r in cl], c['id'], dep=ref, factor=f))
        if need_present:
            ids = sorted(set(need_present), key=[r['id'] for r in lines].index)
            plan.insert(0, variant('s0', 's0', 'd1', th, [], [], ids, 'present', existing=True, keep=True))
    elif stage == 'b2':
        names = [x for x in (args.choice or '').split(',') if x]
        if not names:
            raise SystemExit('--stage b2 needs --choice CANDIDATE[,CANDIDATE...] or present')
        if names == ['present']:
            return plan
        covered = {}
        for n in names:
            if n not in cands:
                raise SystemExit(f'unknown candidate {n}')
            c = cands[n]
            if not c.get('enabled', True):
                raise SystemExit(f'candidate {n} is disabled')
            cl = select(lines, c['lines'])
            for r in cl:
                if r['id'] in covered:
                    raise SystemExit(f"line {r['id']} is covered by both {covered[r['id']]} and {n}")
                covered[r['id']] = n
            lay, pri = layout_args(c, defaults), prior_args(c)
            mapping = lay + pri
            f = c.get('time_factor', 1.0)
            ref = ('s0-' + n) if lay else 's0'
            ids = [r['id'] for r in cl]
            ref_flags = (lay + (pri if c.get('ref_includes_prior', True) else [])) if lay else []
            existing = [v for v in plan if v['name'] == ref]
            if existing:
                existing[0]['lines'] = sorted(set(existing[0]['lines'] + ids), key=[r['id'] for r in lines].index)
            else:
                plan.append(variant(ref, 's0', 'd1', th, ref_flags, ref_flags, ids, n, existing=True))
            plan.append(variant(f'sbn-{n}-b128', 'sbn', 'b128', th, ['--l1-boards', '128', *mapping, *SBN_TRAIN],
                                mapping + SBN_DIAG, ids, n, dep=ref, factor=f))
    elif stage in ('sa-trial', 'sa'):
        sth = args.sa_threads
        if stage == 'sa-trial':
            ids = ['K6-L06']
            plan.append(variant('sa-d1', 'sa', 'd1', sth, SA_FLAGS, SA_FLAGS, ids, 'SA'))
        else:
            ids = [r['id'] for r in lines if r['sa']]
            plan.append(variant('sa-d1', 'sa', 'd1', sth, SA_FLAGS, SA_FLAGS, ids, 'SA'))
            plan.append(variant('sa-b128', 'sa', 'b128', sth, ['--l1-boards', '128', *SA_FLAGS], SA_FLAGS, ids, 'SA'))
    elif stage == 'repro':
        # The present setting on two spot lines, trained by today's build: its diagnostics are compared byte by byte
        # with the records. On K1 L13 a second SB-n takes the recorded S0 store (uploaded) as its reference, which
        # also shows whether today's build reads the recorded stores.
        ids = ['K1-L13', 'K6-L08']
        plan.append(variant('s0', 's0', 'd1', th, [], [], ids, 'present', keep=True))
        plan.append(variant('sbn', 'sbn', 'd1', th, SBN_TRAIN, SBN_DIAG, ids, 'present', dep='s0'))
        plan.append(variant('s0rec', 's0', 'd1', th, [], [], ['K1-L13'], 'recorded-store', existing=True))
        plan.append(variant('sbn-rec', 'sbn', 'd1', th, SBN_TRAIN, SBN_DIAG, ['K1-L13'], 'recorded-store', dep='s0rec'))
    elif stage == 'present-check':
        ids = [r['id'] for r in lines if r['cond'] == 'K1']
        plan.append(variant('s0', 's0', 'd1', th, [], [], ids, 'present'))
        plan.append(variant('sbn', 'sbn', 'd1', th, SBN_TRAIN, SBN_DIAG, ids, 'present', dep='s0'))
    else:
        raise SystemExit(f'unknown stage {stage}')
    for ex in args.exclude or []:
        v, _, lid = ex.partition('@')
        hit = [p for p in plan if p['name'] == v]
        if not hit or lid not in hit[0]['lines']:
            raise SystemExit(f'--exclude {ex}: no such step in this stage')
        hit[0]['lines'].remove(lid)
    return [p for p in plan if p['lines']]


def source_for(variant_name, cond, band, index, sources):
    """The file of a reference store on this PC, or None."""
    rel = f'{band}/own-{variant_name}/train{index}/postflop.bin'
    if variant_name in ('s0', 's0rec') and sources.get('present_s0', {}).get(cond):
        # 's0rec' (stage repro) is the recorded present S0 store under a name of its own
        p = Path(sources['present_s0'][cond]) / f'{band}/own-s0/train{index}/postflop.bin'
        if p.is_file():
            return p
    if sources.get('b1_keep'):
        p = Path(sources['b1_keep']) / cond / rel
        if p.is_file():
            return p
    return None


def expected(line, v, diag_seconds):
    col = ('sbn_' if v['kind'] == 'sbn' else 's0_') + v['tier'] + '_s'
    return line[col] * v['factor']


def hint(v, lines_by_id, defaults):
    col = ('sbn_' if v['kind'] == 'sbn' else 's0_') + v['tier'] + '_gib'
    vals = [lines_by_id[i][col] for i in v['lines'] if lines_by_id[i][col] is not None]
    return math.ceil(max(vals) * 2) / 2 if vals else defaults['memory_gib_hint']


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--stage', required=True, choices=['b1', 'b1c', 'b2', 'sa-trial', 'sa', 'repro', 'present-check'])
    p.add_argument('--choice', help='b2: candidate id(s), comma separated, or present')
    p.add_argument('--lines', type=Path, default=HERE / 'lines.tsv')
    p.add_argument('--candidates', type=Path, default=HERE / 'candidates.json')
    p.add_argument('--inputs-root', type=Path, default=Path('E:/solvers-data/hind/runs/abs2'),
                   help='folder holding p1-K1/input, p1-K3/input, p1-K6/input')
    p.add_argument('--sources', type=Path, help='json: {"present_s0": {"K1": OUTDIR, ...}, "b1_keep": KEEPDIR} (local reference stores)')
    p.add_argument('--out', type=Path, required=True, help='folder that receives one sub-folder per stage')
    p.add_argument('--name', help='sub-folder name (default: the stage, with the choice for b2)')
    p.add_argument('--exclude', action='append', help='VARIANT@LINEID: leave this step out (already done)')
    p.add_argument('--sa-threads', type=int, default=4)
    p.add_argument('--machine-cores', type=int, default=32)
    p.add_argument('--overhead', type=float, default=1.3, help='machine hours = core hours / cores x this (the records)')
    p.add_argument('--price', type=float, default=0.417, help='USD per hour, for the printed estimate only')
    p.add_argument('--allow-missing', action='store_true', help='b2: write the specs although reference stores are not on this PC yet')
    p.add_argument('--no-pairs', action='store_true', help='skip the dry-run composition of the argument-line pairs')
    args = p.parse_args()

    lines = load_lines(args.lines)
    defaults, cands = load_candidates(args.candidates)
    by_id = {r['id']: r for r in lines}
    sources = json.loads(args.sources.read_text(encoding='utf-8')) if args.sources else {}
    name = args.name or (args.stage if args.stage != 'b2' else 'b2-' + (args.choice or '').replace(',', '+'))
    outdir = args.out / name
    plan = build_plan(args.stage, args, lines, defaults, cands)
    if outdir.exists():
        shutil.rmtree(outdir)
    outdir.mkdir(parents=True)
    if not plan:
        (outdir / 'stage.json').write_text(json.dumps({'stage': args.stage, 'choice': args.choice, 'nothing_to_train': True}, indent=1) + '\n')
        print(f'{args.stage} {args.choice}: nothing to train (the recorded diagnostics are used). Wrote {outdir / "stage.json"}')
        return

    # Which rows are trained here, which reference stores are uploaded.
    refs, steps, missing = [], [], []
    for v in plan:
        for lid in v['lines']:
            r = by_id[lid]
            if v['existing']:
                src = source_for(v['name'], r['cond'], r['band'], r['index'], sources)
                if src is not None:
                    refs.append({'cond': r['cond'], 'band': r['band'], 'index': r['index'], 'variant': v['name'], 'source': str(src).replace('\\', '/')})
                    continue
                if args.stage == 'b2':
                    missing.append(f"{lid} {v['name']}")
            steps.append((v, r))
    if missing:
        msg = 'reference stores not found on this PC: ' + ', '.join(missing)
        if not args.allow_missing:
            raise SystemExit(msg + '\n(b2 trains no references; pass --sources with the b1_keep folder, or --allow-missing to write the specs anyway)')
        print('WARNING', msg)
        for m in missing:
            lid, vn = m.split()
            r = by_id[lid]
            refs.append({'cond': r['cond'], 'band': r['band'], 'index': r['index'], 'variant': vn, 'source': 'MISSING'})
        steps = [(v, r) for v, r in steps if not (v['existing'] and f"{r['id']} {v['name']}" in missing)]
    for i, ref in enumerate(refs, 1):
        ref['flat'] = f'ref-{i:04d}.bin'

    # Specs per condition.
    conds = [c for c in CONDS if any(by_id[i]['cond'] == c for v in plan for i in v['lines'])]
    for c in conds:
        cl = [r for r in lines if r['cond'] == c and any(r['id'] in v['lines'] for v in plan)]
        spec = {'lines': [r['key'] for r in cl], 'variants': []}
        for v in plan:
            vl = [r['key'] for r in cl if r['id'] in v['lines']]
            if not vl:
                continue
            entry = {'name': v['name'], 'threads': v['threads'], 'memory_gib_hint': hint(v, by_id, defaults),
                     'train_flags': v['train_flags'], 'diag_flags': v['diag_flags']}
            if v['depends_on']:
                entry['depends_on'] = v['depends_on']
            entry['lines'] = vl
            if v['existing']:
                entry['existing'] = True
            if v['keep']:
                entry['keep'] = True
            spec['variants'].append(entry)
        (outdir / c).mkdir()
        (outdir / c / 'matrix-variants.json').write_text(json.dumps(spec, indent=1) + '\n', encoding='utf-8')

    # steps.tsv (the expected seconds are the recorded per-line seconds of lines.tsv x the candidate's factor)
    dsec = defaults['diag_seconds']
    rows = []
    for v, r in steps:
        e = expected(r, v, dsec)
        rows.append((r['cond'], r['band'], r['index'], r['id'], v['name'], 'train', v['tier'], e, v['threads'], v['cand']))
        rows.append((r['cond'], r['band'], r['index'], r['id'], v['name'], 'diag', v['tier'], dsec, v['threads'], v['cand']))
    with open(outdir / 'steps.tsv', 'w', encoding='utf-8', newline='\n') as f:
        f.write('cond\tband\tindex\tline\tvariant\tkind\ttier\texpected_s\tthreads\tcand\n')
        for row in rows:
            f.write('\t'.join(num(x) if isinstance(x, float) else str(x) for x in row) + '\n')
    with open(outdir / 'refs.tsv', 'w', encoding='utf-8', newline='\n') as f:
        f.write('flat\tcond\tband\tindex\tvariant\tsource\n')
        for ref in refs:
            f.write(f"{ref['flat']}\t{ref['cond']}\t{ref['band']}\t{ref['index']}\t{ref['variant']}\t{ref['source']}\n")

    # Split of the machine's cores between the condition runs (multiples of the largest thread count).
    unit = max(v['threads'] for v in plan)
    work = {c: sum(e * t for (cc, _, _, _, _, _, _, e, t, _) in rows if cc == c) for c in conds}
    total_units = args.machine_cores // unit
    alloc = {c: 1 for c in conds}
    if total_units < len(conds):
        raise SystemExit('machine too small for one run per condition')
    for _ in range(total_units - len(conds)):
        alloc[max(conds, key=lambda c: work[c] / alloc[c])] += 1
    split = ' '.join(f'{c}:{alloc[c] * unit}' for c in conds)
    train_s = sum(r[7] for r in rows if r[5] == 'train')
    diag_s = sum(r[7] for r in rows if r[5] == 'diag')
    core_h = sum(r[7] * r[8] for r in rows) / 3600
    mach_h = core_h / args.machine_cores * args.overhead
    n_train = sum(1 for r in rows if r[5] == 'train')
    stage_info = {'stage': args.stage, 'choice': args.choice, 'conds': conds, 'split': split, 'train_steps': n_train,
                  'diag_steps': n_train, 'expected_train_s': train_s, 'expected_diag_s': diag_s,
                  'core_hours': core_h, 'machine_hours_rule': mach_h, 'uploaded_reference_stores': sum(1 for r in refs if r['source'] != 'MISSING'),
                  'missing_reference_stores': sum(1 for r in refs if r['source'] == 'MISSING'),
                  'launchable': args.stage != 'present-check' and not missing,
                  'by_cond_core_seconds': work, 'variants': [v['name'] for v in plan]}
    (outdir / 'stage.json').write_text(json.dumps(stage_info, indent=1) + '\n')
    (outdir / 'split.env').write_text(f'STAGE={name}\nCONDS="{" ".join(conds)}"\nSPLIT="{split}"\nLAUNCHABLE={int(stage_info["launchable"])}\n', encoding='utf-8',
                                        newline='\n')  # sourced by bash, here and on the instance: LF only

    # The table: candidate x line -> steps / expected seconds (train + diag).
    labels = []
    for v, _ in steps:
        if v['cand'] not in labels:
            labels.append(v['cand'])
    lid_order = [r['id'] for r in lines if any(r['id'] in v['lines'] for v in plan)]
    cell = {}
    for v, r in steps:
        s = cell.setdefault((v['cand'], r['id']), [0, 0.0])
        s[0] += 1
        s[1] += expected(r, v, dsec) + dsec
    out = [f'# {name}: candidate x line -> train steps / expected seconds (train + 40 s diagnosis each; 4-thread step seconds)\n']
    out.append('| candidate | ' + ' | '.join(i.replace('-', ' ') for i in lid_order) + ' | steps | seconds |')
    out.append('|---|' + '---:|' * (len(lid_order) + 2))
    for lab in labels:
        cs = [cell.get((lab, i)) for i in lid_order]
        out.append(f'| {lab} | ' + ' | '.join(f'{c[0]} / {c[1]:.0f}' if c else '.' for c in cs) +
                   f' | {sum(c[0] for c in cs if c)} | {sum(c[1] for c in cs if c):.0f} |')
    out.append('| total | ' + ' | '.join(f"{sum(cell.get((lab, i), [0, 0])[0] for lab in labels)} / {sum(cell.get((lab, i), [0, 0])[1] for lab in labels):.0f}" for i in lid_order) +
               f' | {n_train} | {train_s + diag_s:.0f} |')
    out.append('')
    for c in conds:
        cr = [r for r in rows if r[0] == c]
        out.append(f'- {c}: {sum(1 for r in cr if r[5] == "train")} train steps, {sum(r[7] for r in cr):.0f} s of 4-thread steps, split {alloc[c] * unit} cores')
    out.append(f'- reference stores uploaded: {stage_info["uploaded_reference_stores"]}; trained as references here (present S0 without a local store): '
               f'{sum(1 for v, r in steps if v["existing"])}')
    out.append(f'- core hours {core_h:.2f}; machine hours by the records\' rule (core hours / {args.machine_cores} x {args.overhead}) {mach_h:.2f}; '
               f'at {args.price} USD/h {mach_h * args.price:.2f} USD, plus setup and build (about 0.25 h) {0.25 * args.price:.2f} USD')
    out.append('- the expected seconds are the recorded cloud seconds of the PRESENT size for every candidate (time_factor 1.0): extrapolated')
    (outdir / 'table.md').write_text('\n'.join(out) + '\n', encoding='utf-8')
    print('\n'.join(out))

    # The pairs of command lines, composed by the real matrix_run code path (dry run).
    if args.no_pairs or args.stage in ('sa-trial', 'sa'):
        print(f'\nspecs written to {outdir}')
        return
    import matrix_dryrun
    pairs = []
    bad = []
    for lab in labels:
        cvars = [v for v in plan if v['cand'] == lab and v['kind'] == 'sbn']
        for sv in cvars:
            cl = [i for i in sv['lines']]
            rep = 'K1-L13' if 'K1-L13' in cl else cl[0]
            r = by_id[rep]
            ref = next(v for v in plan if v['name'] == sv['depends_on']) if sv['depends_on'] else None
            mini = {'lines': [r['key']], 'variants': []}
            for v in ([ref] if ref else []) + [sv]:
                e = {'name': v['name'], 'threads': v['threads'], 'train_flags': v['train_flags'], 'diag_flags': v['diag_flags']}
                if v['depends_on']:
                    e['depends_on'] = v['depends_on']
                mini['variants'].append(e)
            dry = args.out / '_dry' / name / sv['name']
            if dry.exists():
                shutil.rmtree(dry)
            dry.mkdir(parents=True)
            (dry / 'spec.json').write_text(json.dumps(mini))
            inp = args.inputs_root / f"p1-{r['cond']}" / 'input'
            calls, _ = matrix_dryrun.capture(dry / 'spec.json', inp, dry / 'results', 32)
            pick = {(c['variant'], c['kind']): c['cmd'] for c in calls}

            def short(cmd):
                s = ' '.join(cmd)
                for a, b in ((str(inp.resolve()), '$IN'), (str((dry / 'results').resolve()), '$OUT'), (str((dry / 'dry-tables').resolve()), '$TABLES'),
                             (str((dry / 'dry-trunk_solve').resolve()), 'trunk_solve'), (str((dry / 'dry-l1_leaf_diag').resolve()), 'l1_leaf_diag')):
                    s = s.replace(a, b).replace(a.replace('\\', '/'), b)
                return s.replace('\\', '/')

            def strip(cmd, kind):
                out_, i = [], 0
                while i < len(cmd):
                    t = cmd[i]
                    if t in ('--l1-relative-reach', '--l1-relative-reference', '--l1-relative-entry-profile') or \
                       (kind == 'train' and t in ('--output-postflop', '--output')) or (kind == 'diag' and t == '--postflop') or \
                       (sv['tier'] != 'd1' and t == '--l1-boards'):  # b2: the reference is the D1 store, boards differ by design
                        i += 2
                        continue
                    out_.append(t)
                    i += 1
                return out_
            refname = sv['depends_on'] or 's0'
            lines_out = [f"## {lab}  (line {rep}, {r['band']}:{r['index']})"]
            for kind in ('train', 'diag'):
                a = pick.get((refname, kind))
                b = pick.get((sv['name'], kind))
                if a is None or b is None:
                    continue
                lines_out.append(f"S0 {refname} {kind}:\n{short(a)}\nSB-n {sv['name']} {kind}:\n{short(b)}")
                sa_, sb_ = strip(a, kind), strip(b, kind)
                if sa_ == sb_:
                    lines_out.append(f'-> {kind}: identical apart from the reach mode, the reference and the entry profile (and output paths)')
                elif refname == 's0' and not any(v['name'] == 's0-' + lab for v in plan) and                         sorted(sb_) == sorted(sa_ + prior_args(cands[lab])):
                    lines_out.append(f'-> {kind}: prior-only candidate, same layout, the present S0 D1 store is the reference; '
                                     f'SB-n adds only {prior_args(cands[lab])} (the later prior overrides the earlier one)')
                else:
                    only_a = [t for t in sa_ if sa_.count(t) > sb_.count(t)]
                    only_b = [t for t in sb_ if sb_.count(t) > sa_.count(t)]
                    lines_out.append(f'-> {kind}: DIFFERENT. only in S0: {only_a}; only in SB-n: {only_b}')
                    if sv['depends_on'] != 's0' or any(v['name'] == 's0-' + lab for v in plan):
                        bad.append(f'{lab} {kind}')
            pairs.append('\n'.join(lines_out))
    (outdir / 'args-pairs.txt').write_text('\n\n'.join(pairs) + '\n', encoding='utf-8')
    print('\n' + '\n\n'.join(pairs))
    if bad:
        print('\nERROR: the S0 reference and SB-n differ in more than the reach mode for:', ', '.join(bad), file=sys.stderr)
        sys.exit(2)
    print(f'\nspecs written to {outdir}')


if __name__ == '__main__':
    main()
