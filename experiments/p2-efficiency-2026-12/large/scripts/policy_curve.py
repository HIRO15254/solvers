"""Screen deterministic PF-only transforms on existing independent action masses."""
from argparse import ArgumentParser
from pathlib import Path
from time import perf_counter

import numpy as np

from compare import COMBOS
from ordered_train import load,write
from recover_open import read_pair,solve
from screen import checksum


VARIANTS=('reinforce','redistribute','terminal','reverse')
SCREEN=('A','B','D')


def prepare(pf):
    nodes={tuple(r['path']):r for r in pf['nodes']}
    policy={path:np.asarray(r['probabilities']) for path,r in nodes.items()}
    tail={}
    weights={}
    def visit(path,prior):
        if path not in nodes:
            return 0
        row=nodes[path]
        who=row['actor']
        p=policy[path]
        weights[path]=prior.get(who,np.asarray(COMBOS,dtype=float))
        if p.shape!=(169,len(row['actions'])) or not np.allclose(p.sum(axis=1),1.,rtol=0,atol=1e-12) or p.min()<=0:
            raise ValueError('expected a fully supported behavioral policy')
        seen=0
        for i,a in enumerate(row['actions']):
            child=path+(a,)
            if child in nodes:
                reach=prior.copy()
                reach[who]=weights[path]*p[:,i]
                seen|=visit(child,reach)
        tail[path]=not (seen & (1<<who))
        return seen|(1<<who)
    visit((),{})
    if len(tail)!=len(pf['nodes']):
        raise ValueError('not a complete tree')
    return policy,weights,tail


def curve(p,weight,kind):
    # Equivalent to a simultaneous antisymmetric transfer between each pair
    # of actions. The bound keeps every positive action strictly positive.
    if kind=='redistribute':
        delta=np.zeros_like(p)
        for j in range(1,p.shape[1]):
            for i in range(j):
                pair=p[:,i]*p[:,j]
                v=p[:,i]-p[:,j]
                w=weight*pair
                shift=.25*pair*(v-(w@v)/w.sum())
                delta[:,i]+=shift
                delta[:,j]-=shift
        return p+delta
    sign=-.5 if kind=='reverse' else .25 if kind=='half' else .5
    return p+sign*p*(p-(p*p).sum(axis=1,keepdims=True))


def transform(pf,variant):
    if variant not in (*VARIANTS,'half'):
        raise ValueError('unknown update')
    t=perf_counter()
    policy,weights,tail=prepare(pf)
    freq=0.
    changed=0
    for r in pf['nodes']:
        key=tuple(r['path'])
        if variant=='terminal' and not tail[key]:
            continue
        p=policy[key]
        q=curve(p,weights[key],variant)
        if not np.isfinite(q).all() or np.min(q)<=0 or np.max(abs(q.sum(axis=1)-1))>1e-12:
            raise ValueError('invalid changed policy')
        freq=max(freq,float(np.max(abs(weights[key]@(q-p)))))
        r['probabilities']=q.tolist()
        changed+=1
    if not changed or (variant=='redistribute' and freq>1e-10):
        raise ValueError('empty or unbalanced')
    return dict(changed=changed,total=len(policy),seconds=perf_counter()-t,largest_shift=freq)


def single(pf,books,refs):
    # Candidates depend solely on the saved profile. Materialize before scoring.
    policy,weights,tail=prepare(pf)
    candidates={k:np.stack([p if v=='terminal' and not tail[k] else curve(p,weights[k],v)
                            for v in VARIANTS]) for k,p in policy.items()}
    if any(book.keys()!=policy.keys() for book in books):
        raise ValueError('different histories for the evaluator')
    seats=len(refs[0]['gains'])
    totals=np.zeros((len(VARIANTS),2,seats))
    error=0.
    exposure=np.zeros(len(VARIANTS))
    original={tuple(x['path']):x for x in pf['nodes']}
    def visit(k,reach):
        nonlocal error
        x=books[0][k]
        s=x['actor']
        old=policy[k]
        other=candidates[k]
        if (x['actions']!=original[k]['actions'] or s!=original[k]['actor'] or
                np.max(abs(old-np.asarray(x['probabilities'])))>1e-12):
            raise ValueError('prices do not describe source PF')
        if other.min()<=0 or not np.allclose(other.sum(axis=2),1.,rtol=0,atol=1e-12):
            raise ValueError('bad row')
        mass=np.asarray(x['mass']).T
        value=np.asarray([b[k]['ev'] for b in books])*mass
        diff=other-old
        error=max(error,float(np.max(abs(weights[k]@diff[1]))))
        exposure[:]+=np.sum(abs(diff)*mass*reach[s][:,:,None],axis=(1,2))*.5
        totals[:,:,s]+=np.einsum('va,vab,dab->vd',reach[s],diff,value)
        for i,a in enumerate(x['actions']):
            child=k+(a,)
            if child not in policy:
                continue
            prev=reach[s]
            reach[s]=prev*other[:,:,i]
            visit(child,reach)
            reach[s]=prev
    visit((),[np.ones((len(VARIANTS),169)) for _ in range(seats)])
    if error>1e-10 or not np.isfinite(totals).all():
        raise ValueError('mass or price invalid')
    checks=[]
    for s in range(seats):
        br,_=solve(books,s,None)
        ref=[x['gains'][str(s)] for x in refs]
        if np.max(abs(br[:2]-ref))>1e-6 or np.any(totals[:,:,s]>br[None,:2]+1e-8):
            raise ValueError('unilateral change or BR incompatible with reference')
        checks.append(float(np.max(abs(br[:2]-ref))))
    return dict(balance=error,checks=checks,exposure=exposure.tolist(),
                gain={m:totals[i].tolist() for i,m in enumerate(VARIANTS)})


def price(study,code):
    fresh=code=='A2'
    root=study/('study89' if fresh else 'study86')/code
    tag='dense' if fresh else 'base'
    bank=study/('study92' if fresh else 'study87/centered')/code
    if fresh:
        bank=bank/'masses'
    record=root/f'{tag}.json'
    d=load(record)
    b=load(bank/'prices.json')
    if any(d['bank'][k]!=b[k] for k in ('profiles','sha256','eval_seed','eval_boards')):
        raise ValueError('different independent price source')
    samples=[]
    for i,g in enumerate('ab'):
        p=root/f'{g}-all'/'pf-clock.json'
        if checksum(p)!=b['profiles'][2*i]:
            raise ValueError('different control')
        books=read_pair(bank,root/tag,2*i,b['eval_seed'])
        samples.append(single(load(p),books,d['paired']['all'][2*i:2*i+2]))
    scores={k:float(np.mean([x['gain'][k] for x in samples])) for k in VARIANTS}
    print('CURVE',code,scores,flush=True)
    return dict(source=checksum(record),samples=samples,scores=scores)


def choose(data):
    worst={v:min(data[c]['scores'][v] for c in SCREEN) for v in VARIANTS if v!='reverse'}
    pick=max(worst,key=worst.get)
    return pick if worst[pick]>0 else None


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('study',type=Path)
    p.add_argument('output',type=Path)
    a=p.parse_args()
    scores={c:price(a.study,c) for c in SCREEN}
    winner=choose(scores)
    print('CHOSEN',winner,flush=True)
    scores['A2']=price(a.study,'A2')
    write(a.output,dict(results=scores,winner=winner))
