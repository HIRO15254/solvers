"""Price changes to final HU all-in calls on physical deals, prior folds included.

Use the by_class=1 mode of closing_showdown: seats 0 and 2 contest the
pot, all others occupy two cards apiece. The proposal for seat 0 is tilted
by the largest call change across plans. Shared samples price all plans.
"""
from argparse import ArgumentParser
from collections import defaultdict
from contextlib import closing
import json
from math import comb,ceil
from pathlib import Path
import subprocess as sp

import numpy as np

from closing_showdown import estimate
from compare import COMBOS
from first_response import stream
from played import terminal
from screen import checksum

BLOCKS=40


def proposals(base,data,plans,stack):
    seats=len(data['checks'])
    live=[0,1,1]+[0]*(seats-3)
    ante=[0,0,1]+[0]*(seats-3)
    needed={}
    for r in data['sites']:
        h=tuple(r['path'])
        for j in range(len(h)):
            needed.setdefault(h[:j],set()).add(h[j])
        needed.setdefault(h,set())
    actors={}
    flow={}
    call={}
    for row in stream(base):
        h=tuple(row['path'])
        if h in actors:
            raise ValueError('duplicate decision')
        actors[h]=row['actor']
        if h not in needed:
            continue
        probs=np.asarray(row['probabilities'])
        menu=row['actions']
        if probs.shape!=(169,len(menu)) or not np.isfinite(probs).all() or probs.min()<0 or probs.max()>1:
            raise ValueError('invalid action row')
        if needed[h]:
            flow[h]={k:probs[:,menu.index(k)].copy()for k in needed[h]}
        else:
            if len(menu)!=2 or menu[0]!='fold' or not menu[1].startswith('call:'):
                raise ValueError('not a closing decision')
            call[h]=(menu[1],probs[:,1].copy())
    if len(call)!=len(data['sites']):
        raise ValueError('missing site')
    denom=np.asarray([comb(52-2*i,2) for i in range(seats)])
    for i,r in enumerate(data['sites']):
        h=tuple(r['path'])
        label,original=call[h]
        if actors[h]!=r['actor'] or h+(label,)in actors or h+('fold',)in actors:
            raise ValueError('not terminal')
        pot,n,_,locked=terminal(h+(label,),actors,live,ante,stack)
        cost=int(label.split(':')[1])
        if n!=2 or not locked or pot<=60 or not 0<cost<pot-4:
            raise ValueError('unsupported pot or unmatched call')
        deltas=np.stack([np.asarray(w[i])*(np.asarray(r['target'])-original)for w in plans])
        if not np.isfinite(deltas).all() or (original+deltas).min()<-1e-14 or (original+deltas).max()>1.+1e-14:
            raise ValueError('invalid call movement')
        env=np.max(abs(deltas),axis=0)
        if env.max()==0:
            continue
        reach=np.ones((seats,169))
        folded=[]
        for j,k in enumerate(h):
            p=actors[h[:j]]
            reach[p]*=flow[h[:j]][k]
            if k=='fold':
                folded.append(p)
        order=[r['actor'],folded[0],r['other'],*folded[1:]]
        if sorted(order)!=list(range(seats)):
            raise ValueError('bad active pair')
        reach=reach[order]
        reach[0]*=env
        scale=np.prod((reach@COMBOS)/denom)
        if scale==0:
            continue
        ratios=np.divide(deltas,env,out=np.zeros_like(deltas),where=env>0)
        yield i,scale,reach,ratios,pot-4,cost


def simulate(job,case,samples,seed):
    _,scale,reaches,ratios,main,cost=case
    print(json.dumps(dict(reaches=reaches.tolist(),main=main,side=0,samples=samples,
                          seed=seed,by_class=1),allow_nan=False),file=job.stdin,flush=True)
    factor,items=json.loads(job.stdout.readline())
    if not np.isclose(factor,scale,rtol=1e-11,atol=0.):
        raise ValueError('proposal normalizer mismatch')
    out=np.zeros((len(ratios),3,BLOCKS))
    if items:
        block,hand,count,paid=np.asarray(items).T
        if count.sum()>samples or np.any(paid>main*count) or np.any(paid<0):
            raise ValueError('invalid showdown accounting')
        index=block.astype(int)
        for slot,weight in enumerate(ratios[:,hand.astype(int)]):
            for k,v in enumerate((count*weight,count*abs(weight),(paid-cost*count)*weight)):
                out[slot,k]=np.bincount(index,weights=v,minlength=BLOCKS)
    return out*(BLOCKS/samples*factor)


def summary(x):
    calls,moved,own=x
    return dict(calls_per_million=estimate(calls*1e6),moved_per_million=estimate(moved*1e6),
                caller=estimate(own*1000),opponent=estimate((-own-4*calls)*1000),rake=estimate(4000*calls))


def run(a):
    if a.samples<=0 or a.seed<0 or a.stack<40:
        raise ValueError('invalid sampling settings')
    path=a.folder/'report.json'
    data=json.loads(path.read_bytes())
    seats=len(data['checks'])
    if not 3<=seats<=9 or not 0<a.folds<=seats-2:
        raise ValueError('unsupported prefix')
    plans={}
    hashes={}
    base=checksum(a.base)
    report=checksum(path)
    for spec in a.plans:
        filename,key=spec.split(':')
        f=a.folder/filename
        r=json.loads(f.read_bytes())
        if r['base']!=base or r['report']!=report or spec in plans:
            raise ValueError('incompatible or repeated plan')
        plans[spec]=r['plans'][key]['weights']
        hashes[spec]=checksum(f)
    cases=list(proposals(a.base,data,plans.values(),a.stack))
    if not cases:
        raise ValueError('no changed decisions')
    mass=sum(item[1]*item[4]for item in cases)
    total=defaultdict(lambda:np.zeros((len(plans),3,BLOCKS)))
    draws=0
    prefix=['fold']*a.folds
    with sp.Popen([a.binary],stdin=sp.PIPE,stdout=sp.PIPE,text=True,encoding='utf8')as job:
        with closing(job.stdin):
            for item in cases:
                i,s,_,_,pot,_=item
                samples=BLOCKS*ceil(a.samples*s*pot/mass/BLOCKS)
                draws+=samples
                r=data['sites'][i]
                x=simulate(job,item,samples,a.seed+i)
                total['all']+=x
                total['inside'if r['path'][:a.folds]==prefix else 'outside']+=x
                total[str(r['actor'])]+=x
        if job.wait()!=0:
            raise ValueError('simulation failed')
    np.testing.assert_allclose(total['all'],total['inside']+total['outside'],atol=1e-12,rtol=0.)
    if 'outside'not in total or not np.isfinite(total['all']).all():
        raise ValueError('missing results')
    result=dict(base=base,report=report,inputs=hashes,binary=checksum(a.binary),seed=a.seed,
                folds=a.folds,requested=a.samples,attempts=draws,sites=len(cases),seats=seats,groups={})
    for k,x in total.items():
        rows={name:summary(v)for name,v in zip(plans,x,strict=True)}
        rows['vs_first']={name:summary(v-x[0])['caller']for name,v in zip(plans,x,strict=True)}
        result['groups'][k]=rows
    with a.out.open('x',encoding='utf8')as f:
        json.dump(result,f,allow_nan=False,indent=2)
        f.write('\n')
    print('JAM_PHYSICAL',a.out,len(cases),draws,{k:[v['caller']for name,v in result['groups'][k].items()if name!='vs_first']for k in ('all','outside')},flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','base','folder','out'):
        p.add_argument(k,type=Path)
    p.add_argument('--plans',nargs='+',required=True)
    p.add_argument('--stack',type=int,default=150)
    p.add_argument('--folds',type=int,required=True)
    p.add_argument('--seed',type=int,default=169001)
    p.add_argument('--samples',type=int,default=2000000)
    run(p.parse_args())
