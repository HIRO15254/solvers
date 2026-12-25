"""Compare the selected jam-call correction to a complete checkpoint replay."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path

import numpy as np
from scipy.optimize import linprog

from first_response import stream
from panel import grade, gap
from screen import checksum


def proposals(data):
    """The shover faces the only changed response. Callers' payoffs are affine."""
    scores=np.asarray(data['scores'])
    n=scores.shape[1]
    steps=np.asarray(data['steps'])
    gains=np.zeros((n,n))
    for r in data['sites']:
        if r['other']==r['actor'] or r['gain']<0:
            raise ValueError('invalid shover/caller')
        gains[r['other'],r['actor']]+=r['gain']
    # Column i is how much seat i's deviation increases when changing the
    # defense against shover j, without changes to other closing decisions.
    delta=-steps[None,:,None]*gains[:,None,:]
    for j in range(n):
        delta[j,:,j]=scores[:,j]-scores[0,j]+steps*gains[:,j].sum()
    np.testing.assert_allclose(delta.sum(0),scores-scores[0],rtol=0.,atol=1e-12)
    unit=np.eye(len(steps))
    ix=delta.sum(2).argmin(1)
    choices={'pure':np.full(n,16),'half':np.full(n,8),'common':np.full(n,data['best']),'split':ix}
    # Mixtures interpolate a convex best-response curve from above. Zero
    # change is feasible even when no other point helps all seats together.
    mat=delta.reshape(-1,n).T*1000
    fit=linprog(mat.sum(0),A_ub=mat,b_ub=np.zeros(n),
                A_eq=np.repeat(np.eye(n),len(steps),axis=1),b_eq=np.ones(n),
                bounds=(0.,1.),method='highs')
    if not fit.success:
        raise ValueError(fit.message)
    policies={k:unit[idx]for k,idx in choices.items()}
    policies['balanced']=fit.x.reshape(n,-1)
    out={}
    for name,p in policies.items():
        w=np.clip(p@steps,0.,1.)
        estimate=scores[0]+np.einsum('jk,jks->s',p,delta)
        if name=='balanced' and np.max(estimate-scores[0])>1e-9:
            raise ValueError('infeasible seat constraint')
        out[name]=dict(steps=w.tolist(),bound=estimate.tolist(),
                       interpolated=bool(np.any((p>1e-12)&(p<1.-1e-12))))
    return out


def write_trial(base,trial,sites,weights,*,group='other'):
    # Profile::from_json normalizes every row, including those outside the
    # trial. Modify only the eligible rows of the original serialization.
    temp=trial.with_suffix('.partial')
    if trial.exists():
        raise FileExistsError(trial)
    with temp.open('x',encoding='utf8')as out:
        out.write('{"format":"p2-class-profile","version":1,"nodes":[')
        for i,row in enumerate(stream(base)):
            r=sites.get(tuple(row['path']))
            if r:
                steps=weights[r[group]]
                if steps:
                    for c,(old,target) in enumerate(zip(row['probabilities'],r['target'],strict=True)):
                        w=steps[c] if isinstance(steps,list) else steps
                        if w and old[1]!=target:
                            if w<0.:
                                # A free step away from the best reply may
                                # be much larger than the original segment.
                                call=old[1]+w*(target-old[1])
                                if not -1e-15<=call<=1.+1e-15:
                                    raise ValueError('infeasible opposite step')
                                old[1]=min(1.,max(0.,call))
                            else:
                                old[1]=(1.-w)*old[1]+w*target
                            old[0]=1.-old[1]
            if i:
                out.write(',')
            out.write(json.dumps(row,separators=(',',':'),allow_nan=False))
        out.write(']}\n')
    temp.rename(trial)


def inspect(base,trial,sites,weights,*,group='other'):
    seen=set()
    count=0
    changes=0
    for old,new in zip(stream(base),stream(trial),strict=True):
        path=tuple(old['path'])
        if any(old[k]!=new[k]for k in ('path','actor','actions')):
            raise ValueError('changed tree')
        count+=1
        if path not in sites:
            if old['probabilities']!=new['probabilities']:
                raise ValueError(('changed earlier action',path))
            continue
        if path in seen or old['actor']!=sites[path]['actor'] or len(old['actions'])!=2 or old['actions'][0]!='fold' or not old['actions'][1].startswith('call:'):
            raise ValueError('unexpected closing action')
        seen.add(path)
        p=np.asarray(new['probabilities'])
        if p.shape!=(169,2) or not np.isfinite(p).all() or p.min()<0 or p.max()>1:
            raise ValueError('invalid probabilities')
        np.testing.assert_allclose(p.sum(1),1.,rtol=0.,atol=1e-12)
        old_call=np.asarray(old['probabilities'])[:,1]
        weight=weights[sites[path][group]]
        np.testing.assert_allclose(p[:,1],old_call+weight*(np.asarray(sites[path]['target'])-old_call),atol=1e-15,rtol=0.)
        changes+=int((p[:,1]!=old_call).sum())
    if seen!=sites.keys() or not changes:
        raise ValueError('missing closing actions')
    return dict(profile=checksum(trial),decisions=count,changes=changes)


def check(a):
    f=a.folder/'report.json'
    data=json.loads(f.read_bytes())
    scores=np.asarray(data['scores'])
    best=int(scores.sum(1).argmin())
    if scores.shape!=(17,len(data['checks'])) or len(data['steps'])!=17 or best!=data['best'] or not np.isfinite(scores).all():
        raise ValueError('unexpected scores')
    np.testing.assert_array_equal(data['steps'],np.arange(17)/16)
    if np.diff(scores,n=2,axis=0).min() < -1e-10:
        raise ValueError('nonconvex response')
    sites={tuple(r['path']):r for r in data['sites']}
    if len(sites)!=len(data['sites']):
        raise ValueError('duplicate path')
    plans=proposals(data)
    order=['base']
    paths=[a.base]
    profiles=[]
    for key,plan in plans.items():
        weights=plan['steps']
        if not any(weights) or any(weights==plans[k]['steps']for k in order[1:]):
            continue
        if a.only and key not in a.only:
            continue
        path=a.folder/f'{key}.json'
        if a.export:
            write_trial(a.base,path,sites,weights)
        profiles.append(inspect(a.base,path,sites,weights))
        paths.append(path)
        order.append(key)
    out=dict(report=checksum(f),base=checksum(a.base),order=order,plans=plans,profiles=profiles)
    if a.binary:
        if not a.checkpoint or not a.reference:
            raise ValueError('need paired checkpoint and exported reference')
        os.environ.update(PANEL_VERIFY_FIRST='1',RAYON_NUM_THREADS='2')
        if a.reference==a.base and not a.seed:
            reference,*panel=grade(a.binary,a.checkpoint,paths)
            replay=gap(reference,panel[0])
        else:
            reference,export,*panel=grade(a.binary,a.checkpoint,[a.reference,*paths],['--seed',str(a.seed),'--eval-boards','32'])
            replay=gap(reference,export)
        if replay>1e-10:
            raise ValueError('native replay mismatch')
        observed=np.array([[s['gain'] for s in sorted(p['seats'],key=lambda x:x['seat'])]for p in panel])
        native=np.array([scores[0],*[plans[k]['bound']for k in order[1:]]])
        delta=(observed-observed[0])-(native-native[0])
        if not a.seed:
            np.testing.assert_allclose(observed[0],native[0],atol=1e-6,rtol=0.)
            for k,d in zip(order[1:],delta[1:],strict=True):
                if plans[k]['interpolated']:
                    if d.max()>1e-7:
                        raise ValueError(('invalid upper bound',k,d))
                else:
                    np.testing.assert_allclose(d,0.,atol=1e-7,rtol=0.)
        out.update(binary=checksum(a.binary),checkpoint=checksum(a.checkpoint),export=checksum(a.reference),
                   seed=a.seed,replay=replay,scores=observed.tolist(),difference=delta.tolist())
        print('JAM_REPLAY',order,observed.mean(1),np.max(abs(delta)),flush=True)
    with a.out.open('x',encoding='utf8')as f:
        json.dump(out,f,indent=2,allow_nan=False)
        f.write('\n')
    print('JAM_CHECKED',a.out,len(sites),order,flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for field in ('base','folder','out'):
        p.add_argument(field,type=Path)
    for field in ('binary','checkpoint','reference'):
        p.add_argument('--'+field,type=Path)
    p.add_argument('--seed',type=int,default=0)
    p.add_argument('--export',action='store_true')
    p.add_argument('--only',nargs='+',choices=['pure','half','common','split','balanced'])
    check(p.parse_args())
