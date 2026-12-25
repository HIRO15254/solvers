"""Compare reach-adaptive PF export with the same moved mass from ordinary sharpening."""
from argparse import ArgumentParser
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from bank_replay import replay
from compare import COMBOS
from joint_export import setup
from ordered_train import inputs,load,write
from policy_curve import prepare
from screen import checksum
from transfer_scores import report


DRAWS={'B':71700,'I':71710,'A':71720,'F':71730}
MODES=('all','both','equal','support')


def centered(p,w,score):
    delta=np.zeros_like(p)
    for j in range(1,p.shape[1]):
        for i in range(j):
            mix=p[:,i]*p[:,j]
            mass=w*mix
            v=score[:,i]-score[:,j]
            d=mix*(v-(mass@v)/mass.sum())
            delta[:,i]+=d
            delta[:,j]-=d
    return delta


def emit(src,ref,root,g):
    original=src/'pf-original.json'
    both=src/'pf-both.json'
    if checksum(original)!=ref['profiles']['all'] or checksum(both)!=ref['profiles']['both']:
        raise ValueError('different training')
    n=ref['steps']
    total=n*(n+1)*(2*n+1)/6
    base,mass,_=prepare(load(original))
    copies=[load(both),load(both)]
    pol,weight,_=prepare(copies[0])
    if base.keys()!=pol.keys():
        raise ValueError('different trees')
    buckets={}
    actors={tuple(r['path']):r['actor'] for r in copies[0]['nodes']}
    limits=0
    size=error=drift=0.
    start=perf_counter()
    for r,s in zip(*(doc['nodes'] for doc in copies),strict=True):
        path=tuple(r['path'])
        who=r['actor']
        prior=[path[:i] for i in range(len(path)) if actors[path[:i]]==who]
        kind='return' if prior else 'first'
        if len(r['actions'])==1:
            continue
        stats=buckets.setdefault(kind,dict(nodes=0,entries=0,initial=0,small=0,own=0.,early=0.,support=0.,equal=0.,moved=0.))
        p=pol[path]
        w=weight[path]
        raw=base[path]
        own=mass[path]/COMBOS
        count=total*own[:,None]*raw
        # Exactly one uniform policy at t=1 contributes through every prior action by this seat.
        init=1./p.shape[1]
        for prev in prior:
            init/=base[prev].shape[1]
        small=count<=n*n
        if count.min()<init-1e-9:
            raise ValueError('initial realization mass missing')
        stats['nodes']+=1
        stats['entries']+=p.size
        stats['initial']+=int((abs(count-init)<1e-10).sum())
        stats['small']+=int(small.sum())
        stats['own']+=float(mass[path].sum())
        stats['early']+=float(np.sum(mass[path][:,None]*raw*small))
        # Use the original realization counts, not the already corrected probabilities.
        x=count/(n*n)
        candidate=centered(p,w,x/(1+x))
        control=centered(p,w,p)
        def volume(d):
            return float(w@np.abs(d).sum(axis=1))*.5
        f,h=volume(candidate),volume(control)
        goal=min(.4*f,.49*h)
        limits+=int(.4*f>.49*h)
        if goal<=1e-14:
            continue
        moved=[]
        for dst,key,d,mag in ((r,'equal',control,h),(s,'support',candidate,f)):
            q=p+(goal/mag)*d
            if not np.isfinite(q).all() or np.min(q)<=0 or np.max(abs(q.sum(axis=1)-1))>1e-12:
                raise ValueError('invalid PF')
            diff=q-p
            moved.append(volume(diff))
            stats[key]+=float(w@np.maximum(-diff*small,0).sum(axis=1))
            drift=max(drift,float(np.abs(w@diff).max()))
            dst['probabilities']=q.tolist()
        error=max(error,abs(moved[0]-moved[1]))
        size+=goal
        stats['moved']+=goal
    secs=perf_counter()-start
    if size<=0 or max(drift,error)>1e-10:
        raise ValueError('unequal or empty movement')
    files=[original,both]
    for doc,mode in zip(copies,MODES[2:],strict=True):
        f=root/f'{g}-{mode}.json'
        f.write_text(json.dumps(doc,allow_nan=False,separators=(',',':')),encoding='utf-8')
        files.append(f)
    meta=dict(seed=ref['seed'],steps=n,seconds=secs,drift=drift,error=error,limits=limits,stats=buckets,sha=[checksum(f) for f in files])
    print('SUPPORT',ref['seed'],round(secs,5),limits,[(k,t['nodes'],round(t['initial']/t['entries'],4),round(t['early']/t['own'],4),
                                                       round(t['equal']/t['moved'],4),round(t['support']/t['moved'],4)) for k,t in buckets.items()],flush=True)
    return meta,files


def run(a):
    c=a.case
    game,bank,_=setup(a.study,c)
    ref=a.records/f'joint-export-{c}.json'
    data=load(ref)
    root=a.out/c
    root.mkdir(parents=True,exist_ok=True)
    files=[]
    training=[]
    fixed=[]
    for g,t in zip('ab',data['training'],strict=True):
        src=a.joint/c/g
        if inputs(src)!=inputs(bank):
            raise ValueError('different game')
        if a.task=='make':
            meta,paths=emit(src,t,root,g)
            write(root/f'{g}.json',meta)
        else:
            meta=load(root/f'{g}.json')
            paths=[src/'pf-original.json',src/'pf-both.json',root/f'{g}-equal.json',root/f'{g}-support.json']
            if [checksum(p) for p in paths]!=meta['sha'] or meta['sha'][:2]!=[t['profiles'][m] for m in MODES[:2]] or t['seed']!=meta['seed']:
                raise ValueError('different profiles')
        training.append(meta)
        files.extend(paths)
        fixed.append(paths[0])
    if a.task=='make':
        return
    seed=load(bank/'trial.json')['seed']
    if len({seed,DRAWS[c],DRAWS[c]+1,*(t['seed'] for t in training)})!=5:
        raise ValueError('overlapping seeds')
    if a.task=='grade':
        prices=replay(a.binary,a.cache,bank,root/'prices',files,seed=DRAWS[c])
        write(root/'prices.json',prices)
    else:
        prices=load(root/'prices.json')
    if (any(prices[k]!=data['bank'][k] for k in ('binary','sha256','threads','eval_boards')) or
            prices['profiles']!=[checksum(p) for p in files] or prices['eval_seed']!=DRAWS[c]):
        raise ValueError('different bank or scoring order')
    out=report(root,game,prices,modes=MODES,prices_dir=root/'prices',fixed_paths=fixed)
    prices.pop('scores')
    out.update(case=c,training=training,source=checksum(ref),bank=dict(prices,seed=seed))
    write(a.records/f'support-curve-{c}.json',out)
    print('SUPPORT_EVAL',c,[[round(t[f],7) for f in ('conv','held','absolute','signed','bias','other_abs','other_bias')] for t in out['summary'].values()],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for name in ('binary','cache','study','joint','records','out'):
        p.add_argument(name,type=Path)
    p.add_argument('case',choices=DRAWS)
    p.add_argument('task',choices=('make','grade','score'))
    run(p.parse_args())
