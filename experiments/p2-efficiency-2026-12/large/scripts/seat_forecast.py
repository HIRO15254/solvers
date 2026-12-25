"""Test whether older opponents predict a PF change's sign against a held-out table."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import subprocess
import tempfile

import numpy as np

from screen import checksum


def values(report):
    checks = report['checks']
    seats = [c['name'] for c in checks]
    if (not seats or [c['seat'] for c in checks] != list(range(len(seats)))
            or any(c['absent'] or c['partial'] or not abs(c['stored'] - c['gain']) <= 1e-7 for c in checks)):
        raise ValueError('missing or misaligned action values')
    result = []
    for row in report['rows']:
        if (len(row['restricted']) != len(seats) or any(row['restricted'])
                or len(row['entries']) != len(seats) or len(row['total']) != len(seats)):
            raise ValueError('incomplete replay')
        entry = [x['direct'] + x['later'] for x in row['entries']]
        result.append([row['total'], entry])
    data = np.array(result, dtype=float)
    if not np.isfinite(data).all() or data[0].any():
        raise ValueError('nonfinite prices or missing self replay')
    return seats, data[1:]


def decision(changes):
    a, b = changes
    return {'first': a > 0, 'second': b > 0, 'pooled': a + b > 0,
            'unless_both_negative': (a >= 0) | (b >= 0), 'always': np.ones_like(a, dtype=bool)}


def assess(names, banks, pairs):
    """Rows are alternatives, columns are seats. Selection does not see bank 3."""
    if len(banks) != 3 or not pairs or len(set(names)) != len(names):
        raise ValueError('expected three tables, unique labels and nonempty pairs')
    rows = []
    for start, end in pairs:
        if start == end:
            raise ValueError('same alternative')
        i, j = names.index(start), names.index(end)
        rows.append([table[j] - table[i] for table in banks])
    delta = np.stack(rows, axis=1)
    result = {}
    for col, label in enumerate(('whole', 'entry')):
        past = delta[:2, :, col]
        predictions = decision(past)
        y = delta[2, :, col]
        agreed = (past[0] * past[1] > 0)
        stats = {}
        for method, take in predictions.items():
            gain = np.where(take, y, 0.)
            # Each comparison starts afresh. Do not chain these counterfactuals.
            loss = np.maximum(y, 0.) - gain
            stats[method] = dict(later=int(take.sum()), wrong=int((loss > 0).sum()),
                                 loss=loss.mean(), worst=loss.max(), gain=gain.mean(),
                                 by_step=loss.mean(axis=1).tolist(), by_seat=loss.mean(axis=0).tolist())
        result[label] = dict(count=y.size, agreement=int(agreed.sum()),
                             reversed=int((agreed & (past[0] * y < 0)).sum()), stats=stats,
                             changes=delta[:, :, col].tolist())
    return result


def run(args):
    tables = []
    alternatives = [p for _, p in args.strategy]
    labels = [n for n, _ in args.strategy]
    sources = []
    with tempfile.TemporaryDirectory() as folder:
        for i, (root, ref) in enumerate(args.bank):
            path = Path(folder)/f'replay-{i}.json'
            env = dict(os.environ, GAME_FILE=str(args.input), RUN_DIR=str(root), EQUITY_DIR=str(args.cache),
                       REFERENCE=str(ref), ALTERNATIVES=os.pathsep.join([str(ref), *alternatives]),
                       ENTRY_PLANS='1', REPORT=str(path))
            subprocess.run([args.binary, 'seat_replay', '--ignored'], env=env, check=True)
            current, matrix = values(json.loads(path.read_bytes()))
            if len(matrix) != len(labels) or (i and current != seats):
                raise ValueError('unmatched seats or strategies')
            seats = current
            tables.append(matrix)
            sources.append(dict(solution=checksum(root/'solution.mwsol'), reference=checksum(ref)))
    result = assess(labels, tables, args.pair)
    return dict(seats=seats, sources=sources, pairs=args.pair, input=checksum(args.input),
                strategies={n: checksum(Path(p)) for n, p in args.strategy}, **result)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('binary', type=Path)
    parser.add_argument('cache', type=Path)
    parser.add_argument('input', type=Path)
    parser.add_argument('--strategy', action='append', nargs=2, metavar=('LABEL', 'PROFILE'), required=True)
    parser.add_argument('--pair', action='append', nargs=2, metavar=('FROM', 'TO'), required=True)
    parser.add_argument('--bank', action='append', nargs=2, type=Path, metavar=('RUN', 'PROFILE'), required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    if len(args.bank) != 3:
        parser.error('provide two training banks, then the unseen bank')
    out = run(args)
    with args.out.open('x', encoding='utf8') as f:
        json.dump(out, f, indent=2, allow_nan=False)
        f.write('\n')
