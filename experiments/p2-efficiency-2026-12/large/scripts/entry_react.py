"""Measure a closing Call change before and after adapting the three-way game.

Requires the 1/1/1 full-range cash fixtures used by entry_fit. The two earlier
players' PF decisions are held fixed, including when they would prefer to change.
"""
import argparse
import json
from pathlib import Path

import numpy as np

from closing_reach import read_table
from entry_fit import target, export, read_holdout
from screen import checksum


def consensus(states,banks):
    updates={}
    for h,(_,p,f,c,wc,wf) in states.items():
        prices=np.stack([bank[h][2] for bank in banks])*wc+2*wf
        new=np.where((prices>0.).all(axis=0), p[:,c]+p[:,f],
                     np.where((prices<0.).all(axis=0),0.,p[:,c]))
        if (prices*(new-p[:,c]) < 0).any():
            raise ValueError('opposed transfer')
        updates[h[:-1]]=(p,f,c,new)
    return updates


def assess(proof,states,tables,trial,updates,oracle=None):
    seen=set()
    rows=[]
    for node in proof['rows']:
        h=tuple(node['path'])
        if h in seen or h not in states or tables[h][0]!=node['node']:
            raise ValueError('unexpected closing line')
        seen.add(h)
        seats,p,f,c,wc,wf=states[h]
        seat2,pt,ft,ct,wct,wft=trial[h]
        if seats!=node['active'] or seats!=seat2 or (f,c)!=(ft,ct) or pt.shape!=p.shape:
            raise ValueError('changed actions or players')
        np.testing.assert_array_equal(wc,wct)
        np.testing.assert_array_equal(wf,wft)
        np.testing.assert_allclose(pt[:,c],updates[h[:-1]][-1],atol=1e-13,rtol=0.)
        np.testing.assert_allclose(pt[:,c]+pt[:,f],p[:,c]+p[:,f],atol=1e-13,rtol=0.)
        np.testing.assert_array_equal(np.delete(pt,[c,f],axis=1),np.delete(p,[c,f],axis=1))
        old,new=(np.asarray(node[k][seats.index(2)])for k in ['base','new'])
        if old.shape!=(169,) or new.shape!=(169,) or not np.isfinite([old,new]).all():
            raise ValueError('missing continuation')
        if oracle is not None:
            np.testing.assert_array_equal(old,oracle[h])
        d=pt[:,c]-p[:,c]
        if node['changed']!=bool(np.any(d!=0)):
            raise ValueError('retrained a different range')
        before=float(d@(old*wc+2*wf))
        after=float(d@(new*wc+2*wf))
        react=float((pt[:,c]*wc)@(new-old))
        incumbent=float((p[:,c]*wc)@(new-old))
        # Two equivalent paths between the diagonal points of the 2x2 game.
        diag=float(wc@(pt[:,c]*new-p[:,c]*old)-2*wf@(pt[:,f]-p[:,f]))
        if max(abs(diag-before-react),abs(diag-after-incumbent))>1e-12:
            raise ValueError('reaction accounting mismatch')
        rows.append(dict(node=node['node'],path=h,before=before,after=after,
                         reaction=react,incumbent=incumbent,diagonal=diag,
                         changed=int(np.count_nonzero(d)),calls=float(wc@d),moved=float(wc@abs(d))))
    if seen!=states.keys():
        raise ValueError('missing closing decision')
    metrics=['before','after','reaction','incumbent','diagonal','changed','calls','moved']
    return dict(seed=proof['seed'],seconds=proof['seconds'],rows=rows,
                totals={key:sum(row[key]for row in rows) for key in metrics})


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('base','trial'):
        p.add_argument(key,type=Path)
    p.add_argument('--banks',type=Path,nargs='+',required=True)
    p.add_argument('--seats',type=int,required=True)
    p.add_argument('--amount',type=int,required=True)
    p.add_argument('--grade',type=Path,nargs=2,metavar=('REACTIONS','REPORT'))
    p.add_argument('--oracle',type=Path)
    a=p.parse_args()
    ids=list(map(checksum,a.banks))
    if len(set(ids))!=len(ids):
        raise ValueError('repeated bank')
    states,t,_=target(a.base,a.banks[0],a.seats,a.amount)
    updates=consensus(states,[t,*[read_table(path,states)for path in a.banks[1:]]])
    if not a.grade:
        export(a.base,a.trial,updates)
        print('CONSENSUS_READY',a.trial,len(updates),checksum(a.trial),flush=True)
        return
    proof,report=a.grade
    values=json.loads(proof.read_bytes())
    trial,_,_=target(a.trial,a.banks[0],a.seats,a.amount)
    oracle=None
    if a.oracle:
        hold=json.loads(a.oracle.read_bytes())
        if hold['options']['seed']!=values['seed']:
            raise ValueError('different boards')
        oracle=read_holdout(hold,states,t)
    result=assess(values,states,t,trial,updates,oracle)
    result.update(base=checksum(a.base),trial=checksum(a.trial),banks=ids,source=checksum(proof),oracle=checksum(a.oracle) if a.oracle else None)
    with report.open('x',encoding='utf8')as f:
        json.dump(result,f,indent=2,allow_nan=False)
        f.write('\n')
    print('REACTION_CHECKED',report,result['totals'],flush=True)


if __name__=='__main__':
    main()
