"""Double a single centered redistribution without adding a second pass over the tree."""
from argparse import ArgumentParser
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from bank_replay import replay
from ordered_train import inputs,load,write
from policy_curve import prepare
from pure_horizon import ORDER,plan
from screen import checksum
from support_curve import centered
from transfer_scores import report


def emit(src,both,path):
    pf=load(src)
    base,w,_=prepare(pf)
    old,_,_=prepare(load(both))
    if base.keys()!=old.keys():
        raise ValueError('different tree')
    start=perf_counter()
    for node in pf['nodes']:
        k=tuple(node['path'])
        p=base[k]
        node['probabilities']=(p+.5*centered(p,w[k],p)).tolist()
    cost=perf_counter()-start
    q,_,_=prepare(pf)
    drift=error=moved=0.
    for k,p in base.items():
        delta=q[k]-p
        drift=max(drift,float(abs(w[k]@delta).max()))
        error=max(error,float(abs(delta-2*(old[k]-p)).max()))
        moved+=float(w[k]@abs(delta).sum(axis=1))*.5
    if not 0<moved or drift>1e-10 or error>1e-12:
        raise ValueError('empty, unmatched volume or different direction')
    path.write_text(json.dumps(pf,allow_nan=False,separators=(',',':')),encoding='utf-8')
    return dict(seconds=cost,drift=drift,error=error,moved=moved,sha=checksum(path))


def run(a):
    c=a.case
    src,dest,game,n,seed=plan(c)
    bank=a.study/dest
    ref=a.records/f'pure-horizon-{c}.json'
    old=load(ref)
    root=a.out/c
    root.mkdir(parents=True,exist_ok=True)
    training=[]
    files=[]
    fixed=[]
    for g,t in zip('ab',old['training'],strict=True):
        folder=a.study/src.format(g)
        orig=folder/'pf-all.json'
        pure=a.horizon/c/f'{g}-pure.json'
        both=a.horizon/c/f'{g}-both.json'
        after=root/f'{g}-double.json'
        if (inputs(folder)!=inputs(bank) or t['steps']!=n or checksum(orig)!=t['pure']['source'] or
                checksum(pure)!=t['pure']['after'] or checksum(both)!=t['both']['after']):
            raise ValueError('changed strategy')
        meta=root/f'{g}.json'
        if a.task=='make':
            result=emit(pure,both,after)
            write(meta,dict(seed=t['seed'],steps=n,**result))
            print('SINGLE',c,g,result,flush=True)
        entry=load(meta)
        if entry['sha']!=checksum(after) or entry['seed']!=t['seed']:
            raise ValueError('changed adjusted strategy')
        training.append(entry)
        fixed.append(orig)
        files.append(after)
    if a.task=='make':
        return
    if a.task=='grade':
        prices=replay(a.binary,a.cache,bank,root/'prices',files,seed=seed)
        write(root/'prices.json',prices)
    else:
        prices=load(root/'prices.json')
    if (any(prices[k]!=old['bank'][k] for k in ('threads','sha256','binary','eval_boards','eval_seed')) or
            prices['profiles']!=[t['sha'] for t in training] or load(bank/'trial.json')['seed']!=old['bank']['seed']):
        raise ValueError('different bank, PF or board draws')
    output=report(root,game,prices,modes=('double',),prices_dir=root/'prices',fixed_paths=fixed)
    prices.pop('scores')
    for key in ('paired','summary'):
        for m in ('all','both'):
            output[key][m]=old[key][m]
    output.update(case=c,source=checksum(ref),training=training,bank=dict(prices,seed=old['bank']['seed']))
    write(a.records/f'single-strength-{c}.json',output)
    keys=('conv','held','absolute','signed','bias','other_abs','other_bias')
    print('SINGLE_EVAL',c,[[round(output['summary'][m][k],7) for k in keys] for m in ('both','double')],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for name in ('binary','cache','study','horizon','records','out'):
        p.add_argument(name,type=Path)
    p.add_argument('case',choices=ORDER)
    p.add_argument('task',choices=('make','grade','score'))
    run(p.parse_args())
