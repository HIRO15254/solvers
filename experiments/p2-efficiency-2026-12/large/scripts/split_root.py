"""Use a short prefix of the same learner to split the realization average into disjoint windows."""
from argparse import ArgumentParser
from pathlib import Path
from time import perf_counter

import numpy as np

from compare import COMBOS
from mature_parts import CASES,checksum,load,prepare,score,write


PARTS=('root','suffix')


def mass(n):
    return n*(n+1)*(2*n+1)/6


def make(a,c,g,root):
    fp=a.records/f'long-next-{c}-{g}.json'
    old=a.records/f'full-next-{c}-{g}.json'
    sources=[a.study/f'study{n}'/c/g for n in (150,151)]
    early,late=[load(s/'trial.json') for s in sources]
    before,after=load(old),load(fp)
    if (after['source']!=checksum(old) or (early['steps'],late['steps'])!=(81,241) or
            any(early[k]!=late[k] for k in ('prefix','first','seed','seats','arm','boards','binary','threads')) or
            checksum(sources[0]/'frozen-tables.bin')!=after['frozen'] or
            any(checksum(f/'pf-all.json')!=v['profiles']['following'] for f,v in zip(sources,(before,after),strict=True))):
        raise ValueError('not a coupled training pair')
    return _split(sources,root,c,g,early['steps'],late['steps'],after['seed'],checksum(fp))


def _split(sources,root,c,g,first,last,seed,source):
    fraction=mass(first)/mass(last)
    start=perf_counter()
    left,right=[load(s/'pf-all.json') for s in sources]
    p,u,_=prepare(left)
    r,w,_=prepare(right)
    if p.keys()!=r.keys():
        raise ValueError('changed game')
    zero=sparse=total=0
    max_error=diff=0.
    for node,tail in zip(right['nodes'],left['nodes'],strict=True):
        if any(node[k]!=tail[k] for k in ('actor','actions','path')):
            raise ValueError('changed decision')
        key=tuple(node['path'])
        a1=fraction*u[key][:,None]
        a2=w[key][:,None]
        avail=a2*r[key]
        used=a1*p[key]
        # Exact zero suffixes inherit the full conditional only where the suffix cannot reach the node.
        raw=avail-used
        tol=64*np.finfo(float).eps*np.maximum(avail,used)
        if (raw < -tol).any():
            raise ValueError('negative suffix mass outside roundoff')
        raw[abs(raw)<=tol]=0.
        m=raw.sum(axis=1,keepdims=True)
        q=np.divide(raw,m,out=r[key].copy(),where=m>0)
        beta=a1/(a1+m)
        proposal=(beta*np.sqrt(p[key])+(1-beta)*np.sqrt(q))**2
        proposal/=proposal.sum(axis=1,keepdims=True)
        error=abs(beta*p[key]+(1-beta)*q-r[key]).max()
        max_error=max(max_error,float(error))
        diff=max(diff,float(abs(proposal-r[key]).max()))
        zero+=int((m==0).sum())
        sparse+=int(((m[:,0]>0)&(q.min(axis=1)==0)).sum())
        total+=len(m)
        node['probabilities']=proposal.tolist()
        tail['probabilities']=q.tolist()
    combined=root/f'{g}-root.json'
    suffix=root/f'{g}-suffix.json'
    write(combined,right)
    seconds=perf_counter()-start
    write(suffix,left)
    prepare(right)
    # Independently propagate actual probabilities of the suffix policy, including zero-reach branches.
    prior={():{}}
    joint_error=0.
    for n in sorted(left['nodes'],key=lambda x:len(x['path'])):
        path=tuple(n['path'])
        actor=n['actor']
        state=prior.pop(path)
        q=np.asarray(n['probabilities'])
        if not np.isfinite(q).all() or q.min()<0 or abs(q.sum(axis=1)-1).max()>1e-12:
            raise ValueError('invalid suffix policy')
        seq=state.get(actor,np.asarray(COMBOS))[:,None]*q
        merged=fraction*u[path][:,None]*p[path]+(1-fraction)*seq
        joint_error=max(joint_error,float(abs(merged-w[path][:,None]*r[path]).max()))
        for j,act in enumerate(n['actions']):
            child=path+(act,)
            if child in p:
                prior[child]={**state,actor:seq[:,j]}
    if prior or max(max_error,joint_error)>1e-10 or not 0<diff<=1:
        raise ValueError('inconsistent reconstruction')
    print('SPLIT',c,g,zero,sparse,total,max_error,joint_error,diff,seconds,flush=True)
    return dict(learner=g,source=source,seed=seed,fraction=fraction,root=checksum(combined),suffix=checksum(suffix),
                missing=zero,sparse=sparse,total=total,error=max_error,joint=joint_error,max_change=diff,seconds=seconds)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('make','grade','saved'))
    p.add_argument('cases',nargs='+',choices=CASES)
    a=p.parse_args()
    for c in a.cases:
        root=a.study/'study157'/c
        if a.stage=='make':
            root.mkdir(parents=True)
            write(a.records/f'split-parts-{c}.json',[make(a,c,g,root) for g in 'ab'])
        else:
            score(a,c,root,'split',PARTS)
