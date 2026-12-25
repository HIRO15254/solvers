"""Update saved cash-game PF deviations after replacing only folds-to-SB play.

Requires the original evaluation deal schedule and unmodified outside branches.
Do not substitute held gains: the saved action values pool both board halves.
"""
import argparse
import json
from pathlib import Path

import numpy as np

from screen import checksum


def estimate(run, suffix, candidate, seed, boards):
    n = candidate['seats']
    by_seat = sorted(run['evaluation']['seats'], key=lambda r: r['seat'])
    current = candidate['scores'][0]
    pair = current['scores']
    if (run['utilityUnit'] != 'BB' or not 3 <= n <= 9 or boards < 8 or boards % 2 or
            (candidate['eval_seed'], candidate['boards']) != (seed, boards) or
            candidate['updates'] or candidate['iteration'] or current['fixed'] != 0 or
            [s['hero'] for s in pair] != [1, 2] or
            [s['seat'] for s in by_seat] != list(range(n)) or
            [s['position'] for s in by_seat[1:3]] != ['SB', 'BB']):
        raise ValueError('expected matching zero-update, own-mapping evaluation for cash blinds')
    old = np.array([s['gain'] for s in by_seat])
    gains = np.asarray(suffix['gains'])
    if (gains.shape != (n, n) or not np.isfinite(gains).all() or gains.min() < -1e-10 or
            sum(suffix['decisions']) + sum(map(sum, suffix['terminals'])) != candidate['nodes'] or
            sum(suffix['decisions'][-2:]) + sum(map(sum, suffix['terminals'][-2:])) != candidate['focus'] or
            any(gains[-2:, [0, *range(3, n)]].ravel())):
        raise ValueError('different scope or unexplained outside gain')
    checks = suffix['checks']
    if len(checks) != n or any(
        c['absent'] or c['partial'] or c['name'] != s['position'] or c['seat'] != s['seat']
        or abs(c['stored']-s['gain']) > 1e-14
        for c, s in zip(checks, by_seat, strict=True)
    ):
        raise ValueError('incomplete or inconsistent source values')
    residual = abs(old - gains.sum(axis=0))
    former = gains[-2:].sum(axis=0)
    new = np.zeros(n)
    new[1:3] = [s['gain'] for s in pair]
    updated = old - former + new
    if (not np.isfinite([old, new]).all() or residual.max() > 1e-6 or new.min() < -1e-10 or
            abs(old.sum() - run['evaluation']['nash_conv']) > 1e-10):
        raise ValueError('invalid native gain or saved reconstruction')
    return dict(seed=seed, boards=boards, seats=[s['position'] for s in by_seat],
                original=old.tolist(), removed=former.tolist(), added=new.tolist(),
                estimate=updated.tolist(), residual=residual.tolist(),
                mean=[old.mean(), updated.mean()], peak=[old.max(), updated.max()])


def verify(data, full):
    original, control, trial = full
    for k, native in [('original', original), ('original', control), ('estimate', trial)]:
        seats = sorted(native['seats'], key=lambda row: row['seat'])
        if [r['seat'] for r in seats] != list(range(len(data['seats']))):
            raise ValueError('different direct evaluation')
        truth = np.array([r['gain'] for r in seats])
        error = abs(truth-data[k])
        if not np.isfinite(error).all() or error.max() > (1e-6 if k == 'estimate' else 1e-10):
            raise ValueError(f'unmatched direct {k} evaluation: {error}')
    data.update(direct=truth.tolist(), error=error.tolist())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('run', 'suffix', 'candidate', 'out'):
        parser.add_argument(arg, type=Path)
    parser.add_argument('--verify', type=Path, help='three PANEL evaluations: original, control, joined')
    parser.add_argument('--seed', type=int, required=True, help='actual original evaluation seed, including research overrides')
    parser.add_argument('--boards', type=int, required=True)
    args = parser.parse_args()
    files = dict(run=args.run/'run.json', suffix=args.suffix, candidate=args.candidate/'result.json')
    result = estimate(*(json.loads(p.read_bytes()) for p in files.values()), args.seed, args.boards)
    if args.verify:
        verify(result, json.loads(args.verify.read_bytes()))
        files['direct'] = args.verify
    result['sources'] = {k: checksum(p) for k,p in files.items()}
    with args.out.open('x', encoding='utf8') as stream:
        json.dump(result, stream, allow_nan=False, indent=2)
        stream.write('\n')
    print('SPLICE_PF', result['mean'], result['peak'], result.get('error'))
