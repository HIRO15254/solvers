"""Scale each redistribution by first/last-pass agreement; never read grading prices to move hands."""
from argparse import ArgumentParser
import json
from math import sqrt
from pathlib import Path
from time import perf_counter

import numpy as np

from bank_replay import replay
from holdout_transfer import CASES
from joint_export import setup
from ordered_train import load,write
from policy_curve import prepare,curve
from screen import checksum
from transfer_scores import report


GAMES=('B','I','N3','N4')


def adjust(p,early,reach):
    out=p.copy()
    active=total=amount=available=0
    for j in range(1,p.shape[1]):
        for i in range(j):
            pair=p[:,i]*p[:,j]
            w=reach*pair
            u=early[:,i]-early[:,j]
            v=p[:,i]-p[:,j]
            mass=w.sum()
            u-=w@u/mass
            v-=w@v/mass
            uv=(w*u)@v
            norm=sqrt(((w*u)@u)*((w*v)@v))
            scale=min(1.,uv/norm) if norm>0 and uv>0 else 0.
            flow=.25*pair*v
            size=reach@abs(flow)
            available+=size
            amount+=scale*size
            total+=1
            active+=int(scale>0)
            out[:,i]+=scale*flow
            out[:,j]-=scale*flow
    return out,active,total,amount,available


def materialize(folder,t,dest):
    prefix=folder/f'prefix-{load(folder/"trial.json")["first"]}.json'
    pure=folder/'pf-pure.json'
    if checksum(prefix)!=t['prefix'] or checksum(pure)!=t['pure']:
        raise ValueError('changed training artifact')
    start=perf_counter()
    doc=load(pure)
    early=load(prefix)
    key=lambda r:(r['actor'],r['path'],r['actions'])
    if list(map(key,early['nodes']))!=list(map(key,doc['nodes'])):
        raise ValueError('tree mismatch')
    a,_,_=prepare(early)
    p,w,_=prepare(doc)
    ready=perf_counter()
    active=total=moved=available=0
    for row in doc['nodes']:
        k=tuple(row['path'])
        q,n,m,x,y=adjust(p[k],a[k],w[k])
        active+=n
        total+=m
        moved+=x
        available+=y
        row['probabilities']=q.tolist()
    elapsed=perf_counter()-ready
    dest.write_text(json.dumps(doc,allow_nan=False,separators=(',',':')),encoding='utf-8')
    wall=perf_counter()-start
    result,_,_=prepare(load(dest))
    reference,_,_=prepare(load(folder/'pf-both.json'))
    err=max(float(abs(w[k]@(result[k]-p[k])).max()) for k in p)
    full=max(float(abs(curve(p[k],w[k],'redistribute')-reference[k]).max()) for k in p)
    if max(err,full)>1e-10 or not 0<moved<available or not 0<active<=total:
        raise ValueError('unmatched flow, full update or invalid attenuation')
    return dict(seed=t['seed'],prefix=t['prefix'],pure=t['pure'],profile=checksum(dest),
                active=active,pairs=total,fraction=moved/available,flow_error=err,full_error=full,
                seconds=elapsed,wall=wall,save_pure=sum(t['times']['pure'].values()),next_seconds=t['next_seconds'])


def evaluate(a,c):
    old=load(a.records/'fixed-bank-cohorts.json')[c]
    if checksum(a.records/old['source'])!=old['sha256']:
        raise ValueError('control changed')
    orig=load(a.records/old['source'])
    if c in CASES:
        source=a.study/'study131'/c
        game=CASES[c][0]
        bank=source/'bank'
    else:
        source=a.study/'study108'/c
        game,bank,_=setup(a.study,c)
    root=a.study/'study140'/c
    folder=root/'prices'
    files=[root/f'{g}.json' for g in 'ab']
    if not a.saved:
        root.mkdir(parents=True)
        trials=[materialize(source/g,t,f) for g,t,f in zip('ab',orig['training'],files,strict=True)]
        write(root/'transforms.json',trials)
        print('GATE',c,[(t['seed'],round(t['fraction'],3),round(t['wall']*1000,2)) for t in trials],flush=True)
        write(root/'scores.json',replay(a.binary,a.cache,bank,folder,files,seed=orig['bank']['eval_seed']))
    trials=load(root/'transforms.json')
    r=load(root/'scores.json')
    keys=('sha256','binary','threads','eval_seed','eval_boards')
    if (any(r[k]!=orig['bank'][k] for k in keys) or r['binary']!=checksum(a.binary) or
            r['profiles']!=[checksum(f) for f in files] or r['profiles']!=[t['profile'] for t in trials] or
            any(checksum(bank/f)!=v for f,v in r['sha256'].items()) or checksum(bank/'pf-all.json')!=old['cohort']):
        raise ValueError('non-comparable grading')
    fixed=report(root,game,r,modes=('gate',),prices_dir=folder,fixed_paths=[bank/'pf-all.json']*2)
    rows=fixed['paired']['gate']
    for x,y in zip(rows,old['paired']['both'],strict=True):
        if (x['learner']!=y['learner'] or x['draw']!=y['draw'] or
                {str(k):w['classes'] for k,w in x['seat'].items()}!={k:w['classes'] for k,w in y['seat'].items()}):
            raise ValueError('different population')
    own=report(root,game,r,modes=('gate',),prices_dir=folder,fixed_paths=[source/g/'pf-original.json' for g in 'ab'])
    r.pop('scores')
    avg=fixed['summary']['gate']
    write(a.records/f'cross-pass-{c}.json',dict(case=c,training=trials,bank=r,control=old['sha256'],
              averages=avg,samples=rows,own=own['summary']['gate']))
    print('CROSS_PASS',c,[(k,*[round(v[k],6) for v in [old['summary']['all'],old['summary']['both'],avg]])
                          for k in ('conv','held','absolute','signed','bias')],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('cases',nargs='+',choices=GAMES)
    p.add_argument('--saved',action='store_true')
    args=p.parse_args()
    for c in args.cases:
        evaluate(args,c)
