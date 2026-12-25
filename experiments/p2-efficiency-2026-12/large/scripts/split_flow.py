"""Project a two-period square-root average to original action totals, then compare independent prices."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean
from time import perf_counter

import numpy as np

from bank_replay import replay
from ordered_train import inputs,load,write
from policy_curve import prepare
from pure_horizon import plan
from screen import checksum
from sequence_balance import project
from split_holdout import SEED
from transfer_scores import report


NEW=('first','flow')


def constrain(original,proposal,mode,out):
    start=perf_counter()
    p,w,_=prepare(original)
    q,u,_=prepare(proposal)
    nodes={tuple(r['path']):r for r in proposal['nodes']}
    if any(any(l[k]!=r[k] for k in ('actor','actions','path')) for l,r in zip(original['nodes'],proposal['nodes'],strict=True)):
        raise ValueError('incompatible trees')
    steps=[]
    constrained=[]
    def walk(path,prior):
        row=nodes[path]
        seat=row['actor']
        z=prior.get(seat,w[path])
        r=q[path]
        if mode=='flow' or seat not in prior:
            constrained.append(path)
            if len(row['actions'])>1:
                r,count=project(r,z,w[path]@p[path])
                row['probabilities']=r.tolist()
                steps.append(count)
        for j,action in enumerate(row['actions']):
            child=path+(action,)
            if child in nodes:
                walk(child,{**prior,seat:z*r[:,j]})
    walk((),{})
    seconds=perf_counter()-start
    write(out,proposal)
    r,v,_=prepare(load(out))
    def drift(paths,m,a):
        return max(float(np.max(abs(m[k]@a[k]-w[k]@p[k]))) for k in paths)
    before=drift(constrained,u,q)
    after=drift(constrained,v,r)
    all_rows=drift(nodes,v,r)
    if (after>1e-9 or before<1e-9 or (mode=='flow')!=(len(constrained)==len(nodes)) or
            any(not np.array_equal(q[k],r[k]) for k in nodes.keys()-set(constrained))):
        raise ValueError('failed action conservation or changed unaffected row')
    return dict(seconds=seconds,rows=len(constrained),iterations=sum(steps),peak=max(steps),before=before,after=after,
                unconstrained=drift(nodes,u,q),overall=all_rows,profile=checksum(out))


def run(a,c):
    root=a.study/'study160'/c
    if a.stage=='make':
        root.mkdir(parents=True)
    src,bank,game,_,draw=plan(c)
    ref=a.records/f'split-transfer-{c}.json'
    saved=load(ref)
    sources=[a.study/src.format(g) for g in 'ab']
    if c=='A':
        meta=a.records/'split-holdout-A.json'
        prior=load(meta)
        if checksum(ref)!=prior['reference']:
            raise ValueError('different previous profiles')
        old=prior['panels']['144']
        fixed=[a.study/f'study65/{g}4-ref/pf-all.json' for g in 'ab']
        if [checksum(f) for f in fixed]!=prior['fixed']:
            raise ValueError('different cohort')
        bank='study35/4-long'
        draw=SEED
    else:
        meta=ref
        prior=saved
        old={k:prior['paired'][k] for k in ('all','root')}
        fixed=[s/'pf-all.json' for s in sources]
    bank=a.study/bank
    baseline=load(a.records/f'pure-horizon-{c}.json')
    if (prior['bank']['binary']!=checksum(a.binary) or prior['bank']['eval_seed']!=draw or
            any(inputs(s)!=inputs(bank) for s in sources) or checksum(a.records/f'pure-horizon-{c}.json')!=saved['source']):
        raise ValueError('different comparison conditions')
    training=[]
    files=[]
    for i,g in enumerate('ab'):
        original=sources[i]/'pf-all.json'
        proposal=a.study/f'study158/{c}/{g}-root.json'
        if (checksum(original)!=baseline['training'][i]['pure']['source'] or
                checksum(proposal)!=saved['training'][i]['root']):
            raise ValueError('changed training input')
        out=root/f'{g}.json'
        paths=[root/f'{g}-{k}.json' for k in NEW]
        if a.stage=='make':
            stats={k:constrain(load(original),load(proposal),k,f) for k,f in zip(NEW,paths,strict=True)}
            write(out,dict(seed=saved['training'][i]['seed'],original=checksum(original),proposal=checksum(proposal),**stats))
            for k,x in stats.items():
                print('SPLIT_FLOW',c,g,k,x['rows'],x['peak'],x['seconds'],x['before'],x['after'],x['overall'],flush=True)
        t=load(out)
        if ([t[k]['profile'] for k in NEW]!=[checksum(f) for f in paths] or
                t['original']!=checksum(original) or t['proposal']!=checksum(proposal)):
            raise ValueError('different flow input')
        training.append(t)
        files.extend(paths)
    if a.stage=='make':
        return
    if a.stage=='grade':
        write(root/'prices.json',replay(a.binary,a.cache,bank,root/'prices',files,seed=draw))
    prices=load(root/'prices.json')
    if (any(prices[k]!=prior['bank'][k] for k in ('sha256','eval_boards','eval_seed','threads','binary')) or
            prices['profiles']!=[checksum(f) for f in files]):
        raise ValueError('different replay conditions')
    fresh=report(root,game,prices,modes=NEW,prices_dir=root/'prices',fixed_paths=fixed)['paired']
    prices.pop('scores')
    for k,panel in fresh.items():
        for x,y in zip(panel,old['all'],strict=True):
            if any(x[f]!=y[f] for f in ('learner','draw')):
                raise ValueError('unpaired samples')
            for row,initial in ((x,y),(x['other'],y['other'])):
                for field in ('classes','weight'):
                    if {str(s):v[field] for s,v in row['seat'].items()}!={s:v[field] for s,v in initial['seat'].items()}:
                        raise ValueError('different hands or weights')
    combined={**old,**fresh}
    for k,group in combined.items():
        print('FLOW_COMPARE',c,k,*[round(mean(row[f] for row in group),7) for f in ('conv','held')],
              *[round(mean((row[f]+row['other'][f])/2 for row in group),7) for f in ('absolute','bias','signed')],flush=True)
    write(a.records/f'split-flow-{c}.json',dict(source=checksum(meta),training=training,bank=prices,paired=combined))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('make','grade','saved'))
    p.add_argument('cases',nargs='+',choices=('A','B'))
    a=p.parse_args()
    for c in a.cases:
        run(a,c)
