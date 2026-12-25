"""Cross-fit checkdown controls with additional draws and no assumed checkdown EV."""
from argparse import ArgumentParser
import json
from pathlib import Path

import numpy as np

from screen import checksum


def compare(row):
    x = np.asarray(row['means'], dtype=float).reshape(3, 169, 24, 4)
    times = np.asarray(row['seconds'], dtype=float)
    if (row['rounds'] != 24 or row['draws'] != 32 or times.shape != (24, 3)
            or not np.isfinite(x).all() or not np.isfinite(times).all() or times.min() <= 0):
        raise ValueError('unexpected replications')
    # Pilot half and validation half are disjoint. Center each class before
    # pooling within each seat, so between-hand strength is not a predictor.
    halves = []
    for pilot, valid in ((x[:, :, :12], x[:, :, 12:]), (x[:, :, 12:], x[:, :, :12])):
        u, check = (v - v.mean(axis=2, keepdims=True) for v in np.moveaxis(pilot[..., :2], -1, 0))
        denom = (check * check).sum(axis=(1, 2), keepdims=True)
        if denom.min() <= 0:
            raise ValueError('uninformative pilot')
        slope = (u * check).sum(axis=(1, 2), keepdims=True) / denom
        base, paired, extra, more = np.moveaxis(valid, -1, 0)
        var = base.var(axis=2, ddof=1)
        if var.mean() <= 0:
            raise ValueError('constant utility')
        estimates = []
        for multiplier, independent in ((2, extra), (4, (extra + 2 * more) / 3)):
            # E[paired-independent] = 0. For k total groups, the variance
            # of that difference is k/(k-1) times the paired variance.
            gain = slope * ((multiplier - 1) / multiplier)
            mean = base - gain * (paired - independent)
            ratio = mean.var(axis=2, ddof=1).mean() / var.mean()
            cost = times[:, :2 if multiplier == 2 else 3].sum() / times[:, 0].sum()
            estimates.append(dict(multiplier=multiplier, variance_ratio=ratio, time_ratio=cost,
                                  cost_variance=ratio * cost, mean_shift=(mean - base).mean()))
        halves.append(dict(slope=slope.ravel().tolist(), reference=var.mean(), measures=estimates))
    return dict(case=row['case'], players=row['players'], training_seed=row['seed'],
                draws=row['draws'], rounds=row['rounds'], seconds=times.sum(axis=0).tolist(), halves=halves)


def main():
    p = ArgumentParser(description=__doc__)
    p.add_argument('log', type=Path)
    p.add_argument('output', type=Path)
    a = p.parse_args()
    cases = [compare(json.loads(line.partition('DUAL ')[2]))
             for line in a.log.read_text().splitlines() if 'DUAL ' in line]
    if [r['case'] for r in cases] != ['broad', 'narrow', 'tight']:
        raise ValueError('incomplete set of experiments')
    for r in cases:
        print(r['case'], [[round(m['cost_variance'], 4) for m in h['measures']] for h in r['halves']])
    with a.output.open('x', encoding='utf8') as f:
        json.dump(dict(log=checksum(a.log), cases=cases), f, indent=2, allow_nan=False)
        f.write('\n')


if __name__ == '__main__':
    main()
