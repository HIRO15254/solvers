"""Overlay a scoped change on stored opener action margins, in bb per deal."""
from argparse import ArgumentParser
import json
from math import fsum, isfinite
from pathlib import Path

from reply_bounds import summarize
from screen import checksum


def overlay(source, folder, full=None):
    data = json.loads(source.read_bytes())
    report = summarize(data)
    rows = json.loads((folder/'checks.json').read_bytes())['checks']
    n = data['seats']
    if (len(rows) != n or any(row['seat'] != i or row['absent'] or row['partial'] or
            not abs(row['gain']-row['stored']) < 1e-5 for i,row in enumerate(rows))):
        raise ValueError('incomplete original prices')
    proof = json.loads(full.read_bytes()) if full else None
    if proof:
        if len(proof['scores']) != 3 or any(len(s) != n for s in proof['scores']):
            raise ValueError('need original and both substitutions')
        if any(not abs(row['stored']-x) < 1e-11 for row,x in zip(rows,proof['scores'][0],strict=True)):
            raise ValueError('different original evaluation')
    margins = {}
    for pair in data['scored']:
        s = pair['opener']
        file = folder/f'opener-{s}.json'
        opener = json.loads(file.read_bytes())
        if len(opener) != 169 or any(not (0 <= p <= 1 and isfinite(d) and isfinite(g)) for p,d,g in opener):
            raise ValueError('invalid opener margins')
        old = pair['scores'][0][1]
        gap = max(abs(p-q) for (p,_,_),q in zip(opener,old['prior'],strict=True))
        if proof and gap > 1e-11:
            raise ValueError('different prior policy')
        margins[s] = dict(sha256=checksum(file), prior_gap=gap)
        for i,trial in enumerate(report['reports'],1):
            case, = (x for x in trial['cases'] if x['seat']==s)
            new = pair['scores'][i][1]
            diff = [b-a for a,b in zip(old['br'],new['br'],strict=True)]
            delta = fsum(max(d+x,0)-max(d,0) for (_,d,_),x in zip(opener,diff,strict=True))
            guess = delta - case['opener']['value']
            if not case['opener']['lower']-1e-11 <= guess <= case['opener']['upper']+1e-11:
                raise ValueError('inconsistent opening envelope')
            case['opening_change'] = guess
            case['changes_of_choice'] = sum((d>0)!=(d+x>0) for (_,d,_),x in zip(opener,diff,strict=True))
    trials = []
    for i,trial in enumerate(report['reports'],1):
        changes = [0.0]*n
        for case in trial['cases']:
            changes[case['seat']] += case['opening_change']
            changes[2] += case['blind']['gain']
        item = dict(trial=trial['trial'],changes=changes,classes=[r['changes_of_choice'] for r in trial['cases']])
        if proof and i in (1,3):
            observed = [b-a for a,b in zip(proof['scores'][0],proof['scores'][(i+1)//2],strict=True)]
            if any(not abs(z-x)<1e-7 for z,x in zip(observed,changes,strict=True)):
                raise ValueError(f'full replay mismatch: {observed}, {changes}')
            item.update(observed=observed,max_error=max(abs(z-x) for z,x in zip(observed,changes,strict=True)))
        trials.append(item)
    return dict(source=checksum(source),seed=data['seed'],boards=data['boards'],
                matched=bool(proof),full=proof,margins=margins,trials=trials)


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path)
    p.add_argument('margins',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('--full',type=Path,help='matched checkpoint, PF, seed and board count only')
    args = p.parse_args()
    r = overlay(args.source,args.margins,args.full)
    args.out.write_text(json.dumps(r,indent=2,allow_nan=False)+'\n',encoding='utf8')
    for t in r['trials']:
        print('OPENING_DELTA',t['trial'],t['changes'],t.get('max_error','unmatched'))
