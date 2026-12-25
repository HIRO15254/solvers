"""Compare exchange, matched response + redistribution, and their composition on identical training."""
from argparse import ArgumentParser
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from action_inversions import COUNT,SEEDS,improve
from action_inversions_report import oracle
from bank_replay import replay
from joint_export import setup
from ordered_report import validate
from ordered_train import inputs,load,write
from policy_curve import prepare,transform
from reduced_reply import propose
from screen import checksum
from shadow_reply import DRAWS
from sync_report import rows
from transfer_scores import report


CASES=(*SEEDS,*DRAWS)
ORDER=('all','swap','joint','overlay')


def sources(study,records,c,g):
    if c in SEEDS:
        return study/f'study123/{c}/{g}',records/f'action-inversions-{c}.json'
    return study/f'study121/{c}/{g}-all',records/f'shadow-reply-{c}.json'


def swap(doc,signals):
    nodes={tuple(r['path']):r for r in doc['nodes']}
    tasks=[]
    for key,v in signals.items():
        if len(v['actions'])<2 or any(nodes[key[:i]]['actor']==v['actor'] for i in range(len(key))):
            continue
        node=nodes[key]
        if (node['actions'],node['actor'])!=(v['actions'],v['actor']):
            raise ValueError('changed decision')
        tasks.append((node,v))
    start=perf_counter()
    checks=[]
    for node,v in tasks:
        p=np.array(node['probabilities'])
        tail=np.array(v['recent_regret'])
        q,n=improve(p,np.array(v['all_regret'])-tail,tail)
        node['probabilities']=q.tolist()
        checks.append((p,q,v,n))
    extra=perf_counter()-start
    err=drift=0.
    total=0.
    for p,q,v,n in checks:
        ref,edges=oracle(p,v)
        if edges!=n or np.min(q/p)<.5-1e-9:
            raise ValueError('different graph or probability bound')
        err=max(err,float(abs(q-ref).max()))
        drift=max(drift,float(abs(COUNT@(p-q)).max()))
        total+=float(COUNT@abs(q-p).sum(axis=1))/2
    if err>1e-12 or drift>1e-10 or total<=0:
        raise ValueError('different transfers or imbalance')
    return dict(seconds=extra,oracle=err,drift=drift,combos=total,nodes=len(tasks))


def store(doc,path):
    path.write_text(json.dumps(doc,separators=(',',':'),allow_nan=False),encoding='utf-8')
    return checksum(path)


def compose(folder,root,g,prior):
    cfg=load(folder/'trial.json')
    src=folder/'pf-all.json'
    hist=folder/'training.jsonl.zst'
    pure=root/f'{g}-pure.json'
    signals={tuple(v['path']):v for v in rows(hist)}
    hashes={'all':checksum(src)}
    doc=load(src)
    direct=swap(doc,signals)
    hashes['swap']=store(doc,root/f'{g}-swap.json')
    if prior and prior!=hashes['swap']:
        raise ValueError('did not reproduce the original standalone exchange')
    before,_,_=prepare(load(src))
    changed,_,_=prepare(doc)
    response=propose(folder,cfg['steps'],[pure],['pure'])['pure']
    base=load(pure)
    redistribution=transform(base,'redistribute')
    hashes['joint']=store(base,root/f'{g}-joint.json')
    p,_,_=prepare(base)
    layered=swap(base,signals)
    q,_,_=prepare(base)
    if not layered['nodes']==direct['nodes'] or len(before)!=len(q):
        raise ValueError('different menu')
    error=0.
    for k in before:
        node=signals.get(k)
        eligible=node and all(signals[k[:i]]['actor']!=node['actor'] for i in range(len(k)))
        if not eligible and (not np.array_equal(p[k],q[k]) or not np.array_equal(before[k],changed[k])):
            raise ValueError('changed later decision')
        if eligible:
            error=max(error,float(abs(COUNT@(before[k]-q[k])).max()))
    if error>1e-10:
        raise ValueError('combined adjustment changed first-decision action totals')
    hashes['overlay']=store(base,root/f'{g}-overlay.json')
    print('OVERLAY_POLICY',folder,cfg['seed'],layered['nodes'],round(direct['combos'],3),round(layered['combos'],3),error,flush=True)
    return dict(seed=cfg['seed'],steps=cfg['steps'],seconds=cfg['time']['seconds'],history=checksum(hist),pure=response,
                redistribution=redistribution,swap=direct,overlay=layered,mass=error,profiles=hashes)


def main(a):
    c=a.case
    root=a.out/c
    root.mkdir(parents=True,exist_ok=True)
    game,bank,_=setup(a.study,c)
    ref=sources(a.study,a.records,c,'a')[1]
    orig=load(ref)
    if orig['case']!=c or orig['bank']['binary']!=checksum(a.replay):
        raise ValueError('wrong source or replay binary')
    old=c in SEEDS
    draw=SEEDS[c][1] if old else DRAWS[c]
    labels=ORDER[2:] if old else ORDER[1:]
    files=[]
    fixed=[]
    runs=[]
    for g,t in zip('ab',orig['training'],strict=True):
        folder=sources(a.study,a.records,c,g)[0]
        path=root/f'{g}.json'
        if inputs(folder)!=inputs(bank):
            raise ValueError('different game')
        if a.task=='prepare':
            write(path,compose(folder,root,g,t['profiles']['both'] if old else None))
        rec=load(path)
        fixed.append(folder/'pf-all.json')
        digest=t['profiles']['all'] if old else t['all']['sha']['all']
        if not (rec['profiles']['all']==checksum(fixed[-1])==digest and rec['history']==checksum(folder/'training.jsonl.zst') and
                rec['seed']==(t if old else t['all'])['seed']):
            raise ValueError('different training run')
        if old and (rec['history']!=t['history'] or rec['profiles']['swap']!=t['profiles']['both']):
            raise ValueError('standalone exchange differed')
        for mode in ORDER[1:]:
            pf=root/f'{g}-{mode}.json'
            if rec['profiles'][mode]!=checksum(pf):
                raise ValueError('altered candidate')
            if mode in labels:
                files.append(pf)
        runs.append(rec)
    if a.task=='prepare':
        return
    if a.task=='grade':
        r=replay(a.replay,a.cache,bank,root/'prices',files,seed=draw)
        write(root/'prices.json',r)
    else:
        r=load(root/'prices.json')
    if (r['profiles']!=[checksum(f) for f in files] or r['eval_seed']!=draw or
            any(r[k]!=orig['bank'][k] for k in ('sha256','eval_boards','threads','binary','eval_seed'))):
        raise ValueError('different grading conditions')
    z=report(root,game,r,modes=labels,prices_dir=root/'prices',fixed_paths=fixed)
    # JSON archive seat IDs are object keys. Normalize new seats before comparing cohorts.
    for panel in z['paired'].values():
        for row in panel:
            for v in (row,row['other']):
                v['seat']={str(s):data for s,data in v['seat'].items()}
    for key in ('paired','summary'):
        z[key]['all']=orig[key]['all' if old else 'all_all']
        if old:
            z[key]['swap']=orig[key]['both']
    r.pop('scores')
    z.update(case=c,source=checksum(ref),training=runs,bank=dict(r,seed=orig['bank']['seed']))
    validate(z,draw)
    write(a.records/f'overlay-inversions-{c}.json',z)
    for m in ORDER:
        print('OVERLAY_PRICE',c,m,[round(z['summary'][m][k],8) for k in ('conv','held','absolute','signed','bias','other_abs','other_bias')],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('replay','cache','study','records','out'):
        p.add_argument(k,type=Path)
    p.add_argument('case',choices=CASES)
    p.add_argument('task',choices=('prepare','grade','score'))
    main(p.parse_args())
