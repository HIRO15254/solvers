"""Symmetric diagnostics at the common endpoint. Do not use for choosing the training arm."""
import argparse
from math import isclose
from pathlib import Path
from statistics import mean

from compare import COMBOS
from ordered_drift import split
from ordered_train import GAMES_TRAIN,load,write
from pool_train import MODES
from screen import checksum
from transfer_loss import price_rows
from transfer_scores import cohort,measure


def sample(study,records,code):
    src=records/f'pool-train-{code}.json'
    r=load(src)
    data=[]
    for j,ref in enumerate(r['end']['paired']['all']):
        g=ref['learner']
        prices=[]
        groups={}
        for i,mode in enumerate(MODES):
            k=4*g+2*i+1
            f=study/code/f"{'ab'[g]}-{mode}/pf-all.json"
            if checksum(f)!=r['bank']['profiles'][k]:
                raise ValueError('strategy changed')
            groups[mode]=cohort(f,f'raise-to:{GAMES_TRAIN[code].opening}')
            if groups[mode][0][0]!=[]:
                raise ValueError('expected BTN at root')
            row=price_rows(study/code/'prices'/f"control{k}-all-{ref['draw']}.jsonl.zst")
            fixed=measure(row,groups['all'])
            if any(fixed[t]!=r['end']['paired'][mode][j][t] for t in ('absolute','signed','bias')):
                raise ValueError('different price or cohort')
            prices.append({0:row[0]})
        groups={name:{0:group[0]} for name,group in groups.items()}
        a,b=(groups[mode][0][1] for mode in MODES)
        groups['both']={0:([],{i:min(a[i],b[i]) for i in a.keys() & b.keys()})}
        groups['any']={0:([],{i:max(a.get(i,0),b.get(i,0)) for i in a.keys() | b.keys()})}
        groups['full']={0:([],dict(enumerate(COMBOS)))}
        row=dict(learner=g,draw=ref['draw'],fixed={})
        for name,fixed in groups.items():
            n=len(fixed[0][1])
            if n==0:
                row['fixed'][name]=None
                continue
            x,y=(measure(p,fixed) for p in prices)
            v=split(fixed,groups['pool'],prices)
            if not (isclose(v['stayed']+v['exited'],y['absolute']-x['absolute'],abs_tol=1e-12) and
                    isclose(v['old_loss']+v['policy']+v['quote'],v['loss'],abs_tol=1e-12)):
                raise ValueError('split did not close')
            if name=='full' and any(v[key]>r['end']['paired'][mode][j]['gains']['0']+1e-6
                                    for key,mode in zip(('old_loss','loss'),MODES,strict=True)):
                raise ValueError('root-only gain exceeds unrestricted response')
            row['fixed'][name]=dict(n=n,before=x['absolute'],after=y['absolute'],signed_before=x['signed'],
                signed_after=y['signed'],**{k:v[k] for k in ('old_loss','loss','policy','quote','open_shift','stayed','exited')})
        data.append(row)
    for key in data[0]['fixed']:
        vals=[x['fixed'][key] for x in data]
        print(code,key,[v['n'] if v else 0 for v in vals],
              [round(mean(v[t] for v in vals),6) for t in vals[0] if t!='n'] if all(vals) else 'empty intersection')
    return dict(source=checksum(src),paired=data)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('study',type=Path)
    p.add_argument('records',type=Path)
    args=p.parse_args()
    write(args.records/'pool-hands.json',{c:sample(args.study,args.records,c) for c in 'BD'})
