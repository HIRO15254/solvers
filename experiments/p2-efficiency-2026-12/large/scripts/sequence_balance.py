"""Match original sequence totals after changes to earlier decisions by the same seat."""
import argparse
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from balance_deep import PLANS
from bank_replay import replay
from ordered_train import load,write
from policy_curve import prepare,curve
from screen import checksum
from transfer_report import check
from transfer_scores import report


def project(q,w,target):
    # Minimize weighted KL to q subject to the original column totals. The
    # largest column is the dependent one: its price is fixed at zero.
    cols=np.arange(q.shape[1])!=target.argmax()
    scale=w.sum()
    if scale<=0 or target.min()<=0 or abs(scale-target.sum())>1e-9:
        raise ValueError('unbalanced parent')
    r=q
    for step in range(48):
        total=w@r
        residual=total-target
        if abs(residual[cols]).max()<1e-13*scale:
            return r,step
        v=r[:,cols]
        h=np.diag(total[cols])-v.T@(w[:,None]*v)
        adjustment=np.linalg.solve(h,residual[cols])
        # A bounded step avoids saturating a nearly pure row in one update.
        shift=np.ones(q.shape[1])
        shift[cols]=np.exp(-adjustment/max(1.,abs(adjustment).max()))
        r=r*shift
        r/=r.sum(axis=1,keepdims=True)
    raise ArithmeticError('sequence totals did not converge')


def apply(pf):
    start=perf_counter()
    policy,weights,_=prepare(pf)
    nodes={tuple(n['path']):n for n in pf['nodes']}
    stats=dict(before=0.,after=0.,visits=0,steps=0,largest=0,total=len(nodes))
    def visit(path,original_shift,prior):
        n=nodes[path]
        seat=n['actor']
        p=policy[path]
        w=weights[path]
        q=curve(p,w,'redistribute')
        desired=w@p
        if seat in prior and p.shape[1]>1:
            r,steps=project(q,prior[seat],desired)
            stats['visits']+=1
            stats['steps']+=steps
            stats['largest']=max(stats['largest'],steps)
        else:
            r=q
        a=original_shift.get(seat,w)
        b=prior.get(seat,w)
        stats['before']=max(stats['before'],float(abs(a@q-desired).max()))
        stats['after']=max(stats['after'],float(abs(b@r-desired).max()))
        if not np.isfinite(r).all() or r.min()<=0 or abs(r.sum(axis=1)-1).max()>1e-12:
            raise ValueError('invalid action probability')
        n['probabilities']=r.tolist()
        for i,action in enumerate(n['actions']):
            child=path+(action,)
            if child in nodes:
                visit(child,{**original_shift,seat:a*q[:,i]},{**prior,seat:b*r[:,i]})
    visit((),{},{})
    if stats['after']>1e-9 or stats['visits']==0:
        raise ValueError('missing reach correction')
    return dict(stats,seconds=perf_counter()-start)


def evaluate(binary,cache,study,out,code):
    src,target,game,_,seed=PLANS[code]
    deep=study/'study96'/code/'result.json'
    prior=load(deep)
    bank=study/target
    root=out/code
    root.mkdir(parents=True)
    files=[]
    fixed=[]
    changes=[]
    for g,t in zip('ab',prior['training'],strict=True):
        f=study/src.format(g)/'pf-all.json'
        if checksum(f)!=t['before']:
            raise ValueError('changed strategy')
        pf=load(f)
        stats=apply(pf)
        dest=root/f'{g}-flow.json'
        dest.write_text(json.dumps(pf,separators=(',',':'),allow_nan=False),encoding='utf-8')
        fixed.append(f)
        files.append(dest)
        changes.append(dict(**stats,after_profile=checksum(dest)))
    prices=replay(binary,cache,bank,root/'prices',files,seed=seed)
    if any(prices[k]!=prior['bank'][k] for k in ('sha256','binary','threads','eval_seed','eval_boards')):
        raise ValueError('different evaluation')
    write(root/'prices.json',prices)
    result=report(root,game,prices,modes=('flow',),prices_dir=root/'prices',fixed_paths=fixed)
    prices.pop('scores')
    for k in ('paired','summary'):
        result[k].update(prior[k])
    compare={k:{'flow':result[k]['flow'],'all':result[k]['adjusted']} for k in ('paired','summary')}
    result.update(code=code,source=checksum(deep),changes=changes,bank=prices,
                  fail=check(result,'flow'),against_adjusted=check(compare,'flow'))
    write(root/'result.json',result)
    print('FLOW',code,[r['before'] for r in changes],result['fail'],result['against_adjusted'],flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ('binary','cache','study','out'):
        parser.add_argument(key,type=Path)
    parser.add_argument('code',choices=('B','U','A','V'))
    evaluate(**vars(parser.parse_args()))
