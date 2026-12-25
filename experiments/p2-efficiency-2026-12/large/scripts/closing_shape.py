"""Hold rank and hand-type exposure constant when changing BB's Fold/Call composition."""
from argparse import ArgumentParser
from itertools import combinations
from pathlib import Path
from time import perf_counter

import numpy as np

from closing_signal import WEIGHT, change, rows, targets
from closing_transfer import CASES, DRAWS, banks, checksum, inputs, load, replay, write


ARMS=('shape','scaled')
R,C=divmod(np.arange(169),13)
DESIGN=np.column_stack((np.eye(13)[R]+np.eye(13)[C],R==C,R<C))


def removal():
    # One representative hero per class. Count every remaining villain combo.
    table=np.zeros((169,169),dtype=np.int16)
    for i,(r,c) in enumerate(zip(R,C,strict=True)):
        dead={4*r,4*c+int(r>=c)}
        for a,b in combinations(sorted(set(range(52))-dead),2):
            x,y=a//4,b//4
            table[i,13*x+y if a%4==b%4 else 13*y+x]+=1
    if set(table.sum(axis=1))!={1225}:
        raise ValueError('wrong deck')
    return table


def project(p,dcfr):
    f,c=p[:,:2].T
    w=np.divide(f*c,f+c,out=np.zeros_like(f),where=f+c>0)
    signal=np.sign(dcfr[:,1]-dcfr[:,0])
    weight=np.sqrt(w*WEIGHT)
    fit=np.linalg.lstsq(DESIGN*weight[:,None],signal*weight,rcond=None)[0]
    residual=signal-DESIGN@fit
    d=w*residual/max(2.,float(np.max(abs(residual))))
    base=change(p,dcfr,None,'composition')[:,1]-c
    cap=WEIGHT@abs(base)
    size=WEIGHT@abs(d)
    if not cap or not size:
        return np.zeros_like(w),np.zeros_like(w)
    matched=min(size,cap)
    return d*(matched/size),base*(matched/cap)


def apply(p,d):
    q=p.copy()
    q[:,0]-=d
    q[:,1]+=d
    if (not np.isfinite(q).all() or q.min()<0 or abs(q.sum(axis=1)-1).max()>1e-12 or
            abs(WEIGHT@(q-p)).max()>1e-10 or not np.array_equal(q[:,2:],p[:,2:])):
        raise ValueError('invalid or unbalanced BB action change')
    return q


def transform(docs,signals,n,table):
    notes=[]
    for i in targets(docs[0],n):
        node=docs[0]['nodes'][i]
        sig=signals[tuple(node['path'])]
        if sig['actor']!=2 or sig['actions']!=node['actions']:
            raise ValueError('wrong regret vector')
        p=np.asarray(node['probabilities'])
        dcfr=np.asarray(sig['dcfr'])
        start=perf_counter()
        shape,scaled=project(p,dcfr)
        elapsed=perf_counter()-start
        moves=[]
        for doc,d in zip(docs,(shape,scaled),strict=True):
            q=apply(p,d)
            doc['nodes'][i]['probabilities']=q.tolist()
            moves.append(q[:,1]-p[:,1])
        x,y=moves
        # The sum over surviving holdings equals the overlap counted twice
        # when removing both cards: only hero's own class remains as a residual.
        drift=float(abs(DESIGN.T@(x*WEIGHT)).max())
        removed=table@x
        mismatch=float(abs(WEIGHT@abs(x)-WEIGHT@abs(y)))
        if max(drift,mismatch,float(abs(removed-x).max()))>1e-10:
            raise ValueError('shape or blocker check failed')
        base=change(p,dcfr,None,'composition')[:,1]-p[:,1]
        notes.append(dict(path=node['path'],drift=drift,mismatch=mismatch,elapsed=elapsed,
                          transfer=float(WEIGHT@abs(x)/2),reference=float(WEIGHT@abs(base)/2),
                          maxBlocker=float(abs(removed).max()/1225),controlBlocker=float(abs(table@y).max()/1225)))
    return notes


def run(a,c,table):
    game,choices=banks(a.study,c)
    bank=choices['old']
    root=a.study/'study206'/c
    if not a.check:
        root.mkdir(parents=True)
    ref=next(s for s in load(a.records/'closing-transfer.json') if s['code']==c)
    files=[]
    records=[]
    for g,t in zip('ab',ref['training'],strict=True):
        source,pf=inputs(a.study,c,g)
        if checksum(pf['full'])!=t['full'] or checksum(source/'training.jsonl.zst')!=t['signal']:
            raise ValueError('not the same training')
        docs=[load(pf['full']) for _ in ARMS]
        wanted={tuple(docs[0]['nodes'][i]['path']) for i in targets(docs[0],game.seats)}
        signals={tuple(r['path']):r for r in rows(source/'training.jsonl.zst') if tuple(r['path']) in wanted}
        stats=transform(docs,signals,game.seats,table)
        for tag,doc in zip(ARMS,docs,strict=True):
            dest=root/f'{g}-{tag}.json'
            if not a.check:
                write(dest,doc)
            elif load(dest)!=doc:
                raise ValueError('changed export')
            files.append(dest)
        records.append(dict(seed=t['seed'],stats=stats))
    receipt=root/'timing.json'
    if not a.check:
        write(receipt,records)
        write(root/'replay.json',replay(a.binary,a.cache,bank,root/'prices',files,seed=DRAWS[c]))
    else:
        saved=load(receipt)
        for batch in (records,saved):
            for record in batch:
                for x in record['stats']:
                    if x.pop('elapsed')<=0:
                        raise ValueError('invalid timing')
        if saved!=records:
            raise ValueError('different movements')
    prices=load(root/'replay.json')
    control=load(a.study/f'study204/{c}/old.json')
    if (any(control[k]!=prices[k] for k in ('binary','threads','sha256','eval_seed','eval_boards')) or
            prices['profiles']!=[checksum(p) for p in files] or len(prices['scores'])!=8):
        raise ValueError('different evaluation')
    print(c,prices['wall'],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for name in ('study','records','binary','cache'):
        p.add_argument(name,type=Path)
    p.add_argument('cases',nargs='+',choices=CASES)
    p.add_argument('--check',action='store_true')
    a=p.parse_args()
    table=removal()
    for c in a.cases:
        run(a,c,table)
