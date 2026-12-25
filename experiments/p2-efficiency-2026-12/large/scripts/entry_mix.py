"""Choose a movement between a solved BB strategy and a conditional joint fit.

Only the original price and the co-trained price (and optionally extra fit
banks) enter selection. Do not select using the re-solved fixed-range bank.
"""
import argparse
import json
from pathlib import Path

import numpy as np
from scipy.optimize import linprog

from closing_reach import read_table
from entry_fit import target, read_holdout, export
from screen import checksum


def robust(gains):
    """Maximize the minimum aggregate gain over banks, certifying by the dual."""
    m,n=gains.shape
    if not m or not n or not np.isfinite(gains).all():
        raise ValueError('invalid gain matrix')
    scale=abs(gains).max()
    if not scale:
        return np.zeros(n), [1/m]*m, 0.
    # Arbitrary box bounds [0,1]. Scaling preserves every nonzero movement.
    a=gains/scale
    sol=linprog(np.r_[np.zeros(n),-1.],np.c_[-a,np.ones(m)],np.zeros(m),
                bounds=[(0.,1.)]*n+[(None,None)],method='highs-ds',
                options={'primal_feasibility_tolerance':1e-10,'dual_feasibility_tolerance':1e-10})
    if not sol.success:
        raise ValueError(sol.message)
    x=sol.x[:-1].clip(0.,1.)
    y=(-sol.ineqlin.marginals).clip(min=0.)
    if not y.sum():
        raise ValueError('missing dual weights')
    y/=y.sum()
    bound=np.maximum(y@gains,0.).sum()
    value=min(gains@x)
    if not -1e-10<=value<=bound+1e-10 or bound-value>1e-10:
        raise ValueError('uncertified worst-case gain')
    return x,y.tolist(),float(bound)


def compare(states,tables,fit,validation,data,held,mode):
    if data['options']['seed']==held['options']['seed']:
        raise ValueError('not independent')
    probes={tuple(r['path']):r for r in data['rows']}
    if probes.keys()!=states.keys() or len(data['rows'])!=len(states):
        raise ValueError('missing or repeated entry')
    price_rows=[]
    mass=[]
    changes=[]
    for h,(_,p,f,c,wc,wf) in states.items():
        r=probes[h]
        a=np.asarray(r['snapshots'][-1]['call'])
        if (r['node']!=tables[h][0] or r['snapshots'][-1]['t']!=data['options']['iterations'] or
            a.shape!=(169,) or not np.isfinite(a).all() or (a<0).any() or (a>p[:,c]+p[:,f]+1e-13).any()):
            raise ValueError('wrong candidate or weights')
        co=np.asarray(r['values'])[:,0]
        price_rows.append(np.stack([tables[h][2],co,*[b[h][2] for b in fit]])*wc+2*wf)
        changes.append(np.minimum(a,p[:,c]+p[:,f])-p[:,c])
        mass.append(wc)
    d=np.stack(changes)
    wc=np.stack(mass)
    gains=np.stack(price_rows)*d[:,None,:]
    weights=[]
    certificates=[]
    for g in gains:
        if mode=='maxmin':
            x,dual,bound=robust(g)
            certificates.append(dict(banks=dual,bound=bound))
        elif mode=='agree':
            x=(g>0).all(axis=0).astype(float)
        else:
            raise ValueError('unknown mode')
        weights.append(x)
    change=d*np.stack(weights)
    # The separate test data is accessed only after the entire move is fixed.
    fresh=read_holdout(held,states,tables)
    moves={}
    checks=[]
    for i,(h,(_,p,f,c,w,wf)) in enumerate(states.items()):
        check=np.stack([fresh[h],*[b[h][2] for b in validation]])*w+2*wf
        checks.append(np.concatenate([price_rows[i],check]))
        moves[h[:-1]]=(p,f,c,p[:,c]+change[i])
    all_edges=np.stack(checks)
    raw=np.einsum('ijk,ik->ij',all_edges,d)
    scored=np.einsum('ijk,ik->ij',all_edges,change)
    summary=dict(fit=len(fit)+2,certificates=certificates,
                 raw=raw.sum(axis=0).tolist(),gains=scored.sum(axis=0).tolist(),
                 by_path=[dict(path=h,gains=v.tolist()) for h,v in zip(states,scored,strict=True)],
                 moved=float((wc*abs(change)).sum()),calls=float((wc*change).sum()))
    return summary,moves


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for field in ('profile','bank','learn','holdout','report'):
        p.add_argument(field,type=Path)
    p.add_argument('--seats',type=int,required=True)
    p.add_argument('--amount',type=int,required=True)
    p.add_argument('--fit',type=Path,nargs='*',default=[])
    p.add_argument('--check',type=Path,nargs='+',required=True)
    p.add_argument('--mode',choices=['maxmin','agree'],required=True)
    p.add_argument('--export',type=Path)
    a=p.parse_args()
    if a.report.exists():
        raise FileExistsError(a.report)
    ids=list(map(checksum,[a.bank,a.learn,a.holdout,*a.fit,*a.check]))
    if len(set(ids))!=len(ids):
        raise ValueError('repeated bank')
    s,t,_=target(a.profile,a.bank,a.seats,a.amount)
    get=lambda files:[read_table(f,s)for f in files]
    result,swaps=compare(s,t,get(a.fit),get(a.check),json.loads(a.learn.read_bytes()),
                         json.loads(a.holdout.read_bytes()),a.mode)
    result.update(mode=a.mode,profile=checksum(a.profile),sources=ids)
    if a.export:
        export(a.profile,a.export,swaps)
        result['trial']=checksum(a.export)
    with a.report.open('x',encoding='utf8') as out:
        json.dump(result,out,indent=2,allow_nan=False)
        out.write('\n')
    print('ENTRY_MIX',a.report,result['fit'],np.round(np.asarray(result['gains'])*1000,6).tolist(),result['calls'],flush=True)


if __name__=='__main__':
    main()
