"""Benchmark an in-place split using the final computed policy, then actually take that iteration."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

import numpy as np

from ahead_flow import paths
from bank_replay import replay
from holdout_transfer import CASES,make_plan
from joint_export import learn,load,write,prepare,checksum
from split_forward import WEIGHTS,estimate,mass
from transfer_scores import report


def oracle(folder,cut,end):
    p,u,_=prepare(load(folder/'pf-cut.json'))
    final=load(folder/'pf-all.json')
    r,w,_=prepare(final)
    direct=load(folder/'pf-first.json')
    f=prepare(direct)[0]
    actors={tuple(n['path']):n['actor'] for n in final['nodes']}
    diff=reconstruction=drift=0.
    initial=entries=0
    for left,right in zip(final['nodes'],direct['nodes'],strict=True):
        if any(left[k]!=right[k] for k in ('actor','path','actions')):
            raise ValueError('changed tree')
        k=tuple(left['path'])
        first=all(actors[k[:j]]!=actors[k] for j in range(len(k)))
        _,expected,e=estimate(p[k],r[k],u[k]/WEIGHTS,w[k]/WEIGHTS,mass(cut)/mass(end),first)
        diff=max(diff,float(abs(expected-f[k]).max()))
        reconstruction=max(reconstruction,e)
        entries+=f[k].size
        if first:
            initial+=1
            drift=max(drift,float(abs(WEIGHTS@(f[k]-r[k])).max()))
    if max(diff,reconstruction)>1e-10 or drift>1e-9:
        raise ValueError(f'wrong native profile {diff} {reconstruction} {drift}')
    return dict(max_error=diff,reconstruction=reconstruction,drift=drift,initial=initial,entries=entries)


def run(a,c,g):
    source,_,_=paths(a.study,c)
    plan=make_plan(c,source)
    root=a.study/'study163'/c
    root.mkdir(parents=True,exist_ok=True)
    if a.stage=='learn':
        learn(a.binary,a.study,a.records,root,c,g,plan=plan)
    folder=root/g
    t=load(root/f'{g}.json')
    old=a.records/f'pf-lookahead-{c}-{g}.json'
    baseline=load(old)
    if (checksum(a.binary)!=t['binary'] or any(t[k]!=baseline[k] for k in ('seed','steps','config')) or
            t['profiles']['all']!=baseline['original'] or t['profiles']['following']!=baseline['next'] or
            checksum(folder/'pf-all.json')!=baseline['next'] or checksum(folder/'pf-original.json')!=baseline['original'] or
            any(t[k]!=load(source/f'{g}.json')[k] for k in ('prefix','frozen','profiles'))):
        raise ValueError('training trajectory mismatch')
    logs=(folder/'stderr.log').read_text(encoding='utf-8').splitlines()
    capture,=[s.split() for s in logs if s.startswith('SPLIT_CAPTURE ')]
    timing,=[s.split() for s in logs if s.startswith('SPLIT_PROFILE ')]
    _,cut,entries,copy=capture
    _,end,count,compute,save=timing
    end,cut=int(end),int(cut)
    copy,compute,save=map(float,(copy,compute,save))
    extra=t['next_seconds']-compute-save
    cost=copy+compute+save
    proof=oracle(folder,cut,end)
    if (end!=t['steps']+1 or cut!=(end+2)//3 or int(entries)!=proof['entries'] or int(count)!=proof['initial'] or
            min(copy,compute,save,extra)<=0 or checksum(folder/'pf-first.json')==baseline['next']):
        raise ValueError('invalid timing or unchanged profile')
    result=dict(seed=t['seed'],case=c,source=checksum(old),binary=t['binary'],config=t['config'],prefix=t['prefix'],frozen=t['frozen'],
                start=t['steps'],end=end,cut=cut,snapshot_bytes=8*int(entries),capture=copy,compute=compute,save=save,cost=cost,
                extra=extra,ratio=cost/extra,proof=proof,control=baseline['next'],split=checksum(folder/'pf-cut.json'),
                output=checksum(folder/'pf-first.json'))
    write(a.records/f'split-native-{c}-{g}.json',result)
    print('NATIVE_SPLIT',c,g,proof,'ms',round(cost*1000,3),round(extra*1000,3),'ratio',round(cost/extra,5),flush=True)


def grade(a,c):
    _,game,bank=paths(a.study,c)
    root=a.study/'study163'/c
    fp=a.records/f'ahead-flow-{c}.json'
    ref=load(fp)
    docs=[a.records/f'split-native-{c}-{g}.json' for g in 'ab']
    files=[root/g/'pf-first.json' for g in 'ab']
    for f,d,x in zip(files,docs,ref['training'],strict=True):
        t=load(d)
        if t['output']!=checksum(f) or t['control']!=x['reference']['following'] or t['seed']!=x['seed']:
            raise ValueError('unmatched native variant')
    if checksum(bank/'pf-all.json')!=ref['cohort'] or checksum(a.binary)!=ref['bank']['binary']:
        raise ValueError('wrong hand or evaluator')
    if a.stage=='grade':
        write(root/'prices.json',replay(a.binary,a.cache,bank,root/'prices',files,seed=ref['bank']['eval_seed']))
    prices=load(root/'prices.json')
    if any(prices[k]!=ref['bank'][k] for k in ('eval_seed','eval_boards','threads','binary','sha256')) or prices['profiles']!=[checksum(f) for f in files]:
        raise ValueError('not the same bank')
    scores=report(root,game,prices,modes=('first',),prices_dir=root/'prices',fixed_paths=[bank/'pf-all.json']*2)['paired']['first']
    prices.pop('scores')
    for r,t in zip(scores,ref['paired']['following'],strict=True):
        r.pop('other')
        if (any(r[k]!=t[k] for k in ('learner','draw')) or any({str(s):v[k] for s,v in r['seat'].items()}!=
                {s:v[k] for s,v in t['seat'].items()} for k in ('classes','weight'))):
            raise ValueError('changed RFI cohort or board')
    write(a.records/f'split-native-grade-{c}.json',dict(case=c,ref=checksum(fp),training=[checksum(p) for p in docs],prices=prices,rows=scores))
    for k in ('all','following'):
        print('NATIVE_PRICE',c,k,*[round(mean(x[f]-y[f] for x,y in zip(scores,ref['paired'][k],strict=True)),7)
                                 for f in ('conv','held','absolute','bias','signed')],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('learn','verify','grade','saved'))
    p.add_argument('cases',nargs='+',choices=CASES)
    p.add_argument('--learners',default='ab',choices=('a','b','ab'))
    a=p.parse_args()
    for c in a.cases:
        if a.stage in ('learn','verify'):
            for g in a.learners:
                run(a,c,g)
        else:
            grade(a,c)
