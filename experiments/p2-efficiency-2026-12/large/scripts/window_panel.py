"""Compare the final PF snapshots with frozen HU and three-way continuations."""
import argparse
import json
import os
from pathlib import Path
import tomllib

from extend_pair import measure
from panel import grade, gap
from screen import checksum


def game(path):
    # Retain the training batch size and all abstraction choices. The
    # independent bank need not have the same seed or training budget.
    doc = tomllib.loads(path.read_text(encoding='utf8'))
    solver = doc['solver']
    leaves = solver['leaves']
    leaves.setdefault('leaf_groups', 'own')
    del leaves['first_pass_iterations'], leaves['eval_boards']
    del solver['stop']['check_every'], solver['stop']['max_iterations']
    deals = solver['values']['solve']
    deals.pop('seed', None)
    for key in ('training_deals', 'value_deals', 'refresh_every', 'refresh_until'):
        del deals[key]
    return doc


def panel(binary, study, bank, seed):
    runs = json.loads((study / 'result.json').read_bytes())
    cfg = study / 'input.toml'
    if checksum(cfg) != runs['config'] or game(cfg) != game(bank / 'input.toml'):
        raise ValueError('different underlying game')
    cases, paths = [], []
    for case in runs['cases']:
        arms = case['arms']
        widths = {a['width'] for a in arms}
        if (len(arms) != 2 or len(widths) != 2 or 1 not in widths or arms[0]['first'] != arms[1]['first']
                or seed in (case['seed'], case['eval_seed'])):
            raise ValueError('incomplete pair, different classifications or reused seed')
        for arm in sorted(arms, key=lambda a: a['width']):
            root = study / f"{case['seed']}-{arm['width']}"
            t = arm['points'][-1]['iteration']
            path = root / f'2-{t}.json'
            if checksum(path) != arm['last'] or checksum(root / '1-8.json') != arm['first']:
                raise ValueError('changed PF')
            paths.append(path)
            cases.append(dict(training_seed=case['seed'], width=arm['width'], t=t, profile=arm['last']))
    if not paths or len({x['t'] for x in cases}) != 1:
        raise ValueError('missing or mismatched endpoint')
    proof = json.loads((bank / 'second.json').read_bytes())
    checkpoint = bank / 'run/checkpoint.mwckpt'
    ref = bank / '2-512.json'
    if any(checksum(path) != proof[k] for path, k in [(checkpoint, 'checkpoint'), (ref, 'reference'),
                                                        (bank / 'input.toml', 'input')]):
        raise ValueError('changed bank')
    os.environ['PANEL_VERIFY_FIRST'] = '1'
    a, b, *scores = grade(binary, checkpoint, [ref, *paths], ['--seed', str(seed), '--eval-boards', '64'])
    if gap(a, b) != 0:
        raise ValueError('checkpoint round trip failed')
    for row, ev in zip(cases, scores, strict=True):
        row.update(measure(ev))
    return dict(binary=checksum(binary), source=checksum(study / 'result.json'), seed=seed, boards=64,
                checkpoint=proof['checkpoint'], reference=measure(a), cases=cases)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('binary', type=Path)
    p.add_argument('study', type=Path)
    p.add_argument('bank', type=Path)
    p.add_argument('--seed', type=int, default=39911)
    p.add_argument('--out', type=Path, required=True)
    args = p.parse_args()
    report = panel(args.binary, args.study, args.bank, args.seed)
    with args.out.open('x', encoding='utf8') as out:
        json.dump(report, out, indent=2, allow_nan=False)
        out.write('\n')
