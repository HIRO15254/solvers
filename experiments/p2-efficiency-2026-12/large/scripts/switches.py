"""Order-averaged attribution of PF outcome gaps. Not an EV or equilibrium test."""
from argparse import ArgumentParser
import json
from math import comb, sqrt, isclose
from pathlib import Path
from statistics import mean, stdev
import subprocess
import tempfile

from played import classify
from screen import checksum


STAGES=['unopened','open','3bet','4bet+']
BLINDS=['rest','sb_first','sb_later','bb']
METRICS=['flop','multi','cap','locked','xx','rake_chips']
ROUTES=['hu_0_1','hu_2','hu_3_plus','multi_0_1','multi_2','multi_3_plus']


def effects(values):
    shares=[]
    for i in range(4):
        bit=1<<i
        shares.append(sum((values[s|bit]-values[s])/(4*comb(3,s.bit_count())) for s in range(16) if not s&bit))
    delta=values[-1]-values[0]
    if not isclose(delta,sum(shares),abs_tol=1e-10):
        raise ValueError('attribution mismatch')
    return [values[0],values[-1],delta,*shares]


def open_parts(blocks,seats,*,lines=False):
    """Reconcile every block in integer units of 1/24 deal before averaging."""
    changes,visits={},{}
    totals=[]
    for base,parts,actual in blocks:
        for bit in ((1,2,4,8) if lines else (2,)):
            expected=[2*sum((base[m|bit][j]-base[m][j])*(3 if m in (0,15-bit) else 1)
                            for m in range(16) if not m&bit) for j in range(6)]
            if expected!=[sum(row[j] for k,row in parts if not lines or k[0]==bit) for j in range(6)]:
                raise ValueError('decision attribution does not telescope')
        totals.append(base)
        for rows,dest,width,columns in ((parts,changes,5,6),(actual,visits,4,2)):
            seen=set()
            for key,row in rows:
                key=tuple(key)
                if len(key)!=width or key in seen or len(row)!=columns:
                    raise ValueError('invalid decision record')
                if lines:
                    if key[0] not in (1,2,4,8) or key[1]<0 or not 0<=key[2]<seats or min(key[3:])<0:
                        raise ValueError('invalid line key')
                elif (key[0]==key[1] or not all(0<=s<seats for s in key[:2]) or
                      not 0<=key[2]<=seats-2 or not all(0<=action<=2 for action in key[3:])):
                    raise ValueError('invalid open decisions')
                seen.add(key)
                if key not in dest:
                    dest[key]=[0]*columns
                for i,v in enumerate(row):
                    dest[key][i]+=v
    return totals,dict(scale=24,changes=sorted(changes.items()),visits=sorted(visits.items()))


def paired_difference(blocks, deals):
    """Use 40 independent deal blocks; keep covariance within each paired block."""
    if len(blocks) != 40:
        raise ValueError('incomplete paired run')

    def summarize(samples):
        return dict(value=mean(samples), se=stdev(samples)/sqrt(len(samples)))

    rows = {}
    for j, metric in enumerate(METRICS):
        samples = []
        for left, right, (forward, reverse) in blocks:
            if any(len(v) != len(METRICS) for v in (left, right, forward, reverse)):
                raise ValueError('incomplete metrics')
            change = right[j] - left[j]
            both = (forward[j] - reverse[j])/2
            samples.append([x*40/deals for x in (left[j], right[j], change, forward[j], -reverse[j],
                                                   both, both-change, forward[j]+reverse[j])])
        names = ('from', 'to', 'sampled', 'forward', 'reverse', 'integrated', 'difference', 'order_gap')
        rows[metric] = {k: summarize(col) for k, col in zip(names, zip(*samples), strict=True)}
    return rows


def measure(binary,left,right,ends,seats,cap,deals,*,routes=False,blind_split=False,open_split=False,smooth=False,line_split=False):
    if min(cap,deals)<=0 or deals%40:
        raise ValueError('positive cap and a positive multiple of 40 deals required')
    with tempfile.TemporaryDirectory()as tmp:
        table=Path(tmp)/'leaves.jsonl'
        with table.open('w',encoding='utf8')as out:
            for path,(pot,k,raises,locked) in ends.items():
                if routes:
                    # Count each flop exactly once, by the number of players
                    # left and the final raise level, not the changed decision.
                    values=[0]*len(ROUTES)
                    if k>=2:
                        values[3*(k>=3)+max(0,min(raises,3)-1)]=1
                else:
                    charge=min((pot+19)//20,cap)if k>=2 else 0
                    values=[k>=2,k>=3,charge==cap,locked,not raises and k==2 and path[-2:]==('check','check'),charge]
                print(json.dumps([path,list(map(int,values))],separators=(',',':')),file=out)
        if sum((blind_split,open_split,line_split))>1:
            raise ValueError('choose a single partition')
        command='--open-switches' if open_split else '--blind-switches' if blind_split else '--switches'
        if line_split:
            command='--line-switches'
        if smooth:
            if routes or blind_split or open_split or line_split:
                raise ValueError('integrated differences are totals, not attributions')
            command='--smooth-delta'
        proc=subprocess.run([binary,command,str(seats),str(deals),table,left,right],check=True,stdout=subprocess.PIPE)
    blocks=[json.loads(r)for r in proc.stdout.splitlines()]
    if smooth:
        return dict(binary=checksum(binary),left=checksum(left),right=checksum(right),seats=seats,
                    cap=cap,deals=deals,rows=paired_difference(blocks,deals))
    if open_split or line_split:
        blocks,detail=open_parts(blocks,seats,lines=line_split)
    if len(blocks)!=40 or any(len(b)!=16 for b in blocks):
        raise ValueError('incomplete combinations')
    rows={}
    groups=BLINDS if blind_split else STAGES
    for j,key in enumerate(ROUTES if routes else METRICS):
        samples=[effects([r[j]*40/deals for r in b]) for b in blocks]
        rows[key]={k:dict(value=mean(y),se=stdev(y)/sqrt(len(y))) for k,y in zip(['from','to','gap',*groups],zip(*samples),strict=True)}
        print('SWITCH',key,*[round(x['value'],7)for x in rows[key].values()],flush=True)
    result=dict(binary=checksum(binary),left=checksum(left),right=checksum(right),seats=seats,cap=cap,deals=deals,rows=rows)
    if open_split or line_split:
        result['open_parts' if open_split else 'line_parts']=detail
    return result


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path);p.add_argument('left',type=Path);p.add_argument('right',type=Path)
    p.add_argument('--live',type=int,nargs='+',required=True);p.add_argument('--ante',type=int,nargs='+',required=True)
    p.add_argument('--stack',type=int,required=True);p.add_argument('--cap',type=int,required=True)
    p.add_argument('--deals',type=int,default=1000000);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--routes',action='store_true',help='split flops by active seats and total raises')
    p.add_argument('--smooth',action='store_true',help='integrate action differences on paired walks instead of splitting by stage')
    p.add_argument('--blind-split',action='store_true',help='separate the all-folds-to-SB subgame by actor')
    p.add_argument('--open-split',action='store_true',help='attribute facing-open changes by opener, responder, prior callers and action')
    p.add_argument('--line-split',action='store_true',help='attribute every stage by decision index and action pair')
    a=p.parse_args()
    if any(x<0 or y<0 or x+y>=a.stack for x,y in zip(a.live,a.ante,strict=True)):
        raise ValueError('invalid full stack inputs')
    terminals=classify(a.left,a.live,a.ante,a.stack,None)
    r=measure(a.binary,a.left,a.right,terminals,len(a.live),a.cap,a.deals,routes=a.routes,blind_split=a.blind_split,open_split=a.open_split,smooth=a.smooth,line_split=a.line_split)
    r.update(live=a.live,ante=a.ante,stack=a.stack)
    with a.out.open('x',encoding='utf8')as f:
        json.dump(r,f,indent=2,allow_nan=False);f.write('\n')
