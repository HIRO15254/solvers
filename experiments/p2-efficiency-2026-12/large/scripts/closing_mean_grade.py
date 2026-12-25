"""Score strategy changes and separate the BB seat's own value from the BR benchmark."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

import numpy as np

from closing_live_grade import cohort, compact, delta, price_rows, score, select, verify
from closing_mean import CASES, MODES, PERIODS, WEIGHT, checksum, load, setup, strategies, write
from sync_report import rows


FIELDS=('conv','held','bb','absolute','bias','signed','loss')


def seat_value(run,i,draw):
    s,=[v['eval']['seats'][2] for v in run['scores'] if v['name']==f'control{i}-all' and v['seed']==draw]
    verify(s['best_response']-s['value'],s['gain'])
    return dict(value=s['value'],best=s['best_response'])


def book(file,record,stats):
    if checksum(file)!=record['file']:
        raise ValueError('wrong price record')
    targets={tuple(v['path']) for v in stats}
    upstream={k[:j] for k in targets for j in range(len(k))}
    wanted=upstream|targets
    data={tuple(r['path']):r for r in rows(file) if tuple(r['path']) in wanted}
    if data.keys()!=wanted or any(data[k]['actor']!=2 or not all(data[k]['ev']) for k in targets):
        raise ValueError('incomplete BB book')
    return data


def changes(base,other):
    result=[]
    for k in base:
        x,y=base[k],other[k]
        if x['actions']!=y['actions'] or x['actor']!=y['actor']:
            raise ValueError('changed decision')
        p,q=[np.asarray(r['probabilities']) for r in (x,y)]
        if x['actor']!=2:
            if not np.array_equal(p,q):
                raise ValueError('incoming strategy changed')
            continue
        a,b=[np.asarray(r['ev']) for r in (x,y)]
        if np.max(abs(p[:,2:]-q[:,2:]))>1e-14:
            raise ValueError('raise changed')
        # These are conditional on the decision, not root contributions.
        w=WEIGHT*np.asarray(x['reach'])
        w/=w.sum()
        direct=w@((q[:,1]-p[:,1])*(a[:,1]-a[:,0]))
        price=w@((q*(b-a)).sum(axis=1))
        # The evaluator's accumulated class weights are not the upstream policy.
        v=WEIGHT*np.asarray(y['reach'])
        v/=v.sum()
        updated=(q*b).sum(axis=1)
        weight=(v-w)@updated
        net=v@updated-w@(p*a).sum(axis=1)
        verify(direct+price+weight,net)
        result.append(dict(path=list(k),direct=float(direct),price=float(price),weight=float(weight),net=float(net)))
    return result


def collect(a,c,previous):
    game,_,_=setup(a.study,c)
    root=a.study/f'study208/{c}'
    old=a.study/f'study207/{c}'
    bank=a.study/f'study152/{c}/bank'
    pf=strategies(a.study,c)
    ref=load(bank/'trial.json')
    live=load(old/'prices.json')
    prices=load(root/'prices.json')
    if (any(prices[k]!=live[k] for k in ('binary','threads','eval_seed','eval_boards','sha256')) or
            prices['profiles']!=[checksum(root/f'{t}-{g}-{m}.json') for t in PERIODS for g in 'ab' for m in MODES]):
        raise ValueError('changed holdout')
    timing=load(root/'timings.json')
    fixed=select(bank,game)
    for idx,stats in enumerate(timing):
        g,t=stats['g'],stats['t']
        r,=[r for r in previous if r['code']==c and r['training']['g']==g and r['t']==t]
        groups={'own':cohort(pf[t,g,'all'],f'raise-to:{game.opening}'),'old':fixed}
        draws=[]
        for pair in r['draws']:
            stamp=pair['draw']
            panel={}
            for tag,run,folder,i in [('full',ref,bank,list(pf).index((t,g,'full'))),('joint',live,old/'prices',idx*2+1),
                                     *((m,prices,root/'prices',idx*2+offset) for offset,m in enumerate(MODES))]:
                file=folder/f'control{i}-all-{stamp}.jsonl.zst'
                if tag in MODES:
                    trial=score(run,folder,i,stamp,groups,game)
                    entry=compact(trial,price_rows(file),groups)
                else:
                    entry=pair['arms'][tag].copy()
                entry.update(seat_value(run,i,stamp))
                verify(entry['best']-entry['value'],entry['bb'])
                current=book(file,entry,stats['stats'])
                if tag=='full':
                    base=current
                entry['bbNodes']=changes(base,current)
                panel[tag]=entry
            draws.append(dict(draw=stamp,arms=panel))
        yield dict(code=c,t=t,seed=r['seed'],stats=stats['stats'],draws=draws)


def describe(data):
    for t in PERIODS:
        sample=[r for r in data if r['t']==t]
        for arm,base in [('joint','matched'),('average','full'),('joint','average'),('joint','full')]:
            for group in ('own','old'):
                cols=list(zip(*(delta(r,arm,base,group) for r in sample),strict=True))
                print(t,arm,base,group,[sum(v<0 for v in k) for k in cols],[round(mean(k),7) for k in cols])


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('study',type=Path)
    p.add_argument('records',type=Path)
    p.add_argument('--check',action='store_true')
    a=p.parse_args()
    previous=load(a.records/'closing-live.json')['records']
    data=[v for c in CASES for v in collect(a,c,previous)]
    out=a.records/'closing-mean.json'
    if a.check:
        if load(out)!=data:
            raise ValueError('mismatched report')
    else:
        write(out,data)
    describe(data)
