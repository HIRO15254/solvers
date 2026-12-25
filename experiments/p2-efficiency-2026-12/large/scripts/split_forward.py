"""Read-only profile forecast test. Future policy disagreement is not EV or NashConv."""
from argparse import ArgumentParser
from contextlib import ExitStack
from pathlib import Path
import json
from time import perf_counter

import numpy as np
import psutil

from compare import COMBOS,Document,TOTAL_COMBOS
from ordered_train import load,write
from reweight import mass
from screen import checksum
from sequence_balance import project


WINDOWS=((100,350,500),(150,500,750),(250,750,1000))
WEIGHTS=np.array(COMBOS,dtype=float)
MIX=WEIGHTS/TOTAL_COMBOS
KINDS=('all','root','first')


def remove(full,part):
    residual=full-part
    tol=64*np.finfo(float).eps*np.maximum(full,part)
    if (residual < -tol).any():
        raise ValueError(f'negative suffix outside roundoff: {float(residual.min())}')
    residual[abs(residual)<=tol]=0.
    return residual


def estimate(p,r,early,now,ratio,initial):
    used=ratio*early[:,None]
    extra=remove(now[:,None]*r,used*p)
    w=extra.sum(axis=1,keepdims=True)
    q=np.divide(extra,w,out=r.copy(),where=w>0)
    beta=used/(used+w)
    proposal=(beta*np.sqrt(p)+(1-beta)*np.sqrt(q))**2
    proposal/=proposal.sum(axis=1,keepdims=True)
    adjusted=proposal
    if initial and p.shape[1]>1:
        adjusted,_=project(proposal,WEIGHTS,WEIGHTS@r)
    error=float(abs(beta*p+(1-beta)*q-r).max())
    return proposal,adjusted,error


def oracle(study):
    error=0.
    for c in ('B','I'):
        for g in 'ab':
            src=[study/f'study{n}'/c/g/'pf-all.json' for n in (150,151)]
            expected=[study/f'study{n}'/c/f'{g}-{k}.json' for n,k in ((157,'root'),(161,'first'))]
            from policy_curve import prepare
            (p,u,_),(r,w,_)=map(lambda f:prepare(load(f)),src)
            root,first=[prepare(load(f))[0] for f in expected]
            actors={tuple(row['path']):row['actor'] for row in load(src[0])['nodes']}
            for k in actors:
                initial=all(actors[k]!=actors[k[:j]] for j in range(len(k)))
                q,f,e=estimate(p[k],r[k],u[k]/WEIGHTS,w[k]/WEIGHTS,mass(81)/mass(241),initial)
                error=max(error,e,float(abs(root[k]-q).max()),float(abs(first[k]-f).max()))
    if error>1e-10:
        raise ValueError('different projection from 157/161')
    return error


def compare(paths,steps):
    a,b,c=steps
    ratio=mass(a)/mass(b)
    cut=mass(b)/mass(c)
    stats=np.zeros((2,5))
    errors=drift=elapsed=0.
    rows=initials=depth=0
    stack=[]
    start=perf_counter()
    with ExitStack() as handles:
        docs=[Document(handles.enter_context(f.open(encoding='utf-8'))).nodes() for f in paths]
        for one,two,three in zip(*docs,strict=True):
            actor,path,actions=(one[k] for k in ('actor','path','actions'))
            if any(one[k]!=r[k] for k in ('actor','path','actions') for r in (two,three)):
                raise ValueError('public tree changed')
            del stack[len(path):]
            if not rows and not path:
                reach=np.ones((3,8,169))
            elif path and len(stack)==len(path) and stack[-1][0]==path[:-1]:
                _,seat,labels,parent,joint=stack[-1]
                reach=parent.copy()
                reach[:,seat]=joint[:,:,labels.index(path[-1])]
            else:
                raise ValueError('not a DFS profile')
            p=np.array([one['probabilities'],two['probabilities'],three['probabilities']])
            if p.shape!=(3,169,len(actions)) or p.min()<=0 or not np.isfinite(p).all() or abs(p.sum(axis=2)-1).max()>1e-10:
                raise ValueError('invalid average strategy')
            initial=all(v[1]!=actor for v in stack)
            joint=reach[:,actor,:,None]*p
            stack.append((path,actor,actions,reach,joint))
            rows+=1
            depth=max(depth,len(stack))
            initials+=initial
            timer=perf_counter()
            q,f,e=estimate(p[0],p[1],reach[0,actor],reach[1,actor],ratio,initial)
            elapsed+=perf_counter()-timer
            errors=max(errors,e)
            if initial:
                drift=max(drift,float(abs(WEIGHTS@(f-p[1])).max()))
            future=remove(joint[2],cut*joint[1])/(1-cut)
            incoming=remove(reach[2],cut*reach[1])/(1-cut)
            weight=incoming[actor,:,None]
            if abs(future.sum(axis=1)-weight[:,0]).max()>1e-10:
                raise ValueError('inconsistent future segment')
            seats=incoming@MIX
            visits=float(seats[actor])
            seats[actor]=1.
            other=float(seats.prod())
            distances=[float(MIX@abs(x*weight-future).sum(axis=1))*.5 for x in (p[1],q,f)]
            moved=float(MIX@(weight[:,0]*abs(p[1]-f).sum(axis=1)))*.5
            stats[int(not initial)]+=other*np.array([visits,*distances,moved])
    if rows!=24764 or max(drift,errors)>1e-9:
        raise ValueError('changed tree or inconsistent totals')
    def summary(v):
        return dict(visits=v[0],**dict(zip((*KINDS,'movement'),v[1:]/v[0],strict=True)))
    return dict(steps=steps,rows=rows,initial=initials,depth=depth,drift=drift,reconstruction=errors,
                wall=perf_counter()-start,math=elapsed,first=summary(stats[0]),later=summary(stats[1]),total=summary(stats.sum(axis=0)))


def run(a):
    steady=a.study/'steady'
    trace=steady/'trace.jsonl'
    saves={}
    for line in trace.read_bytes().splitlines():
        r=json.loads(line)
        if r.get('event')=='COMPUTE' and r['phase']==2 and r['save']:
            saves[r['t']]=r['s']
    stages=sorted({t for group in WINDOWS for t in group})
    if any(t not in saves for t in stages):
        raise ValueError('unrecorded save')
    proof=oracle(a.study)
    print('SMALL_PROFILE_ERROR',proof,flush=True)
    paths={t:steady/f'2-{t}.json' for t in stages}
    files={t:dict(seconds=saves[t],bytes=p.stat().st_size,sha=checksum(p)) for t,p in paths.items()}
    result=[]
    for group in WINDOWS:
        v=compare([paths[t] for t in group],group)
        result.append(v)
        print('FORWARD',group,v['initial'],v['wall'],v['math'],v['drift'],v['total'],flush=True)
    peak=psutil.Process().memory_info().peak_wset
    print('PEAK_MIB',peak/2**20,flush=True)
    write(a.records/'split-forward.json',dict(trace=checksum(trace),files=files,oracle=proof,peak_bytes=peak,windows=result))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('study',type=Path)
    p.add_argument('records',type=Path)
    run(p.parse_args())
