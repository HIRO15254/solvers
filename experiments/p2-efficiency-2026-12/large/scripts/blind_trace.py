"""Freeze one pricing environment at a time and swap just the current seat's entire PF policy."""
import argparse
from pathlib import Path
from statistics import mean

import numpy as np

from bb_trace import load_seat,trace
from compare import CLASSES
from ordered_train import GAMES_TRAIN,load,write
from recover_open import metrics,solve
from sync_report import rows
from transfer_scores import cohort
from pool_train import MODES,SCOPES
from screen import checksum


def reopen(folder,r):
    out=[]
    seed=r['bank']['eval_seed']
    for g,name in enumerate('ab'):
        pf=folder/f'{name}-all/pf-all.json'
        if checksum(pf)!=r['bank']['profiles'][6*g+1]:
            raise ValueError('changed follow-up cohort')
        fixed=cohort(pf,f"raise-to:{GAMES_TRAIN[r['code']].opening}")[0]
        ids=list(fixed[1])
        for i,mode in enumerate(SCOPES):
            idx=6*g+2*i+1
            quotes=[{tuple(x['path']):x for x in rows(folder/'prices'/f'control{idx}-all-{j}.jsonl.zst')}
                    for j in (seed,seed+1)]
            gains,part=solve(quotes,0,fixed)
            vals=metrics([part])
            ref=r['end']['paired'][mode][2*g:2*g+2]
            if (max(abs(gains[j]-ref[j]['gains']['0']) for j in range(2))>1e-6 or
                    any(abs(vals[k]-mean(x['seat']['0'][k] for x in ref))>1e-10 for k in ('signed','absolute'))):
                raise ValueError('incorrect open price or best response')
            w,before,_,after=part
            root=quotes[0][()]
            hands=[dict(hand=CLASSES[c],weight=float(w[j]/sum(w)),open=root['probabilities'][c][1],
                        before=before[:2,j].tolist(),cross=after[[3,2],j].tolist()) for j,c in enumerate(ids)]
            hands.sort(key=lambda h:h['weight']*mean(h['before']))
            print(r['code'],g,mode,'BTN signed, cross signed, abs, cross abs',
                  [round(x,5) for x in (vals['signed'],vals['cross']['signed'],vals['absolute'],vals['cross']['absolute'])],
                  hands[0]['hand'],round(hands[0]['open'],7))
            out.append(dict(learner=g,mode=mode,metrics=vals,hands=hands))
    return out


def decompose(folder,ref,fresh):
    r=load(ref)
    bank=r['bank']
    t=load(folder/'prices.json')
    if any(t[k]!=bank[k] for k in ('sha256','eval_seed','eval_boards','threads')):
        raise ValueError('pricing environment changed')
    if t['profiles']!=(bank['profiles'] if fresh else bank['profiles'][1::2]):
        raise ValueError('different strategy or ordering')
    seed=t['eval_seed']
    modes=SCOPES if fresh else MODES
    results=[]
    for g in (0,1):
        for actor in range(3):
            books=[]
            for i,mode in enumerate(modes):
                idx=g*len(modes)+i
                if fresh:
                    idx=2*idx+1
                books.append(load_seat(folder if not fresh else folder/'prices',idx,seed,actor))
                for j in (0,1):
                    actual=t['scores'][2*idx+j]
                    expected=r['end']['paired'][mode][2*g+j]
                    if actual['seed']!=expected['draw'] or actual['eval']['seats'][actor]['gain']!=expected['gains'][str(actor)]:
                        raise ValueError('different reference seat gain')
            for i,mode in enumerate(modes[1:],1):
                pair=[books[0],books[i]]
                values=[]
                errors=[]
                if not pair[0] or pair[0].keys()!=pair[1].keys():
                    raise ValueError('different menus')
                for k,name in enumerate(('all',mode)):
                    first=trace(pair[k],pair[1-k])
                    totals=sum(v.sum(axis=1) for v,_ in first.values())
                    target=np.array([x['gains'][str(actor)] for x in r['end']['paired'][name][2*g:2*g+2]])
                    err=float(np.max(abs(totals[:2]-target)))
                    if err>1e-6:
                        raise ValueError('failed seat reconstruction')
                    errors.append(err)
                    values.append(totals)
                a,b=values
                for j in (0,1):
                    d=b[j]-a[j]
                    own=(-a[j+4]+b[j+4])/2
                    results.append(dict(learner=g,actor=actor,mode=mode,draw=seed+j,nodes=len(pair[0]),
                                        first=len(first),error=max(errors),base=a[j],after=b[j],delta=d,
                                        fixed_old=-a[j+4],fixed_new=b[j+4],own=own,environment=d-own,
                                        cross=b[j+2]-a[j+2]))
    for mode in modes[1:]:
        for actor in range(3):
            selected=[x for x in results if x['mode']==mode and x['actor']==actor]
            print(r['code'],mode,actor,'delta,old,new,mean,rest,cross',
                  [round(mean(row[k] for row in selected),6) for k in ('delta','fixed_old','fixed_new','own','environment','cross')],
                  'err',max(x['error'] for x in selected))
    output=dict(source=checksum(ref),replay=t['binary'],rows=results)
    if fresh:
        output['reopen']=reopen(folder,r)
    return output


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('study',type=Path)
    p.add_argument('records',type=Path)
    p.add_argument('--fresh',action='store_true')
    args=p.parse_args()
    name='blind-train' if args.fresh else 'pool-train'
    folder=args.study if args.fresh else args.study/'mass'
    write(args.records/f'{name}-trace.json',{c:decompose(folder/c,args.records/f'{name}-{c}.json',args.fresh) for c in 'BD'})
