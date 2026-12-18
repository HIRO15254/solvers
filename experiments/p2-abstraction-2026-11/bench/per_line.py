"""Per-line A and paired differences for one condition, with each line's flop SPR.

Runs eval_p1.py once per selected line (`--lines BAND:I`), in parallel, and collects
the A of every variant and its paired difference from the base on that line.
`--m3` marks a worsening larger than max(2 SE, 0.1) (the M3 rule, for resource steps
of one family against their base step).

Usage (repo root):
  python per_line.py VARIANT... --input RUN/input --root DIAGS --p1 P1_OUT --base VARIANT \
    [--lines srp:1,4 --lines 4bet:6] [--m3] --json OUT.json --markdown OUT.md
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from eval_p1 import leaf_state  # noqa: E402


def selected_lines(inp, specs):
    """[(band, i, line)] in bands.txt order, restricted to BAND:I[,I...] specs when given."""
    keep = {}
    for spec in specs or []:
        band, _, diags = spec.partition(':')
        keep.setdefault(band, set()).update(int(d) for d in diags.split(','))
    out = []
    for row in (inp / 'bands.txt').read_text(encoding='utf-8').splitlines():
        if not row.strip():
            continue
        band, linefile, _ = row.split()
        lines = (inp / linefile).read_text(encoding='utf-8').strip().split(';')
        for i, line in enumerate(lines, 1):
            if not keep or i in keep.get(band, ()):
                out.append((band, i, line))
    return out


def evaluate(args, band, i, tmp):
    stem = Path(tmp) / f'{band}-{i}'
    cmd = [sys.executable, str(HERE / 'eval_p1.py'), '--bands', str(args.input / 'bands.txt'),
           '--reach', str(args.input / 'reach.json'), '--tree', str(args.input / 'eval-tree.toml'),
           *args.variants, '--root', str(args.root), '--multi', 'none', '--base', args.base,
           '--lines', f'{band}:{i}', '--json', f'{stem}.json', '--markdown', f'{stem}.md']
    for p1 in args.p1:
        cmd += ['--p1', str(p1)]
    subprocess.run(cmd, check=True, capture_output=True)
    return json.loads(Path(f'{stem}.json').read_text(encoding='utf-8'))['bands'].get(band, {})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('variants', nargs='+')
    ap.add_argument('--input', type=Path, required=True, help='bands.txt, lines files, reach.json, eval-tree.toml')
    ap.add_argument('--root', type=Path, required=True)
    ap.add_argument('--p1', type=Path, action='append', required=True)
    ap.add_argument('--base', required=True)
    ap.add_argument('--lines', action='append')
    ap.add_argument('--m3', action='store_true')
    ap.add_argument('--jobs', type=int, default=8)
    ap.add_argument('--json', type=Path, required=True)
    ap.add_argument('--markdown', type=Path, required=True)
    args = ap.parse_args()
    variants = [args.base] + [v for v in args.variants if v != args.base]
    tree = tomllib.loads((args.input / 'eval-tree.toml').read_text(encoding='utf-8'))
    leaves = {leaf['line']: leaf for leaf in
              json.loads((args.input / 'reach.json').read_text(encoding='utf-8'))['leaves']}
    lines = selected_lines(args.input, args.lines)
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(args.jobs) as pool:
        results = list(pool.map(lambda x: evaluate(args, x[0], x[1], tmp), lines))
    rows = []
    for (band, i, line), result in zip(lines, results):
        leaf = leaves[line]
        _, remaining, active, _ = leaf_state(tree, leaf)
        spr = min(remaining[s] for s in active) / leaf['pot']
        cells = {}
        for name in variants:
            x = result.get(name)
            if x is not None:
                cells[name] = {k: x[k] for k in ('A', 'd', 'd_se') if k in x}
        rows.append(dict(band=band, diag=i, leaf=leaf['leaf'], line=line, pot=leaf['pot'], spr=spr, variants=cells))
    args.json.write_text(json.dumps(dict(base=args.base, rows=rows), indent=1) + '\n', encoding='utf-8', newline='\n')
    head = ['帯', 'line', 'leaf', 'SPR', 'pot', f'{args.base} A'] + [f'{v} − {args.base}' for v in variants[1:]]
    text = ['|' + '|'.join(head) + '|', '|---|---:|---|---:|---:|' + '---:|' * len(variants)]
    for row in sorted(rows, key=lambda r: (r['band'], r['spr'])):
        base = row['variants'].get(args.base)
        cells = [row['band'], str(row['diag']), str(row['leaf']), f"{row['spr']:.2f}", f"{row['pot']:.2f}",
                 f"{base['A']:.2f}" if base else '—']
        for name in variants[1:]:
            x = row['variants'].get(name)
            if x is None or 'd' not in x:
                cells.append('—')
                continue
            bad = args.m3 and x['d'] > max(2 * x['d_se'], 0.1)
            cells.append(f"{x['d']:+.2f} ± {x['d_se']:.2f}{' ✗' if bad else ''}")
        text.append('|' + '|'.join(cells) + '|')
    args.markdown.write_text('\n'.join(text) + '\n', encoding='utf-8', newline='\n')
    print('\n'.join(text))


if __name__ == '__main__':
    main()
