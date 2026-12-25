"""Compare BB re-entry with solutions derived solely from past prices.

All controls leave each raise probability unchanged. No validation bank is
used to set a movement or to choose which snapshot of a fit to use.
"""
import argparse
from pathlib import Path
import json

import numpy as np

from closing_reach import read_table
from entry_fit import read_holdout, target
from entry_mix import robust
from screen import checksum


def window(trial, spot):
    steps=spot['snapshots']
    n=trial['options']['iterations']
    if len(steps)!=3 or [x['t'] for x in steps]!=[n//4,n//2,n]:
        raise ValueError('expected quarter, half and complete panels')
    def count(t):
        # The first probe is tick 0, followed by one every third tick.
        return np.bincount((53*np.arange(169))%169,
            weights=((t+2)//3+168-np.arange(169))//169,minlength=169).astype(int)
    b,c=map(count,[n//2,n])
    if (b>=c).any() or not np.array_equal(c,spot['visits']):
        raise ValueError('not a stratified run')
    full=np.array(steps[2]['call'])
    late=(c*full-b*np.array(steps[1]['call']))/(c-b)
    return np.stack([full,late])


def controls(states,tables,fit,learners):
    result={}
    for h,(_,p,f,c,wc,wf) in states.items():
        old=p[:,c]
        v=np.stack([b[h][2] for b in [tables,*fit]])*wc+2*wf
        cap=p[:,f]+old
        # All feasible call changes are in [-old, fold]. Two nonnegative
        # moves, one in each direction, give precisely this same interval.
        x,y,bound=robust(np.c_[v*p[:,f],-v*old])
        move=x[:169]*p[:,f]-x[169:]*old
        if not abs(min(v@move)-bound)<1e-10:
            raise ValueError('incorrect combined move')
        shifts={'old':np.where(v[0]>0,p[:,f],np.where(v[0]<0,-old,0.)),
                'consensus':np.where((v>0).all(axis=0),p[:,f],np.where((v<0).all(axis=0),-old,0.)),
                'robust':move}
        for trial,rows in learners:
            item=rows[h]
            if item['node']!=tables[h][0]:
                raise ValueError('wrong terminal for trial')
            full,tail=window(trial,item)
            key=str(trial['options']['seed'])
            shifts['joint-'+key]=full-old
            shifts['late-'+key]=tail-old
        for tag,m in shifts.items():
            if not np.isfinite(m).all() or (m+old < -1e-12).any() or (m+old>cap+1e-12).any():
                raise ValueError('moved a raise or invalid weight: '+tag)
        result[h]=(shifts,y,bound)
    return result


def evaluate(states,tables,fit,changes,validation,fresh):
    totals={}
    nodes=[]
    for h,(_,p,f,c,wc,wf) in states.items():
        moves,dual,upper=changes[h]
        prices=np.stack([tables[h][2],*[x[h][2]for x in fit],fresh[h],*[x[h][2]for x in validation]])
        edges=wc*prices+2*wf
        detail={}
        for key,change in moves.items():
            total=totals.setdefault(key,dict(gain=np.zeros(len(prices)),calls=0.,moved=0.))
            gain=edges@change
            total['gain']+=gain
            total['moved']+=float(wc@abs(change))
            total['calls']+=float(wc@change)
            detail[key]=gain.tolist()
        nodes.append(dict(path=h,gains=detail,dual=dual,upper=upper))
    for total in totals.values():
        total['gain']=total['gain'].tolist()
    return dict(fit=1+len(fit),totals=totals,nodes=nodes)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for field in ('profile','bank','holdout','report'):
        p.add_argument(field,type=Path)
    p.add_argument('--seats',type=int,required=True)
    p.add_argument('--amount',type=int,required=True)
    p.add_argument('--fit',type=Path,nargs='*',default=[])
    p.add_argument('--check',type=Path,nargs='*',default=[])
    p.add_argument('--learn',type=Path,nargs='+',required=True)
    a=p.parse_args()
    if a.report.exists():
        raise FileExistsError(a.report)
    states,tables,_=target(a.profile,a.bank,a.seats,a.amount)
    ids=list(map(checksum,[a.bank,*a.fit,a.holdout,*a.check,*a.learn]))
    if len(set(ids))!=len(ids):
        raise ValueError('repeated data')
    fit=[read_table(f,states)for f in a.fit]
    learners=[]
    for file in a.learn:
        trial=json.loads(file.read_bytes())
        rows={tuple(r['path']):r for r in trial['rows']}
        if len(rows)!=len(trial['rows']) or rows.keys()!=states.keys():
            raise ValueError('mismatched path sets')
        learners.append((trial,rows))
    plan=controls(states,tables,fit,learners)
    held=json.loads(a.holdout.read_bytes())
    if len({t['options']['seed']for t,_ in learners}|{held['options']['seed']})!=len(learners)+1:
        raise ValueError('repeated board seed')
    fresh=read_holdout(held,states,tables)
    result=evaluate(states,tables,fit,plan,[read_table(f,states)for f in a.check],fresh)
    result.update(profile=checksum(a.profile),sources=ids,seconds=[r['seconds']for r,_ in learners])
    with a.report.open('x',encoding='utf8')as o:
        json.dump(result,o,indent=2,allow_nan=False)
        o.write('\n')
    print('CONTROL_ENTRY',a.report,[(k,round(v['gain'][result['fit']]*1000,5))for k,v in result['totals'].items()])


if __name__=='__main__':
    main()
