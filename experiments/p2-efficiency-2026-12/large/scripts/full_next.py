"""Replay the previously saved training paths. Export using full response weights before the extra iteration."""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from ahead_flow import DRAWS,paths
from compare import COMBOS
from holdout_transfer import CASES,make_plan
from joint_export import checksum,error,learn,load,write
from policy_curve import prepare,transform
from reply_match import balance


def oracle(folder,t,*,matched=None):
    # Use only the normalized next average and pure actions of the current policy.
    source=folder/'pf-next.json'
    doc=load(source)
    current={tuple(x['path']):x for x in load(folder/'pf-live.json')['nodes']}
    p,w,_=prepare(doc)
    total=(t+1)*(t+2)*(2*t+3)/6
    mask={}
    for node in sorted(doc['nodes'],key=lambda x:len(x['path'])):
        key=tuple(node['path'])
        seen=mask[key[:-1]] if key else 0
        seat=1<<node['actor']
        mask[key]=seen|seat
        if any(node[f]!=current[key][f] for f in ('actor','actions')):
            raise ValueError('wrong policy tree')
        if not seen&seat or len(node['actions'])<=1 or sum(x.startswith('raise-to:') for x in key)>2:
            continue
        live=np.asarray(current[key]['probabilities'])
        ok=(live>0).sum(axis=1)==1
        rate=4*t*t/(total*w[key]/COMBOS+4*t*t)
        q=p[key].copy()
        q[ok]+=(live[ok]-q[ok])*rate[ok,None]
        node['probabilities']=q.tolist()
    with TemporaryDirectory(dir=folder) as tmp:
        before,after=Path(tmp)/'proposal.json',Path(tmp)/'paired.json'
        write(before,doc)
        result=balance(source,before,after,False)
        ref=load(after)
    if matched is not None:
        write(matched,ref)
    drift=transform(ref,'redistribute')['largest_shift']
    native=prepare(load(folder/'pf-combined.json'))[0]
    diff=error(native,prepare(ref)[0])
    if diff>1e-10 or drift>1e-10 or error(p,native)<1e-8:
        raise ValueError('incorrect action flows')
    return dict(worst=diff,paired=result['retained'],balance=result['local'],drift=drift)


def compare(a,c,g):
    source,_,_=paths(a.study,c)
    plan=make_plan(c,source) if c in CASES else None
    root=a.study/'study150'/c
    root.mkdir(parents=True,exist_ok=True)
    if not a.saved and not (root/f'{g}.json').exists():
        learn(a.binary,a.study,a.records,root,c,g,plan=plan)
    folder=root/g
    v=load(root/f'{g}.json')
    prior=load(source/f'{g}.json')
    if (v['binary']!=checksum(a.binary) or v['config']!=checksum(folder/'input.toml') or
            any(v[k]!=prior[k] for k in ('seed','steps','config','profiles','prefix','frozen','pure','adjusted')) or
            checksum(folder/'pf-next.json')!=prior['profiles']['following'] or
            checksum(folder/'pf-original.json')!=prior['profiles']['all'] or checksum(folder/'pf-all.json')!=v['profiles']['following']):
        raise ValueError('different trajectory')
    check=oracle(folder,v['steps'])
    if c in CASES:
        old=a.study/f'study149/{c}/{g}-full.json'
        if checksum(old)!=load(a.records/f'pending-amount-{c}-old.json')['training']['ab'.index(g)]['full']['profile']:
            raise ValueError('changed reference')
        check['previous']=error(prepare(load(folder/'pf-combined.json'))[0],prepare(load(old))[0])
        if check['previous']>1e-10:
            raise ValueError('not the previously graded rule')
    record,=[line.split() for line in (folder/'stderr.log').read_text(encoding='utf-8').splitlines() if line.startswith('COMBINED ')]
    _,step,n,*times=record
    head,correction,save,diagnostic=map(float,times)
    total=head+correction+save
    regular=v['next_seconds']-total-diagnostic
    if min(regular,head,correction,save,diagnostic)<=0 or int(step)!=v['steps']+1 or int(n)<=0:
        raise ValueError('invalid measurement')
    result=dict(case=c,learner=g,seed=v['seed'],steps=v['steps'],config=v['config'],prefix=v['prefix'],profiles=v['profiles'],
                binary=v['binary'],out=checksum(folder/'pf-combined.json'),check=check,head=head,correction=correction,
                save=save,total=total,regular=regular,ratio=total/regular,diagnostic=diagnostic,changed=int(n))
    write(a.records/f'full-next-{c}-{g}.json',result)
    print('FULL_NEXT',c,g,round(total*1000,3),round(regular*1000,3),check,flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('cases',nargs='+',choices=DRAWS)
    p.add_argument('--saved',action='store_true')
    a=p.parse_args()
    for c in a.cases:
        for g in 'ab':
            compare(a,c,g)
