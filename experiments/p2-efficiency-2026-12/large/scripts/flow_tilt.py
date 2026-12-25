"""At full absolute pair flow, favor judgments shared by both training passes."""
from argparse import ArgumentParser
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from bank_replay import replay
from cross_pass import GAMES,adjust
from holdout_transfer import CASES
from joint_export import setup
from ordered_train import load,write
from policy_curve import prepare,curve
from screen import checksum
from transfer_scores import report


CASES_TILT=(*GAMES,'F')


def materialize(folder,t,dest):
    prefix=folder/f'prefix-{load(folder/"trial.json")["first"]}.json'
    pure=folder/'pf-pure.json'
    if checksum(prefix)!=t['prefix'] or checksum(pure)!=t['pure']:
        raise ValueError('wrong starting strategies')
    start=perf_counter()
    doc=load(pure)
    early=load(prefix)
    key=lambda r:(r['path'],r['actor'],r['actions'])
    if list(map(key,doc['nodes']))!=list(map(key,early['nodes'])):
        raise ValueError('different tree')
    a,_,_=prepare(early)
    p,w,_=prepare(doc)
    ready=perf_counter()
    full={}
    gated={}
    amount=total=0
    for k,v in p.items():
        gated[k],_,_,x,y=adjust(v,a[k],w[k])
        full[k]=curve(v,w[k],'redistribute')
        amount+=x
        total+=y
    level=amount/total
    if not 0<level<1:
        raise ValueError('no variation in flow shares')
    for row in doc['nodes']:
        k=tuple(row['path'])
        # Per pair the multiplier is 1 + positive correlation - global flow-weighted mean.
        row['probabilities']=(gated[k]+(1-level)*(full[k]-p[k])).tolist()
    elapsed=perf_counter()-ready
    dest.write_text(json.dumps(doc,separators=(',',':'),allow_nan=False),encoding='utf-8')
    wall=perf_counter()-start
    result,_,_=prepare(load(dest))
    ref,_,_=prepare(load(folder/'pf-both.json'))
    shift=error=diff=volume=0
    for k,q in result.items():
        error=max(error,float(abs(w[k]@(q-p[k])).max()))
        diff=max(diff,float(abs(full[k]-ref[k]).max()))
        shift=max(shift,float(abs(q-ref[k]).max()))
        # Verify before netting across 3+ actions, reconstructing each pair explicitly.
        v=p[k]
        test=v.copy()
        for j in range(1,v.shape[1]):
            for i in range(j):
                pw=w[k]*v[:,i]*v[:,j]
                u=a[k][:,i]-a[k][:,j]
                z=v[:,i]-v[:,j]
                z-=np.average(z,weights=pw)
                u-=np.average(u,weights=pw)
                norm=np.sqrt(np.sum(pw*u*u)*np.sum(pw*z*z))
                corr=max(0.,min(1.,np.sum(pw*u*z)/norm)) if norm>0 else 0.
                delta=.25*(1+corr-level)*v[:,i]*v[:,j]*z
                volume+=w[k]@abs(delta)
                test[:,i]+=delta
                test[:,j]-=delta
        error=max(error,float(abs(q-test).max()))
    if max(diff,error,abs(volume/total-1))>1e-10 or not shift:
        raise ValueError('unmatched formula, action mass or volume')
    return dict(seed=t['seed'],profile=checksum(dest),mean=level,volume=volume,relative_error=abs(volume/total-1),
                max_error=error,full_error=diff,max_shift=shift,wall=wall,seconds=elapsed,
                save_pure=sum(t['times']['pure'].values()),next_seconds=t['next_seconds'])


def evaluate(a,c):
    old=load(a.records/'fixed-bank-cohorts.json')[c]
    if old['sha256']!=checksum(a.records/old['source']):
        raise ValueError('wrong source')
    orig=load(a.records/old['source'])
    if c in CASES:
        source=a.study/'study131'/c
        game=CASES[c][0]
        bank=source/'bank'
    else:
        source=a.study/'study108'/c
        game,bank,_=setup(a.study,c)
    root=a.study/'study141'/c
    files=[root/f'{g}.json' for g in 'ab']
    folder=root/'prices'
    if not a.saved:
        root.mkdir(parents=True)
        trials=[materialize(source/g,t,f) for g,t,f in zip('ab',orig['training'],files,strict=True)]
        write(root/'transforms.json',trials)
        print('TILT_FLOW',c,[(t['seed'],round(float(t['mean']),5),t['max_error']) for t in trials],flush=True)
        write(root/'scores.json',replay(a.binary,a.cache,bank,folder,files,seed=orig['bank']['eval_seed']))
    trials=load(root/'transforms.json')
    r=load(root/'scores.json')
    if (any(r[k]!=orig['bank'][k] for k in ('sha256','binary','threads','eval_seed','eval_boards')) or
            r['binary']!=checksum(a.binary) or r['profiles']!=[checksum(f) for f in files] or
            r['profiles']!=[t['profile'] for t in trials] or checksum(bank/'pf-all.json')!=old['cohort']):
        raise ValueError('non-comparable grading')
    if c in GAMES and [t['mean'] for t in trials]!=[t['fraction'] for t in load(a.records/f'cross-pass-{c}.json')['training']]:
        raise ValueError('flow mismatch with the scaled trial')
    fixed=report(root,game,r,modes=('tilt',),prices_dir=folder,fixed_paths=[bank/'pf-all.json']*2)
    samples=fixed['paired']['tilt']
    for x,y in zip(samples,old['paired']['both'],strict=True):
        if (x['learner']!=y['learner'] or x['draw']!=y['draw'] or
                {str(k):v['classes'] for k,v in x['seat'].items()}!={k:v['classes'] for k,v in y['seat'].items()}):
            raise ValueError('different fixed hands')
    own=report(root,game,r,modes=('tilt',),prices_dir=folder,fixed_paths=[source/g/'pf-original.json' for g in 'ab'])
    r.pop('scores')
    avg=fixed['summary']['tilt']
    write(a.records/f'flow-tilt-{c}.json',dict(case=c,training=trials,bank=r,control=old['sha256'],
            averages=avg,samples=samples,own=own['summary']['tilt']))
    print('TILT_SCORE',c,[(k,round(avg[k]-old['summary']['both'][k],7)) for k in ('conv','held','absolute','signed','bias')],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('cases',nargs='+',choices=CASES_TILT)
    p.add_argument('--saved',action='store_true')
    args=p.parse_args()
    for c in args.cases:
        evaluate(args,c)
