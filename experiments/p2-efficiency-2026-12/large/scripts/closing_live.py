"""BB composition using live decisions only. Abstain when both live actions tie."""
from argparse import ArgumentParser
from pathlib import Path
from time import perf_counter

import numpy as np

from bank_replay import replay
from closing_shape import apply
from closing_signal import WEIGHT, rows, targets
from closing_transfer import CASES as PRIOR, inputs
from long_bank import CASES, PERIODS, checksum, load, setup, strategies, write


ARMS={'mix':'all','joint':'full'}


def signals(doc,live,n):
    for i in targets(doc,n):
        node=doc['nodes'][i]
        other=live['nodes'][i]
        if any(other[k]!=node[k] for k in ('actor','actions','path')):
            raise ValueError('mismatched endpoint')
        q=np.asarray(other['probabilities'])
        yield i,np.sign(q[:,1]-q[:,0])


def audit(study):
    proof=[]
    for c in PRIOR:
        for g in 'ab':
            history,pf=inputs(study,c,g)
            if checksum(pf['base'])!=checksum(history/'pf-all.json'):
                raise ValueError('different T')
            doc=load(pf['base'])
            live=load(pf['base'].parent/'pf-live.json')
            arms={tuple(v['path']):v for v in rows(history/'training.jsonl.zst') if v['actor']==2}
            for i,s in signals(doc,live,4 if c=='N4' else 3):
                path=tuple(doc['nodes'][i]['path'])
                raw=np.asarray(arms[path]['dcfr'])
                truth=np.sign(raw[:,1]-raw[:,0])
                if np.any((s!=0)&(truth!=s)):
                    raise ValueError('direction mismatch')
                proof.append(dict(code=c,learner=g,path=list(path),ties=int(sum(s==0)),known=int(sum(s!=0)),
                                  hidden=int(sum((s==0)&(truth!=0)))))
    return proof


def adjust(p,s):
    f,c=p[:,:2].T
    w=np.divide(f*c,f+c,out=np.zeros_like(f),where=(f+c>0)&(s!=0))
    mass=WEIGHT@w
    if not mass or np.all(s[w>0]==s[w>0][0]):
        return np.zeros_like(w)
    return .5*w*(s-(WEIGHT@(w*s))/mass)


def transform(doc,live,n):
    moved=[]
    for i,s in signals(doc,live,n):
        node=doc['nodes'][i]
        p=np.asarray(node['probabilities'])
        start=perf_counter()
        d=adjust(p,s)
        elapsed=perf_counter()-start
        q=apply(p,d)
        shift=q[:,1]-p[:,1]
        if np.any(shift*s<0) or np.any(shift[s==0]!=0):
            raise ValueError('reversal or tie altered')
        node['probabilities']=q.tolist()
        moved.append(dict(path=node['path'],elapsed=elapsed,transfer=float(WEIGHT@abs(shift)/2),ties=int(sum(s==0))))
    return moved


def create(a,c):
    root=a.study/'study207'/c
    game,_,_=setup(a.study,c)
    bank=a.study/f'study152/{c}/bank'
    meta=load(a.records/f'long-bank-{c}.json')
    files=strategies(a.study,c)
    actual=load(a.records/f'mature-grade-{c}.json')['prices']
    if (checksum(bank/'trial.json')!=meta['trial'] or [checksum(v) for v in files.values()]!=meta['profiles'] or
            checksum(a.binary)!=actual['binary'] or meta['steps']!=240):
        raise ValueError('different benchmark')
    if not a.check:
        root.mkdir(parents=True)
    paths=[]
    training=[]
    for t in PERIODS:
        for g in 'ab':
            source=files[t,g,'all'].parent
            ref=load(a.records/f"{'full' if t==80 else 'long'}-next-{c}-{g}.json")
            live_file=source/'pf-live.json'
            live=load(live_file)
            if (ref['steps']!=t or meta['seed']==ref['seed'] or
                    ref['seed'] in (meta['draw'],meta['draw']+1)):
                raise ValueError('overlap or altered training')
            row=dict(t=t,g=g,seed=ref['seed'],live=checksum(live_file),cost=ref['total'],
                     regular=ref['regular' if t==80 else 'actual'])
            for arm,mode in ARMS.items():
                name=root/f'{t}-{g}-{arm}.json'
                doc=load(files[t,g,mode])
                row[arm]=transform(doc,live,game.seats)
                if not a.check:
                    write(name,doc)
                elif load(name)!=doc:
                    raise ValueError('changed export')
                paths.append(name)
            training.append(row)
    # Repeat one unmodified endpoint to verify that the replay matches the original embedded grading.
    paths.append(files[240,'a','all'])
    if not a.check:
        write(root/'training.json',training)
        write(root/'prices.json',replay(a.binary,a.cache,bank,root/'prices',paths,seed=meta['draw']))
    else:
        original=load(root/'training.json')
        for run in (training,original):
            for r in run:
                for arm in ARMS:
                    for node in r[arm]:
                        if node.pop('elapsed')<=0:
                            raise ValueError('bad timing')
        if original!=training:
            raise ValueError('mismatched run')
    prices=load(root/'prices.json')
    if (prices['profiles']!=[checksum(f) for f in paths] or
            any(prices[k]!=actual[k] for k in ('binary','threads','eval_seed','eval_boards','sha256'))):
        raise ValueError('wrong holdout')
    k=list(files).index((240,'a','all'))
    for trial in prices['scores'][-2:]:
        stamp=trial['seed']
        dest=root/'prices'/f'control8-all-{stamp}.jsonl.zst'
        if checksum(dest)!=checksum(bank/f'control{k}-all-{stamp}.jsonl.zst'):
            raise ValueError('mismatched action EVs')
    print(c,prices['wall'],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for field in ('study','records','binary','cache'):
        p.add_argument(field,type=Path)
    p.add_argument('cases',nargs='+',choices=CASES)
    p.add_argument('--check',action='store_true')
    a=p.parse_args()
    report=audit(a.study)
    print('known/tied',sum(v['known'] for v in report),sum(v['ties'] for v in report))
    for c in a.cases:
        create(a,c)
