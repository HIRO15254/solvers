"""Compare two controlled sample allocations with 96 full three-player traversals."""
from argparse import ArgumentParser
import json
from pathlib import Path

import numpy as np

from screen import checksum


def summarize(name, records):
    if [r['sample'] for r in records] != list(range(95641, 95659)):
        raise ValueError('missing paired replication')
    for i, r in enumerate(records):
        if [a['mode'] for a in r['rows']] != [(i + j) % 3 for j in range(3)]:
            raise ValueError('unexpected trial order')
        if any(a['control'] != r['rows'][0]['control'] for a in r['rows']):
            raise ValueError('inconsistent downstream RNG or training')
    rows = [sorted(r['rows'], key=lambda x: x['mode']) for r in records]
    estimates = np.asarray([[a['means'] for a in r] for r in rows], dtype=float)
    seconds = np.asarray([[a['seconds'] for a in r] for r in rows], dtype=float)
    if (estimates.shape != (18, 3, 3, 169) or not np.isfinite(estimates).all()
            or not np.isfinite(seconds).all() or seconds.min() <= 0):
        raise ValueError('invalid samples')
    # The unit of replication is the full valuation, including both folds.
    var = estimates.var(axis=0, ddof=1).mean(axis=2)
    if var[0].min() <= 0:
        raise ValueError('no variation in the reference')
    sec = seconds.sum(axis=0)
    median = np.median(seconds, axis=0)
    report = []
    for m in range(3):
        delta = (estimates[:, m] - estimates[:, 0]).mean(axis=(1, 2))
        ratio = var[m].mean() / var[0].mean()
        elapsed = sec[m] / sec[0]
        report.append(dict(mode=m, seconds=sec[m], time_ratio=elapsed,
                           median_seconds=median[m], median_ratio=median[m]/median[0],
                           max_seconds=seconds[:, m].max(), faster=int((seconds[:, m] < seconds[:, 0]).sum()),
                           variance=var[m].tolist(), variance_ratio=ratio,
                           by_seat=(var[m] / var[0]).tolist(), cost_variance=ratio * elapsed,
                           mean_shift=delta.mean(), shift_se=delta.std(ddof=1) / np.sqrt(len(delta))))
    return dict(game=name, trials=report)


def main():
    p = ArgumentParser(description=__doc__)
    p.add_argument('log', type=Path)
    p.add_argument('output', type=Path)
    selection = p.add_mutually_exclusive_group()
    paired = p.add_mutually_exclusive_group()
    paired.add_argument('--triad', action='store_true', help='two groups of additional draws instead of three')
    paired.add_argument('--balanced', action='store_true', help='compare 64 plain and 64 balanced full draws')
    selection.add_argument('--joint', action='store_true', help='fit payoff and strength at 64 and 48 draws')
    selection.add_argument('--paths', type=Path, help='replay the joint variant on price_paths.py inputs')
    a = p.parse_args()
    if not a.paths and (a.triad or a.balanced):
        p.error('two additional groups require --paths')
    cases = {}
    balanced_log = False
    with a.log.open(encoding='utf8') as f:
        for line in f:
            if 'balanced_valuation' in line:
                balanced_log = True
            if 'MEANS ' in line:
                sample = json.loads(line.partition('MEANS ')[2])
                cases.setdefault(sample['case'], []).append(sample)
    if balanced_log != a.balanced:
        p.error('balanced_valuation logs require --balanced and vice versa')
    expected = ['open', 'thin', 'uneven', 'forced']
    source = {}
    if a.paths:
        selection = json.loads(a.paths.read_bytes())
        expected = ['depth1-1', 'depth1-2', 'depth2-1', 'depth3-1']
        if [r['name'] for r in selection['picks']] != expected:
            raise ValueError('unexpected action depths')
        source = dict(input_hash=checksum(a.paths), profile=selection['profile'], tables=selection['tables'])
    if list(cases) != expected:
        raise ValueError('incomplete results')
    out = [summarize(k, v) for k, v in cases.items()]
    for c in out:
        print(c['game'], [[round(float(r[k]), 5) for k in ('time_ratio', 'median_ratio', 'variance_ratio', 'cost_variance',
                                                          'mean_shift', 'shift_se')] for r in c['trials'][1:]])
    if a.balanced:
        counts, extra = [96, 64, 64], [0, 128, 128]
    elif a.triad:
        counts, extra = [96, 64, 56], [0, 128, 112]
    elif a.joint or a.paths:
        counts, extra = [96, 64, 48], [0, 192, 144]
    else:
        counts, extra = [96, 96, 64], [0, 288, 192]
    with a.output.open('x', encoding='utf8') as f:
        json.dump(dict(training=8754, valuation=[95641, 95658], samples=counts,
                       extra=extra, log=checksum(a.log), cases=out, **source),
                  f, indent=2, allow_nan=False)
        f.write('\n')


if __name__ == '__main__':
    main()
