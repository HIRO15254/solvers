"""Blind 4-to-64-board samples from earlier HU finite populations, available means fixed."""
from argparse import ArgumentParser
from pathlib import Path

import numpy as np

from board_fit import inputs,estimates
from ordered_train import load,write


def resample(x,d,w,cd,n,seed,repeats):
    rng=np.random.default_rng(seed)
    known=x.mean(axis=0)
    truth=d.mean(axis=0)
    gap=truth+cd
    sums={}
    for _ in range(repeats):
        ix=rng.permutation(len(x)).reshape(-1,n)
        a,b=x[ix],d[ix]
        dx=a-a.mean(axis=1,keepdims=True)
        dd=b-b.mean(axis=1,keepdims=True)
        var=(dx*dx).mean(axis=1)
        cov=(dx*dd).mean(axis=1)
        shift=a.mean(axis=1)-known
        valid=var>1.e-12*np.maximum((a*a).mean(axis=1),known**2)
        old=estimates(a,b,known,w,adaptive=True)
        def adjusted(denom):
            return b.mean(axis=1)-shift*np.divide(cov,denom,where=valid,out=np.zeros_like(cov))
        if not np.allclose(adjusted(var),old['fit'],rtol=1e-11,atol=1e-11):
            raise ArithmeticError('different baseline prices')
        anchor=adjusted(var+shift**2/(n+1))
        # Direct augmented-data regression: one observation at the known X,
        # with the current sample mean residual. Neither sees the target D.
        if not sums:
            ax=np.concatenate((a,np.broadcast_to(known,a[:,0:1].shape)),axis=1)
            bx=np.concatenate((b,b.mean(axis=1,keepdims=True)),axis=1)
            ax-=ax.mean(axis=1,keepdims=True)
            bx-=bx.mean(axis=1,keepdims=True)
            check=b.mean(axis=1)-shift*np.divide((ax*bx).sum(axis=1),(ax*ax).sum(axis=1),where=valid,out=np.zeros_like(var))
            if not np.allclose(check,anchor,rtol=1e-10,atol=1e-10):
                raise ArithmeticError('different augmented fit')
        for name,pred in [('current',old['fit']),('unit',old['plain']),('anchor',anchor),('leverage',old['leverage'])]:
            err=pred-truth
            loss=np.maximum(gap,0.)-(cd+pred>0.)*gap
            if name not in sums:
                sums[name]=np.zeros((3,169))
            sums[name][0]+=err.mean(axis=0)
            sums[name][1]+=(err**2).mean(axis=0)
            sums[name][2]+=loss.mean(axis=0)
    return {k:dict(rmse=float(np.sqrt(mse@w)),bias_rms=float(np.sqrt((bias*bias)@w)),loss=float(loss@w))
            for k,(bias,mse,loss) in ((k,r/repeats) for k,r in sums.items())}


def run(root,cases):
    proof=load(root/'board-contrast.json')
    old=load(root/'board-fit.json')
    output=[]
    for (raw,subset),ref in zip(cases,old['cases'],strict=True):
        meta,_,x,d,w,cd=inputs(raw,subset,proof)
        if any(ref[k]!=v for k,v in meta.items()):
            raise ValueError('different population or hand weights')
        scores={}
        for n in (4,8,16,32,64):
            scores[n]=r=resample(x,d,w,cd,n,old['seed'],old['repeats'])
            if n>=8 and any(abs(ref['scores'][str(n)]['fit'][k]-v)>1e-11 for k,v in r['current'].items()):
                raise ValueError('old fit not replicated')
            print(n,[(k,round(r['anchor'][k]/r['current'][k],5)) for k in ('rmse','loss','bias_rms')])
        output.append(dict(meta,scores=scores))
    write(root/'anchor-population.json',dict(seed=old['seed'],repeats=old['repeats'],cases=output))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('--case',action='append',nargs=2,type=Path,required=True)
    args=p.parse_args()
    run(args.root,args.case)
