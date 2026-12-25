"""Frozen consensus priority on the long four- and three-player tests from study 160."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean
from time import perf_counter

import numpy as np

from balance_deep import PLANS,checksum,inputs,load,replay,report,transform,write
from common_priority import KEYS,prepare,replace
from overlay_inversions import store
from split_holdout import SEED


def make(base,first,alloc,dest,proof):
    original=load(base)
    transform(original,'redistribute')
    if store(original,alloc)!=proof['after']:
        raise ValueError('different allocation')
    start=perf_counter()
    doc=load(base)
    seconds=replace(doc,load(first))
    output=store(doc,dest)
    wall=perf_counter()-start
    p,w,_=prepare(load(base))
    q=prepare(load(dest))[0]
    r=prepare(original)[0]
    drift=tv=reassigned=0.
    for k in p:
        d,e=q[k]-p[k],r[k]-p[k]
        drift=max(drift,float(abs(w[k]@d).max()))
        tv=max(tv,.5*abs(float(w[k]@(abs(d)-abs(e)).sum(axis=1))))
        reassigned+=.5*float(w[k]@abs(d-e).sum(axis=1))
        if np.any((d*e<0)&(abs(d)>1e-14)):
            raise ValueError('opposite transfer')
    if max(drift,tv)>1e-10 or reassigned<=0:
        raise ValueError('wrong total')
    return dict(priority=output,seconds=seconds,wall=wall,drift=drift,matched=tv,reassigned=reassigned)


def run(a,c):
    root=a.study/'study170'/c
    source=a.records/f'split-flow-{c}.json'
    ref=load(source)
    alloc=a.records/f'balance-deep-{c}.json'
    prior=load(alloc)
    pattern,target,game,steps,draw=PLANS[c]
    folders=[a.study/pattern.format(g) for g in 'ab']
    fixed=[f/'pf-all.json' for f in folders]
    modes=('priority',)
    if c=='A':
        target='study35/4-long'
        draw=SEED
        modes=('priority','allocate')
        fixed=[a.study/f'study65/{g}4-ref/pf-all.json' for g in 'ab']
        hold=a.records/'split-holdout-A.json'
        if checksum(hold)!=ref['source'] or [checksum(f) for f in fixed]!=load(hold)['fixed']:
            raise ValueError('changed external selection')
    elif (any(ref['bank'][k]!=prior['bank'][k] for k in KEYS) or prior['paired']['all']!=ref['paired']['all']):
        raise ValueError('different paired controls')
    bank=a.study/target
    if (checksum(a.binary)!=ref['bank']['binary'] or draw!=ref['bank']['eval_seed'] or
            any(checksum(bank/k)!=v for k,v in ref['bank']['sha256'].items())):
        raise ValueError('different continuation or scorer')
    if a.stage=='make':
        root.mkdir(parents=True)
    records=[]
    files=[]
    for g,t,u,folder in zip('ab',ref['training'],prior['training'],folders,strict=True):
        base=folder/'pf-all.json'
        first=a.study/'study160'/c/f'{g}-first.json'
        flow=root/f'{g}-allocate.json'
        dest=root/f'{g}-priority.json'
        if (checksum(base)!=t['original'] or t['original']!=u['before'] or t['seed']!=u['seed'] or steps!=u['steps'] or
                inputs(folder)!=inputs(bank) or checksum(first)!=t['first']['profile']):
            raise ValueError('different long-run sources')
        detail=root/f'{g}.json'
        if a.stage=='make':
            stats=make(base,first,flow,dest,u)
            write(detail,dict(seed=t['seed'],steps=steps,baseline=u['before'],first=t['first']['profile'],allocate=u['after'],**stats))
            print('DEEP_PRIORITY',c,g,stats,flush=True)
        row=load(detail)
        if (row['seed']!=t['seed'] or any(checksum(p)!=row[k] for k,p in zip(('baseline','first','allocate','priority'),(base,first,flow,dest),strict=True)) or
                row['allocate']!=u['after']):
            raise ValueError('changed export')
        files.extend([dest,flow] if c=='A' else [dest])
        records.append(row)
    if a.stage=='make':
        return
    if a.stage=='grade':
        write(root/'scores.json',replay(a.binary,a.cache,bank,root/'prices',files,seed=draw))
    prices=load(root/'scores.json')
    if any(prices[k]!=ref['bank'][k] for k in KEYS) or prices['profiles']!=[checksum(p) for p in files]:
        raise ValueError('different scoring sources')
    new=report(root,game,prices,modes=modes,prices_dir=root/'prices',fixed_paths=fixed)['paired']
    prices.pop('scores')
    if c=='B':
        new['allocate']=prior['paired']['adjusted']
    for panel in new.values():
        for v,x in zip(panel,ref['paired']['all'],strict=True):
            if any(v[k]!=x[k] for k in ('learner','draw')):
                raise ValueError('wrong pairing')
            for z,b in ((v,x),(v['other'],x['other'])):
                for k in ('weight','classes'):
                    if {str(s):w[k] for s,w in z['seat'].items()}!={s:w[k] for s,w in b['seat'].items()}:
                        raise ValueError('different selector')
    write(a.records/f'priority-deep-{c}.json',dict(case=c,source=checksum(source),allocation=checksum(alloc),training=records,
          bank=prices,selectors=[checksum(f) for f in fixed],panel=new))
    for base,rows in [('all',ref['paired']['all']),('allocate',new['allocate']),('first',ref['paired']['first'])]:
        pairs=list(zip(new['priority'],rows,strict=True))
        def stat(key):
            def metric(v):
                return v[key] if key in ('conv','held') else (v[key]+v['other'][key])/2
            diff=[metric(v)-metric(b) for v,b in pairs]
            return round(mean(diff),7),sum(x<0 for x in diff)
        print('DEEP_PRICES',c,base,*[stat(k) for k in ('conv','held','absolute','bias','signed')],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('make','grade','saved'))
    p.add_argument('cases',nargs='+',choices=('A','B'))
    a=p.parse_args()
    for c in a.cases:
        run(a,c)
