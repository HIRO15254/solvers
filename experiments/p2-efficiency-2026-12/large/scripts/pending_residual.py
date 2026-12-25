"""Compare native response matching on the next PF with a separate realization-mass calculation."""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from compare import COMBOS
from holdout_transfer import make_plan
from joint_export import error,learn,load,write,checksum
from policy_curve import prepare,transform
from rebank import SEEDS
from reply_match import balance


def reconstruct(folder,t):
    # Difference of the two realized strategy masses, NOT the engine's live reaches.
    source=folder/'pf-next.json'
    doc=load(source)
    post,weights,_=prepare(doc)
    prior,w0,_=prepare(load(folder/'pf-original.json'))
    live={tuple(r['path']):r for r in load(folder/'pf-live.json')['nodes']}
    if post.keys()!=prior.keys() or live.keys()!=post.keys():
        raise ValueError('different trees')
    total=t*(t+1)*(2*t+1)/6
    extra=(t+1)**2
    budget=4*t*t
    coverage=[0,0,0]
    history={}
    worst=0.
    for n in sorted(doc['nodes'],key=lambda n:len(n['path'])):
        path=tuple(n['path'])
        if any(live[path][f]!=n[f] for f in ('actions','actor')):
            raise ValueError('changed actions')
        who=1<<n['actor']
        seen=history[path[:-1]] if path else 0
        history[path]=seen|who
        old=total*w0[path]/COMBOS
        full=(total+extra)*weights[path]/COMBOS
        added=full-old
        now=np.asarray(live[path]['probabilities'])
        if (added.min() < -1e-8 or added.max()>extra+1e-8 or now.min()<0 or
                np.max(abs(now.sum(axis=1)-1))>1e-12):
            raise ValueError('inconsistent live or projected mass')
        predicted=old[:,None]*prior[path]+added[:,None]*now
        worst=max(worst,float(np.max(abs(predicted-full[:,None]*post[path]))))
        if not seen&who or len(n['actions'])<2 or sum(s.startswith('raise-to:') for s in path)>2:
            continue
        pure=(now>0).sum(axis=1)==1
        coverage[0]+=int(np.sum(pure&(added<1e-8)))
        coverage[1]+=int(np.sum(pure&(added>=1e-8)&(added<extra-1e-8)))
        coverage[2]+=int(np.sum(pure&(added>=extra-1e-8)))
        remaining=np.maximum(0.,budget-added)
        rate=np.where(pure,remaining/(remaining+full),0.)
        n['probabilities']=(post[path]+rate[:,None]*(now-post[path])).tolist()
    if worst>1e-7 or not coverage[0] or not coverage[2]:
        raise ValueError(('missing zero/full exposure or mismatch',coverage,worst))
    with TemporaryDirectory(dir=folder) as scratch:
        raw=Path(scratch)/'raw.json'
        balanced=Path(scratch)/'matched.json'
        write(raw,doc)
        match=balance(source,raw,balanced,False)
        ref=load(balanced)
    redistribution=transform(ref,'redistribute')
    native=prepare(load(folder/'pf-residual.json'))[0]
    diff=error(native,prepare(ref)[0])
    changed=error(native,post)
    if diff>1e-10 or changed<1e-6 or match['local']>1e-10:
        raise ValueError(('unmatched projection',diff,changed))
    return dict(error=diff,coverage=coverage,mass_error=worst,matched=match['retained'],
                deviation=changed,balance=match['local'],redistributed=redistribution['largest_shift'])


def run(a,c,g):
    old=a.study/'study131'/c
    root=a.study/'study148'/c
    root.mkdir(parents=True,exist_ok=True)
    if not a.saved and not (root/f'{g}.json').exists():
        learn(a.binary,a.study,a.records,root,c,g,plan=make_plan(c,old))
    folder=root/g
    t=load(root/f'{g}.json')
    earlier=load(a.study/'study145'/c/f'{g}.json')
    if (t['binary']!=checksum(a.binary) or t['config']!=checksum(folder/'input.toml') or
            any(t[k]!=earlier[k] for k in ('seed','steps','profiles','prefix','config','frozen','pure','adjusted')) or
            checksum(folder/'pf-next.json')!=earlier['profiles']['following'] or
            checksum(folder/'pf-all.json')!=t['profiles']['following'] or checksum(folder/'pf-original.json')!=t['profiles']['all']):
        raise ValueError('not the original trajectory')
    fields,=[s.split() for s in (folder/'stderr.log').read_text(encoding='utf-8').splitlines() if s.startswith('RESIDUAL ')]
    _,step,count,*timings=fields
    head,match,save,diag=map(float,timings)
    cost=head+match+save
    actual=t['next_seconds']-cost-diag
    if int(step)!=t['steps']+1 or int(count)<=0 or min(head,match,save,diag,actual)<=0:
        raise ValueError('wrong iteration or costs')
    proof=reconstruct(folder,t['steps'])
    record=dict(case=c,learner=g,seed=t['seed'],steps=t['steps'],config=t['config'],control=t['profiles'],binary=t['binary'],
                out=checksum(folder/'pf-residual.json'),live=checksum(folder/'pf-live.json'),changed=int(count),proof=proof,
                project=head,match=match,save=save,diagnostics=diag,full=actual,cost=cost,ratio=cost/actual)
    write(a.records/f'pending-residual-{c}-{g}.json',record)
    print('PENDING_MATCH',c,g,proof['error'],proof['coverage'],round(cost*1000,4),round(actual*1000,3),flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('cases',nargs='+',choices=SEEDS)
    p.add_argument('--saved',action='store_true')
    a=p.parse_args()
    for c in a.cases:
        for g in 'ab':
            run(a,c,g)
