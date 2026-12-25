"""Compare three unbiased proposal laws at the same terminal policies."""
from argparse import ArgumentParser
from contextlib import closing
import json
from math import ceil
import os
from pathlib import Path
import subprocess as sp

import numpy as np

from jam_deals import BLOCKS, proposals, summary
from screen import checksum


def compare(job,item,seed,samples,order):
    _,scale,reach,ratios,pot,cost=item
    request=dict(reaches=reach.tolist(),ratios=ratios.tolist(),main=pot,cost=cost,
                 seed=seed,samples=samples,modes=order)
    print(json.dumps(request,allow_nan=False),file=job.stdin,flush=True)
    mass,rows=json.loads(job.stdout.readline())
    if not np.isclose(scale,mass,rtol=1e-11,atol=0.):
        raise ValueError('incorrect proposal scale')
    seen={}
    for expected,(code,elapsed,tail,valid,results) in zip(order,rows,strict=True):
        values=np.asarray(results).transpose(0,2,1)
        if code!=expected or not 0<=valid<=samples or values.shape!=(len(ratios),3,BLOCKS) or not np.isfinite(values).all():
            raise ValueError('invalid sampling result')
        if code in seen:
            np.testing.assert_array_equal(seen[code],values)
        seen[code]=values
        yield elapsed,tail,valid,values*(mass*BLOCKS/samples)


def check(job):
    # With every folded hand uniform, drawing it from the remaining deck
    # has weight exactly one in the physical distribution. The two active
    # hands are disjoint point ranks. The first can be AA or KK, the other QQ.
    for n in (3,4,8,9):
        w=np.ones((n,169))
        w[[0,2]]=0.
        w[0,[0,14]]=1.
        w[2,28]=1.
        scale=1.
        for i,m in enumerate([12,1326,6]+[1326]*(n-3)):
            scale*=2*m/((52-2*i)*(51-2*i))
        expected=12*6/(1326*1225)
        ratios=np.vstack((np.ones(169),np.zeros(169),-np.ones(169)))
        trial=(0,scale,w,ratios,300,130)
        for dt,tail,accepted,x in compare(job,trial,17000+n,160000,'ABC'):
            np.testing.assert_array_equal(x[0,[0,2]],-x[2,[0,2]])
            np.testing.assert_array_equal(x[1],0.)
            if tail:
                if tail!=n-2 or accepted!=160000:
                    raise ValueError('unexpected draws for uniform folds')
                np.testing.assert_allclose(x[0,0],expected,rtol=1e-12,atol=0.)
            else:
                e=x[0,0].std(ddof=1)/BLOCKS**.5
                if abs(x[0,0].mean()-expected)>6*e:
                    raise ValueError('incorrect physical normalization')


def run(a):
    path=a.folder/'report.json'
    data=json.loads(path.read_bytes())
    base=checksum(a.base)
    proof=a.folder/a.proof
    r=json.loads(proof.read_bytes())
    if r['base']!=base or r['report']!=checksum(path) or min(a.samples,a.top)<=0:
        raise ValueError('incompatible input')
    cases=list(proposals(a.base,data,[r['plans']['safe']['weights']],150))
    def size(item):
        return item[1]*item[4]
    cases.sort(key=size,reverse=True)
    full=sum(map(size,cases))
    selected=cases[:a.top]
    budget=sum(map(size,selected))
    order='ABCCBA'
    clocks=np.zeros(len(order))
    valid=np.zeros(len(order),dtype=np.int64)
    tails=np.zeros((len(order),10),dtype=np.int64)
    outcomes=np.zeros((len(order),3,BLOCKS))
    attempts=0
    with sp.Popen([a.binary],stdin=sp.PIPE,stdout=sp.PIPE,text=True,encoding='utf8',env=dict(os.environ,COMPARE_DRAWS='1'))as job:
        with closing(job.stdin):
            check(job)
            for item in selected:
                draws=BLOCKS*ceil(a.samples*size(item)/budget/BLOCKS)
                attempts+=draws
                for i,(dt,tail,kept,x)in enumerate(compare(job,item,a.seed+item[0],draws,order)):
                    clocks[i]+=dt
                    outcomes[i]+=x[0]
                    valid[i]+=kept
                    tails[i,tail]+=draws
        if job.wait()!=0:
            raise ValueError('sampler failed')
    rows={}
    for i,k in enumerate('ABC'):
        row=summary(outcomes[i])
        dt=[clocks[i],clocks[-1-i]]
        row.update(seconds=dt,accepted=int(valid[i]),tail= tails[i].tolist(),
                   noise_cost=row['caller'][1]**2*np.mean(dt))
        rows[k]=row
        print('SAMPLING',k,attempts,row['accepted'],np.round(dt,4),np.round(row['caller'],5),row['noise_cost'],flush=True)
    result=dict(base=base,proof=checksum(proof),binary=checksum(a.binary),seed=a.seed,order=order,
                sites=len(selected),requested=a.samples,attempts=attempts,share=budget/full,rows=rows)
    with a.out.open('x',encoding='utf8')as f:
        json.dump(result,f,allow_nan=False,indent=2)
        f.write('\n')
    print('JAM_SAMPLING_DONE',a.out,flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','base','folder','proof','out'):
        p.add_argument(k,type=Path)
    p.add_argument('--seed',type=int,default=211001)
    p.add_argument('--samples',type=int,default=1500000)
    p.add_argument('--top',type=int,default=96)
    run(p.parse_args())
