"""Allocate unilateral PF improvement among four sets of decisions, not seats."""
from argparse import ArgumentParser
import json
import math
from pathlib import Path

from screen import checksum
from stage_swaps import summarize


def summarize_responses(paired, report):
    checks = paired['checks']
    n = len(checks)
    seats = sorted(report['evaluation']['seats'], key=lambda r: r['seat'])
    if not 2 <= n <= 9 or len({r['name'] for r in checks}) != n or report['utilityUnit'] != 'BB':
        raise ValueError('need one row per cash seat')
    if len(paired['rows']) < 2:
        raise ValueError('provide both the base and a different policy')
    out = {}
    for s, (ref, old, values) in enumerate(zip(seats, checks, paired['responses'], strict=True)):
        if (ref['seat'] != s or old['seat'] != s or ref['position'] != old['name'] or
                old['absent'] or old['partial'] or abs(old['stored'] - ref['gain']) > 1e-12):
            raise ValueError('missing payoffs or mismatched solution')
        row = summarize(values)
        if (abs(values[15] - old['gain']) > 1e-9 or abs(values[15] - ref['gain']) >= 1e-5 or
                min(row['low']) < -1e-10):
            raise ValueError('inconsistent restricted response')
        for i, candidate in enumerate(paired['rows']):
            actual = candidate['subsets'][s]
            if (i == 0 and any(actual)) or any(not math.isfinite(x) or x > limit + 1e-9
                                               for x, limit in zip(actual, values, strict=True)):
                raise ValueError('feasible strategy beats the restricted maximum')
        out[old['name']] = row
    average = summarize([math.fsum(group) / n for group in zip(*paired['responses'], strict=True)])
    if abs(report['evaluation']['nash_conv'] / n - average['gains'][15]) >= 1e-5:
        raise ValueError('full response mismatch')
    return dict(seats=out, average=average)


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('run', type=Path)
    p.add_argument('paired', type=Path)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    record = json.loads(a.paired.read_bytes())
    result = summarize_responses(record, json.loads((a.run / 'run.json').read_bytes()))
    result.update(solution=checksum(a.run / 'solution.mwsol'), source=checksum(a.paired))
    with a.out.open('x', encoding='utf8') as f:
        json.dump(result, f, indent=2, allow_nan=False)
        f.write('\n')
