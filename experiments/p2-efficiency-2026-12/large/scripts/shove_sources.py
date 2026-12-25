"""Shapley decomposition of a BB jam rate on disjoint cards, not a payoff test.

Integrate the derivative of every history probability along the line between
policies. Gauss-Legendre needs ceil(depth/2) points for a degree depth-1
polynomial. Sampling is only over the dealt hands, including prior folds.
"""
from argparse import ArgumentParser
from collections import defaultdict
import json
from math import comb
from pathlib import Path
import numpy as np

from closing_showdown import estimate
from compare import COMBOS
from first_response import stream
from screen import checksum


def combos():
    masks=[];labels=[]
    for a in range(52):
        for b in range(a):
            x,y=a//4,b//4
            labels.append(13*y+x if a%4==b%4 else 13*x+y)
            masks.append((1<<a)|(1<<b))
    if not np.array_equal(np.bincount(labels),COMBOS):
        raise ValueError('invalid combo convention')
    return np.asarray(masks,dtype=np.uint64),np.asarray(labels)


MASKS,LABELS=combos()


def integrate(a,b,rule):
    # a,b have already been divided by the per-action envelope.
    change=b-a
    effects=np.zeros_like(a)
    for t,weight in rule:
        m=(1-t)*a+t*b
        prefix=np.cumprod(m,axis=0)
        suffix=np.cumprod(m[::-1],axis=0)[::-1]
        values=change*weight
        values[1:]*=prefix[:-1]
        values[:-1]*=suffix[1:]
        effects+=values
    left=np.prod(a,axis=0)
    right=np.prod(b,axis=0)
    if not np.allclose(effects.sum(axis=0),right-left,atol=2e-13,rtol=2e-13):
        raise ValueError('decision effects do not telescope')
    return np.vstack((left,right,effects))


def rules(depth):
    points,weights=np.polynomial.legendre.leggauss((depth+1)//2)
    return list(zip((1+points)/2,weights/2,strict=True))


def samples(a,b,actors,seats,n,rng,rule):
    envelope=np.maximum(a,b)
    group=np.ones((seats,169))
    for seat,row in zip(actors,envelope,strict=True):
        group[seat]*=row
    out=np.zeros((len(actors)+2,40))
    if np.any(group.max(axis=1)==0):
        return out
    # Each accepted proposal contributes an unbiased weight. Never replace
    # an overlapping seat in an already sampled hand, or normalize by accepts.
    used=np.zeros(n,dtype=np.uint64)
    ok=np.ones(n,dtype=bool)
    hands=np.empty((seats,n),dtype=int)
    scale=1.
    for seat,g in enumerate(group):
        cdf=np.cumsum(g[LABELS])
        ids=np.searchsorted(cdf,np.minimum(rng.random(n)*cdf[-1],np.nextafter(cdf[-1],0.)),side='right')
        hands[seat]=LABELS[ids]
        ok&=(used&MASKS[ids])==0
        used|=MASKS[ids]
        scale*=cdf[-1]/comb(52-2*seat,2)
    slots=np.flatnonzero(ok)
    idx=np.arange(len(actors))[:,None],hands[:,slots][actors]
    den=envelope[idx]
    if np.any(den<=0):
        raise ValueError('zero-density draw')
    result=integrate(a[idx]/den,b[idx]/den,rule)
    for row,values in zip(out,result,strict=True):
        row[:]=np.bincount(slots%40,values,minlength=40)*scale*(40/n)
    return out


def decisions(path,seats,stack):
    jam=f'raise-to:{stack-1}:all-in'
    roots=[tuple(n['path'])+(jam,) for n in stream(path) if n['actor']==2 and 'fold' in n['actions'] and
           jam in n['actions'] and n['path'].count('fold')==seats-3]
    if not roots or len(set(roots))!=len(roots):
        raise ValueError('missing or duplicate BB jam')
    return roots


def group_key(h,actors):
    raises=[j for j,k in enumerate(h) if k.startswith('raise-to:')]
    if len(raises)>2 and actors[raises[1]]==2:
        return 'BB squeeze: flat then 4bet' if any(s.startswith('call:') for s in h[raises[1]+1:raises[2]]) else 'BB squeeze: immediate 4bet'
    return 'other'


def split(h,actors,j):
    if j==len(h)-1:
        return 'BB shove'
    prev=[i for i,s in enumerate(h[:j]) if s.startswith('raise-to:')]
    if not prev:
        return 'unopened'
    if len(prev)==1:
        if actors[j]==2 and h[j].startswith('raise-to:'):
            return 'BB squeeze'
        return 'facing open'
    role='opener' if actors[j]==actors[prev[0]] else 'caller' if any(
        actor==actors[j] and s.startswith('call:') for actor,s in zip(actors[:j],h[:j])) else 'other'
    return ('vs 3bet' if len(prev)==2 else 'vs 4bet+')+': '+role+': '+h[j].split(':')[0]


def analyze(left,right,seats,stack,n,seed):
    if seats not in range(3,10) or stack<40 or n<=0 or n%40:
        raise ValueError('need 3-9 seats, stack >= 40 and a positive multiple of 40 attempts')
    paths=decisions(left,seats,stack)
    if paths!=decisions(right,seats,stack):
        raise ValueError('different target decisions')
    needed={h[:j]for h in paths for j in range(len(h))}
    data=[]
    for path in (left,right):
        rows={}
        for r in stream(path):
            key=tuple(r['path'])
            if key in needed:
                a=np.asarray(r['probabilities'])
                if (key in rows or a.shape!=(169,len(r['actions'])) or not np.isfinite(a).all() or
                    np.min(a)<0 or abs(a.sum(axis=1)-1).max()>1e-9 or r['actor'] not in range(seats)):
                    raise ValueError('invalid node')
                rows[key]=(r['actor'],r['actions'],a)
        if rows.keys()!=needed:
            raise ValueError('missing ancestor')
        data.append(rows)
    if any(data[0][h][:2]!=data[1][h][:2] for h in needed):
        raise ValueError('different actor or order')
    rng=np.random.default_rng(seed)
    totals=defaultdict(lambda:defaultdict(lambda:np.zeros(40)))
    rs={d:rules(d)for d in set(map(len,paths))}
    for h in paths:
        keys=[h[:j]for j in range(len(h))]
        actors=[data[0][k][0]for k in keys]
        a,b=[np.stack([t[k][2][:,t[k][1].index(s)] for k,s in zip(keys,h,strict=True)])for t in data]
        r=samples(a,b,actors,seats,n,rng,rs[len(h)])*1e6
        for name in ('all',group_key(h,actors)):
            doc=totals[name]
            doc['left']+=r[0];doc['right']+=r[1];doc['change']+=r[1]-r[0]
            for j,row in enumerate(r[2:]):
                doc[split(h,actors,j)]+=row
    for doc in totals.values():
        if not np.allclose(doc['change'],sum(v for k,v in doc.items() if k not in ('left','right','change')),rtol=1e-11,atol=1e-9):
            raise ValueError('group total differs')
    return dict(left=checksum(left),right=checksum(right),seats=seats,stack=stack,histories=len(paths),seed=seed,
                samples=n,unit='per million hands',groups={k:{s:estimate(v)for s,v in d.items()} for k,d in totals.items()})


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for key in ['left','right','out']:
        p.add_argument(key,type=Path)
    p.add_argument('--seats',type=int,required=True)
    p.add_argument('--stack',type=int,default=150)
    p.add_argument('--seed',type=int,default=161007)
    p.add_argument('--samples',type=int,default=16000)
    a=p.parse_args()
    doc=analyze(a.left,a.right,a.seats,a.stack,a.samples,a.seed)
    with a.out.open('x',encoding='utf8') as f:
        json.dump(doc,f,indent=2,allow_nan=False);f.write('\n')
    print('JAM_DELTA',a.out.name,[(k,round(v[0],3),round(v[1],3))for k,v in doc['groups']['all'].items()])
