"""Separate local RFI action changes from repricing on already-scored matching profiles."""
import argparse
import json
from math import fsum, isclose
from pathlib import Path
from statistics import mean

from screen import checksum
from sync_report import opener, rows
from transfer_game import GAMES, MODES
from transfer_scores import cohort, measure


def price_rows(path):
    result = {}
    for row in rows(path):
        if opener(row):
            if row['actor'] in result:
                raise ValueError('duplicate opening quote')
            result[row['actor']] = row
    return result


def split(fixed, prices):
    # All terms use the same original fixed weights, even when the action is
    # almost pure after redistribution. Not a path-weighted best response.
    parts = []
    for seat, (path, weights) in fixed.items():
        a, b, c = (p[seat] for p in prices)
        if any(row['path'] != path or row['actions'] != a['actions'] for row in (b, c)):
            raise ValueError('unmatched RFI')
        if b['probabilities'] != c['probabilities']:
            raise ValueError('joint changed the opening policy again')
        for i, w in weights.items():
            p, q = a['probabilities'][i][1], b['probabilities'][i][1]
            d, e, f = (r['ev'][i][1] - r['ev'][i][0] for r in (a, b, c))
            old = max(d, 0.) - p*d
            direct = (p-q)*d
            one = max(e, 0.) - q*e
            both = max(f, 0.) - q*f
            shift = abs(q-p)
            parts.append((w, old, direct, one-old-direct, both-one, both, shift,
                          shift if direct < 0 else 0., shift if direct > 0 else 0.))
    total = fsum(r[0] for r in parts)
    values = [fsum(r[0]*r[j] for r in parts)/total for j in range(1, 9)]
    if not isclose(fsum(values[:4]), values[4], abs_tol=1e-12):
        raise ValueError('loss decomposition did not close')
    return dict(zip(('old','direct','open_price','response_price','joint','moved','favorable','adverse'), values, strict=True))


def run(root, code):
    src = root/code
    record = json.loads((src/'result.json').read_bytes())
    if record['code'] != code or len(record['training']) != 2:
        raise ValueError('wrong source')
    opening = f'raise-to:{GAMES[code].opening}'
    cohorts = []
    for g, proof in zip('ab', record['training'], strict=True):
        path = src/g/'pf-all.json'
        if checksum(path) != proof['mass']['before']:
            raise ValueError('changed control')
        cohorts.append(cohort(path, opening))
    data = []
    for j, trial in enumerate(record['paired']['all']):
        learner, draw = trial['learner'], trial['draw']
        prices = []
        for k, mode in enumerate(MODES):
            row = record['paired'][mode][j]
            p = price_rows(src/'bank'/f'control{learner*len(MODES)+k}-all-{draw}.jsonl.zst')
            for fixed, ref in ((cohorts[learner], row), (cohorts[1-learner], row['other'])):
                measured = json.loads(json.dumps(measure(p, fixed)))
                if any(ref[key] != v for key,v in measured.items()):
                    raise ValueError('price or mix changed')
            prices.append(p)
        data.append(dict(learner=learner, draw=draw, same=split(cohorts[learner], prices),
                         other=split(cohorts[1-learner], prices)))
    if len(data) != 4:
        raise ValueError('incomplete panel')
    summary = {group:{key:mean(r[group][key] for r in data) for key in data[0][group]}
               for group in ('same', 'other')}
    print(code, *[[round(x, 6) for x in s.values()] for s in summary.values()], flush=True)
    return dict(source=checksum(src/'result.json'), paired=data, summary=summary)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('games',nargs='+',choices=GAMES)
    args = parser.parse_args()
    report = {code:run(args.root, code) for code in args.games}
    args.output.write_text(json.dumps(report,indent=1,allow_nan=False)+'\n',encoding='utf-8')
