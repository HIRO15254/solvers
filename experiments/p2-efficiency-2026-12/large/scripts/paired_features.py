"""Test additional three-way controls on existing draws, without refitting on the test half."""
from argparse import ArgumentParser
import json
from pathlib import Path

import numpy as np

from screen import checksum


COLUMNS = {
    'showdown': [0],
    'river': [0, 3, 6],
    'streets': list(range(7)),
    'interaction': list(range(13)),
}


def summarize(r, ref):
    if not all(r[k] == ref[k] for k in ('case', 'means', 'seed', 'players', 'draws', 'rounds')):
        raise ValueError('unmatched policy valuation or payoff sample')
    m = np.asarray(r['means']).reshape(3, 169, 24, 4)
    b = np.asarray(r['features']).reshape(3, 169, 24, 3, 12)
    if not np.isfinite(b).all() or not np.isfinite(m).all():
        raise ValueError('invalid samples')
    y = m[..., 0]
    features = np.concatenate([m[..., 1:, None], b], axis=-1)
    paired = features[..., 0, :]
    delta = paired - (features[..., 1, :] + 2.0 * features[..., 2, :]) / 3.0
    halves = []
    for train, test in ((slice(0, 12), slice(12, 24)), (slice(12, 24), slice(0, 12))):
        def centered(values):
            sample = values[:, :, train]
            return sample - sample.mean(axis=2, keepdims=True)
        train_x = centered(paired).reshape(3, -1, 13)
        train_y = centered(y).reshape(3, -1)
        raw = y[:, :, test]
        base = raw.var(axis=2, ddof=1).mean(axis=1)
        if base.min() <= 0:
            raise ValueError('no variation in the reference')
        models = {}
        for label, columns in COLUMNS.items():
            beta = np.stack([np.linalg.lstsq(x[:, columns], z, rcond=1e-10)[0]
                             for x, z in zip(train_x, train_y, strict=True)])
            adjusted = raw - .75 * np.einsum('shri,si->shr', delta[:, :, test, :][..., columns], beta)
            variance = adjusted.var(axis=2, ddof=1).mean(axis=1)
            models[label] = dict(ratio=variance.mean() / base.mean(), by_seat=(variance / base).tolist(),
                                 shift=(adjusted - raw).mean(), coefficients=beta.tolist())
        halves.append(models)
    return dict(game=r['case'], halves=halves, seconds=np.sum(r['seconds'], axis=0).tolist())


def rows(path):
    with path.open(encoding='utf8') as f:
        for line in f:
            if 'DUAL ' in line:
                yield json.loads(line.partition('DUAL ')[2])


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('original', type=Path)
    parser.add_argument('features', type=Path)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    baseline = json.loads(args.baseline.read_bytes())
    if baseline['log'] != checksum(args.original):
        raise ValueError('incorrect scalar control reference')
    cases = []
    for x, y, z in zip(rows(args.features), rows(args.original), baseline['cases'], strict=True):
        case = summarize(x, y)
        if case['game'] != z['case']:
            raise ValueError('case order')
        for test, ref in zip(case['halves'], z['halves'], strict=True):
            scalar = ref['measures'][1]
            if scalar['multiplier'] != 4 or abs(scalar['variance_ratio'] - test['showdown']['ratio']) > 1e-10:
                raise ValueError('scalar control disagreement')
            print(case['game'], {k: round(float(v['ratio']), 5) for k, v in test.items()})
        cases.append(case)
    if len(cases) != 3:
        raise ValueError('incomplete games')
    with args.output.open('x', encoding='utf8') as f:
        json.dump(dict(reference=baseline['log'], log=checksum(args.features), cases=cases), f,
                  indent=2, allow_nan=False)
        f.write('\n')


if __name__ == '__main__':
    main()
