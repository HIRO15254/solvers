"""Classify actual PF terminal visits. Full-range equal-stack cash, 5% rounded up by chip.

The charge is the rake if no more chips enter the pot. It is not the realized
rake after playing the postflop strategy. All labels use chips (not BB).
"""
from argparse import ArgumentParser
from collections import Counter
import json
from pathlib import Path
import subprocess

from compare import index
from screen import checksum


def terminal(path,actors,live,ante,stack):
    paid=list(live);active=set(range(len(live)));raises=0
    for i,action in enumerate(path):
        s=actors[path[:i]]
        if s not in active or paid[s]+ante[s]>=stack:
            raise ValueError('inactive seat acted')
        if action=='fold':
            active.remove(s)
        elif action=='check':
            if paid[s]!=max(paid):
                raise ValueError('check facing a bet')
        else:
            move,amount,*flag=action.split(':');amount=int(amount)
            if move=='call' and paid[s]+amount==min(max(paid),stack-ante[s]):
                paid[s]+=amount
            elif move=='raise-to' and amount>max(paid):
                raises+=1;paid[s]=amount
            else:
                raise ValueError(f'unsupported action {action}')
            if paid[s]+ante[s]>stack or flag!=(['all-in'] if paid[s]+ante[s]==stack else []):
                raise ValueError('all-in flag or stack mismatch')
    if len(active)<2:
        return 0,1,raises,False
    high,second=sorted(paid,reverse=True)[:2]
    pot=sum(paid)+sum(ante)-(high-second)
    if any(paid[i]<second and paid[i]+ante[i]<stack for i in active):
        raise ValueError('unmatched live bet')
    locked=sum(paid[i]+ante[i]<stack for i in active)<2
    return pot,len(active),raises,locked


def classify(profile,live,ante,stack,tables):
    with index(profile) as (nodes,_):
        actors={path:row[0] for path,row in nodes.items()}
        ends={path+(a,) for path,(_,actions,_) in nodes.items()for a in actions if path+(a,) not in nodes}
    if set(actors.values())!=set(range(len(live))):
        raise ValueError('wrong seat count')
    result={path:terminal(path,actors,live,ante,stack) for path in ends}
    if tables:
        with tables.open('rb') as f:
            for line in f:
                row=json.loads(line)
                pot,n,_,_=result[tuple(row['path'])]
                if pot!=row['pot'] or n!=len(row['active']):
                    raise ValueError(f"terminal mismatch {row['node']}: {pot} vs {row['pot']}")
    return result


def assess(binary,source,ends,seats,deals,cap):
    totals=Counter();pots=Counter();families=Counter();boundaries=Counter();seen=set()
    with subprocess.Popen([binary,'--terminals',str(seats),str(deals),source],stdout=subprocess.PIPE) as job:
        for line in job.stdout:
            prefix,a,n=json.loads(line);path=tuple(prefix)+(a,)
            if path in seen or n<0:
                raise ValueError('duplicate path or invalid count')
            seen.add(path)
            pot,k,raises,locked=ends[path]
            if not n:
                continue
            if k==1:
                totals['no_flop']+=n
                continue
            charge=min((pot+19)//20,cap)
            totals['flop']+=n;totals['rake_chips']+=n*charge
            if locked:
                totals['locked']+=n
            if k>=3:
                totals['multi']+=n
            if not raises and k==2 and path[-2:]==('check','check'):
                totals['xx']+=n
            if charge==cap:
                totals['cap']+=n
            if 1<=pot%20<=4 and 0<pot//20<cap:
                boundaries[pot//20*20]+=n
            pots[pot]+=n;families[raises]+=n
        if job.wait():
            raise ValueError('failed to sample terminal histories')
    if seen!=ends.keys() or totals['no_flop']+totals['flop']!=deals:
        raise ValueError('inconsistent tree or sample size')
    return dict(profile=checksum(source),deals=deals,totals=totals,over=boundaries,pots=pots,raises=families)


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path)
    p.add_argument('profiles',nargs='+',type=Path)
    p.add_argument('--live',type=int,nargs='+',required=True)
    p.add_argument('--ante',type=int,nargs='+',required=True)
    p.add_argument('--stack',type=int,required=True)
    p.add_argument('--cap',type=int,required=True)
    p.add_argument('--tables',type=Path)
    p.add_argument('--deals',type=int,default=1000000)
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    if a.cap<=0 or a.deals<=0 or any(x<0 or y<0 or x+y>=a.stack for x,y in zip(a.live,a.ante,strict=True)):
        raise ValueError('invalid cash inputs')
    ends=classify(a.profiles[0],a.live,a.ante,a.stack,a.tables)
    doc=dict(binary=checksum(a.binary),live=a.live,ante=a.ante,stack=a.stack,cap=a.cap,terminals=len(ends),rows=[])
    for source in a.profiles:
        row=assess(a.binary,source,ends,len(a.live),a.deals,a.cap);doc['rows'].append(row)
        print('PLAYED',source,dict(row['totals']),dict(row['over']),flush=True)
    with a.out.open('x',encoding='utf8')as f:
        json.dump(doc,f,indent=2,allow_nan=False);f.write('\n')


if __name__=='__main__':
    main()
