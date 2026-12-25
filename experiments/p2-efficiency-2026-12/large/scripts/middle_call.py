"""Close an uncontested open with a call when two independent BB choices are fold and raise."""
from argparse import ArgumentParser
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from compare import COMBOS
from menu_grade import DRAWS,load,write,checksum


MODES=('middle','flat')
WEIGHT=np.array(COMBOS,dtype=float)


def proposals(p):
    # Columns: fold, call, raise(s). Each unit of fold/raise disagreement
    # transfers the same probability from the two extremes to call.
    f=p[:,0]
    r=p[:,2:]
    raised=r.sum(axis=1)
    delta=np.zeros_like(p)
    delta[:,0]=-f*raised
    delta[:,2:]=-r*f[:,None]
    delta[:,1]=-2*delta[:,0]
    # Control: take the identical combo total from each source action,
    # proportional to its existing mass, independently of the other actions.
    total=WEIGHT@p
    scale=np.divide(WEIGHT@delta,total,out=np.zeros_like(total),where=total>0)
    flat=p*scale
    flat[:,1]=-flat[:,0]-flat[:,2:].sum(axis=1)
    return p+delta,p+flat


def exchange(p):
    # A single 3bet option is required to preserve all three action totals.
    f,c,r=p.T
    score=f*r-c*(f+r)
    want=np.maximum(score,0.)
    give=np.maximum(-score,0.)
    demand,supply=WEIGHT@want,WEIGHT@give
    moved=min(demand,supply)
    if not moved:
        return p.copy(),p.copy()
    want*=moved/demand
    give*=moved/supply
    share=np.divide(f,f+r,out=np.zeros_like(f),where=(f+r)>0)
    common=(WEIGHT@(give*share))/moved
    # Both variants take the same mix from each recipient. Only the
    # destination of relinquished calls differs, not the hands that call.
    def allocate(ratio):
        q=p.copy()
        q[:,0]+=give*ratio-want*common
        q[:,1]+=want-give
        q[:,2]+=give*(1-ratio)-want*(1-common)
        return q
    return allocate(share),allocate(common)


def exchange_checks(p,mid,flat):
    delta=mid-p
    control=flat-p
    drift=max(float(abs(WEIGHT@d).max()) for d in (delta,control))
    volume=abs(delta).sum(axis=1)/2
    mismatch=float(abs(volume-abs(control).sum(axis=1)/2).max())
    if (drift>1e-9 or mismatch>1e-12 or not np.array_equal(mid[:,1],flat[:,1]) or
            not np.allclose(volume,abs(delta[:,1]),atol=1e-12,rtol=0)):
        raise ValueError('not an equal-mass call exchange')
    return dict(drift=drift,mismatch=mismatch,moved=float(WEIGHT@volume),
                replaced=float(WEIGHT@np.maximum(delta[:,1],0)),composition=float(WEIGHT@abs(mid[:,0]-flat[:,0])))


def targets(doc,n):
    found=[]
    for i,r in enumerate(doc['nodes']):
        path=r['path']
        if (r['actor']==2 and len(path)==n-1 and path.count('fold')==n-2 and
                any(x.startswith('raise-to:') for x in path)):
            actions=r['actions']
            if (len(actions)<3 or actions[0]!='fold' or not actions[1].startswith('call:') or
                    not all(a.startswith('raise-to:') for a in actions[2:])):
                raise ValueError('not an ordinary open response')
            found.append(i)
    if len(found)!=n-1:
        raise ValueError('not one uncontested open per opponent')
    return found


def transform(doc,n,*,neutral=False):
    ids=targets(doc,n)
    results=[]
    for i in ids:
        node=doc['nodes'][i]
        p=np.asarray(node['probabilities'])
        start=perf_counter()
        mid,flat=exchange(p) if neutral else proposals(p)
        elapsed=perf_counter()-start
        drift=float(abs(WEIGHT@(mid-flat)).max())
        if (drift>1e-9 or max(float(abs(x.sum(axis=1)-1).max()) for x in (mid,flat))>1e-12 or
                not all(np.isfinite(x).all() and x.min()>=0 and x.max()<=1 for x in (mid,flat))):
            raise ValueError('invalid or unmatched action flow')
        if neutral:
            notes=exchange_checks(p,mid,flat)
            results.append((i,mid,flat,dict(path=node['path'],actions=node['actions'],before=(WEIGHT@p).tolist(),
                           after=(WEIGHT@mid).tolist(),matched=drift,seconds=elapsed,**notes)))
            continue
        rows=[]
        for j,prob in enumerate(p):
            # Independently enumerate the two draws instead of relying on FR algebra.
            exact=np.zeros_like(prob)
            for a,u in enumerate(prob):
                for b,v in enumerate(prob):
                    exact[1 if min(a,b)==0 and max(a,b)>1 else a]+=u*v
            rows.append(float(abs(exact-mid[j]).max()))
        if max(rows)>1e-12:
            raise ValueError('different from independent draws')
        results.append((i,mid,flat,dict(path=node['path'],actions=node['actions'],before=(WEIGHT@p).tolist(),
                       after=(WEIGHT@mid).tolist(),matched=drift,enumeration=max(rows),seconds=elapsed)))
    outputs=[]
    for j in (1,2):
        nodes=doc['nodes'].copy()
        for update in results:
            i=update[0]
            nodes[i]=dict(nodes[i],probabilities=update[j].tolist())
        outputs.append(dict(doc,nodes=nodes))
    return outputs,[t[-1] for t in results]


def make(a,c,g):
    src=a.study/'study181'/c/g/'pf-all.json'
    ref=load(a.records/f'menu-train-{c}-{g}.json')
    if ref['files']['all']!=checksum(src):
        raise ValueError('wrong starting PF')
    root=a.study/('study183' if a.exchange else 'study182')/c/g
    tag='exchange' if a.exchange else 'middle'
    receipt=a.records/f'{tag}-call-{c}-{g}.json'
    start=perf_counter()
    outputs,notes=transform(load(src),int(c[1:]),neutral=a.exchange)
    hashes=[]
    if a.stage=='make':
        root.mkdir(parents=True)
    for name,doc in zip(MODES,outputs,strict=True):
        path=root/f'pf-{name}.json'
        if a.stage=='make':
            path.write_text(json.dumps(doc,allow_nan=False,separators=(',',':')),encoding='utf8')
        if load(path)!=doc:
            raise ValueError('different export')
        hashes.append(checksum(path))
    elapsed=perf_counter()-start
    if len(set(hashes+[checksum(src)]))!=3:
        raise ValueError('no transfer')
    result=dict(case=c,seed=ref['seed'],source=checksum(src),profiles=hashes,seconds=elapsed,paths=notes)
    if a.stage=='make':
        write(receipt,result)
    else:
        saved=load(receipt)
        for d in (result,saved):
            d.pop('seconds')
            for item in d['paths']:
                item.pop('seconds')
        if saved!=result:
            raise ValueError('control mismatch')
    print(tag,c,g,'reassigned calls' if a.exchange else 'added calls',
          [round(r['replaced'] if a.exchange else r['after'][1]-r['before'][1],3) for r in notes],
          'max drift',max(x['matched'] for x in notes),flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('study',type=Path)
    p.add_argument('records',type=Path)
    p.add_argument('stage',choices=('make','check'))
    p.add_argument('cases',nargs='+',choices=DRAWS)
    p.add_argument('--exchange',action='store_true',help='keep original fold/call/3bet totals')
    a=p.parse_args()
    for c in a.cases:
        for g in 'ab':
            make(a,c,g)
