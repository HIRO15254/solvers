"""Reconstruct prices with identical per-hand denominators, both on and off the training draw."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

import numpy as np
from hu_roles import COMBOS,TOTAL_COMBOS,SEATS,DRAWS,checksum,load,write,rows

COLUMNS=('mass','before','after','fresh_before','fresh_after')
WEIGHTS=np.asarray(COMBOS)/TOTAL_COMBOS


def aggregate(data,train,k,field,later):
    mass,old,new,fresh_old,fresh_new=data
    if np.any(mass<=0) or not np.isfinite(data).all():
        raise ValueError('missing mass or price')
    if not later and not (np.array_equal(old,new) and np.array_equal(fresh_old,fresh_new)):
        raise ValueError('earlier caller should not see any HU update')
    fold,call=np.asarray(train[field])[:,[0,k]].T
    error=float(np.max(np.abs(new/mass-call)))
    if not error<1e-9:
        raise ValueError(('different price from native calculation',error))
    prices=(data[1:]/mass-fold)@WEIGHTS
    before,after,other_before,other_after=map(float,prices)
    on=after-before
    off=other_after-other_before
    return dict(before=before,after=after,fresh_before=other_before,fresh_after=other_after,
                effect=on,transfer=off,extra=on-off,error=error)


def read_case(a,c,g,role):
    folder=a.study/'study185'/c/g
    source=a.records/f'hu-shadow-{c}-{g}.json'
    ref=load(source)
    trial=load(folder/'trial.json')
    log=folder/'stderr.log'
    train=folder/'training.jsonl.zst'
    if (ref['log']!=checksum(log) or ref['seed']!=role['seed'] or role['mode']!='current' or
            ref['proof']['sha256'][train.name]!=checksum(train) or ref['count']!=trial['steps']*len(role['paths'])):
        raise ValueError('unmatched instrumented run')
    expected={tuple(p['path']+[p['call']]):p for p in role['paths']}
    data={k:np.zeros((2,len(COLUMNS),169)) for k in expected}
    ticks={k:0 for k in expected}
    with log.open(encoding='utf8') as stream:
        for line in stream:
            if not line.startswith('SHADOW '):
                continue
            r=json.loads(line[7:])
            key=tuple(r['path'])
            ticks[key]+=1
            if r['iteration']!=ticks[key] or r['actor']!=expected[key]['actor']:
                raise ValueError('missing or repeated price')
            x=np.asarray([r[k] for k in COLUMNS])
            if x.shape!=(5,169) or x[0].min()<0:
                raise ValueError('inconsistent sample')
            data[key][0]+=x
            if r['iteration']>trial['steps']-trial['window']:
                data[key][1]+=x
    if set(ticks.values())!={trial['steps']}:
        raise ValueError('incomplete history')
    books={tuple(r['path']):r for r in rows(train)}
    result=[]
    for key,p in expected.items():
        train_row=books[key[:-1]]
        v=dict(path=p['path'],actor=p['actor'],other=p['other'])
        for slot,name in enumerate(('all','recent')):
            x=aggregate(data[key][slot],train_row,p['action'],name+'_ev',p['later'])
            x['gap']=mean(p['bank'])-x['after']
            x['residual']=mean(p['bank'])-x['before']
            if abs(x['after']-p[name])>1e-9 or abs(x['residual']-x['effect']-x['gap'])>1e-10:
                raise ValueError('wrong baseline or decomposition')
            v[name]=x
        result.append(v)
        if p['later']:
            print(c,g,SEATS[p['actor']],SEATS[p['other']],p['raises'],'gap / effect / fresh effect / extra / residual',
                  [round(v['all'][k],6) for k in ('gap','effect','transfer','extra','residual')])
    return dict(source=checksum(source),seed=role['seed'],paths=result)


def analyze(a,c):
    roles=a.records/f'hu-roles-{c}.json'
    cases=load(roles)['results']
    result=dict(source=checksum(roles),cases=[read_case(a,c,g,cases[i]) for g,i in zip('ab',(0,2),strict=True)])
    dest=a.records/f'hu-shadow-price-{c}.json'
    if a.stage=='check':
        if load(dest)!=result:
            raise ValueError('changed differential analysis')
    else:
        write(dest,result)
    print('MAX ERROR',c,max(p[k]['error'] for r in result['cases'] for p in r['paths'] for k in ('all','recent')))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('study',type=Path)
    p.add_argument('records',type=Path)
    p.add_argument('stage',choices=('collect','check'))
    p.add_argument('cases',nargs='+',choices=DRAWS)
    a=p.parse_args()
    for c in a.cases:
        analyze(a,c)
