"""Separate the gain with fixed opponents from the change in the best responses of all players."""
import argparse
from math import fsum
from pathlib import Path
from statistics import mean

import numpy as np

from bb_trace import load_seat,trace
from compare import CLASSES
from first_follow import local
from ordered_report import validate
from ordered_train import GAMES_TRAIN,load,write
from reply_replay import PLAN
from reply_match import VARIANTS
from screen import checksum
from transfer_loss import price_rows
from transfer_scores import cohort


def analyze(study,root,records,case,variant='last'):
    code,seed=PLAN[case]
    base=records/f'reply-{case}.json'
    src=base if variant=='last' else records/f'reply-match-{case}.json'
    r=load(src)
    ref=r if src==base else load(base)
    if src!=base and (r['source']!=checksum(base) or r['paired']['all']!=ref['paired']['all']):
        raise ValueError('not the same pre-correction prices')
    modes=('all',variant)
    validate(r,seed)
    game=GAMES_TRAIN[code]
    data=[]
    original=study/f'study102/{case}/prices' if variant!='last' else root/case/'prices'
    prices=[original,root/case/'prices']
    for g,group in enumerate('ab'):
        fixed=study/('study86' if code=='A' else 'study101')/code/f'{group}-all/pf-all.json'
        if checksum(fixed)!=ref['training'][g]['fixed']:
            raise ValueError('incorrect RFI cohort')
        hands=cohort(fixed,f'raise-to:{game.opening}')
        pair=[dict(learner=g,draw=seed+j,seats=[],fixed={}) for j in (0,1)]
        idx=(2*g,2*g+int(variant!='matched'))
        for seat in range(game.seats):
            books=[load_seat(prices[k],idx[k],seed,seat) for k in (0,1)]
            if books[0].keys()!=books[1].keys():
                raise ValueError('different decisions')
            vals=[]
            for i,mode in enumerate(modes):
                first=trace(books[i],books[1-i])
                if any(np.max(abs(books[0][k][2]-books[1][k][2]))>1e-14 for k in first):
                    raise ValueError('changed first decision')
                totals=sum(v.sum(axis=1) for v,_ in first.values())
                exp=[x['gains'][str(seat)] for x in r['paired'][mode][2*g:2*g+2]]
                if np.max(abs(totals[:2]-exp))>1e-6:
                    raise ValueError('reconstruction error')
                vals.append(totals)
            a,b=vals
            for j,row in enumerate(pair):
                diff=b[j]-a[j]
                own=(b[j+4]-a[j+4])/2
                row['seats'].append(dict(delta=diff,own=own,rest=diff-own,held=b[j+2]-a[j+2],old_only=-a[j+4]))
        for j,row in enumerate(pair):
            for k,mode in enumerate(modes):
                quotes=price_rows(prices[k]/f'control{idx[k]}-all-{seed+j}.jsonl.zst')
                stats=local(quotes,hands)
                if case=='X' and g==0:
                    hand=CLASSES.index('K7o')
                    p=quotes[0]['probabilities'][hand][1]
                    ev=quotes[0]['ev'][hand]
                    stats.update(k7o=p,k7o_gap=ev[1]-ev[0])
                row['fixed'][mode]=stats
            total=mean(s['delta'] for s in row['seats'])
            if abs(total-(r['paired'][variant][2*g+j]['conv']-r['paired']['all'][2*g+j]['conv']))>1e-6:
                raise ValueError('wrong aggregate response')
        data.extend(pair)
    print(case,'own,rest,delta,held',*[round(fsum(s[k] for row in data for s in row['seats'])/(len(data)*game.seats),8)
                                            for k in ('own','rest','delta','held')],
          'played',*[mean(t['fixed'][m]['open_loss'] for t in data) for m in modes],flush=True)
    return dict(source=checksum(src),rows=data)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for k in ('study','out','records'):
        parser.add_argument(k,type=Path)
    parser.add_argument('--paired',action='store_true')
    a=parser.parse_args()
    if a.paired:
        write(a.records/'reply-match-effect.json',{m:{k:analyze(a.study,a.out,a.records,k,m) for k in PLAN} for m in VARIANTS})
    else:
        write(a.records/'reply-effect.json',{k:analyze(a.study,a.out,a.records,k) for k in PLAN})
