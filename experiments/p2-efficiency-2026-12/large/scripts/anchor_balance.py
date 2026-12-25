"""Do worst-relative-seat predictions survive joint postflop regrading?"""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import tempfile

from anchored_panel import fit
from extend_pair import measure
from panel import gap, grade
from screen import checksum


def choose(proof):
    prices = dict(proof['tested'])
    base = prices[0]
    if min(base) <= 0:
        raise ValueError('relative scores need positive initial regrets')
    n = len(base)
    full = (1 << n) - 1
    all_seats = prices[full]
    removed = [prices[full ^ (1 << i)] for i in range(n)]

    def rank(mask):
        estimate = [v + sum(row[j] - v for i, row in enumerate(removed) if not mask & (1 << i))
                    for j, v in enumerate(all_seats)]
        return max(x/y for x, y in zip(estimate, base, strict=True))

    eligible = sorted((m for m in range(1, full+1) if rank(m) < 1), key=rank)[:2]
    # The earlier study already repriced these particular candidates jointly.
    # Do not substitute the additive forecast when a joint score is missing.
    if any(m not in prices for m in eligible):
        raise ValueError('candidate requires a new joint evaluation')
    return min([0, *eligible], key=lambda m: max(x/y for x, y in zip(prices[m], base, strict=True)))


def mix(base, first, mask, out):
    if mask == 0:
        return base
    source, target = [json.loads(p.read_bytes()) for p in (base, first)]
    for old, new in zip(source['nodes'], target['nodes'], strict=True):
        if any(old[k] != new[k] for k in ('actor', 'path', 'actions')):
            raise ValueError('different decision tree')
        if mask & (1 << old['actor']):
            old['probabilities'] = new['probabilities']
    out.write_text(json.dumps(source, separators=(',', ':'), allow_nan=False), encoding='utf8')
    return out


def regrade(binary, checkpoint, source, paths, bank, prior):
    if checksum(checkpoint) != bank['checkpoint'] or bank['boards'] != 32:
        raise ValueError('different postflop bank')
    files = list(dict.fromkeys([source, *paths]))
    rows = grade(binary, checkpoint, files, ['--seed', str(bank['seed']), '--eval-boards', '32'])
    if gap(*rows[:2]) != 0 or measure(rows[0]) != bank['control']:
        raise ValueError('failed replay')
    by_file = dict(zip(files, rows[1:], strict=True))
    output = []
    for offset in range(0, len(paths), 3):
        scores = [by_file[p] for p in paths[offset:offset+3]]
        if [measure(r) for r in scores[:2]] != prior['scores'][offset:offset+2]:
            raise ValueError('different original or all-seat response')
        output.append([[v['gain'] for v in r['seats']] for r in scores])
    return dict(seed=bank['seed'], boards=bank['boards'], checkpoint=bank['checkpoint'], gains=output)


def main(a):
    os.environ.update(PANEL_VERIFY_FIRST='1', RAYON_NUM_THREADS='2')
    if 'PANEL_TRAINING_SEEDS' in os.environ or a.out.exists():
        raise ValueError('unexpected seed override or existing output')
    selection, previous = [json.loads(p.read_bytes()) for p in (a.selection, a.previous)]
    expected = dict(reader=checksum(a.reader), scorer=checksum(a.binary), native_scorer=checksum(a.native))
    if not all(previous[k] == v for k, v in expected.items()):
        raise ValueError('unexpected scorer or first-step reader')
    report = dict(**expected, selection=checksum(a.selection), previous=checksum(a.previous), cases=[], independent=[])
    # Reproduce the first step from the previous trial; no best-response
    # mixture from that reader is used in a selected strategy.
    a.first_turn = a.adaptive = a.subsets = False
    a.repair = True
    with tempfile.TemporaryDirectory(dir=a.out.parent) as name:
        inputs = []
        for src in a.origins:
            for case in json.loads((src/'result.json').read_bytes())['cases']:
                i = len(report['cases'])
                sel, prev = selection['fits'][i], previous['fits'][i]
                tmp = Path(name)/str(i)
                row, paths, state = fit(a, src, case, tmp)
                if (not all(row[k] == sel[k] == prev[k] for k in ('config', 'solution', 'arm', 'seed'))
                        or row['profiles'] != prev['profiles'] or row['proof']['gaps'] != sel['proof']['gaps']
                        or row['proof']['gain'] != dict(sel['proof']['tested'])[7]):
                    raise ValueError('first update differs')
                mask = choose(sel['proof'])
                base, first = paths['base'], paths['extra1']
                picked = mix(base, first, mask, tmp/'selected.json')
                panel = [base, first, picked]
                os.environ['PANEL_TRAINING_SEEDS'] = f"{case['seed']}:{case['eval_seed']}"
                try:
                    own = regrade(a.native, state, base, panel, sel['own'], prev['own'])
                finally:
                    del os.environ['PANEL_TRAINING_SEEDS']
                report['cases'].append(dict(seed=case['seed'], arm=case['arm'], mask=mask,
                                            profile=checksum(picked), own=own))
                inputs.extend(panel)
        if len(inputs) != 12:
            raise ValueError('expected four training cases')
        for i, folder in enumerate((a.original, a.second)):
            bank = regrade(a.binary, folder/'run/checkpoint.mwckpt', folder/'2-512.json', inputs,
                           selection['independent'][i], previous['independent'][i])
            report['independent'].append(bank)
    with a.out.open('x', encoding='utf8') as out:
        json.dump(report, out, indent=2, allow_nan=False)
        out.write('\n')


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    for key in ('binary', 'native', 'reader', 'cache', 'original', 'second', 'selection', 'previous'):
        parser.add_argument(key, type=Path)
    parser.add_argument('origins', nargs=2, type=Path)
    parser.add_argument('--out', type=Path, required=True)
    main(parser.parse_args())
