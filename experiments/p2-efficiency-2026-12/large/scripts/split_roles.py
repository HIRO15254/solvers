"""Does a time split need any memory after the actor's first decision?"""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean
from time import perf_counter

import numpy as np

from common_transfer import CASES,FIELDS,LONG,checksum,inputs,load,paths,prepare,replay,report,write
from common_transfer_report import KEYS
from compare import Document
from reweight import mass
from split_forward import WEIGHTS,estimate


MODES=('entry','return')


def indices(nodes):
    seen={}
    stats=dict(rows=0,initial=0,choices=0,full_bytes=0,entry_bytes=0)
    first=set()
    for n in nodes:
        k=tuple(n['path'])
        bit=1<<n['actor']
        before=seen[k[:-1]] if k else 0
        if k in seen:
            raise ValueError('duplicate decision')
        seen[k]=before|bit
        width=len(n['actions'])
        stats['rows']+=1
        stats['full_bytes']+=width*169*8
        if not before&bit:
            first.add(k)
            stats['initial']+=1
            if width>1:
                stats['choices']+=1
                stats['entry_bytes']+=width*169*8
    return first,stats


def make(a,c,g,files,root):
    if c in LONG:
        prefix=a.study/'study150'/c/g/'pf-all.json'
        cut,end=81,241
    else:
        t=load(a.records/f'split-native-{c}-{g}.json')
        prefix=files[0].parent/'pf-cut.json'
        cut,end=t['cut'],t['end']
        if checksum(prefix)!=t['split']:
            raise ValueError('changed prefix')
    alpha=mass(cut)/mass(end)
    early=load(prefix)
    plain=load(files[0])
    all_moves=load(files[1])
    first,stats=indices(plain['nodes'])
    p=prepare(plain)[0]
    q=prepare(all_moves)[0]
    drift=seconds=error=0.
    unit=np.ones(169)
    for e,x,y in zip(early['nodes'],plain['nodes'],all_moves['nodes'],strict=True):
        if any(e[f]!=x[f] or x[f]!=y[f] for f in ('actor','actions','path')):
            raise ValueError('unmatched strategies')
        k=tuple(x['path'])
        if k in first:
            y['probabilities']=x['probabilities']
            if len(x['actions'])>1:
                early_row=np.asarray(e['probabilities'])
                start=perf_counter()
                _,entry,err=estimate(early_row,p[k],unit,unit,alpha,True)
                seconds+=perf_counter()-start
                drift=max(drift,float(abs(WEIGHTS@(entry-p[k])).max()))
                error=max(error,err,float(abs(entry-q[k]).max()))
                x['probabilities']=entry.tolist()
    exports={}
    for m,doc in zip(MODES,(plain,all_moves),strict=True):
        path=root/f'{g}-{m}.json'
        write(path,doc)
        exports[m]=checksum(path)
        v=prepare(load(path))[0]
        changed=0
        for k in p:
            if (k in first)==(m=='entry'):
                error=max(error,float(abs(v[k]-q[k]).max()))
                changed+=int(abs(v[k]-p[k]).max()>1e-11)
            elif not np.array_equal(v[k],p[k]):
                raise ValueError('changed an excluded action')
        if changed==0:
            raise ValueError('no nontrivial change')
        stats[m+'_changed']=changed
    if error>1e-10 or drift>1e-9:
        raise ValueError('prefix-only and full projection disagree')
    return dict(**exports,**stats,cut=cut,end=end,seconds=seconds,drift=drift,error=error,prefix=checksum(prefix))


def run(a,c):
    root=a.study/'study173'/c
    meta=a.records/f'roles-parts-{c}.json'
    if a.stage=='make':
        root.mkdir(parents=True,exist_ok=True)
        records=[]
    else:
        records=load(meta)
    for i,g in enumerate('ab'):
        files,info=inputs(a,c,g,i)
        if a.stage=='make':
            r=make(a,c,g,files,root)
            records.append(dict(info,**r))
            print('ROLES',c,g,r['initial'],r['rows'],r['entry_bytes'],r['full_bytes'],r['seconds'],r['error'])
        elif any(records[i][k]!=v for k,v in info.items()):
            raise ValueError('wrong source')
    if a.stage=='make':
        write(meta,records)
        return
    grade(a,c,root,meta,records,MODES,a.records/f'roles-grade-{c}.json')


def grade(a,c,root,meta,records,modes,receipt):
    _,game,bank=paths(a.study,c)
    if c in LONG:
        bank=a.study/'study152'/c/'bank'
    source=a.records/f'common-grade-{c}.json'
    ref=load(source)
    prior=ref['prices']
    outputs=[root/f'{g}-{m}.json' for g in 'ab' for m in modes]
    hashes=[t[m] for t in records for m in modes]
    if ([checksum(f) for f in outputs]!=hashes or checksum(a.binary)!=prior['binary'] or
            any(checksum(bank/k)!=v for k,v in prior['sha256'].items())):
        raise ValueError('changed files or bank')
    if a.stage=='grade':
        write(root/'scores.json',replay(a.binary,a.cache,bank,root/'prices',outputs,seed=prior['eval_seed']))
    prices=load(root/'scores.json')
    if any(prices[k]!=prior[k] for k in KEYS) or prices['profiles']!=hashes:
        raise ValueError('changed grading')
    pairs=report(root,game,prices,modes=modes,prices_dir=root/'prices',fixed_paths=[bank/'pf-all.json']*2)['paired']
    prices.pop('scores')
    for m,rows in pairs.items():
        for new,old in zip(rows,ref['panel']['agree'],strict=True):
            new.pop('other')
            if any(new[k]!=old[k] for k in ('learner','draw')) or any({str(s):v[k] for s,v in new['seat'].items()}!=
                    {s:v[k] for s,v in old['seat'].items()} for k in ('classes','weight')):
                raise ValueError('unmatched evaluation')
        print('SCORE',c,m,[round(mean(x[key] for x in rows),7) for key in FIELDS],flush=True)
    write(receipt,dict(source=checksum(source),exports=checksum(meta),prices=prices,panel=pairs))


def large(a):
    proof=load(a.records/'split-eight.json')['source']['public']
    original=a.study/'shelter'/'2-1000.json'
    if checksum(original)!=proof['end']:
        raise ValueError('changed large profile')
    with original.open(encoding='utf8') as f:
        _,info=indices(Document(f).nodes())
    if any(info[k]!=proof[k] for k in ('initial','rows')):
        raise ValueError('large count mismatch')
    print('EIGHT',info)
    write(a.records/'roles-storage.json',dict(source=proof['end'],**info))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('make','grade','saved','storage'))
    p.add_argument('cases',nargs='*')
    a=p.parse_args()
    if a.stage=='storage':
        large(a)
    else:
        for c in a.cases or CASES:
            if c not in CASES:
                p.error('unknown case')
            run(a,c)
