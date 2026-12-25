"""Move only flow supported by both the time split and redistribution; match volume per node."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean
from time import perf_counter

import numpy as np

from ahead_flow import paths
from bank_replay import replay
from mature_parts import score
from ordered_train import load,write
from policy_curve import prepare
from screen import checksum
from transfer_scores import report


MODES=('agree','scaled')
LONG=('B','I')
CASES=(*LONG,'N3','N4')
FIELDS=('conv','held','absolute','bias','signed')


def common(d,e,w):
    # Reserve only the overlap of two intervals with the same endpoint zero.
    gains=np.maximum(0,np.minimum(d,e))
    losses=np.maximum(0,np.minimum(-d,-e))
    capacity=np.maximum(gains.sum(axis=1),losses.sum(axis=1))
    factor=np.divide(1.,capacity,out=np.zeros_like(capacity),where=capacity>0)
    pairs=(losses*factor[:,None])[:,:,None]*gains[:,None,:]
    totals=(w@pairs.reshape(len(w),-1)).reshape(d.shape[1],-1)
    keep=np.divide(np.minimum(totals,totals.T),totals,out=np.zeros_like(totals),where=totals>0)
    pairs*=keep
    return pairs.sum(axis=1)-pairs.sum(axis=2)


def inputs(a,c,g,i):
    if c in LONG:
        prior=a.records/f'long-next-{c}-{g}.json'
        t=load(prior)
        x=load(a.records/f'project-parts-{c}.json')[i]
        y=load(a.records/f'mature-parts-{c}.json')[i]
        files=[a.study/'study151'/c/g/'pf-all.json',a.study/'study161'/c/f'{g}-first.json',a.study/'study153'/c/f'{g}-allocate.json']
        expected=[t['profiles']['following'],x['first'],y['allocate']]
        if x['source']!=checksum(prior) or y['source']!=x['source'] or x['original']!=expected[0]:
            raise ValueError('different long training')
    else:
        prior=a.records/f'split-native-{c}-{g}.json'
        t=load(prior)
        f=a.study/'study163'/c/g
        files=[f/'pf-all.json',f/'pf-first.json',a.study/'study146'/c/f'{g}.json']
        x=load(a.records/f'ahead-flow-{c}.json')['training'][i]
        expected=[t['control'],t['output'],x['result']]
        if x['reference']['following']!=t['control'] or x['seed']!=t['seed']:
            raise ValueError('different short training')
    if [checksum(p) for p in files]!=expected:
        raise ValueError('input probabilities changed')
    return files,dict(learner=g,seed=t['seed'],source=checksum(prior),control=expected[0],first=expected[1],allocate=expected[2])


def make(files,root,g):
    start=perf_counter()
    original,split,allocated=map(load,files)
    p,w,_=prepare(original)
    q=prepare(split)[0]
    r=prepare(allocated)[0]
    drift=matched=limit=seconds=0.
    volume=np.zeros(3)
    changed=0
    for v,x,y in zip(original['nodes'],split['nodes'],allocated['nodes'],strict=True):
        if any(v[f]!=x[f] or v[f]!=y[f] for f in ('path','actor','actions')):
            raise ValueError('inconsistent public tree')
        k=tuple(v['path'])
        t=perf_counter()
        d=q[k]-p[k]
        e=r[k]-p[k]
        m=common(d,e,w[k])
        seconds+=perf_counter()-t
        a,b,z=[float(w[k]@np.abs(vv).sum(axis=1))*.5 for vv in (d,e,m)]
        scale=z/b if b else 0.
        h=e*scale
        volume+=(a,b,z)
        changed+=int(z>0.)
        if scale>1+1e-10 or z>a+1e-10 or np.any((m*d<0)|(m*e<0)):
            raise ValueError('unconfirmed movement')
        limit=max(limit,float(np.max(abs(m)-np.minimum(abs(d),abs(e)))))
        for move,node in ((m,x),(h,y)):
            drift=max(drift,float(abs(w[k]@move).max()))
            node['probabilities']=(p[k]+move).tolist()
        matched=max(matched,abs(.5*float(w[k]@abs(h).sum(axis=1))-z))
    hashes={}
    for mode,doc in zip(MODES,(split,allocated),strict=True):
        path=root/f'{g}-{mode}.json'
        write(path,doc)
        hashes[mode]=checksum(path)
        j,_,_=prepare(load(path))
        for k in p:
            drift=max(drift,float(abs(w[k]@(j[k]-p[k])).max()))
    if max(limit,matched,drift)>1e-10 or not 0<changed<=len(p) or not 0<volume[2]<min(volume[:2]):
        raise ValueError('unbalanced transfer or no genuine reduction')
    return dict(**hashes,changed=changed,nodes=len(p),seconds=seconds,wall=perf_counter()-start,volume=volume.tolist(),
                drift=drift,match_error=matched,overshoot=limit)


def short(a,c,root,records):
    _,game,bank=paths(a.study,c)
    fp=a.records/f'ahead-flow-{c}.json'
    ref=load(fp)
    first=load(a.records/f'split-native-grade-{c}.json')
    if (first['ref']!=checksum(fp) or first['training']!=[r['source'] for r in records] or
            checksum(bank/'pf-all.json')!=ref['cohort'] or checksum(a.binary)!=ref['bank']['binary']):
        raise ValueError('wrong short control or cohort')
    files=[root/f'{g}-{m}.json' for g in 'ab' for m in MODES]
    if a.stage=='grade':
        write(root/'scores.json',replay(a.binary,a.cache,bank,root/'prices',files,seed=ref['bank']['eval_seed']))
    prices=load(root/'scores.json')
    if any(prices[k]!=ref['bank'][k] for k in ('eval_seed','eval_boards','threads','binary','sha256')) or prices['profiles']!=[checksum(f) for f in files]:
        raise ValueError('different independent replay conditions')
    panel=report(root,game,prices,modes=MODES,prices_dir=root/'prices',fixed_paths=[bank/'pf-all.json']*2)['paired']
    prices.pop('scores')
    for mode in MODES:
        for row,old in zip(panel[mode],ref['paired']['following'],strict=True):
            row.pop('other')
            if (any(row[k]!=old[k] for k in ('learner','draw')) or any({str(s):x[k] for s,x in row['seat'].items()}!=
                    {s:x[k] for s,x in old['seat'].items()} for k in ('classes','weight'))):
                raise ValueError('different fixed set')
        print('COMMON_PRICE',c,mode,[round(mean(x[k]-y[k] for x,y in zip(panel[mode],ref['paired']['following'])),8) for k in FIELDS])
    write(a.records/f'common-grade-{c}.json',dict(case=c,source=checksum(fp),exports=checksum(a.records/f'common-parts-{c}.json'),prices=prices,panel=panel))


def run(a,c):
    root=a.study/'study167'/c
    target=a.records/f'common-parts-{c}.json'
    if a.stage=='make':
        root.mkdir(parents=True)
        archive=[]
    else:
        archive=load(target)
    for i,g in enumerate('ab'):
        files,info=inputs(a,c,g,i)
        if a.stage=='make':
            record=make(files,root,g)
            archive.append(dict(info,**record))
            print('COMMON_MOVE',c,g,record['volume'],record['changed'],record['nodes'],record['seconds'],record['drift'],flush=True)
        elif any(archive[i][k]!=v for k,v in info.items()) or any(checksum(root/f'{g}-{m}.json')!=archive[i][m] for m in MODES):
            raise ValueError('training or output mismatch')
    if a.stage=='make':
        write(target,archive)
    elif c in LONG:
        score(a,c,root,'common',MODES)
    else:
        short(a,c,root,archive)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('make','grade','saved'))
    p.add_argument('cases',nargs='+',choices=CASES)
    args=p.parse_args()
    for c in args.cases:
        run(args,c)
