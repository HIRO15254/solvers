"""Reconcile paired BB trials with the global replay, allowing changes to opening decisions."""
from argparse import ArgumentParser
import json
from math import isfinite, fsum
from pathlib import Path

from screen import checksum


def close(a, b):
    if not isfinite(a) or not isfinite(b) or abs(a-b) > 1e-11:
        raise ValueError(f'inconsistent values: {a}, {b}')


def compare(old, new, *, blind, frozen, passive):
    if old['prior'] != new['prior'] or old['hero'] != new['hero']:
        raise ValueError('different prefix')
    for row in (old, new):
        p = row['prior']
        if len(p) != 169 or not all(0 <= x <= 1 for x in p) or (blind and min(p) != 1):
            raise ValueError('wrong number of classes or invalid prior')
        for key, expected in [('mix',row['value']), ('br',row['value']+row['gain'])]:
            close(fsum(w*x for w,x in zip(p,row[key],strict=True)), expected)
        if len(row['held']) != 2 or not all(map(isfinite,row['held'])):
            raise ValueError('missing split scores')
    diff = [y-x for x,y in zip(old['br'],new['br'],strict=True)]
    value = new['value'] - old['value']
    gain = new['gain'] - old['gain']
    held = fsum(y-x for x,y in zip(old['held'],new['held'],strict=True))/2
    # BB always acts here if the opponents choose this route. The opener can
    # instead opt out on every class. For unknown continuation payoff b,
    # max(a+d,b)-max(a,b) lies between min(0,d) and max(0,d).
    lo = hi = gain
    if not blind:
        lo = fsum(min(0,x) for x in diff) - value
        hi = fsum(max(0,x) for x in diff) - value
        if passive:
            close(gain, 0)
            close(held, 0)
    elif frozen:
        for x in diff:
            close(x, 0)
    return dict(value=value, gain=gain, held=held, lower=lo, upper=hi)


def summarize(data, full=None):
    seats = data['seats']
    spans = data['spans']
    records = data['scored']
    if (seats < 4 or [r['opener'] for r in records] != [0,seats-1] or
            [s[2] for s in spans] != [0,seats-1] or
            not 0 <= spans[0][0] < spans[0][1] <= spans[1][0] < spans[1][1] <= data['nodes'] or
            [r['terminal'] for r in data['restore']['leaves']] != data['hu'] or
            data['restore']['bytes'] != data['slots']*16 or not 0 <= data['restore']['delta'] < 1e-10):
        raise ValueError('invalid scope or checkpoint')
    reports = []
    for i, label in enumerate(['all','all_fixed','passive','passive_fixed'],1):
        cases = []
        frozen = label.endswith('_fixed')
        passive = label.startswith('passive')
        for pair in records:
            s = pair['scores']
            if len(s) != 5 or any([r['hero'] for r in scores] != [2,pair['opener']] for scores in s):
                raise ValueError('invalid paired trials')
            bb,opener = [compare(a,b,blind=j==0,frozen=frozen,passive=passive)
                         for j,(a,b) in enumerate(zip(s[0],s[i],strict=True))]
            cases.append(dict(seat=pair['opener'],blind=bb,opener=opener))
        out = dict(trial=label,cases=cases)
        if full and not frozen:
            proof = full[int(passive)]
            if (seats != 4 or proof['seed'] != data['seed'] or proof['boards'] != data['boards'] or
                    proof['base'] != full[0]['base'] or proof['checkpoint'] != full[0]['checkpoint'] or
                    [r['name'] for r in proof['rows']] != ['stored','base','trial','donor']):
                raise ValueError('different grading environment')
            base,trial = proof['rows'][1:3]
            diffs = [y-x for x,y in zip(base['seats'],trial['seats'],strict=True)]
            close(diffs[1],0)
            close(diffs[2],sum(c['blind']['gain'] for c in cases))
            for case in cases:
                x, bounds = diffs[case['seat']],case['opener']
                if not bounds['lower']-1e-11 <= x <= bounds['upper']+1e-11:
                    raise ValueError('outside opener bounds')
            out['full'] = diffs
        reports.append(out)
    return dict(**{k:v for k,v in data.items() if k != 'scored'}, reports=reports)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('input',type=Path)
    parser.add_argument('out',type=Path)
    parser.add_argument('--full',type=Path,nargs=2)
    args = parser.parse_args()
    report = summarize(json.loads(args.input.read_bytes()),
                       [json.loads(f.read_bytes()) for f in args.full] if args.full else None)
    report['source'] = checksum(args.input)
    args.out.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf8')
    for r in report['reports']:
        print('REPLY',r['trial'],[(c['seat'],c['blind']['gain'],c['opener']['lower'],c['opener']['upper']) for c in r['cases']])
