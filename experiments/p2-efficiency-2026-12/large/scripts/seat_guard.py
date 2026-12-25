"""Two saved tables select earlier seats. Other continuation banks grade the joint PF."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from extend_pair import WARM, measure
from panel import gap, grade
from screen import checksum
from time_panel import matched_short


def load(path):
    return json.loads(path.read_bytes())


def hybrid(old, new, seats, path):
    if not seats:
        return new
    if set(seats) == {0, 1, 2}:
        return old
    before, after = load(old), load(new)
    actors = set()
    for i, (x, y) in enumerate(zip(before['nodes'], after['nodes'], strict=True)):
        if any(x[k] != y[k] for k in ('actor', 'actions', 'path')):
            raise ValueError('different PF trees')
        actors.add(x['actor'])
        if x['actor'] in seats:
            after['nodes'][i] = x
    if actors != {0, 1, 2} or not actors.issuperset(seats):
        raise ValueError('expected three seats')
    path.write_text(json.dumps(after, separators=(',', ':'), allow_nan=False), encoding='utf8')
    return path


def prepare(args, work, origin, cross):
    base, later = load(origin/'result.json'), load(cross/'result.json')
    if later['source'] != checksum(origin/'result.json'):
        raise ValueError('changed source study')
    cases, paths, refs = [], [], []
    for label, arm in [('base', 'base'), ('warm', WARM)]:
        row, = [r for r in base['cases'] if r['arm'] == arm]
        run, = [r for r in later['cases'] if r['origin'] == r['donor'] == label]
        folder, cont = origin/arm, cross/(label+'-'+label)
        if (any(row[k] != run[k] for k in ('prefix', 'seed', 'eval_seed', 'config'))
                or run['config'] != checksum(folder/'input.toml') or run['original'] != run['table']
                or run['initial'] != row['points'][-1]['profile']
                or not matched_short(folder/'input.toml', args.first/'input.toml')):
            raise ValueError('not an unmodified continuation')
        refs.append((folder, len(paths)))
        for point in (row['points'][-1], *run['points']):
            t = point['t']
            path = (folder if t == 512 else cont)/f'{t}.json'
            if checksum(path) != point['profile']:
                raise ValueError('changed snapshot')
            if t != 512:
                cases.append((row['seed'], label, t, len(paths)))
            paths.append(path)
    if [t for _, _, t, _ in cases] != [640, 768, 896, 1024]*2:
        raise ValueError('incomplete trajectory')
    started = time.perf_counter()
    fixed, sources = [], []
    for folder, i in refs:
        file = work/f'prices-{i}.json'
        env = dict(os.environ, GAME_FILE=str(folder/'input.toml'), EQUITY_DIR=str(args.cache),
                   REFERENCE=str(paths[i]), RUN_DIR=str(folder/'run'), REPORT=str(file),
                   ALTERNATIVES=os.pathsep.join(map(str, paths)))
        subprocess.run([args.price, 'seat_replay', '--ignored'], check=True, env=env)
        report = load(file)
        if (len(report['checks']) != 3 or len(report['rows']) != len(paths)
                or any(c['absent'] or c['partial'] or abs(c['gain']-c['stored']) > 1e-7 for c in report['checks'])
                or any(any(r['restricted']) for r in report['rows']) or any(report['rows'][i]['total'])):
            raise ValueError('incomplete prices')
        sources.append(dict(solution=checksum(folder/'run/solution.mwsol'), profile=checksum(paths[i])))
        fixed.append([r['total'] for r in report['rows']])
    rows, selected = [], []
    for seed, label, t, i in cases:
        delta = [[v[i-1][s]-v[i][s] for s in range(3)] for v in fixed]
        seats = [s for s in range(3) if min(d[s] for d in delta) > 0]
        new = hybrid(paths[i-1], paths[i], seats, work/f'guard-{i}.json')
        rows.append(dict(seed=seed, arm=label, t=t, seats=seats, delta=delta,
                         previous=checksum(paths[i-1]), current=checksum(paths[i]), pick=checksum(new)))
        selected.append((paths[i], new))
    seconds = time.perf_counter()-started
    print('GUARD_PICKS', seed, [x['seats'] for x in rows], round(seconds, 3), flush=True)
    return dict(sources=sources, selection_seconds=seconds, rows=rows), selected


def main(args):
    os.environ['PANEL_VERIFY_FIRST'] = '1'
    proof = load(args.first/'scores.json')
    second = load(args.second/'second.json')
    if proof['checkpoint'] != second['original'] or second['reference'] == proof['rows'][0]['profile']:
        raise ValueError('need distinct matched banks')
    report = dict(price=checksum(args.price), binary=checksum(args.binary), studies=[], grades=[])
    with tempfile.TemporaryDirectory(dir=args.out.parent) as tmp:
        pairs = []
        for i, (root, cross) in enumerate([(args.origin1, args.cross1), (args.origin2, args.cross2)]):
            folder = Path(tmp)/str(i)
            folder.mkdir()
            session, selected = prepare(args, folder, root, cross)
            report['studies'].append(session)
            pairs.extend(selected)
        if {r['seed'] for q in report['studies'] for r in q['rows']} != {140, 141}:
            raise ValueError('expected both independent runs')
        unique = list(dict.fromkeys(path for pair in pairs for path in pair))
        for seed, folder, manifest, digest in [(12627, args.first, proof, proof['rows'][0]['profile']),
                                               (12628, args.second, second, second['reference'])]:
            cp, ref = folder/'run/checkpoint.mwckpt', folder/'2-512.json'
            if (checksum(cp) != manifest['checkpoint'] or checksum(ref) != digest
                    or checksum(folder/'input.toml') != manifest['input']):
                raise ValueError('changed independent bank')
            results = grade(args.binary, cp, [ref, *unique], ['--seed', str(seed), '--eval-boards', '32'])
            if gap(*results[:2]) != 0:
                raise ValueError('replay mismatch')
            data = dict(zip(unique, map(measure, results[2:]), strict=True))
            records = [dict(current=data[x], pick=data[y]) for x, y in pairs]
            report['grades'].append(dict(seed=seed, boards=32, checkpoint=manifest['checkpoint'], rows=records))
            print('GUARD_SCORE', seed, [round(r['pick']['conv']/r['current']['conv'], 4) for r in records], flush=True)
    with args.out.open('x', encoding='utf8') as f:
        json.dump(report, f, indent=2, allow_nan=False)
        f.write('\n')


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    for name in ('price', 'cache', 'binary', 'first', 'second', 'origin1', 'cross1', 'origin2', 'cross2'):
        p.add_argument(name, type=Path)
    p.add_argument('--out', required=True, type=Path)
    main(p.parse_args())
