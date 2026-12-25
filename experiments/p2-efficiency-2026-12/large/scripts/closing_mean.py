"""Separate a BB live-signal effect from sharpening the Fold/Call conditional average."""
from argparse import ArgumentParser
from pathlib import Path
from time import perf_counter

import numpy as np

from closing_live import CASES, PERIODS, WEIGHT, adjust, apply, checksum, load, replay, setup, strategies, targets, write


MODES=('average','matched')


def export(source,endpoint,seats):
    # A second pass uses the live strategy only to set a matched-size control.
    # The unscaled direction and its amount are entirely determined by the mean.
    docs=[load(source) for _ in MODES]
    other=load(endpoint)
    notes=[]
    for i in targets(docs[0],seats):
        node=docs[0]['nodes'][i]
        check=other['nodes'][i]
        if any(node[k]!=check[k] for k in ('actor','path','actions')):
            raise ValueError('different decision')
        p=np.asarray(node['probabilities'])
        start=perf_counter()
        d=adjust(p,np.sign(p[:,1]-p[:,0]))
        average=apply(p,d)
        elapsed=perf_counter()-start
        live=np.asarray(check['probabilities'])[:,1]-p[:,1]
        budget=float(WEIGHT@abs(live)/2)
        amount=float(WEIGHT@abs(d)/2)
        if not min(budget,amount)>0.:
            raise ValueError('empty comparison')
        scaled=apply(p,d*(budget/amount))
        error=abs(WEIGHT@abs(scaled[:,1]-p[:,1])/2-budget)
        if error>1e-10:
            raise ValueError('not matched')
        for doc,q in zip(docs,(average,scaled),strict=True):
            doc['nodes'][i]['probabilities']=q.tolist()
        notes.append(dict(path=node['path'],budget=budget,amount=amount,elapsed=elapsed,error=float(error),
                          agreement=float(WEIGHT@(abs(live)*(d*live>0))/(2*budget))))
    return docs,notes


def build(a,c):
    root=a.study/f'study208/{c}'
    if not a.check:
        root.mkdir(parents=True)
    game,_,_=setup(a.study,c)
    old=a.study/f'study207/{c}'
    ref=load(old/'prices.json')
    bank=a.study/f'study152/{c}/bank'
    sources=strategies(a.study,c)
    meta=load(a.records/f'long-bank-{c}.json')
    if (meta['trial']!=checksum(bank/'trial.json') or [checksum(p) for p in sources.values()]!=meta['profiles'] or
            ref['binary']!=checksum(a.binary) or ref['eval_seed']!=meta['draw']):
        raise ValueError('changed controls')
    files=[]
    timings=[]
    for t in PERIODS:
        for g in 'ab':
            endpoint=old/f'{t}-{g}-joint.json'
            if checksum(endpoint)!=ref['profiles'][len(files)+1]:
                raise ValueError('different live transfer')
            docs,stats=export(sources[t,g,'full'],endpoint,game.seats)
            for doc,mode in zip(docs,MODES,strict=True):
                path=root/f'{t}-{g}-{mode}.json'
                if not a.check:
                    write(path,doc)
                elif doc!=load(path):
                    raise ValueError('different saved probabilities')
                files.append(path)
            timings.append(dict(t=t,g=g,stats=stats))
    if not a.check:
        write(root/'timings.json',timings)
        write(root/'prices.json',replay(a.binary,a.cache,bank,root/'prices',files,seed=ref['eval_seed']))
    else:
        saved=load(root/'timings.json')
        for group in (saved,timings):
            for r in group:
                for node in r['stats']:
                    if node.pop('elapsed')<=0:
                        raise ValueError('invalid cost')
        if saved!=timings:
            raise ValueError('different BB transfers')
    prices=load(root/'prices.json')
    if (prices['profiles']!=[checksum(f) for f in files] or len(prices['scores'])!=16 or
            any(prices[k]!=ref[k] for k in ('binary','threads','eval_seed','eval_boards','sha256'))):
        raise ValueError('different prices')
    print(c,prices['wall'],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for name in ('study','records','binary','cache'):
        p.add_argument(name,type=Path)
    p.add_argument('cases',nargs='+',choices=CASES)
    p.add_argument('--check',action='store_true')
    a=p.parse_args()
    for c in a.cases:
        build(a,c)
