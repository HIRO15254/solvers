"""Price one PF deviation against two fixed tables, with a numerical bracket."""
from argparse import ArgumentParser
import json
from math import isfinite
from pathlib import Path


def bounds(curve, first, second):
    """Input: frontier rows [weight, loss A, loss B], candidate losses in bb."""
    if (not curve or curve[0][0] != 0 or curve[-1][0] != 1
            or not all(isfinite(x) for x in (first, second))):
        raise ValueError('incomplete frontier or invalid candidate')
    lower, upper = 0., min(first, second)
    prev = None
    for w, a, b in curve:
        if not all(isfinite(v) for v in (w, a, b)) or (prev and w <= prev[0]):
            raise ValueError('frontier must be finite and strictly ordered')
        x, y = first - a, second - b
        # Any mixed-opponent optimum upper bounds the common improvement.
        upper = min(upper, w*x + (1-w)*y)
        lower = max(lower, min(x, y))
        if prev:
            _, u, v = prev
            if u-v > x-y+1e-9:
                raise ValueError('nonmonotone supporting policies')
            if u < v and x > y:
                # Mix whole PF policies before receiving a hand. Do not mix
                # actions independently at each of the hero's later nodes.
                p = (v-u) / ((x-y)+(v-u))
                lower = max(lower, min(u+p*(x-u), v+p*(y-v)))
        prev = w, x, y
    if not -1e-9 <= upper-lower <= 5e-6+1e-9:
        raise ValueError('inconsistent or insufficiently resolved frontier')
    return lower, max(lower, upper)


def evaluate(report, first=None, second=None):
    checks = report['first'], report['second']
    if (first is None) != (second is None):
        raise ValueError('both replay reports are required')
    if first is None:
        zero = [0.] * len(checks[0])
        gains = [(zero, report['to_first']['total']), (report['to_second']['total'], zero)]
    else:
        if (first['checks'], second['checks']) != checks:
            raise ValueError('different opponent evaluations')
        gains = [(a['total'], b['total']) for a, b in zip(first['rows'], second['rows'], strict=True)]
    rows = []
    for a, b in gains:
        prices = []
        for x, y, s, t, f in zip(a, b, *checks, report['floors'], strict=True):
            if s['name'] != t['name'] or any(r['absent'] or r['partial'] for r in (s, t)):
                raise ValueError('incompatible seats or missing action EVs')
            prices.append(bounds(f['frontier'], s['gain']-x, t['gain']-y))
        rows.append(prices)
    return rows


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('report', type=Path)
    p.add_argument('--replays', type=Path, nargs=2, metavar=('FIRST', 'SECOND'), default=[])
    a = p.parse_args()
    print(json.dumps(evaluate(json.loads(a.report.read_bytes()),
                              *(json.loads(file.read_bytes()) for file in a.replays)), allow_nan=False))
