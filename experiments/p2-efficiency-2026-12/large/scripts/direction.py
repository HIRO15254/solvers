"""Three-point policy-only forecasts. Same source trajectory and independent grading bank.

A forecast uses only the last three available saves before the time limit.
No payoff, future save, or gradient is used when choosing the row updates.
"""
from argparse import ArgumentParser
from contextlib import ExitStack
import json
from pathlib import Path
import tempfile
import time

import numpy as np

from compare import Document
from panel import grade,gap
from screen import checksum,movement
from time_panel import select


def predict(history,mode):
    # Work on the positive part of the unit sphere. Only move along the
    # tangent at the latest point. Near-zero action probabilities cannot
    # turn the update into the very large log odds of a floored policy.
    a,b,c=np.sqrt(history)
    old=b-a;recent=c-b
    def inner(x,y):
        return np.sum(x*y,axis=1,keepdims=True)
    corr=2*inner(old,recent)
    energy=inner(old,old)+inner(recent,recent)
    weight=np.divide(corr,energy,out=np.zeros_like(corr),where=energy>1e-24)
    if mode=='continue':
        weight=np.maximum(weight,0.)
    elif mode=='damp':
        weight=np.minimum(weight,0.)
    elif mode!='both':
        raise ValueError(mode)
    tangent=recent-inner(recent,c)*c
    candidate=np.square(np.maximum(0.,c+.5*weight*tangent))
    candidate/=candidate.sum(axis=1,keepdims=True)
    # Leave an unmodified row bit-for-bit intact.
    return np.where(weight==0,history[-1],candidate)


def forecast(paths,out,mode):
    n=0
    with ExitStack()as stack,out.open('x',encoding='utf8')as f:
        readers=[Document(stack.enter_context(p.open(encoding='utf8'))).nodes()for p in paths]
        f.write('{"format":"p2-class-profile","version":1,"nodes":[')
        for a,b,c in zip(*readers,strict=True):
            if any(a[k]!=c[k] or b[k]!=c[k] for k in ('actions','path','actor')):
                raise ValueError('changed PF tree')
            h=np.asarray([d['probabilities']for d in (a,b,c)])
            if (h.shape!=(3,169,len(c['actions'])) or not np.isfinite(h).all() or h.min()<0 or
                    np.max(np.abs(h.sum(axis=2)-1))>1e-8):
                raise ValueError('bad probability')
            c['probabilities']=predict(h,mode).tolist()
            if n:
                f.write(',')
            json.dump(c,f,separators=(',',':'),allow_nan=False);n+=1
        f.write(']}')
    if not n:
        raise ValueError('empty game')


def run(a,folder):
    proof=json.loads((a.bank/'scores.json').read_bytes());model=a.bank/'run/checkpoint.mwckpt';ref=a.bank/'2-512.json'
    if checksum(model)!=proof['checkpoint'] or checksum(ref)!=proof['rows'][0]['profile']:
        raise ValueError('changed bank')
    root=a.records[0].parent
    if any(p.parent!=root for p in a.records):
        raise ValueError('mixed studies')
    records={(r['arm'],r['seed']):r for p in a.records for r in json.loads(p.read_bytes())['cases']}
    paths=[ref];rows=[]
    for path,r in select(root,a.records,[1.],256):
        if r['arm'] not in a.arms:
            continue
        if r['config']!=proof['control']:
            raise ValueError('unmatched game')
        case=records[r['arm'],r['seed']]
        # Reserve one second for postprocessing for all four alternatives.
        checkpoints=[p for p in case['points'] if p['seconds']+1<=r['limit']][-3:]
        if len(checkpoints)!=3 or any(t['t']-s['t']!=32 for s,t in zip(checkpoints,checkpoints[1:])):
            raise ValueError('not enough equal-spaced history')
        source=[path.parent/f"{p['t']}.json" for p in checkpoints]
        if any(checksum(p)!=s['profile']for p,s in zip(source,checkpoints,strict=True)):
            raise ValueError('changed source history')
        last=checkpoints[-1]
        for mode in ['plain','continue','damp','both']:
            out=source[-1];cost=0.
            if mode!='plain':
                out=folder/f'{len(rows)}.json';start=time.perf_counter()
                forecast(source,out,mode);cost=time.perf_counter()-start
            paths.append(out)
            rows.append(dict(arm=r['arm'],seed=r['seed'],t=last['t'],mode=mode,limit=r['limit'],seconds=last['seconds'],
                             extra=cost,within=last['seconds']+cost<=r['limit'],sources=[p['profile']for p in checkpoints],
                             profile=checksum(out),tv=movement(ref,out)['tv']))
    if not rows or set(a.arms)!={r['arm']for r in rows}:
        raise ValueError('missing candidate')
    report=dict(binary=checksum(a.binary),bank=proof['checkpoint'],cases=rows,scores=[],boards=32)
    for seed in a.seeds:
        grades=grade(a.binary,model,paths,['--seed',str(seed),'--eval-boards','32'])
        error=gap(*grades[:2]);results=[]
        if error>1e-10:
            raise ValueError('unmatched checkpoint')
        for row,e in zip(rows,grades[2:],strict=True):
            result=dict(conv=e['nash_conv']/3,held=e['held_nash_conv']/3,worst=max(s['gain']for s in e['seats']),
                        aux=e['auxiliary_nash_conv']/3)
            results.append(result)
            print('DIRECTION',seed,row['seed'],row['arm'],row['t'],row['mode'],round(result['conv'],6),round(result['held'],6),flush=True)
        report['scores'].append(dict(seed=seed,error=error,rows=results))
    return report


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path);p.add_argument('bank',type=Path);p.add_argument('records',nargs='+',type=Path)
    p.add_argument('--arms',nargs='+',default=['base','seed3','seed3+shallow+launch=8'])
    p.add_argument('--seeds',nargs='+',type=int,default=[12091,12092]);p.add_argument('--out',type=Path,required=True)
    args=p.parse_args()
    with tempfile.TemporaryDirectory(dir=args.out.parent)as tmp:
        data=run(args,Path(tmp))
    with args.out.open('x',encoding='utf8')as f:
        json.dump(data,f,indent=2,allow_nan=False);f.write('\n')
