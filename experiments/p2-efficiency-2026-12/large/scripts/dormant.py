"""Discount *only* old realization mass with no new contribution in a later block.

Two cumulative unrounded PF saves, same training, full starting ranges,
quadratic averaging, DFS order. No reference EVs or future training used.
"""
from argparse import ArgumentParser
from contextlib import ExitStack
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time

import numpy as np
from compare import Document
from panel import grade,gap
from reweight import mass
from screen import checksum
from time_panel import select


def discount(row,previous,current):
    # These are realization-plan entries, not conditional frequencies. The
    # tolerance is relative to the older entry, never to the entire tree.
    extra=current-previous
    if extra.min() < -1e-10:
        raise ValueError('history violates cumulative quadratic weighting')
    active=extra.sum(axis=1,keepdims=True)>1e-8*current.sum(axis=1,keepdims=True)
    frozen=(previous>0)&(np.abs(extra)<=1e-9*previous)&active
    touched=np.any(frozen,axis=1)
    if not touched.any():
        return row,0
    out=row.copy()
    out[frozen]*=.25
    out[touched]/=out[touched].sum(axis=1,keepdims=True)
    if np.any((row>0)!=(out>0)) or not np.isfinite(out).all():
        raise ValueError('changed action support')
    return out,int(touched.sum())


def rewrite(files,steps,dest,minimum):
    early,late=steps
    if not 0<early<late or minimum<0:
        raise ValueError('invalid cutoff or threshold')
    prefix=mass(early)/mass(late);stack=[];rows=[0]*4;nodes=0
    with ExitStack()as handles,dest.open('x',encoding='utf8')as out:
        docs=[Document(handles.enter_context(p.open(encoding='utf8'))).nodes()for p in files]
        out.write('{"format":"p2-class-profile","version":1,"nodes":[')
        for a,b in zip(*docs,strict=True):
            if any(a[k]!=b[k]for k in ('actions','actor','path')):
                raise ValueError('different tree or action order')
            path,actor,labels=b['path'],b['actor'],b['actions']
            while len(stack)>len(path):stack.pop()
            if not path and not nodes:
                reach=np.ones((2,9,169))
            elif not path or len(stack)!=len(path) or stack[-1][0]!=path[:-1]:
                raise ValueError('expected a single DFS tree')
            else:
                _,seat,actions,before,joint=stack[-1]
                reach=before.copy();reach[:,seat]=joint[:,:,actions.index(path[-1])]
            p=np.asarray([a['probabilities'],b['probabilities']])
            if p.shape!=(2,169,len(labels)) or not np.isfinite(p).all() or p.min()<0 or np.max(np.abs(p.sum(axis=2)-1))>1e-8:
                raise ValueError('invalid strategy')
            joint=reach[:,actor,:,None]*p
            stack.append((path,actor,labels,reach,joint))
            raises=sum(x.startswith('raise-to:')for x in path)
            if raises>=minimum:
                new,n=discount(p[1],prefix*joint[0],joint[1]);rows[min(3,raises)]+=n
                if n:b['probabilities']=new.tolist()
            elif (joint[1]-prefix*joint[0]).min()<-1e-10:
                raise ValueError('unmatched realization weights')
            if nodes:out.write(',')
            json.dump(b,out,separators=(',',':'),allow_nan=False);nodes+=1
        out.write(']}')
    if not nodes:raise ValueError('empty tree')
    return dict(changes=rows,decisions=nodes)


def test(a,tmp):
    root=a.records[0].parent;proof=json.loads((a.bank/'scores.json').read_bytes());model=a.bank/'run/checkpoint.mwckpt'
    ref=a.bank/'2-512.json';cases=[];files=[ref]
    if checksum(model)!=proof['checkpoint'] or checksum(ref)!=proof['rows'][0]['profile'] or any(p.parent!=root for p in a.records):
        raise ValueError('different checkpoint or study')
    records={(c['seed'],c['arm']):c for p in a.records for c in json.loads(p.read_bytes())['cases']}
    for path,r in select(root,a.records,[1.],256):
        if r['arm']not in ('base','seed3','seed3+shallow+launch=8'):continue
        if r['config']!=proof['control']:raise ValueError('unmatched game')
        points=records[r['seed'],r['arm']]['points']
        last=max((v for v in points if v['seconds']+1<=r['limit']),key=lambda v:v['t'])
        first=max((v for v in points if 2*v['t']<=last['t']),key=lambda v:v['t'])
        steps=[first['t'],last['t']];inputs=[path.parent/f'{t}.json'for t in steps]
        if [checksum(p)for p in inputs]!=[first['profile'],last['profile']]:raise ValueError('different trajectory')
        for mode in [None,3,0]:
            output=inputs[-1];extra=0.;counts={}
            if mode is not None:
                output=tmp/f'{len(cases)}.json';start=time.perf_counter();counts=rewrite(inputs,steps,output,mode)
                extra=time.perf_counter()-start
            if extra>1:raise ValueError('outside reserved time')
            files.append(output);cases.append(dict(arm=r['arm'],seed=r['seed'],limit=r['limit'],steps=steps,time=last['seconds'],
                  extra=extra,minimum=mode,hashes=[first['profile'],last['profile']],profile=checksum(output),**counts))
    if len(cases)!=18:raise ValueError('missing comparison')
    result=dict(cases=cases,binary=checksum(a.binary),checkpoint=proof['checkpoint'],boards=32,scores=[])
    for seed in (12301,12302):
        grades=grade(a.binary,model,files,['--seed',str(seed),'--eval-boards','32']);error=gap(*grades[:2])
        if error>1e-10:raise ValueError('replay error')
        scores=[]
        for trial,e in zip(cases,grades[2:],strict=True):
            s=dict(conv=e['nash_conv']/3,held=e['held_nash_conv']/3,worst=max(x['gain']for x in e['seats']),aux=e['auxiliary_nash_conv']/3)
            scores.append(s)
            print('DORMANT',seed,trial['seed'],trial['arm'],trial['minimum'],round(s['conv'],6),round(s['held'],6),flush=True)
        result['scores'].append(dict(seed=seed,error=error,rows=scores))
    return result


if __name__=='__main__':
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('binary',type=Path);parser.add_argument('bank',type=Path)
    parser.add_argument('records',type=Path,nargs='+');parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    with TemporaryDirectory(dir=args.out.parent)as folder:
        results=test(args,Path(folder))
    with args.out.open('x',encoding='utf8')as f:json.dump(results,f,indent=2,allow_nan=False);f.write('\n')
