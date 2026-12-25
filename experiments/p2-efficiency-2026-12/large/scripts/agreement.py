"""Discount a PF prefix only when two disjoint recent windows agree against it.

Never inspect evaluation EVs or later play in the transformation. This is a
policy forecast, not a claim that independently chosen row weights define
a time average of a full realization plan.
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


def revise(joint,original,weights,mode):
    # Joint probabilities include earlier actions by this same seat. Remove
    # the first window from the second, and the first two from the third.
    cumul=joint*weights[:,None,None]
    sample=np.diff(cumul,axis=0,prepend=np.zeros_like(cumul[:1]))
    if sample.min() < -1e-10:
        raise ValueError('wrong averaging law or input order')
    np.maximum(sample,0,out=sample)
    denom=sample.sum(axis=2,keepdims=True)
    valid=np.all(denom>1e-12,axis=0)
    a,b,c=np.divide(sample,denom,out=np.zeros_like(sample),where=denom>1e-12)
    factors={'half':.5,'eighth':.125,'extra':1.5,'double':2.}
    if mode in factors:
        # No recent use is evidence only if *both* windows saw the row.
        # Leave positive support and ratios between live options intact.
        stale=valid & (a>0) & (original>0) & (b<=1e-12) & (c<=1e-12)
        result=original.copy()
        result[stale]*=factors[mode]
        changed=stale.any(axis=1)
        result[changed]/=result[changed].sum(axis=1,keepdims=True)
        if not np.isfinite(result).all() or np.any((result>0)!=(original>0)):
            raise ValueError('action support changed')
        return result
    x=b-a;y=c-a
    agreement=np.sum(2*x*y,axis=1,keepdims=True)
    scale=np.sum(x*x+y*y,axis=1,keepdims=True)
    if mode=='decision':
        # One coefficient per public decision; avoid reacting to one class.
        reach=denom.min(axis=0)*valid
        agreement=np.sum(reach*agreement,keepdims=True)
        scale=np.sum(reach*scale,keepdims=True)
    confidence=np.divide(agreement,scale,out=np.zeros_like(scale),where=scale>1e-20)
    fraction=.95*valid*np.clip(confidence,0.,1.)
    residual=cumul[-1]-fraction*cumul[0]
    np.maximum(residual,0,out=residual)
    total=residual.sum(axis=1,keepdims=True)
    result=np.divide(residual,total,out=original.copy(),where=(fraction>0)&(total>1e-14))
    if not np.isfinite(result).all() or np.any((result>0)!=(original>0)):
        raise ValueError('action support changed')
    return result


def transform(paths,steps,dest,mode,cubic=False):
    early,second,last=steps
    if not 0<early<second<last or second-early!=last-second:
        raise ValueError('need equal consecutive blocks after the prefix')
    weights=np.array([(t*(t+1))**2 if cubic else mass(t)for t in steps],dtype=float)
    weights/=weights[-1];stack=[];nodes=0
    with ExitStack()as handles,dest.open('x',encoding='utf8')as out:
        docs=[Document(handles.enter_context(p.open(encoding='utf8'))).nodes()for p in paths]
        out.write('{"format":"p2-class-profile","version":1,"nodes":[')
        for entries in zip(*docs,strict=True):
            node=entries[-1];path,actor,labels=node['path'],node['actor'],node['actions']
            if any(n[k]!=node[k]for n in entries[:-1]for k in ('path','actions','actor')):
                raise ValueError('different games')
            while len(stack)>len(path):stack.pop()
            if not path and not nodes:
                reach=np.ones((3,9,169))
            elif not path or len(stack)!=len(path) or stack[-1][0]!=path[:-1]:
                raise ValueError('expected solver node order')
            else:
                _,seat,actions,before,joint=stack[-1];reach=before.copy()
                reach[:,seat]=joint[:,:,actions.index(path[-1])]
            p=np.asarray([n['probabilities']for n in entries])
            if p.shape!=(3,169,len(labels)) or not np.isfinite(p).all() or p.min()<0 or np.max(np.abs(p.sum(axis=2)-1))>1e-10:
                raise ValueError('invalid profile')
            joint=reach[:,actor,:,None]*p
            stack.append((path,actor,labels,reach,joint))
            node['probabilities']=revise(joint,p[-1],weights,mode).tolist()
            if nodes:out.write(',')
            json.dump(node,out,allow_nan=False,separators=(',',':'));nodes+=1
        out.write(']}')
    if not nodes:raise ValueError('empty tree')
    return nodes


def study(a,tmp):
    source=json.loads(a.selection.read_bytes());ref=a.bank/'2-512.json';model=a.bank/'run/checkpoint.mwckpt'
    if source['checkpoint']!=checksum(model) or source['binary']!=checksum(a.binary):raise ValueError('changed grading bank')
    rows=[];paths=[ref]
    modes=['half','eighth'] if a.inactive else ['extra','double'] if a.revisit else ['class','decision']
    for r in source['cases']:
        if r['skip']:continue
        steps=[r['endpoint']-delta for delta in (64,32,0)]
        files=[a.study/f"{r['seed']}-{r['arm']}"/f'{t}.json'for t in steps]
        sigs=[checksum(f)for f in files]
        if sigs[-1]!=r['profile'] or any(not any(x['arm']==r['arm']and x['seed']==r['seed']and x['skip']==t and x['prefix']==h
                              for x in source['cases'])for t,h in zip(steps[:2],sigs[:2],strict=True)):
            raise ValueError('different training histories')
        for mode in ['none',*modes]:
            f=files[-1];extra=0.
            if mode!='none':
                f=tmp/f'{len(rows)}.json';start=time.perf_counter()
                transform(files,steps,f,mode,'gamma=3'in r['arm'].split('+'))
                extra=time.perf_counter()-start
            if r['training']+extra>r['limit']:raise ValueError('over time limit')
            paths.append(f);rows.append(dict(arm=r['arm'],seed=r['seed'],steps=steps,hashes=sigs,profile=checksum(f),mode=mode,
                  extra=extra,limit=r['limit'],training=r['training']))
    if len(rows)!=24:raise ValueError('incomplete comparison')
    scores=[]
    if a.revisit:
        other=a.revisit/'run/checkpoint.mwckpt'
        if checksum(other)==source['checkpoint']:
            raise ValueError('expected an independent continuation')
        screens=[(12703,model,ref),(12703,other,a.revisit/'2-512.json')]
    else:
        screens=[(s,model,ref)for s in ([12701,12702] if a.inactive else [12321,12322])]
    for seed,checkpoint,reference in screens:
        paths[0]=reference
        rated=grade(a.binary,checkpoint,paths,['--seed',str(seed),'--eval-boards','32']);error=gap(*rated[:2])
        if error>1e-10:raise ValueError('bad reference replay')
        measures=[]
        for row,e in zip(rows,rated[2:],strict=True):
            q=dict(conv=e['nash_conv']/3,held=e['held_nash_conv']/3,aux=e['auxiliary_nash_conv']/3,worst=max(s['gain']for s in e['seats']))
            measures.append(q);print('AGREE',seed,row['seed'],row['arm'],row['mode'],round(q['conv'],6),round(q['held'],6),flush=True)
        scores.append(dict(seed=seed,error=error,rows=measures))
        if a.revisit:
            scores[-1].update(checkpoint=checksum(checkpoint),reference=checksum(reference))
    return dict(binary=source['binary'],checkpoint=source['checkpoint'],boards=32,selection=checksum(a.selection),cases=rows,scores=scores)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for key in ('binary','bank','study','selection'):p.add_argument(key,type=Path)
    group=p.add_mutually_exclusive_group()
    group.add_argument('--inactive',action='store_true',help='discount actions not chosen in either of the last two blocks')
    group.add_argument('--revisit',type=Path,metavar='SECOND_BANK',help='upweight inactive actions and check on both continuations')
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    with TemporaryDirectory(dir=a.out.parent)as folder:data=study(a,Path(folder))
    with a.out.open('x',encoding='utf8')as f:json.dump(data,f,indent=2,allow_nan=False);f.write('\n')
