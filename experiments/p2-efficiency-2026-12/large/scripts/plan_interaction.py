"""Separate individual and joint changes of all three PF seats on a fixed bank."""
from argparse import ArgumentParser
import itertools
import json
import os
from pathlib import Path
import tempfile

from consensus_test import fit
from extend_pair import measure
from panel import gap, grade
from screen import checksum


def subsets(first, plan, root):
    before, after = (json.loads(p.read_bytes()) for p in (first, plan))
    pairs = list(zip(before['nodes'], after['nodes'], strict=True))
    if not pairs or {a['actor'] for a, _ in pairs} != {0, 1, 2}:
        raise ValueError('expected a three-seat profile')
    if any(a[k] != b[k] for a, b in pairs for k in ('actor', 'path', 'actions')):
        raise ValueError('different action menus')
    paths = [first]
    for mask in range(1, 7):
        nodes = [b if mask & (1 << a['actor']) else a for a, b in pairs]
        path = root / f'mask-{mask}.json'
        path.write_text(json.dumps(dict(before, nodes=nodes), separators=(',', ':'), allow_nan=False), encoding='utf8')
        paths.append(path)
    return [*paths, plan]


def decompose(rows):
    # Average over all six orders. Row = seat that changes policy;
    # column = seat whose best-response gap changes, including self.
    actions = list(itertools.permutations(range(3)))
    out = [[0.] * 3 for _ in range(3)]
    for order in actions:
        mask = 0
        for actor in order:
            previous = mask
            mask |= 1 << actor
            for seat in range(3):
                out[actor][seat] += (rows[mask]['gain'][seat] - rows[previous]['gain'][seat]) / len(actions)
    for s in range(3):
        if abs(sum(row[s] for row in out) - (rows[7]['gain'][s] - rows[0]['gain'][s])) > 1e-9:
            raise ValueError('incomplete permutation coverage')
    return out


def main(a):
    original = json.loads(a.evidence.read_bytes())
    if checksum(a.reader) != original['reader'] or checksum(a.binary) != original['scorer']:
        raise ValueError('changed reader or scorer')
    bank = original['banks'][0]
    state = a.original / 'run/checkpoint.mwckpt'
    if checksum(state) != bank['checkpoint']:
        raise ValueError('different bank')
    os.environ['PANEL_VERIFY_FIRST'] = '1'
    cases = []
    for origin in a.origins:
        with tempfile.TemporaryDirectory(dir=a.out.parent) as work:
            paths, fit_record = fit(a, origin, Path(work))
            seed = fit_record['seed']
            saved, = [r for r in original['fits'] if r['seed'] == seed]
            if any(saved[k] != fit_record[k] for k in ('profiles', 'sources', 'fit')):
                raise ValueError('plan not reproduced')
            files = subsets(paths['start'], paths['dominant'], Path(work))
            result = grade(a.binary, state, [a.original / '2-512.json', *files],
                           ['--seed', str(bank['seed']), '--eval-boards', str(bank['boards'])])
            if len(result) != 10 or gap(*result[:2]) != 0:
                raise ValueError('wrong reference')
            reference, = [r['values'] for r in bank['rows'] if r['seed'] == seed]
            if measure(result[2]) != reference['start'] or measure(result[-1]) != reference['dominant']:
                raise ValueError('wrong endpoint')
            rows = []
            for path, r in zip(files, result[2:], strict=True):
                if [s['seat'] for s in r['seats']] != [0, 1, 2]:
                    raise ValueError('unexpected seat order')
                rows.append(dict(profile=checksum(path), gain=[s['gain'] for s in r['seats']],
                                 ev=[s['value'] for s in r['seats']], **measure(r)))
            cases.append(dict(seed=seed, rows=rows, contribution=decompose(rows)))
            print('INTERACTION', seed, [round(r['conv'], 5) for r in rows], flush=True)
    if len({c['seed'] for c in cases}) != 2:
        raise ValueError('missing seed')
    with a.out.open('x', encoding='utf8') as f:
        json.dump(dict(source=checksum(a.evidence), cases=cases), f, indent=2, allow_nan=False)
        f.write('\n')


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    for key in ('binary', 'reader', 'cache', 'original', 'evidence'):
        p.add_argument(key, type=Path)
    p.add_argument('origins', type=Path, nargs=2)
    p.add_argument('--out', type=Path, required=True)
    main(p.parse_args())
