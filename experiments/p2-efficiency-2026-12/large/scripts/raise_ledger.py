"""Audit backraises after a BB 3bet and one call, from the point of the raise.

Three active seats. Cash, equal stacks, BB ante, SB and BB one chip each.
Fold is zero at the decision in question. The lower estimate uses a policy
which never folds after the flop; the upper estimate allows winning every
unlocked pot plus every opponent's matching stack. Neither prices a PF flat.
"""
from argparse import ArgumentParser
from collections import defaultdict
import json
from pathlib import Path
import subprocess
import numpy as np

from closing_showdown import estimate
from compare import COMBOS
from first_response import stream
from played import terminal
from screen import checksum


def roots(profile,seats,stack):
    actors={}
    options={}
    want=[]
    for row in stream(profile):
        h=tuple(row['path'])
        if h in actors or row['actor'] not in range(seats):
            raise ValueError('invalid tree')
        actors[h]=row['actor']
        options[h]=row['actions']
    for h,actions in options.items():
        raises=[i for i,k in enumerate(h)if k.startswith('raise-to:')]
        if len(raises)!=2 or h.count('fold')!=seats-3 or 'fold' not in actions:
            continue
        j=raises[1]
        if (actors[h[:j]]==2 and h[j]!=f'raise-to:{stack-1}:all-in' and
            sum(k.startswith('call:')for k in h[j+1:])==1):
            want.extend((h,r)for r in actions if r.startswith('raise-to:'))
    if not want:
        raise ValueError('no eligible 4bet')
    return want,actors,options


def branches(node,options):
    if node not in options:
        yield node
    else:
        for action in options[node]:
            yield from branches(node+(action,),options)


def prepare(profile,donor,seats,stack):
    if seats not in range(3,10) or stack<40:
        raise ValueError('expected 3-9 seats and stack >= 40')
    want,actors,options=roots(profile,seats,stack)
    lines=[(h,k,z) for h,k in want for z in branches(h+(k,),options)]
    keys={z[:j]for _,_,z in lines for j in range(len(z))}
    def extract(path,required):
        rows={}
        for row in stream(path):
            prefix=tuple(row['path'])
            if prefix in required:
                m=np.asarray(row['probabilities'])
                if (prefix in rows or row['actor']!=actors[prefix] or row['actions']!=options[prefix] or
                    m.shape!=(169,len(options[prefix])) or not np.isfinite(m).all() or
                    m.min()<0 or abs(m.sum(axis=1)-1).max()>1e-9):
                    raise ValueError('invalid profile or mismatched tree')
                rows[prefix]=dict(zip(options[prefix],m.T,strict=True))
        if rows.keys()!=required:
            raise ValueError('missing decision')
        return rows
    rows=extract(profile,keys)
    added=extract(donor,{h for h,_ in want}) if donor else None
    live=[0,1,1]+[0]*(seats-3)
    ante=[0,0,1]+[0]*(seats-3)
    for h,action,z in lines:
        hero=actors[h]
        pot,k,_,locked=terminal(z,actors,live,ante,stack)
        reach=np.ones((seats,169))
        paid=live.copy()
        alive=set(range(seats))
        for j,move in enumerate(z):
            key=z[:j];seat=actors[key]
            if key==h:
                prior=paid[hero]
            if added is not None and key==h:
                reach[seat]*=rows[h]['fold']*added[h][action]
            else:
                reach[seat]*=rows[key][move]
            if move=='fold':
                alive.remove(seat)
            elif move.startswith('raise-to:'):
                paid[seat]=int(move.split(':')[1])
            elif move.startswith('call:'):
                paid[seat]+=int(move.split(':')[1])
        high,second=sorted(paid,reverse=True)[:2]
        paid[paid.index(high)]=second
        if len(alive)!=k or k not in (1,2,3) or (k>1 and pot!=sum(paid)+1):
            raise ValueError('unbalanced payments')
        net=sum(paid)+1-(min(4,(pot+19)//20)if k>1 else 0)
        cost=paid[hero]-prior
        # Only hero payout is needed. A folded hero has received zero.
        unresolved=k>1 and not locked and hero in alive
        live_mask=0
        side=0
        order=[hero]
        win=hero in alive and k==1
        if hero in alive and k==3:
            other,=alive-{hero,2}
            order=[hero,other,2]
            live_mask=3
            side=sum(max(0,p-stack+1) for p in paid)
            if side not in (0,2) or (side and paid[2]!=stack-1):
                raise ValueError('unsupported side pot')
        elif hero in alive and k==2:
            other,=alive-{hero}
            order=[hero,min(set(range(seats))-alive),other]
            live_mask=1
        order+=sorted(set(range(seats))-set(order))
        trial=dict(reaches=reach[order],main=net-side,side=side,live=live_mask)
        risk=extra=0
        if unresolved:
            behind=stack-paid[hero]-ante[hero]
            others=[stack-paid[seat]-ante[seat] for seat in alive if seat!=hero]
            risk=min(behind,max(others))+4-min(4,(pot+19)//20)
            extra=sum(min(behind,v)for v in others)
        one_chip=(unresolved and k==3 and paid[2]==stack-1 and
                  paid[hero]==stack-1 and risk==1 and extra==1)
        yield (h,action),z[len(h)+1:],hero,trial,cost,win,unresolved,risk,extra,one_chip


def allocation(lines,n):
    # Bound each sample by the product of unconditional class masses times
    # its largest possible payment. The physical-deal correction is constant
    # across terminals at a fixed table size. Keep every terminal in the run.
    scores=[]
    for _,_,_,trial,cost,_,_,risk,extra,_ in lines:
        mass=np.prod(trial['reaches']@COMBOS/1326)
        net=trial['main']+trial['side']
        scores.append(mass*max(cost+risk,net+extra-cost))
    scale=sum(scores)
    if not scale:
        return np.full(len(lines),n,dtype=np.int64)
    available=(n//40-1)*len(lines)
    ideal=np.asarray(scores)*(available/scale)
    bins=np.floor(ideal).astype(np.int64)
    missing=available-int(bins.sum())
    if missing not in range(len(lines)+1):
        raise ValueError('invalid sample allocation')
    bins[np.argsort(bins-ideal,kind='stable')[:missing]]+=1
    return (bins+1)*40


def metrics(x,own):
    keys=['reach','cost','value','call_down_floor','upper','unlocked']
    if own:
        keys.append('deviation_floor')
    return {k:estimate(v*1000) for k,v in zip(keys,x.T,strict=True)}


def audit(binary,profile,seats,stack,n,seed,donor=None,*,weighted=False):
    if n<=0 or n%40 or seed<0:
        raise ValueError('need positive multiple of 40 and unsigned seed')
    own=donor is None
    total=np.zeros((40,7 if own else 6))
    items=prepare(profile,donor,seats,stack)
    counts=[]
    if weighted:
        items=list(items)
        counts=allocation(items,n).tolist()
    details=defaultdict(lambda:np.zeros_like(total))
    first=defaultdict(lambda:np.zeros_like(total))
    with subprocess.Popen([binary],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as job:
        try:
            for j,(root,tail,hero,trial,cost,win,unresolved,risk,extra,one_chip) in enumerate(items):
                count=counts[j] if weighted else n
                payload=dict(trial,reaches=trial['reaches'].tolist(),samples=count,seed=seed+j)
                print(json.dumps(payload,allow_nan=False),file=job.stdin,flush=True)
                scale,raw=json.loads(job.stdout.readline())
                values=np.asarray(raw,dtype=float)*scale*(40/count)
                if values.shape!=(40,8) or scale<0 or not np.isfinite(values).all():
                    raise ValueError('invalid simulation')
                reach=values[:,0]
                net=trial['main']+trial['side']
                gross=reach*net if win else values[:,1]
                profit=gross-cost*reach
                low=profit-risk*reach
                high=(net+extra-cost)*reach if unresolved else profit
                if np.any(low>profit+1e-13) or np.any(high<profit-1e-13):
                    raise ValueError('payoff out of bounds')
                columns=[reach,cost*reach,profit,low,high,reach*unresolved]
                if own:
                    # Separate unilateral deviations, not a joint change:
                    # fold instead of 4bet; as the other covering player,
                    # call instead of folding to the last possible one-chip bet.
                    # Any main-pot gain from that fold is at most the second
                    # player's relinquished showdown share. Calling recovers
                    # at least that share minus one chip.
                    columns.append(-profit-reach if one_chip else -high)
                result=np.column_stack(columns)
                total+=result
                details[(*root,hero)]+=result
                first[tail[0].split(':')[0]]+=result
        finally:
            job.stdin.close()
        if job.wait() or not details:
            raise ValueError('failed counterfactual replay')
    return dict(profile=checksum(profile),binary=checksum(binary),donor=checksum(donor)if donor else None,
                seats=seats,stack=stack,mean_attempts=n,first_seed=seed,terminals=j+1,
                allocation=counts if weighted else None,totals=metrics(total,own),
                bb={k:metrics(v,own)for k,v in first.items()},
                lines=[dict(path=h,action=a,actor=seat,stats=metrics(v,own))for (h,a,seat),v in details.items()])


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for key in ['binary','profile','out']:
        p.add_argument(key,type=Path)
    p.add_argument('--seats',type=int,required=True)
    p.add_argument('--stack',type=int,default=150)
    p.add_argument('--samples',type=int,default=8000)
    p.add_argument('--seed',type=int,default=181000)
    p.add_argument('--donor',type=Path,help='price only additional raises drawn from the original folds')
    p.add_argument('--weighted',action='store_true',help='share fixed attempts by reach and potential exposure')
    a=p.parse_args()
    d=audit(a.binary,a.profile,a.seats,a.stack,a.samples,a.seed,a.donor,weighted=a.weighted)
    with a.out.open('x',encoding='utf8') as f:
        json.dump(d,f,indent=2,allow_nan=False);f.write('\n')
    print('EARLY_RAISE',a.out.name,len(d['lines']),d['totals'])
