#!/usr/bin/env python3
"""Run the real (patched) matrix_run code path with no solver: every command is recorded instead of started.

The patched matrix_run (matrix_keep.py) is loaded, its subprocess module is replaced by a recorder that creates
small dummy outputs, and run() is called on a real input folder and a matrix-variants.json. It validates the spec
exactly as the job would (variant names, dependencies, line lists), schedules the steps, and returns the command
lines the job would start. Nothing is solved, no network is used.

Usage: python matrix_dryrun.py --spec FILE --input DIR --results DIR [--refs refs.tsv --cond K1] [--cpus 32]
"""
import argparse
import json
import subprocess
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import matrix_keep  # noqa: E402


def capture(spec, inp, results, cpus=32, install=(), keep_dir=None, tables=None):
    """Return (calls, ns). calls: dicts with kind (train|diag), variant, band, index, cmd (list of str).
    install: (variant, band, index) of reference stores to place in the results folder before the run."""
    spec, inp, results = Path(spec), Path(inp), Path(results)
    results.mkdir(parents=True, exist_ok=True)
    fake_solver, fake_diag = results.parent / 'dry-trunk_solve', results.parent / 'dry-l1_leaf_diag'
    fake_solver.write_bytes(b'dry')
    fake_diag.write_bytes(b'dry')
    tables = Path(tables) if tables else results.parent / 'dry-tables'
    for variant, band, index in install:
        d = results / 'out' / band / f'own-{variant}' / f'train{index}'
        d.mkdir(parents=True, exist_ok=True)
        (d / 'postflop.bin').write_bytes(b'installed')
    ns = matrix_keep.load_namespace()
    calls, lock = [], threading.Lock()

    class Recorder:
        STDOUT = subprocess.STDOUT
        PIPE = subprocess.PIPE

        @staticmethod
        def run(cmd, **kwargs):
            cmd = [str(c) for c in cmd]
            exe = Path(cmd[0]).name
            kind = 'train' if exe.endswith('trunk_solve') else 'diag' if exe.endswith('l1_leaf_diag') else None
            if kind is None:
                raise RuntimeError(f'unexpected program {cmd[0]}')
            key = cmd[cmd.index('--output-postflop' if kind == 'train' else '--postflop') + 1]
            parts = Path(key).parts  # .../out/BAND/own-VARIANT/trainI/postflop.bin[.tmp]
            band, variant, train = parts[-4], parts[-3][len('own-'):], parts[-2]
            with lock:
                calls.append({'kind': kind, 'variant': variant, 'band': band, 'index': int(train[len('train'):]), 'cmd': cmd})
            if kind == 'train':
                Path(key).write_bytes(b'dry-store')
                Path(cmd[cmd.index('--output') + 1]).write_text('{}')
            else:
                out = kwargs.get('stdout')
                if out is not None:
                    out.write('dry diagnosis\n')
            return subprocess.CompletedProcess(cmd, 0)

    ns['subprocess'] = Recorder
    args = argparse.Namespace(input=inp, results=results, spec=spec, solver=fake_solver, diag=fake_diag,
                              tables=tables, cpus=cpus, time='none', diag_boards=2048, rivers=4,
                              flops_override=None, keep_dir=Path(keep_dir) if keep_dir else None)
    ns['run'](args)
    return calls, ns


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--spec', type=Path, required=True)
    p.add_argument('--input', type=Path, required=True)
    p.add_argument('--results', type=Path, required=True)
    p.add_argument('--refs', type=Path, help='refs.tsv of the stage (flat cond band index variant source)')
    p.add_argument('--cond')
    p.add_argument('--cpus', type=int, default=32)
    p.add_argument('--keep-dir', type=Path)
    p.add_argument('--show', action='store_true', help='print every command line')
    a = p.parse_args()
    install = []
    if a.refs:
        for row in a.refs.read_text(encoding='utf-8').splitlines()[1:]:
            f = row.split('\t')
            if f[1] == a.cond:
                install.append((f[4], f[2], int(f[3])))
    calls, _ = capture(a.spec, a.input, a.results, a.cpus, install, a.keep_dir)
    summary = {}
    for c in calls:
        summary.setdefault((c['variant'], c['kind']), []).append(f"{c['band']}:{c['index']}")
    for (variant, kind), rows in sorted(summary.items()):
        print(f'{variant:28s} {kind:5s} {len(rows):3d}  {" ".join(sorted(rows))}')
    print(f'total commands: {len(calls)}')
    if a.show:
        for c in calls:
            print(' '.join(c['cmd']))


if __name__ == '__main__':
    main()
