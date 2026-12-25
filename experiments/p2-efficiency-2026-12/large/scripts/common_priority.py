"""Replace the proportional part of redistribution by the equally large consensus move."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean
from time import perf_counter

import numpy as np

from common_transfer import CASES,FIELDS,LONG,checksum,common,inputs,load,paths,prepare,replay,report,write
from common_transfer_report import KEYS
from policy_curve import curve


def replace(original,first):
    p,w,_=prepare(original)
    q=prepare(first)[0]
    seconds=0.
    for x,y in zip(original['nodes'],first['nodes'],strict=True):
        if any(x[k]!=y[k] for k in ('path','actor','actions')):
            raise ValueError('different decision')
        k=tuple(x['path'])
        start=perf_counter()
        v=p[k]
        a=curve(v,w[k],'redistribute')-v
        m=common(q[k]-v,a,w[k])
        size=float(w[k]@abs(a).sum(axis=1))
        if size:
            fraction=float(w[k]@abs(m).sum(axis=1))/size
            out=v+(1.-fraction)*a+m
        else:
            out=v
        seconds+=perf_counter()-start
        x['probabilities']=out.tolist()
    return seconds


def verify(path,files,archive):
    p,w,_=prepare(load(files[0]))
    alloc,agree,small,q=[prepare(load(f))[0] for f in (files[2],*archive,path)]
    if any(v.keys()!=p.keys() for v in (alloc,agree,small,q)):
        raise ValueError('tree changed')
    peak=error=drift=matched=tv=0.
    margin=1.
    for k,v in p.items():
        error=max(error,float(abs(q[k]-(alloc[k]+(agree[k]-small[k]))).max()))
        delta=q[k]-v
        a=alloc[k]-v
        margin=min(margin,float((q[k]/v).min()))
        if np.any((a*delta<0)&(abs(delta)>1e-14)):
            raise ValueError('changed sign')
        drift=max(drift,float(abs(w[k]@delta).max()))
        matched=max(matched,.5*abs(float(w[k]@(abs(delta)-abs(a)).sum(axis=1))))
        peak=max(peak,float(abs(delta-a).max()))
        tv+=.5*float(w[k]@abs(delta-a).sum(axis=1))
    if max(error,drift,matched)>1e-10 or margin<=0 or peak<=0:
        raise ValueError('unbalanced or unchanged result')
    return dict(oracle=error,drift=drift,matched=matched,min_ratio=margin,max_difference=peak,reassigned=tv)


def run(a,c):
    root=a.study/'study168'/c
    source=a.records/f'common-parts-{c}.json'
    meta=a.records/f'priority-parts-{c}.json'
    prior=load(source)
    if a.stage=='make':
        root.mkdir(parents=True)
        records=[]
    else:
        records=load(meta)
    outputs=[]
    for i,g in enumerate('ab'):
        files,info=inputs(a,c,g,i)
        archive=[a.study/'study167'/c/f'{g}-{m}.json' for m in ('agree','scaled')]
        if any(prior[i][k]!=v for k,v in info.items()) or [checksum(f) for f in archive]!=[prior[i][k] for k in ('agree','scaled')]:
            raise ValueError('old consensus source changed')
        path=root/f'{g}.json'
        outputs.append(path)
        if a.stage=='make':
            start=perf_counter()
            doc=load(files[0])
            seconds=replace(doc,load(files[1]))
            write(path,doc)
            wall=perf_counter()-start
            stats=verify(path,files,archive)
            records.append(dict(source=checksum(source),seed=info['seed'],seconds=seconds,wall=wall,result=checksum(path),**stats))
            print('PRIORITY',c,g,seconds,wall,stats,flush=True)
        elif (records[i]['seed']!=info['seed'] or records[i]['source']!=checksum(source) or records[i]['result']!=checksum(path)):
            raise ValueError('different priority export')
    if a.stage=='make':
        write(meta,records)
        return
    _,game,bank=paths(a.study,c)
    if c in LONG:
        bank=a.study/'study152'/c/'bank'
    grade=a.records/f'common-grade-{c}.json'
    ref=load(grade)
    old=ref['prices']
    if (old['binary']!=checksum(a.binary) or ref['exports']!=checksum(source) or
            any(checksum(bank/k)!=v for k,v in old['sha256'].items())):
        raise ValueError('different pricing source')
    if a.stage=='grade':
        write(root/'scores.json',replay(a.binary,a.cache,bank,root/'prices',outputs,seed=old['eval_seed']))
    prices=load(root/'scores.json')
    if any(old[k]!=prices[k] for k in KEYS) or prices['profiles']!=[t['result'] for t in records]:
        raise ValueError('unmatched prices')
    panel=report(root,game,prices,modes=('priority',),prices_dir=root/'prices',fixed_paths=[bank/'pf-all.json']*2)['paired']['priority']
    prices.pop('scores')
    for r,t in zip(panel,ref['panel']['agree'],strict=True):
        r.pop('other')
        if any(r[k]!=t[k] for k in ('learner','draw')) or any({str(s):v[k] for s,v in r['seat'].items()}!=
                {s:v[k] for s,v in t['seat'].items()} for k in ('classes','weight')):
            raise ValueError('changed fixed cohort or boards')
    write(a.records/f'priority-grade-{c}.json',dict(case=c,source=checksum(grade),exports=checksum(meta),prices=prices,rows=panel))
    alloc=load(a.records/f'mature-grade-{c}.json')['panel']['allocate'] if c in LONG else load(a.records/f'ahead-flow-{c}.json')['paired']['ahead']
    print('PRIORITY_SCORE',c,[round(mean(v[k]-u[k] for v,u in zip(panel,alloc,strict=True)),8) for k in FIELDS],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('make','grade','saved'))
    p.add_argument('cases',nargs='+',choices=CASES)
    a=p.parse_args()
    for c in a.cases:
        run(a,c)
