"""Matched-draw, range-weighted precision of three-seat class valuations. No equilibrium claim."""
import argparse
import json
from pathlib import Path

import numpy as np

from dual_budget import summarize
from screen import checksum


def compare(case, records, ref):
    if summarize(case['name'], records) != ref:
        raise ValueError('unmatched means or timing records')
    means = np.asarray([[r['means'] for r in sorted(row['rows'], key=lambda a: a['mode'])]
                        for row in records])
    row, col = np.divmod(np.arange(169), 13)
    copies = np.where(row == col, 6, np.where(row < col, 4, 12))
    pi = np.asarray(case['ranges'])
    if pi.shape != (3, 169) or not np.isfinite(pi).all() or pi.min() < 0 or pi.max() > 1:
        raise ValueError('invalid class weights')
    stats = {}
    for label, mass in [('class', np.ones_like(pi)), ('dealt', np.broadcast_to(copies, pi.shape)),
                        ('reach', copies * pi), ('mixed', copies * pi * (1 - pi))]:
        # Normalize each seat separately: one very wide range must not drown out another seat.
        total = mass.sum(axis=1, keepdims=True)
        if total.min() <= 0:
            raise ValueError('one or more seats have no support for this diagnostic')
        weights = mass / total
        variance = (means.var(axis=0, ddof=1) * weights).sum(axis=2)
        if variance[0].min() <= 0:
            raise ValueError('reference has zero variance')
        seat_ratio = variance[1:] / variance[0]
        ratio = variance[1:].mean(axis=1) / variance[0].mean()
        if label == 'class':
            np.testing.assert_allclose(ratio, [r['variance_ratio'] for r in ref['trials'][1:]], rtol=1e-12)
        # Leave the same valuation seed out of all three arms at once.
        centered = means - means.mean(axis=0)
        n = len(means)
        residual = (np.square(centered).sum(axis=0) - (n / (n - 1)) * np.square(centered))
        remaining = (residual * weights).sum(axis=(2, 3))
        if remaining[:, 0].min() <= 0:
            raise ValueError('no variation after deleting one replication')
        leave_one = remaining[:, 1:] / remaining[:, :1]
        shift = ((means[:, 1:] - means[:, :1]) * weights).sum(axis=3).mean(axis=2)
        stats[label] = dict(variance_ratio=ratio.tolist(), by_seat=seat_ratio.tolist(),
                            effective_classes=(1 / np.square(weights).sum(axis=1)).tolist(),
                            leave_one_min=leave_one.min(axis=0).tolist(), leave_one_max=leave_one.max(axis=0).tolist(),
                            shift=shift.mean(axis=0).tolist(), shift_se=(shift.std(axis=0, ddof=1)/np.sqrt(n)).tolist())
    return dict(game=case['name'], weights=stats)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('input', type=Path)
    p.add_argument('log', type=Path)
    p.add_argument('summary', type=Path)
    p.add_argument('output', type=Path)
    a = p.parse_args()
    doc = json.loads(a.input.read_bytes())
    ref = json.loads(a.summary.read_bytes())
    if (ref['log'] != checksum(a.log) or ref['input_hash'] != checksum(a.input)
            or (ref['samples'], ref['extra']) not in (([96, 64, 48], [0, 192, 144]), ([96, 64, 56], [0, 128, 112]),
                                                      ([96, 64, 64], [0, 128, 128]))):
        raise ValueError('incorrect draw study')
    raw = {}
    with a.log.open(encoding='utf8') as f:
        for line in f:
            if 'MEANS ' in line:
                o = json.loads(line.partition('MEANS ')[2])
                raw.setdefault(o['case'], []).append(o)
    result = []
    for case, expected in zip(doc['picks'], ref['cases'], strict=True):
        name = case['name']
        r = compare(case, raw[name], expected)
        result.append(r)
        for label, data in r['weights'].items():
            print(name, label, *[np.round(data[k], 3) for k in ('variance_ratio', 'leave_one_max', 'effective_classes')])
    with a.output.open('x', encoding='utf8') as f:
        json.dump(dict(reference=checksum(a.summary), cases=result), f, indent=2, allow_nan=False)
        f.write('\n')


if __name__ == '__main__':
    main()
