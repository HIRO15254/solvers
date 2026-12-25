"""Test moving entire class rows, not actions or bet sizes, toward a second PF policy.

All scores are unilateral, per deal. The four fixed price sets include the
prior over hero hands and the opponents' reaches, not the actor's own reach.
Each selected decision is this player's first one and an uncalled open.
"""
from argparse import ArgumentParser
import json
from pathlib import Path
import numpy as np

from first_response import stream
from screen import checksum


def load(paths, seats, amount):
    if len(paths)!=4 or seats<3 or amount<=1:
        raise ValueError('expected two screening banks and two checks')
    opening = f'raise-to:{amount}'
    expected = {}
    for i in range(seats-2):
        for j in range(i+1,seats):
            route = ('fold',)*i+(opening,)+('fold',)*(j-i-1)
            expected[route] = ((3+i)%seats,(3+j)%seats)
    prices = {}
    ids = []
    for run,file in enumerate(paths):
        doc = json.loads(file.read_bytes())
        checks = doc['checks']
        if len(checks)!=seats or any(x['absent'] or x['partial'] or x['seat']!=s or
               not abs(x['gain']-x['stored'])<1e-5 for s,x in enumerate(checks)):
            raise ValueError('price verification failed')
        ids.append(dict(**doc['identity'],source=checksum(file)))
        seen = set()
        for row in doc['responses']:
            key = tuple(row['path'])
            if key in seen or expected.get(key)!=(row['opener'],row['actor']):
                raise ValueError('wrong opener, actor or duplicate path')
            seen.add(key)
            labels = row['actions']
            if not labels or len(set(labels))!=len(labels) or 'fold' not in labels:
                raise ValueError('invalid action labels')
            if not run:
                prices[key]=(labels,np.empty((4,169,len(labels))))
            actions,q = prices[key]
            values = np.asarray(row['q'],dtype=float)
            if actions!=labels or values.shape!=(169*len(labels),) or not np.isfinite(values).all():
                raise ValueError('mismatched action prices')
            q[run]=values.reshape(169,-1)
        if seen!=expected.keys():
            raise ValueError('missing response price')
    if len({i['source'] for i in ids})!=4:
        raise ValueError('repeated price bank')
    return prices,ids


def balanced_transfer(a,b,gain,mode):
    """Maximize the worse selection-bank gain while preserving combo totals."""
    from scipy.optimize import linprog
    from compare import COMBOS, CLASSES, RANKS

    ranks = np.array([[s[:2].count(r) for s in CLASSES] for r in RANKS])
    incidence = (ranks if mode=='rank' else np.ones((1,len(a))))*COMBOS
    # Variables are the largest absolute action changes, not the fractions.
    # This keeps an almost identical pair of profiles well scaled.
    delta = b-a
    size = abs(delta).max(axis=1)
    divisor = np.where(size>0,size,1)
    eq = np.einsum('ij,kj->ikj',incidence,delta[:,:-1].T/divisor).reshape(-1,len(a))
    scores = gain[:2]/divisor
    scale = abs(scores).max()
    if not scale:
        return np.zeros_like(size)
    obj = np.r_[np.zeros(len(a)), -1.]
    sol = linprog(obj, np.c_[-scores/scale,np.ones(2)], np.zeros(2),
                  np.c_[eq,np.zeros(len(eq))],np.zeros(len(eq)),
                  bounds=list(zip(np.zeros_like(size),size))+[(0,None)],method='highs-ds',
                  options={'primal_feasibility_tolerance':1e-10,'dual_feasibility_tolerance':1e-10})
    if not sol.success:
        raise ValueError(sol.message)
    fraction = (sol.x[:-1]/divisor).clip(0,1)
    # Any mixture of selection banks plus any multiple of an exact equality
    # yields an upper bound by taking each positive coefficient up to its cap.
    dual = (-sol.ineqlin.marginals).clip(min=0)
    dual /= dual.sum()
    bound = size @ (dual@scores+scale*(sol.eqlin.marginals@eq)).clip(min=0)
    lower = (gain[:2]@fraction).min()
    if (not abs(bound-lower)<1e-9 or lower < -1e-10 or
            not abs(incidence@(fraction[:,None]*delta)).max()<1e-8):
        raise ValueError('infeasible or uncertified transfer')
    return fraction


def mix(a,b,x):
    if x==0:
        return a
    if x==1:
        return b
    return [(1-x)*v+x*w for v,w in zip(a,b,strict=True)]


def screen(old, donor, prices, mode='screen'):
    labels,q = prices
    a,b = (np.asarray(n['probabilities'],dtype=float) for n in [old,donor])
    for row in (a,b):
        if (row.shape!=q.shape[1:] or not np.isfinite(row).all() or (row<0).any() or
                (abs(row.sum(axis=1)-1)>1e-10).any() or old['actions']!=labels):
            raise ValueError('invalid class rows or reordered labels')
    # Remove the fold price first: an additive constant cannot select a hand.
    gain = np.sum((q-q[:,:,[labels.index('fold')]])*(b-a),axis=2)
    if mode=='screen':
        fraction = ((gain[0]>0) & (gain[1]>0)).astype(float)
    elif mode in ('mass','rank'):
        fraction = balanced_transfer(a,b,gain,mode)
    else:
        raise ValueError('unknown method')
    chosen = (fraction>0) & (a!=b).any(axis=1)
    moved = (1-fraction[:,None])*a+fraction[:,None]*b
    direct = (q*(moved-a)).sum(axis=(1,2))
    if not np.allclose(direct,gain@fraction,atol=1e-12,rtol=1e-12):
        raise ValueError('inconsistent gain')
    report = dict(path=old['path'],seat=old['actor'],chosen=int(chosen.sum()),
                  full=gain.sum(axis=1).tolist(),screened=direct.tolist(),
                  positive_checks=((gain[2:]>0)&chosen).sum(axis=1).tolist())
    return report,fraction


def run(a):
    prices,identity=load(a.banks,a.seats,a.amount)
    if a.trial.exists() or a.out.exists():
        raise FileExistsError('refusing to replace earlier results')
    partial = a.trial.with_suffix('.part')
    rows,chosen = [],{}
    count = 0
    with partial.open('x',encoding='utf8') as out:
        out.write('{"format":"p2-class-profile","version":1,"nodes":[')
        for old,donor in zip(stream(a.base),stream(a.donor),strict=True):
            key = tuple(old['path'])
            if any(old[k]!=donor[k] for k in ('path','actions','actor')):
                raise ValueError('different trees or ordering')
            if key in prices:
                if key in chosen or old['actor']!=(3+len(key))%a.seats:
                    raise ValueError('duplicate or wrong actor')
                report,fraction=screen(old,donor,prices[key],a.mode)
                rows.append(report)
                chosen[key]=fraction
                for c in np.flatnonzero(fraction):
                    old['probabilities'][c]=mix(old['probabilities'][c],donor['probabilities'][c],fraction[c])
            if count:
                out.write(',')
            out.write(json.dumps(old,allow_nan=False,separators=(',',':')))
            count+=1
        out.write(']}\n')
    if chosen.keys()!=prices.keys():
        raise ValueError('missing decisions')
    for x,y,z in zip(stream(a.base),stream(a.donor),stream(partial),strict=True):
        key = tuple(x['path'])
        if key in chosen:
            for i,fraction in enumerate(chosen[key]):
                x['probabilities'][i]=mix(x['probabilities'][i],y['probabilities'][i],fraction)
        if x!=z:
            raise ValueError('unexpected strategy change')
    partial.rename(a.trial)
    result=dict(base=checksum(a.base),donor=checksum(a.donor),trial=checksum(a.trial),
                nodes=count,banks=identity,rows=rows)
    if a.mode!='screen':
        result['mode']=a.mode
    a.out.write_text(json.dumps(result,indent=2,allow_nan=False)+'\n',encoding='utf8')
    print('SCREENED_HANDS',count,sum(r['chosen'] for r in rows),
          np.sum([r['screened'] for r in rows],axis=0))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for name in ('base','donor','trial','out'):
        p.add_argument(name,type=Path)
    p.add_argument('banks',type=Path,nargs=4)
    p.add_argument('--seats',type=int,required=True)
    p.add_argument('--amount',type=int,required=True)
    p.add_argument('--mode',choices=['screen','mass','rank'],default='screen')
    run(p.parse_args())
