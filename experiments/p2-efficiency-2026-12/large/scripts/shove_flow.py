"""Price the BB shove and both responses against folding, on actual reach.

Equal-stack cash, both blinds and BB ante each one. Only includes spots
where the BB can fold, and exactly two other players remain. No extra
bets after PF. The order of the first two opponents is their response order.
"""
from argparse import ArgumentParser
from collections import defaultdict
import json
from pathlib import Path
import subprocess
import numpy as np

from first_response import stream
from closing_showdown import estimate
from played import terminal
from screen import checksum


def inputs(path,seats,stack,*,add=None,donor=None):
    if add not in (None,'bb','first','second') or (add is None and donor is not None):
        raise ValueError('specify one role for a fold transfer')
    if seats not in range(3,10) or stack<40:
        raise ValueError('need 3 to 9 players and capped rake')
    live=[0,1,1]+[0]*(seats-3)
    ante=[0,0,1]+[0]*(seats-3)
    shove=f'raise-to:{stack-1}:all-in'
    roots=[]
    actors={}
    below={}
    for n in stream(path):
        h=tuple(n['path'])
        if h in actors or n['actor'] not in range(seats):
            raise ValueError('invalid node')
        actors[h]=n['actor']
        if n['actor']==2 and 'fold' in n['actions'] and shove in n['actions'] and h.count('fold')==seats-3:
            roots.append(h)
        if shove in h:
            below[h]=n
    ancestors={h[:i] for h in roots for i in range(len(h)+1)}
    below.update((tuple(n['path']),n) for n in stream(path) if tuple(n['path']) in ancestors)
    source={}
    if donor is not None:
        for n in stream(donor):
            h=tuple(n['path'])
            if h in below:
                if h in source or any(n[k]!=below[h][k] for k in ('actor','actions')):
                    raise ValueError('invalid donor tree')
                source[h]=n
        if source.keys()!=below.keys():
            raise ValueError('missing donor history')
    def paths(h):
        if h not in actors:
            yield h
        else:
            for label in below[h]['actions']:
                yield from paths((*h,label))
    for root in roots:
        first=actors[(*root,shove)]
        folded=[actors[root[:j]] for j,label in enumerate(root) if label=='fold']
        second,=set(range(seats))-set(folded)-{first,2}
        order=[first,second,2,*folded]
        if sorted(order)!=list(range(seats)):
            raise ValueError('inconsistent seats')
        for h in paths((*root,shove)):
            pot,k,_,locked=terminal(h,actors,live,ante,stack)
            index=None
            if add is not None:
                index=len(root)+['bb','first','second'].index(add)
                if add!='bb' and not h[index].startswith('call:'):
                    continue
            reach=np.ones((seats,169))
            paid=live.copy()
            active=set(range(seats))
            for j,label in enumerate(h):
                n=below[h[:j]]
                if j==len(root):
                    before=np.array(paid)[order[:3]]
                seat=n['actor']
                m=np.asarray(n['probabilities'])
                if (m.shape!=(169,len(n['actions'])) or not np.isfinite(m).all() or
                    m.min()<0 or abs(m.sum(axis=1)-1).max()>1e-9):
                    raise ValueError('invalid action probabilities')
                choice=n['actions'].index(label)
                if j==index:
                    if seat!=dict(bb=2,first=first,second=second)[add]:
                        raise ValueError('unexpected decision order')
                    reach[seat]*=m[:,n['actions'].index('fold')]
                    if donor is not None:
                        other=np.asarray(source[h[:j]]['probabilities'])
                        if (other.shape!=m.shape or not np.isfinite(other).all() or
                            other.min()<0 or abs(other.sum(axis=1)-1).max()>1e-9):
                            raise ValueError('invalid donor probabilities')
                        reach[seat]*=other[:,choice]
                else:
                    reach[seat]*=m[:,choice]
                if label=='fold':
                    active.remove(seat)
                elif label.startswith('raise-to:'):
                    paid[seat]=int(label.split(':')[1])
                elif label.startswith('call:'):
                    paid[seat]+=int(label.split(':')[1])
            high,runner=sorted(paid,reverse=True)[:2]
            paid[paid.index(high)]=runner
            mask=int(first in active)+2*int(second in active)
            pot_net=sum(paid)+1-4*(k>1)
            if (2 not in active or len(active)!=k or (k>1 and (pot<80 or pot-4!=pot_net)) or
                    k!=mask.bit_count()+1 or actors[h[:len(root)+2]]!=second):
                raise ValueError('unsupported terminal')
            side=2 if k==3 and locked else 0
            if side!=sum(max(0,x-stack+1) for x in paid):
                raise ValueError('unsupported side pot')
            cost=np.array(paid)[order[:3]]-before
            trial=dict(reaches=reach[order].tolist(),main=pot_net-side,side=side,live=mask)
            yield root,h[len(root)+1:],order[:3],trial,cost,int(sum(before)+sum(paid[i] for i in folded)+1)


def summarize(blocks):
    return {name:estimate(1000*column) for name,column in zip(
        ['reach','first','second','bb','pot_before','rake'],blocks.T,strict=True)}


def audit(binary,path,seats,stack,samples,seed,*,add=None,donor=None):
    if samples<=0 or samples%40 or seed<0:
        raise ValueError('need positive multiple of 40 and unsigned seed')
    totals=np.zeros((40,6))
    routes=defaultdict(lambda:np.zeros_like(totals))
    by_root=defaultdict(lambda:np.zeros_like(totals))
    roles={}
    with subprocess.Popen([binary],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as job:
        try:
            for i,(root,tail,order,trial,cost,pot) in enumerate(inputs(path,seats,stack,add=add,donor=donor)):
                print(json.dumps(dict(**trial,samples=samples,seed=seed+i),allow_nan=False),file=job.stdin,flush=True)
                scale,raw=json.loads(job.stdout.readline())
                blocks=np.asarray(raw,dtype=float)*scale*(40/samples)
                if blocks.shape!=(40,8) or not np.isfinite(blocks).all() or scale<0:
                    raise ValueError('invalid simulator output')
                reach=blocks[:,0]
                blocks[:,1:4]-=reach[:,None]*cost
                blocks[:,4]=reach*pot
                blocks[:,5]=reach*4*(trial['live']!=0)
                if not np.allclose(blocks[:,1:4].sum(axis=1),blocks[:,4]-blocks[:,5],rtol=1e-10,atol=1e-14):
                    raise ValueError('chip conservation failed')
                route='-'.join(x.split(':')[0] for x in tail)
                routes[route]+=blocks[:,:6]
                by_root[root]+=blocks[:,:6]
                roles[root]=order
                totals+=blocks[:,:6]
        finally:
            job.stdin.close()
        if job.wait() or not by_root:
            raise ValueError('failed simulator or no applicable history')
    return dict(profile=checksum(path),binary=checksum(binary),seats=seats,stack=stack,
                from_fold=add,donor=None if donor is None else checksum(donor),
                attempts_per_terminal=samples,first_seed=seed,terminals=i+1,totals=summarize(totals),
                routes={k:summarize(v)for k,v in routes.items()},
                lines=[dict(path=h,seats=roles[h],stats=summarize(v))for h,v in by_root.items()])


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for key in ['binary','profile','out']:
        p.add_argument(key,type=Path)
    p.add_argument('--seats',type=int,required=True)
    p.add_argument('--stack',type=int,default=150)
    p.add_argument('--samples',type=int,default=8000)
    p.add_argument('--seed',type=int,default=151000)
    p.add_argument('--add',choices=['bb','first','second'],help='price only extra shoves or calls from previously folded hands')
    p.add_argument('--donor',type=Path,help='move only the fraction that would take the action in this profile')
    a=p.parse_args()
    doc=audit(a.binary,a.profile,a.seats,a.stack,a.samples,a.seed,add=a.add,donor=a.donor)
    with a.out.open('x',encoding='utf8') as f:
        json.dump(doc,f,allow_nan=False,indent=2);f.write('\n')
    print('FLOW_TOTAL',len(doc['lines']),doc['terminals'],doc['totals'])
