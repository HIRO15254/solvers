"""Phase 5 evaluations of the local fixed-line matrices (runs/abs2/p5/local-queue.sh).

own K LINES...: the product solve's own ranges and tree. Fixed-line L1 at 2000 / 6000 / 24000 iterations and the
  product's own L1 (own-prod), against the own-range truths (1 size; multi-size for KPI where present). eval_p1
  uses base own-s0; per_line --m3 uses base own-s0-i6k, the fixed-line step closest to the product's second pass.
own50 K LINES...: the same own ranges with the 50% postflop tree, D1 only, against the 50% single-size truths
  (p1r) and the same multi-size truths, so its KPI compares with own's own-s0 at equal resources. No M3 table.
  own33 / own75 / ownr100 are the same with the b33 / b75 / r100 menus (runs/abs2/p5/own-menu.sh) and their
  menu-queue truths.
i8k K LINES...: the reference ranges and 50% tree. Iterations x4 (own-s0-i8k) and boards x4 (own-s0-b128)
  against the D1 base own-s0, all from the same binaries and machine where possible: K2-K5 take the local D1 base
  and C16's AWS b128 (its AWS D1 base is kept as own-s0aws); K6 takes D1 and b128 from the local b128 run.
menu K LINES...: the size gap (bench/eval_sizegap.py --menu-truth) of each single-size postflop menu on the product
  solve's own ranges: raise (50%, the p1r truths; the base), cond (the condition tree, the p1o truths) and b33 / b75 /
  r100 (runs/abs2/p5/menu-queue.sh), each scored as L1 against the same multi-size truths with the product's own L1
  reach mass, in one run so the menus get paired differences. Menus without a finished truth are left out. Its A
  column compares each menu with the 50% truth.
retrain K LINES...: the KPI of the D1 fixed-line L1 retrained with each postflop menu (own50 as m50, own's condition
  tree own-s0 as mcond, own33 as m33, own75 as m75, ownr100 as mr100; unfinished ones left out), paired against m50.
  They share the product's own ranges, so their diagnosis mass matches. A compares each with the 50% single-size truth.
LINES are band:i,j as in eval_p1.py. Results go to results/phase5/{own,own50,own33,own75,ownr100,i8k,menu}/ (retrain: menu/).

Usage (repo root): python experiments/p2-abstraction-2026-11/bench/eval_p5.py {own|own50|own33|own75|ownr100|i8k|menu|retrain} K LINES...
"""
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
BENCH = Path(__file__).resolve().parent
RUNS = Path('E:/solvers-runs/abs2')


def merge(merged, sources):
    shutil.rmtree(merged, ignore_errors=True)
    for root, name, target in sources:
        for band in root.iterdir():
            src = band / name
            if not src.is_dir():
                continue
            dst = merged / band.name / target
            dst.mkdir(parents=True, exist_ok=True)
            for diag in src.glob('diag*.txt'):
                shutil.copy2(diag, dst / diag.name)


def menu(k, lines):
    out = BENCH.parent / 'results/phase5/menu'
    out.mkdir(parents=True, exist_ok=True)
    inp = REPO / f'runs/abs2/p4/p1r-K{k}/input'
    tasks = (inp / 'tasks.tsv').read_text(encoding='utf-8').splitlines()[1:]
    flops = {band: len((inp / f'flops-{band}.txt').read_text(encoding='utf-8').splitlines()) for band in ('3bet', '4bet')}
    expected = sum(flops[task.split('\t')[3][len('flops-'):-len('.txt')]] for task in tasks)
    truths = {}
    for name in ('raise', 'cond', 'b33', 'b75', 'r100'):
        truth = RUNS / {'raise': f'p1r-K{k}/out', 'cond': f'p1o-K{k}/aws/results/out'}.get(name, f'menu-{name}-K{k}/out')
        if len(list(truth.glob('L*-raise/*.json'))) < expected:
            print(f'K{k} {name}: truth incomplete, left out')
            continue
        truths[f'm-{name}'] = truth
    if 'm-raise' not in truths or len(truths) < 2:
        sys.exit(f'K{k}: needs the 50% truth and at least one other menu')
    merged = RUNS / f'menu-K{k}-merged'
    merge(merged, [(RUNS / f'p4-K{k}/aws/results/K{k}/diag', 'own-prod', name) for name in truths])
    line_args = [a for spec in lines for a in ('--lines', spec)]
    subprocess.run([sys.executable, str(BENCH / 'eval_sizegap.py'), *truths, '--bands', str(inp / 'bands.txt'),
                    '--reach', str(inp / 'reach.json'), '--tree', str(inp / 'eval-tree.toml'), '--root', str(merged),
                    '--base', 'm-raise', '--p1', str(truths['m-raise']),
                    *[a for name, truth in truths.items() for a in ('--menu-truth', f'{name}={truth}')],
                    '--multi', str(RUNS / f'p1g-K{k}/aws/results/out'), *line_args,
                    '--json', str(out / f'K{k}-menus.json'), '--markdown', str(out / f'K{k}-menus.md')],
                   check=True, cwd=REPO)


def retrain(k, lines):
    """KPI of the fixed-line D1 L1 retrained per postflop menu, paired against the 50% menu (own50)."""
    out = BENCH.parent / 'results/phase5/menu'
    out.mkdir(parents=True, exist_ok=True)
    wanted = [(band, int(i)) for spec in lines for band, _, ids in [spec.partition(':')] for i in ids.split(',')]
    sources = []
    for name, run in (('m50', 'own50'), ('mcond', 'own'), ('m33', 'own33'), ('m75', 'own75'), ('mr100', 'ownr100')):
        root = RUNS / f'{run}-K{k}/out'
        if all((root / band / 'own-s0' / f'diag{i}.txt').is_file() for band, i in wanted):
            sources.append((root, 'own-s0', name))
        else:
            print(f'K{k} {name}: D1 diagnoses incomplete, left out')
    if not sources or sources[0][2] != 'm50' or len(sources) < 2:
        sys.exit(f'K{k}: needs own50 and at least one other menu')
    merged = RUNS / f'retrain-K{k}-merged'
    merge(merged, sources)
    inp = REPO / f'runs/abs2/p5/own50-K{k}/input'
    subprocess.run([sys.executable, str(BENCH / 'eval_p1.py'), '--bands', str(inp / 'bands.txt'),
                    '--reach', str(inp / 'reach.json'), '--tree', str(inp / 'eval-tree.toml'),
                    *[name for _, _, name in sources], '--root', str(merged), '--base', 'm50',
                    '--p1', str(RUNS / f'p1r-K{k}/out'), '--multi', str(RUNS / f'p1g-K{k}/aws/results/out'),
                    *[a for spec in lines for a in ('--lines', spec)],
                    '--json', str(out / f'K{k}-retrain.json'), '--markdown', str(out / f'K{k}-retrain.md')],
                   check=True, cwd=REPO)


def main():
    mode, k, lines = sys.argv[1], sys.argv[2], sys.argv[3:]
    if mode in ('menu', 'retrain'):
        (menu if mode == 'menu' else retrain)(k, lines)
        return
    if mode == 'own':
        inp = REPO / f'runs/abs2/p5/own-K{k}/input'
        local = RUNS / f'own-K{k}/out'
        sources = [(local, 'own-s0', 'own-s0'), (local, 'own-s0-i6k', 'own-s0-i6k'),
                   (local, 'own-s0-i24k', 'own-s0-i24k'), (RUNS / f'p4-K{k}/aws/results/K{k}/diag', 'own-prod', 'own-prod')]
        truths = ['--p1', str(RUNS / f'p1o-K{k}/aws/results/out'), '--multi', str(RUNS / f'p1g-K{k}/aws/results/out')]
        m3_base, m3_variants = 'own-s0-i6k', ['own-s0', 'own-s0-i6k', 'own-s0-i24k', 'own-prod']
    elif mode in ('own50', 'own33', 'own75', 'ownr100'):
        inp = REPO / f'runs/abs2/p5/{mode}-K{k}/input'
        sources = [(RUNS / f'{mode}-K{k}/out', 'own-s0', 'own-s0')]
        menu_name = {'own50': None, 'own33': 'b33', 'own75': 'b75', 'ownr100': 'r100'}[mode]
        single = RUNS / (f'p1r-K{k}/out' if menu_name is None else f'menu-{menu_name}-K{k}/out')
        truths = ['--p1', str(single), '--multi', str(RUNS / f'p1g-K{k}/aws/results/out')]
        m3_base, m3_variants = None, []
    elif mode == 'i8k':
        inp = REPO / f'runs/abs2/p1-K{k}/input'
        local = RUNS / f'i8k-K{k}/out'
        if k == '6':
            b128 = RUNS / 'p3-K6-b128/out'
            sources = [(b128, 'own-s0', 'own-s0'), (local, 'own-s0-i8k', 'own-s0-i8k'), (b128, 'own-s0-b128', 'own-s0-b128')]
        else:
            c16 = RUNS / f'c16-K{k}/aws/results/out'
            sources = [(local, 'own-s0', 'own-s0'), (local, 'own-s0-i8k', 'own-s0-i8k'),
                       (c16, 'own-s0-b128', 'own-s0-b128'), (c16, 'own-s0', 'own-s0aws')]
        p1 = sorted(p / 'results/out' for p in (REPO / f'runs/abs2/p1-K{k}').glob('aws*')
                    if not p.name.endswith('.failed') and (p / 'results/out').is_dir())
        truths = [*[a for path in p1 for a in ('--p1', str(path))], '--multi', 'none']
        m3_base, m3_variants = 'own-s0', ['own-s0', 'own-s0-i8k', 'own-s0-b128']
    else:
        sys.exit(f'unknown mode {mode!r}')
    out = BENCH.parent / 'results/phase5' / mode
    out.mkdir(parents=True, exist_ok=True)
    merged = RUNS / f'{mode}-K{k}/merged'
    merge(merged, sources)
    line_args = [a for spec in lines for a in ('--lines', spec)]
    variants = [target for _, _, target in sources]
    subprocess.run([sys.executable, str(BENCH / 'eval_p1.py'), '--bands', str(inp / 'bands.txt'),
                    '--reach', str(inp / 'reach.json'), '--tree', str(inp / 'eval-tree.toml'), *variants,
                    '--root', str(merged), *truths, '--base', 'own-s0', *line_args,
                    '--json', str(out / f'K{k}-eval.json'), '--markdown', str(out / f'K{k}-eval.md')],
                   check=True, cwd=REPO)
    if not m3_variants:
        return
    p1_only = [a for a in truths[:truths.index('--multi')]]
    subprocess.run([sys.executable, str(BENCH / 'per_line.py'), *m3_variants, '--input', str(inp),
                    '--root', str(merged), *p1_only, '--base', m3_base, *line_args, '--m3',
                    '--json', str(out / f'K{k}-m3.json'), '--markdown', str(out / f'K{k}-m3.md')],
                   check=True, cwd=REPO)


if __name__ == '__main__':
    main()
