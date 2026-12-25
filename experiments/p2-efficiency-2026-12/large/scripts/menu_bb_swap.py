"""Re-evaluate both directions of study 181's BB swap, including HU repricing."""
from argparse import ArgumentParser
from pathlib import Path
import numpy as np

from bb_trace import load_seat,trace
from menu_grade import DRAWS,load,write,replay,checksum


def hybrids(a,root):
    profiles=[]
    c='N3'
    for g in 'ab':
        left,right=[a.study/f'study{n}'/c/g/'pf-all.json' for n in (163,181)]
        ref=load(a.records/f'menu-train-{c}-{g}.json')
        if (checksum(left),checksum(right))!=(ref['control'],ref['files']['all']):
            raise ValueError('source mismatch')
        doc,alt=map(load,(left,right))
        for x,y in zip(doc['nodes'],alt['nodes'],strict=True):
            if any(x[k]!=y[k] for k in ('actor','actions','path')):
                raise ValueError('different PF')
            if x['actor']==2:
                x['probabilities'],y['probabilities']=y['probabilities'],x['probabilities']
        for i,d in enumerate((doc,alt)):
            dest=root/f'bb-{g}-{i}.json'
            if a.stage=='grade':
                write(dest,d)
            if load(dest)!=d:
                raise ValueError('swap mismatch')
            profiles.append(dest)
    return profiles


def run(a):
    c='N3'
    root=a.study/'study182'/c
    ref=a.records/'menu-bb-N3.json'
    original=load(ref)
    source=load(a.records/'menu-grade-N3.json')
    bank=a.study/'study178'/c/'bank'
    if (checksum(a.binary)!=original['binary'] or
            any(checksum(bank/f)!=v for f,v in source['bank']['sha256'].items())):
        raise ValueError('wrong grader')
    if a.stage=='grade':
        root.mkdir(parents=True,exist_ok=True)
    files=hybrids(a,root)
    if a.stage=='grade':
        write(root/'swap.json',replay(a.binary,a.cache,bank,root/'swap',files,seed=DRAWS[c]))
    t=load(root/'swap.json')
    if (t['profiles']!=[checksum(f) for f in files] or t['binary']!=original['binary'] or
            any(t[k]!=source['bank'][k] for k in ('eval_seed','eval_boards','sha256','threads'))):
        raise ValueError('replay mismatch')
    result=[]
    for i,old in enumerate(original['cases']):
        swaps=[]
        error=0.
        for j in (2*i,2*i+1):
            b=load_seat(root/'swap',j,DRAWS[c],2)
            if len(b)!=old['nodes']:
                raise ValueError('BB paths changed')
            br=trace(b,b)
            gain={p:v[0][:2].sum(axis=1) for p,v in br.items()}
            target=[next(x['gain'] for x in s['eval']['seats'] if x['seat']==2) for s in t['scores'][2*j:2*j+2]]
            error=max(error,float(abs(sum(gain.values())-target).max()))
            swaps.append(gain)
        if error>1e-6 or any(set(g)!={tuple(r['path']) for r in old['paths']} for g in swaps):
            raise ValueError('hybrid BR does not reproduce')
        cases=[]
        for r in old['paths']:
            p=tuple(r['path'])
            v=r['draws']
            left=swaps[0][p]-v['single']
            right=v['multi']-swaps[1][p]
            own=(left+right)/2
            vals=dict(own_old=left,own_new=right,own=own,others=v['delta']-own,drift=own-v['own'])
            cases.append(dict(path=r['path'],draws={k:x.tolist() for k,x in vals.items()},means={k:float(x.mean()) for k,x in vals.items()}))
        totals={k:sum(r['means'][k] for r in cases) for k in cases[0]['means']}
        print('SWAP',i,totals,error,flush=True)
        result.append(dict(paths=cases,totals=totals,error=error))
    out=dict(source=checksum(ref),profiles=t['profiles'],binary=t['binary'],wall=t['wall'],cases=result)
    dest=a.records/'menu-bb-swap-N3.json'
    if a.stage=='check':
        if load(dest)!=out:
            raise ValueError('different swap receipt')
    else:
        write(dest,out)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for key in ('binary','cache','study','records'):
        p.add_argument(key,type=Path)
    p.add_argument('stage',choices=('grade','collect','check'))
    run(p.parse_args())
