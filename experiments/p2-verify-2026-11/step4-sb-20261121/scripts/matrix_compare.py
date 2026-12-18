#!/usr/bin/env python3
"""Compare the command lines the (patched) matrix_run composes with a recorded GNU time file, argument by argument.

The spec is run through matrix_dryrun.capture (no solver). The recorded line is line 1 of a train.time or diag.time
('Command being timed: "..."'). The folders of the two runs differ, so paths are reduced: the input folder, the
results folder, the tables folder and the program path are replaced by fixed names on both sides.

Usage: python matrix_compare.py --spec FILE --input DIR --results DIR --band 3bet --index 8 --variant s0 --kind train
         --recorded .../train.time [--recorded-home /home/ubuntu] [--recorded-results /home/ubuntu/results]
"""
import argparse
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import matrix_dryrun  # noqa: E402


def norm(tokens, replace):
    out = []
    for t in tokens:
        t = t.replace('\\', '/')
        for a, b in replace:
            t = t.replace(a, b)
        out.append(t)
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--spec', type=Path, required=True)
    p.add_argument('--input', type=Path, required=True)
    p.add_argument('--results', type=Path, required=True)
    p.add_argument('--band', required=True)
    p.add_argument('--index', type=int, required=True)
    p.add_argument('--variant', required=True, help='variant name in the generated spec')
    p.add_argument('--recorded-variant', help='variant name in the recorded path (default: the same)')
    p.add_argument('--kind', choices=['train', 'diag'], required=True)
    p.add_argument('--recorded', type=Path, required=True)
    p.add_argument('--recorded-home', default='/home/ubuntu')
    p.add_argument('--recorded-results', default='/home/ubuntu/results')
    a = p.parse_args()
    calls, _ = matrix_dryrun.capture(a.spec, a.input, a.results)
    mine = [c for c in calls if (c['variant'], c['kind'], c['band'], c['index']) == (a.variant, a.kind, a.band, a.index)]
    if len(mine) != 1:
        sys.exit(f'generated commands for that step: {len(mine)}')
    first = a.recorded.read_text(encoding='utf-8').splitlines()[0]
    prefix = 'Command being timed: "'
    first = first.strip()
    if not first.startswith(prefix) or not first.endswith('"'):
        sys.exit('line 1 of the recorded file is not a "Command being timed" line')
    rec = shlex.split(first[len(prefix):-1])
    inp = str(a.input.resolve()).replace('\\', '/')
    res = str(a.results.resolve()).replace('\\', '/')
    tables = str((a.results.parent / 'dry-tables').resolve()).replace('\\', '/')
    prog = str(a.results.parent.resolve()).replace('\\', '/')
    mine_n = norm(mine[0]['cmd'], [(res, '$RESULTS'), (tables, '$TABLES'), (inp, '$IN'), (prog + '/dry-trunk_solve', 'PROGRAM'),
                                   (prog + '/dry-l1_leaf_diag', 'PROGRAM')])
    rv = a.recorded_variant or a.variant
    rec_n = norm(rec, [(a.recorded_results, '$RESULTS'), (a.recorded_home + '/tables', '$TABLES'), (a.recorded_home + '/src/target/release/examples/trunk_solve', 'PROGRAM'),
                       (a.recorded_home + '/src/target/release/examples/l1_leaf_diag', 'PROGRAM'), (a.recorded_home, '$IN')])
    if rv != a.variant:
        mine_n = [t.replace(f'own-{a.variant}/', f'own-{rv}/') for t in mine_n]
    ok = mine_n == rec_n
    print(f'{a.kind} {a.variant} {a.band}:{a.index}: {len(mine_n)} generated tokens, {len(rec_n)} recorded tokens -> {"IDENTICAL" if ok else "DIFFERENT"}')
    if not ok:
        for i, (x, y) in enumerate(zip(mine_n, rec_n)):
            if x != y:
                print(f'  token {i}: generated {x!r} recorded {y!r}')
                break
        print('  generated:', ' '.join(mine_n))
        print('  recorded: ', ' '.join(rec_n))
        sys.exit(1)
    print('  ' + ' '.join(mine_n))


if __name__ == '__main__':
    main()
