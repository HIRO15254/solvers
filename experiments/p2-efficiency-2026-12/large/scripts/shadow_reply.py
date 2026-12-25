"""Learn unseen responses under a uniform first choice without changing the played policy."""
from argparse import ArgumentParser
from functools import partial
import json
import os
from pathlib import Path
from time import perf_counter

import numpy as np

from bank_replay import replay
from compare import COMBOS
from first_follow import replace
from joint_export import error
from ordered_train import GAMES_TRAIN,endpoint,inputs,load,write
from policy_curve import prepare
from screen import checksum
from sync_run import trial
from train_leverage import MODES
from transfer_game import build
from transfer_scores import report


DRAWS={'D':72100,'B':72110}
POLICIES=('all','corrected','latest')


def verify(folder,n):
    base=folder/'pf-all.json'
    alt=folder/'pf-shadow.json'
    corrected=folder/'pf-corrected.json'
    oracle=folder/'oracle.json'
    initial=replace(base,alt,n,oracle)
    docs=[load(p) for p in (base,alt,corrected)]
    raw,shadow,adjusted=[prepare(doc) for doc in docs]
    err=error(adjusted[0],prepare(load(oracle))[0])
    oracle.unlink()
    total=n*(n+1)*(2*n+1)/6
    nodes={tuple(r['path']):r for r in docs[0]['nodes']}
    changed=visits=late=0
    worst=drift=0.
    start=perf_counter()
    for k,node in nodes.items():
        parent=[k[:i] for i in range(len(k)) if nodes[k[:i]]['actor']==node['actor']]
        p=raw[0][k]
        s=shadow[0][k]
        q=adjusted[0][k]
        if not parent:
            if not np.array_equal(q,p) or np.max(abs(s-1/p.shape[1]))>1e-12:
                raise ValueError('first strategy changed or shadow not uniform')
            continue
        # Recover the two sequence masses independently from exported behavioral probabilities.
        uniform=1.
        for prev in parent:
            uniform/=raw[0][prev].shape[1]
        weight=raw[1][k]*total/COMBOS
        virtual=shadow[1][k]/COMBOS
        diff=weight[:,None]*p-uniform/p.shape[1]
        if diff.min() < -1e-10:
            raise ValueError('unsupported initial plan')
        only=abs(weight-uniform)<1e-12
        if np.any(only):
            worst=max(worst,float(abs(s[only]-q[only]).max()))
            changed+=int((abs(s[only]-p[only]).max(axis=1)>1e-9).sum())
            visits+=int(only.sum())
        late+=int((weight<=n*n).sum())
        count=np.maximum(0.,diff)+n*n*virtual[:,None]*s
        denom=count.sum(axis=1)
        drift=max(drift,float(abs((denom-(weight-uniform+n*n*virtual))/np.maximum(1.,denom)).max()))
        node['probabilities']=(count/denom[:,None]).tolist()
    applied=perf_counter()-start
    if visits!=initial['initial_only'] or not 0<changed<=visits<=late or max(worst,drift,err)>1e-8:
        raise ValueError(('different realization reconstruction',visits,initial['initial_only'],changed,worst,drift,err))
    prepare(docs[0])
    latest=folder/'pf-latest.json'
    latest.write_text(json.dumps(docs[0],allow_nan=False,separators=(',',':')),encoding='utf-8')
    return dict(sha={m:checksum(folder/f'pf-{m}.json') for m in (*POLICIES,'shadow')},error=err,empty=visits,changed=changed,
                shadow_error=worst,drift=drift,late=late,apply_python=applied)


def learn(a,root,c,g,m):
    name=f'{g}-{m}'
    old=a.prior/c/name
    cfg=load(old/'trial.json')
    os.environ['SYNC_PLANES']='1'
    for k in ('SYNC_INITIAL','SYNC_MATCH'):
        os.environ.pop(k,None)
    record=trial(a.binary,root,name,cfg['seats'],cfg['steps'],cfg['boards'],cfg['eval_boards'],cfg['first'],cfg['seed'],
                 cfg['window'],'single',arm=cfg['arm'],eval_seed=cfg['eval_seed'],make_fixture=partial(build,game=GAMES_TRAIN[c]))
    folder=root/name
    if endpoint(folder,record)!=endpoint(old,cfg):
        raise ValueError('actual training or original prices changed')
    stamp,=[s for s in (folder/'stderr.log').read_text(encoding='utf-8').splitlines() if s.startswith('SHADOW_TIMING ')]
    _,seconds,apply,cells=stamp.split()
    t=verify(folder,cfg['steps'])
    t.update(seed=cfg['seed'],steps=cfg['steps'],oracle=checksum(old/'trial.json'),binary=checksum(a.binary),
             seconds=record['time']['seconds'],extra=float(seconds),apply=float(apply),bytes=8*int(cells))
    write(root/f'{name}.json',t)
    print('SHADOW_MATCH',c,name,[(k,t[k]) for k in ('extra','apply','error','empty','changed','shadow_error')],flush=True)


def grade(a,root,c):
    source=a.records/f'train-leverage-{c}.json'
    reference=load(source)
    bank=a.study/f'study69/{c}/bank'
    training=[]
    files=[]
    fixed=[]
    for g,old in zip('ab',reference['training'],strict=True):
        runs={}
        for m in MODES:
            name=f'{g}-{m}'
            t=load(root/f'{name}.json')
            if (t['binary']!=checksum(a.binary) or t['seed']!=old['seed'] or inputs(root/name)!=inputs(bank) or
                    t['oracle']!=checksum(a.prior/c/name/'trial.json') or t['sha']['all']!=old['runs'][m]['endpoint']['pf-all.json']):
                raise ValueError('different learner or continuation game')
            for k in POLICIES:
                path=root/name/f'pf-{k}.json'
                if checksum(path)!=t['sha'][k]:
                    raise ValueError('changed profile')
                if k==m=='all':
                    fixed.append(path)
                files.append(path)
            runs[m]=t
        training.append(runs)
    if a.task=='grade':
        prices=replay(a.replay,a.cache,bank,root/'prices',files,seed=DRAWS[c])
        write(root/'prices.json',prices)
    else:
        prices=load(root/'prices.json')
    if (prices['profiles']!=[checksum(f) for f in files] or prices['eval_seed']!=DRAWS[c] or
            any(prices[k]!=reference['bank'][k] for k in ('sha256','binary','threads','eval_boards'))):
        raise ValueError('unmatched bank or evaluation')
    keys=[f'{m}_{k}' for m in MODES for k in POLICIES]
    panel=report(root,GAMES_TRAIN[c],prices,modes=keys,prices_dir=root/'prices',fixed_paths=fixed)
    prices.pop('scores')
    panel.update(case=c,source=checksum(source),training=training,bank=dict(prices,seed=reference['bank']['seed']))
    write(a.records/f'shadow-reply-{c}.json',panel)
    for m,t in panel['summary'].items():
        print('SHADOW_PRICE',c,m,[round(t[k],8) for k in ('conv','held','absolute','signed','bias','other_abs','other_bias')],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','replay','cache','study','prior','records','out'):
        p.add_argument(k,type=Path)
    p.add_argument('case',choices=DRAWS)
    p.add_argument('task',choices=('a','b','grade','score'))
    a=p.parse_args()
    root=a.out/a.case
    root.mkdir(parents=True,exist_ok=True)
    if a.task in ('a','b'):
        for m in MODES if a.task=='a' else reversed(MODES):
            learn(a,root,a.case,a.task,m)
    else:
        grade(a,root,a.case)
