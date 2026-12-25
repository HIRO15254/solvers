"""Separate the BB policy effect from the opponents' policies at fixed multi-menu continuation."""
from argparse import ArgumentParser
from pathlib import Path
import json

import numpy as np

from bb_trace import load_seat,trace
from compare import COMBOS
from menu_grade import DRAWS,load,write,replay,checksum


def decompose(books,expected):
    maps=[trace(b,books[1-i]) for i,b in enumerate(books)]
    if maps[0].keys()!=maps[1].keys():
        raise ValueError('different initial BB paths')
    totals=[sum(v[0].sum(axis=1) for v in mapping.values()) for mapping in maps]
    error=max(float(abs(t[:2]-target).max()) for t,target in zip(totals,expected,strict=True))
    if error>1e-6:
        raise ValueError(('BR reconstruction mismatch',error))
    result=[]
    for key in sorted(maps[0]):
        a,b=(mapping[key][0].sum(axis=1) for mapping in maps)
        delta=b[:2]-a[:2]
        # With opponents fixed the optimal payoff does not depend on our policy.
        old=-a[4:]
        new=b[4:]
        own=(old+new)/2
        metrics=dict(single=a[:2],multi=b[:2],delta=delta,across=b[2:4]-a[2:4],
                     own_old=old,own_new=new,own=own,others=delta-own)
        actions=books[0][key][0]
        freq=[(np.asarray(COMBOS)@book[key][2]/sum(COMBOS)).tolist() for book in books]
        result.append(dict(path=key,actions=actions,freq=freq,draws={k:x.tolist() for k,x in metrics.items()},
                           means={k:float(x.mean()) for k,x in metrics.items()}))
    return dict(nodes=len(books[0]),error=error,paths=result)


def run(a):
    c='N3'
    root=a.study/'study181'/c
    bank=a.study/'study178'/c/'bank'
    records=[a.records/f'menu-{name}-{c}.json' for name in ('baseline','grade')]
    single,multi=map(load,records)
    if single['source']!=checksum(records[1]):
        raise ValueError('unmatched sources')
    sources=[load(root/f'{tag}.json') for tag in ('baseline','prices')]
    files=[a.study/f'study{n}'/c/g/'pf-all.json' for g in 'ab' for n in (163,181)]
    indices=[(0,0),(1,1),(0,1),(1,4)]
    hashes=[checksum(f) for f in files]
    if hashes!=[r['bank']['profiles'][k] for i,k in indices for r in [(single,multi)[i]]]:
        raise ValueError('changed PF')
    if a.stage=='grade':
        write(root/'bb.json',replay(a.binary,a.cache,bank,root/'bb',files,seed=DRAWS[c]))
    data=load(root/'bb.json')
    if (data['profiles']!=hashes or checksum(a.binary)!=data['binary'] or
            any(data[k]!=multi['bank'][k] for k in ('sha256','eval_seed','threads','eval_boards'))):
        raise ValueError('changed replay inputs')
    for j,(i,k) in enumerate(indices):
        for draw in range(2):
            s=data['scores'][2*j+draw]
            ref=sources[i]['scores'][2*k+draw]
            for grade in (s,ref):
                grade['eval'].pop('evaluation_seconds')
            if s['seed']!=ref['seed'] or s['eval']!=ref['eval']:
                raise ValueError(('all-node grade differs',i,k,draw))
    results=[]
    for i in range(2):
        books=[load_seat(root/'bb',2*i+j,DRAWS[c],2) for j in range(2)]
        expected=[np.array([row['gains']['2'] for row in group[2*i:2*i+2]]) for group in (single['rows'],multi['paired']['all'])]
        r=decompose(books,expected)
        results.append(r)
        print('BB',i,r['nodes'],r['error'])
        for row in r['paths']:
            print(row['path'],[round(v,6) for v in row['means'].values()],flush=True)
    out=dict(source=[checksum(f) for f in records],binary=data['binary'],wall=data['wall'],cases=results)
    dest=a.records/'menu-bb-N3.json'
    if a.stage=='check':
        if load(dest)!=json.loads(json.dumps(out,allow_nan=False)):
            raise ValueError('BB receipt mismatch')
    else:
        write(dest,out)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for key in ('binary','cache','study','records'):
        p.add_argument(key,type=Path)
    p.add_argument('stage',choices=('grade','collect','check'))
    run(p.parse_args())
