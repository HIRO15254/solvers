"""Validate the 16 PF stage subsets against explicit small-tree hybrid profiles."""
from argparse import ArgumentParser
from itertools import permutations
import json
import math
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from screen import checksum


def summarize(gains):
    if len(gains) != 16 or gains[0] != 0 or not all(map(math.isfinite, gains)):
        raise ValueError('missing or invalid stage subset')
    by_order = [[] for _ in range(4)]
    for order in permutations(range(4)):
        mask = 0
        for stage in order:
            nxt = mask | (1 << stage)
            by_order[stage].append(gains[nxt] - gains[mask])
            mask = nxt
    means = [math.fsum(v) / 24 for v in by_order]
    if abs(sum(means) - gains[15]) > 1e-10:
        raise ValueError('stage allocation does not telescope')
    return dict(gains=gains, marginal=means, low=list(map(min, by_order)), high=list(map(max, by_order)))


def masks(a, work):
    base = json.loads(a.reference.read_bytes())
    other = json.loads(a.candidate.read_bytes())
    if {n['actor'] for n in base['nodes']} != {0, 1, 2}:
        raise ValueError('use a small three-seat control')
    nodes = []
    for x, y in zip(base['nodes'], other['nodes'], strict=True):
        if any(x[k] != y[k] for k in ('actor', 'path', 'actions')):
            raise ValueError('different game trees')
        level = sum(v.startswith('raise-to:') for v in x['path'])
        nodes.append((1 << min(3, level), x, y))
    if {bit for bit, _, _ in nodes} != {1, 2, 4, 8}:
        raise ValueError('need a game with all four stages')
    for mask in range(16):
        path = work / f'{mask}.json'
        profile = dict(base, nodes=[y if mask & bit else x for bit, x, y in nodes])
        path.write_text(json.dumps(profile, separators=(',', ':'), allow_nan=False), encoding='utf8')
        yield str(path)


def verify(a, work):
    paired = json.loads(a.subsets.read_bytes())
    if any(c['absent'] or c['partial'] for c in paired['checks']):
        raise ValueError('incomplete action EVs')
    if any(x != 0 for seat in paired['rows'][0]['subsets'] for x in seat):
        raise ValueError('self substitution changed profit')
    expected = paired['rows'][a.row]['subsets']
    report = work / 'materialized.json'
    env = dict(os.environ, GAME_FILE=str(a.input), EQUITY_DIR=str(a.cache), RUN_DIR=str(a.run),
               REFERENCE=str(a.reference), REPORT=str(report), ALTERNATIVES=os.pathsep.join(masks(a, work)))
    env.pop('SUBSETS', None)
    subprocess.run([a.binary, 'seat_replay', '--ignored', '--nocapture'], env=env, check=True)
    actual = json.loads(report.read_bytes())
    if paired['checks'] != actual['checks'] or len(actual['rows']) != 16 or len(expected) != 3:
        raise ValueError('inconsistent replay')
    error = max(abs(x - y) for row, triples in zip(actual['rows'], zip(*expected, strict=True), strict=True)
                for x, y in zip(row['total'], triples, strict=True))
    if error > 1e-9:
        raise ValueError(f'hybrid gain mismatch: {error}')
    print('STAGE_CHECK', error, flush=True)
    return dict(binary=checksum(a.binary), config=checksum(a.input), solution=checksum(a.run/'solution.mwsol'),
                reference=checksum(a.reference), candidate=checksum(a.candidate), max_error=error,
                seats=[dict(position=c['name'], **summarize(row)) for c, row in zip(paired['checks'], expected, strict=True)],
                average=summarize([math.fsum(v) / len(expected) for v in zip(*expected, strict=True)]))


def main():
    p = ArgumentParser(description=__doc__)
    for name in ('binary', 'cache', 'input', 'run', 'reference', 'candidate', 'subsets'):
        p.add_argument(name, type=Path)
    p.add_argument('--row', type=int, required=True, help='index of the alternative in the subset report, starting at 1')
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    if a.row < 1:
        p.error('expected an alternative after the self control')
    with TemporaryDirectory(dir=a.out.parent) as tmp:
        result = verify(a, Path(tmp))
    with a.out.open('x', encoding='utf8') as f:
        json.dump(result, f, indent=2, allow_nan=False)
        f.write('\n')


if __name__ == '__main__':
    main()
