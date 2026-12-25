"""Freeze a cash_envelope order before scoring that order against a different solve."""
from argparse import ArgumentParser
import json
from math import isclose, isfinite
from pathlib import Path
from statistics import mean

from screen import checksum


def sites(path):
    absolute, missing, relative = {}, set(), set()
    with path.open('rb') as stream:
        for record in map(json.loads, stream):
            node, table = record['node'], record['table']
            if node in absolute or node in missing or node in relative:
                raise ValueError('duplicate table')
            if table is None:
                missing.add(node)
            elif table.get('excess'):
                relative.add(node)
            else:
                if any(None in seat for seat in table['active']):
                    raise ValueError('partial absolute table')
                absolute[node] = table['infosets']
    return absolute, missing, relative


def select(prior, tables, limits):
    data = json.loads(prior.read_bytes())
    absolute, missing, relative = sites(tables)
    cut = len(missing)
    rows = data['rows']
    nodes = [row['node'] for row in rows]
    if (data['exact'] or data['count'] != len(nodes) + len(relative) or data['missing'] != cut
            or len(nodes) != len(set(nodes)) or set(nodes[:cut]) != missing
            or not absolute or set(nodes[cut:]) != absolute.keys()):
        raise ValueError('prior tables do not match the prior interval report')
    last = 0
    for row in rows:
        if not isfinite(row['bound']) or row['bound'] < last - 1e-10:
            raise ValueError('nonmonotone prior bounds')
        last = max(last, row['bound'])
    plan = []
    for limit in limits:
        if not isfinite(limit) or limit <= 0:
            raise ValueError('positive finite budget required')
        count = next((i for i, row in enumerate(rows) if row['bound'] > limit), len(rows))
        plan.append(dict(limit=limit, prefix=max(count-cut, 0)))
    return nodes[cut:], dict(report=checksum(prior), tables=checksum(tables), budgets=plan)


def replay(order, plan, tables, interval, exact):
    absolute, missing, relative = sites(tables)
    keys = set(order)
    band, actual = [json.loads(p.read_bytes()) for p in (interval, exact)]
    if (band['exact'] or not actual['exact'] or band['checks'] != actual['checks']
            or not keys or len(keys) != len(order) or not keys <= absolute.keys() | missing
            or any([r['node'] for r in doc['rows']] != order or doc['missing'] != len(keys & missing)
                   or doc['count'] != len(absolute)+len(missing)+len(relative) for doc in (band, actual))):
        raise ValueError('mismatched replay or sites')
    seats = len(actual['checks'])
    previous = [(0., 0.)]*seats
    worst_prefix = work = holes = 0
    curve = []
    for node, row, delta in zip(order, band['rows'], actual['rows'], strict=True):
        values, bounds = [], []
        for (lo, hi), (x, y), (a, b) in zip(row['changes'], delta['changes'], previous, strict=True):
            if not (lo <= a+1e-10 and hi >= b-1e-10 and lo-1e-10 <= x <= hi+1e-10 and x == y):
                raise ValueError('invalid seat envelope or replay')
            values.append(x)
            bounds.append(max(abs(lo), abs(hi)))
        previous = row['changes']
        if not isclose(mean(bounds), row['bound'], abs_tol=1e-12):
            raise ValueError('inconsistent mean bound')
        holes += node in missing
        work += absolute.get(node, 0)
        magnitude = mean(map(abs, values))
        worst_prefix = max(worst_prefix, magnitude)
        curve.append(dict(missing=holes, absolute_infosets=work, bound=mean(bounds), gain=mean(values),
                          absolute=magnitude, worst=max(map(abs, values)), maxPrefix=worst_prefix))
    return [dict(**entry, **curve[entry['prefix']-1],
                 safe=next((i for i, r in enumerate(curve) if r['bound'] > entry['limit']), len(curve)))
            for entry in plan['budgets'] if entry['prefix']]


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='mode', required=True)
    freeze = commands.add_parser('freeze')
    freeze.add_argument('prior', type=Path)
    freeze.add_argument('--limits', type=float, nargs='+', default=[1e-7, 1e-6, 1e-5, 1e-4, 1e-3, 1e-2])
    grade = commands.add_parser('grade')
    grade.add_argument('interval', type=Path)
    grade.add_argument('exact', type=Path)
    for sub in (freeze, grade):
        sub.add_argument('tables', type=Path)
        sub.add_argument('order', type=Path)
        sub.add_argument('manifest', type=Path)
    args = parser.parse_args()
    if args.mode == 'freeze':
        order, manifest = select(args.prior, args.tables, args.limits)
        with args.order.open('x', encoding='utf8') as out:
            json.dump(order, out, separators=(',', ':'))
        manifest['order'] = checksum(args.order)
        with args.manifest.open('x', encoding='utf8') as out:
            json.dump(manifest, out, allow_nan=False)
        print(checksum(args.manifest))
    else:
        manifest = json.loads(args.manifest.read_bytes())
        if checksum(args.order) != manifest['order']:
            raise ValueError('order changed')
        print(json.dumps(replay(json.loads(args.order.read_bytes()), manifest, args.tables,
                                args.interval, args.exact), allow_nan=False))
