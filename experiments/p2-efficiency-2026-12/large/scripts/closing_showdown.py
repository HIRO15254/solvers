"""Audit final decisions against a short BB shove (equal stacks, BBA 1, SB=BB=1).

All values use showdown without additional play. Main pot rake: 5% rounded
up, capped at 4. Excludes hands where the call does not end PF, and any
unmatched side-pot configuration other than both other seats paying one more.
"""
from argparse import ArgumentParser
import json
from pathlib import Path
import subprocess
import numpy as np

from first_response import stream
from played import terminal
from screen import checksum


def inputs(left,right,seats,stack):
    if not 3<=seats<=9 or stack<30:
        raise ValueError('need 3-9 seats and capped rake')
    live=[0,1,1]+[0]*(seats-3)
    ante=[0,0,1]+[0]*(seats-3)
    shove=f'raise-to:{stack-1}:all-in'
    paths={}
    candidates=[]
    for x,y in zip(stream(left),stream(right),strict=True):
        if any(x[k]!=y[k] for k in ('actor','path','actions')):
            raise ValueError('different PF trees')
        h=tuple(x['path'])
        if h in paths or x['actor'] not in range(seats):
            raise ValueError('duplicate path or wrong seat')
        paths[h]=x['actor']
        if (shove in h and h.count('fold')==seats-3 and len(x['actions'])==2 and
                x['actions'][0]=='fold' and x['actions'][1].startswith('call:')):
            candidates.append((h,x['actions'][1],x['probabilities'],y['probabilities']))
    pending={}
    for h,call,a,b in candidates:
        if (*h,call) in paths:
            continue
        pot,n,_,locked=terminal((*h,call),paths,live,ante,stack)
        if n!=3 or paths[h[:h.index(shove)]]!=2 or pot<=60:
            raise ValueError('expected three live hands against short BB')
        hero=paths[h]
        folded=[paths[h[:j]] for j,k in enumerate(h) if k=='fold']
        other,=set(range(seats))-set(folded)-{2,hero}
        side=2 if locked else 0
        if locked!=call.endswith(':all-in') or (locked and f'raise-to:{stack}:all-in' not in h):
            raise ValueError('unsupported side pot')
        order=[hero,other,2,*folded]
        if sorted(order)!=list(range(seats)):
            raise ValueError('invalid active seats')
        pending[h]=(order,np.array([a,b],dtype=float),pot-4-side,side,int(call.split(':')[1]))
    keep={h[:i] for h in pending for i in range(len(h))}
    ancestors={tuple(x['path']):x for x in stream(left) if tuple(x['path']) in keep}
    for h,(order,probs,main,side,cost) in pending.items():
        if (probs.shape!=(2,169,2) or not np.isfinite(probs).all() or probs.min()<0 or
            abs(probs.sum(axis=2)-1).max()>1e-9):
            raise ValueError('invalid calls')
        reaches=np.ones((seats,169))
        for j,k in enumerate(h):
            node=ancestors[h[:j]]
            w=np.asarray(node['probabilities'])
            if (w.shape!=(169,len(node['actions'])) or not np.isfinite(w).all() or
                w.min()<0 or abs(w.sum(axis=1)-1).max()>1e-9):
                raise ValueError('invalid prefix')
            reaches[node['actor']]*=w[:,node['actions'].index(k)]
        yield h,order[0],dict(reaches=reaches[order].tolist(),calls=probs[:,:,1].tolist(),
                              main=main,side=side,cost=cost)


def estimate(blocks):
    return [float(np.mean(blocks)),float(np.std(blocks,ddof=1)/np.sqrt(len(blocks)))]


def summarize(rows):
    reach,equity,a,b,va,vb,moved,always=rows.T
    return {key:estimate(v*1000) for key,v in dict(reach=reach,equity_mass=equity,calls=a,
            replacement_calls=b,own=va,replacement=vb,change=vb-va,moved=moved,
            always=always).items()}


def audit(binary,left,right,seats,stack,samples,seed):
    if samples<=0 or samples%40 or seed<0:
        raise ValueError('positive sample count divisible by 40 and unsigned seed required')
    lines=[]
    total=np.zeros((40,8))
    with subprocess.Popen([binary],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as job:
        try:
            for i,(path,actor,trial) in enumerate(inputs(left,right,seats,stack)):
                print(json.dumps(dict(**trial,samples=samples,seed=seed+i),allow_nan=False),file=job.stdin,flush=True)
                scale,values=json.loads(job.stdout.readline())
                blocks=np.asarray(values,dtype=float)*scale*(40/samples)
                if blocks.shape!=total.shape or not np.isfinite(blocks).all() or scale<0:
                    raise ValueError('invalid simulator output')
                total+=blocks
                lines.append(dict(path=path,actor=actor,main=trial['main'],side=trial['side'],
                                  cost=trial['cost'],stats=summarize(blocks)))
        finally:
            job.stdin.close()
        if job.wait() or not lines:
            raise ValueError('failed simulation or no applicable history')
    return dict(binary=checksum(binary),left=checksum(left),right=checksum(right),seats=seats,stack=stack,
                attempts_per_history=samples,first_seed=seed,totals=summarize(total),lines=lines)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for key in ['binary','left','right','out']:
        p.add_argument(key,type=Path)
    p.add_argument('--seats',type=int,required=True)
    p.add_argument('--stack',type=int,default=150)
    p.add_argument('--samples',type=int,default=8000)
    p.add_argument('--seed',type=int,default=143000)
    args=p.parse_args()
    doc=audit(args.binary,args.left,args.right,args.seats,args.stack,args.samples,args.seed)
    with args.out.open('x',encoding='utf8') as f:
        json.dump(doc,f,allow_nan=False,indent=2);f.write('\n')
    print('CLOSING_AUDIT',len(doc['lines']),doc['totals'])
