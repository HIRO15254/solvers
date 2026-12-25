"""Multiply the pending correction mass by average own reach; contrast a uniform reduction of prior flows."""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np

from mature_parts import CASES,checksum,load,prepare,score,write
from reply_match import balance


PARTS=('scaled','uniform')


def flow(p,w,doc):
    q=prepare(doc)[0]
    if p.keys()!=q.keys():
        raise ValueError('different game')
    peak=drift=amount=0.
    for k,v in p.items():
        change=q[k]-v
        if not np.isfinite(q[k]).all() or q[k].min()<0 or abs(q[k].sum(axis=1)-1).max()>1e-12:
            raise ValueError('invalid action distribution')
        drift=max(drift,float(abs(w[k]@change).max()))
        moved=abs(change).sum(axis=1)*.5
        peak=max(peak,float(moved.max()))
        amount+=float(w[k]@moved)
    if drift>1e-10 or amount<=0:
        raise ValueError('unmatched exchange')
    return dict(peak=peak,drift=drift,total=amount)


def make(a,c,g,root):
    folder=a.study/'study151'/c/g
    source=folder/'pf-all.json'
    ref=a.records/f'long-next-{c}-{g}.json'
    t=load(ref)
    n=t['steps']
    before=load(a.records/f'mature-parts-{c}.json')['ab'.index(g)]
    prev=a.study/'study153'/c/f'{g}-balance.json'
    if (n!=240 or checksum(prev)!=before['balance'] or before['source']!=checksum(ref) or
            checksum(source)!=t['profiles']['following']):
        raise ValueError('changed inputs')
    total=(n+1)*(n+2)*(2*n+3)/6
    rate=4*n*n/(total+4*n*n)
    scaled,uniform=[root/f'{g}-{k}.json' for k in PARTS]
    start=perf_counter()
    current=load(folder/'pf-live.json')
    doc=load(source)
    live={tuple(x['path']):x for x in current['nodes']}
    p,w,_=prepare(doc)
    seen={}
    for node in sorted(doc['nodes'],key=lambda x:len(x['path'])):
        key=tuple(node['path'])
        mask=seen[key[:-1]] if key else 0
        seat=1<<node['actor']
        seen[key]=mask|seat
        if not mask&seat or len(node['actions'])<2 or sum(a.startswith('raise-to:') for a in key)>2:
            continue
        if any(node[k]!=live[key][k] for k in ('actor','actions')):
            raise ValueError('changed live strategy tree')
        now=np.asarray(live[key]['probabilities'])
        ok=(now>0).sum(axis=1)==1
        q=p[key].copy()
        q[ok]+=rate*(now[ok]-q[ok])
        node['probabilities']=q.tolist()
    with TemporaryDirectory(dir=root) as tmp:
        raw=Path(tmp)/'proposal.json'
        write(raw,doc)
        stats=balance(source,raw,scaled,False)
    seconds=perf_counter()-start
    new=load(scaled)
    fixed=load(prev)
    prior=flow(p,w,fixed)
    adjusted=flow(p,w,new)
    factor=adjusted['total']/prior['total']
    if (abs(stats['retained']-adjusted['total'])>1e-10 or adjusted['peak']>rate+1e-12 or not 0<factor<=1 or
            abs(prior['total']-before['check']['paired'])>1e-10):
        raise ValueError('incorrect correction weights')
    for node in fixed['nodes']:
        key=tuple(node['path'])
        prev_mask=seen[key[:-1]] if key else 0
        v=p[key]
        q=np.asarray(node['probabilities'])
        node['probabilities']=(v+factor*(q-v)).tolist()
        if not prev_mask&(1<<node['actor']) and (v!=q).any():
            raise ValueError('unexpected control action')
    write(uniform,fixed)
    control=flow(p,w,fixed)
    if abs(control['total']-adjusted['total'])>1e-10 or abs(control['peak']-prior['peak']*factor)>1e-12:
        raise ValueError('not a matched total')
    print('SCALED_FLOW',c,g,rate,prior,adjusted,control,seconds,flush=True)
    return dict(source=checksum(ref),learner=g,seed=t['seed'],scaled=checksum(scaled),uniform=checksum(uniform),
                previous=before['balance'],rate=rate,factor=factor,seconds=seconds,prior=prior,adjusted=adjusted,control=control)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('make','grade','saved'))
    p.add_argument('cases',nargs='+',choices=CASES)
    a=p.parse_args()
    for c in a.cases:
        root=a.study/'study155'/c
        if a.stage=='make':
            root.mkdir(parents=True)
            write(a.records/f'scaled-parts-{c}.json',[make(a,c,g,root) for g in 'ab'])
        else:
            score(a,c,root,'scaled',PARTS)
