"""UTG continuation audit. Reuse each terminal's payoff and opponent reach; never change the open."""
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess

import numpy as np
import zstandard
from six_live import CLASSES, LARGE, read_object, write_changed


RUN = LARGE/'study223'
PROBE = LARGE/'study224'
RESULTS = Path(__file__).resolve().parents[1]
C = np.arange(169)


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def direct(path):
    return len(path)==6 and path.count('fold')==4 and path[0]=='raise-to:3' and sum(a.startswith('raise-to:') for a in path)==2


def decisions(folder):
    src = folder/'solution.mwsol'
    assert sha(src)==read_object(folder/'proof.json')['solution.mwsol']
    output = subprocess.check_output([LARGE/'solution_rows.exe',src],timeout=40).splitlines()
    meta = json.loads(output[0])
    assert len(output)==meta['count']+1 and meta['boards']==1024 and meta['first']==500
    result = {}
    for row in output[1:]:
        path,seat,actions,_,p,ev = json.loads(row)
        if seat!=3 or (path and not direct(path)):
            continue
        key = ('HJ','CO','BTN','SB','BB')[next(i for i,a in enumerate(path[1:]) if a!='fold')] if path else 'root'
        assert actions[0]=='fold' and key not in result
        result[key] = dict(actions=actions,p=np.array(p),ev=np.array(ev))
    assert len(result)==6 and result['root']['actions']==['fold','raise-to:3']
    return result


def uniform(d):
    return np.logical_and.reduce([np.max(abs(v['p']-1/3),axis=1)<1e-6 for k,v in d.items() if k!='root'])


def source(path):
    tree=[]
    paths={0:()}
    leaves=np.zeros((5719,3,169))
    with path.open('rb') as raw, zstandard.ZstdDecompressor().stream_reader(raw) as z, io.BufferedReader(z) as stream:
        for line in stream:
            row=json.loads(line)
            if isinstance(row,dict):
                assert len(tree)==5719 and row['seat']==3
                summary=row
                break
            (idx,actor,kids,labels),*data=row
            assert idx==len(tree) and idx in paths
            for child,action in zip(kids,labels,strict=True):
                assert child>idx and child not in paths
                paths[child]=paths[idx]+(action,)
            if not kids:
                leaves[idx]=data
            p=np.asarray(data[0]).T if actor==3 else None
            if actor==3:
                assert p.shape==(len(kids),169) and np.allclose(p.sum(axis=0),1)
            tree.append((actor,kids,labels,paths[idx],p))
        assert not stream.read()
    assert tree[0][0]==3 and tree[0][2]==['fold','raise-to:3'] and np.isfinite(leaves).all()
    return tree,leaves,summary


def propagate(tree, leaves, mode, fixed=None):
    # Each row is [mass, payoff on half A, payoff on half B]. Like the engine,
    # choose actions on unnormalized sums. The sign relative to Fold is invariant
    # to division by positive mass. Recompute that divisor for every policy.
    slab=leaves.copy()
    picks={}
    for z in range(len(tree)-1,0,-1):
        actor,kids,labels,path,p=tree[z]
        if not kids:
            continue
        if actor!=3:
            for child in kids:
                slab[z]+=slab[child]
        elif mode=='best' or fixed is not None:
            if fixed is None:
                picks[z]=np.argmax(slab[kids,1:,:].sum(axis=1),axis=0)
            else:
                picks[z]=fixed[z]
            slab[z]=slab[np.asarray(kids)[picks[z]],:,C].T
        elif (mode=='direct' and direct(path)) or (mode=='fold' and len(path)==6):
            assert labels[0]=='fold'
            slab[z]=slab[kids[0]]
        else:
            for child,weight in zip(kids,p,strict=True):
                slab[z]+=slab[child]*weight
    fold,opened=tree[0][1]
    assert np.all(slab[fold,1:]==0) and np.all(slab[opened,0]>0)
    return slab[opened,1:]/slab[opened,0], picks, slab[opened,1:].mean(axis=0)


def score(path, policy=None):
    tree,leaves,summary=source(path)
    scores={}
    for mode in ['original','direct','fold','best']:
        scores[mode],picks,raw=propagate(tree,leaves,mode)
        if mode=='original':
            original=raw
    assert np.all(raw>=original-1e-10*np.maximum(1,abs(original)))
    if policy is not None:
        scores['held'],_,held=propagate(tree,leaves,'best',policy)
        assert np.all(raw>=held-1e-10*np.maximum(1,abs(held)))
    replies={}
    if policy is None:
        for z,actions in picks.items():
            _,_,labels,path,_=tree[z]
            if direct(path):
                seat=('HJ','CO','BTN','SB','BB')[next(i for i,a in enumerate(path[1:]) if a!='fold')]
                replies[seat]=[labels[a] for a in actions]
        assert len(replies)==5
    return {k:v.mean(axis=0) for k,v in scores.items()},picks,tree[0][4][1],summary,scores,replies


def reprice(folder):
    cache = Path(os.environ['LOCALAPPDATA'])/'solvers/p2-trunk'
    rows = json.loads(subprocess.check_output([PROBE/'six_utg_reprice.exe',folder,cache],
                                              env=dict(os.environ,RAYON_NUM_THREADS='3'),timeout=60))
    return dict(zip(['original','direct','fold','best'],np.asarray(rows).T,strict=True))


def main():
    u=decisions(RUN/'part7000-run')
    ref=decisions(LARGE/'study219/part6000-run')
    final=RUN/'part7500-run'
    end=decisions(final)
    cohort=u['root']['ev'][:,1]<-1
    assert cohort.sum()==29 and (cohort & uniform(u)).sum()==28
    seven=reprice(RUN/'part7000-run')
    assert np.array_equal(seven['original'].astype('f4'),u['root']['ev'][:,1].astype('f4'))
    print('7000 saved, direct fold, all fold, PF BR',[(key,float(v[cohort].mean()),float(v[cohort].max())) for key,v in seven.items()])
    saved,picks,freq,ev,_,replies_best=score(PROBE/'0.zst')
    extra,_,same,_,halves,_=score(PROBE/'22401.zst',picks)
    assert np.array_equal(freq,same) and np.max(abs(freq-end['root']['p'][:,1]))<1/65535
    assert np.array_equal(saved['original'].astype('f4'),end['root']['ev'][:,1].astype('f4'))
    check=reprice(final)
    rounding={k:float(np.max(abs(check[k][cohort]-saved[k][cohort]))) for k in saved}
    print('7500 reconstruction vs full',rounding)
    seat=next(x for x in read_object(final/'run.json')['evaluation']['seats'] if x['position']=='UTG')
    for k in ['value','best_response','held_gain']:
        assert abs(seat[k]-ev[k])<1e-10
    def metrics(mask,panel):
        return {key:dict(mean=float(v[mask].mean()),lo=float(v[mask].min()),hi=float(v[mask].max()),
                         positive=int((v[mask]>0).sum())) for key,v in panel.items()}
    def replies(rows,i):
        return {k:dict(p=v['p'][i].tolist(),ev=v['ev'][i].tolist()) for k,v in rows.items() if k!='root'}
    def prices(panel,i):
        return {k:float(v[i]) for k,v in panel.items()}
    def names(mask):
        return [CLASSES[i] for i in np.flatnonzero(mask)]
    comparison={}
    for study in (219,223):
        pair=reprice(LARGE/f'study{study}/part6000-run')
        comparison[str(study)]=metrics(cohort,pair)
    first_only=0.5/(7500*7501*15001/6)
    initial=np.isclose(freq,first_only,rtol=1e-7,atol=0.)
    hands=[dict(hand=c,open=float(freq[i]),outlier=bool(cohort[i]),ev7000=float(u['root']['ev'][i,1]),
                replies7000=replies(u,i),replies7500=replies(end,i),approx7000=prices(seven,i),
                saved=prices(saved,i),independent=prices(extra,i),held_halves=halves['held'][:,i].tolist(),
                best_vs_3bet={k:v[i] for k,v in replies_best.items()}) for i,c in enumerate(CLASSES)]
    report=dict(source={str(x.relative_to(LARGE)):sha(x) for x in [PROBE/'0.zst',PROBE/'22401.zst',
                RUN/'part7000-run/solution.mwsol',final/'solution.mwsol',LARGE/'study219/part6000-run/solution.mwsol']},
                selection='UTG open EV < -1bb at 7000, unweighted classes',training_iterations=7500,
                boards=1024,seeds=[0,22401],uniform7000=names(uniform(u)),uniform7500=names(uniform(end)),
                uniform_reference=names(uniform(ref)),outliers7500=names(saved['original']<-1),
                approx6000=comparison,approx7000=metrics(cohort,seven),reconstruction_max_diff7500=rounding,
                initial_open_only=names(initial),initial_frequency=first_only,
                saved=metrics(cohort,saved),independent=metrics(cohort,extra),
                rare_positive=names((freq<.001)&(saved['best']>0)&(extra['held']>0)),hands=hands)
    payload=(json.dumps(report,allow_nan=False,indent=1)+'\n').encode()
    write_changed(RESULTS/'six-utg-reply.json',payload)
    write_changed(LARGE/'public/six-utg-reply.json',payload)
    print({k:v for k,v in report.items() if k not in ('hands','source')})
    for h in hands:
        if h['outlier'] or h['hand'] in report['rare_positive']:
            print(h['hand'],f"{h['open']:.3g}",*[round(x,5) for x in [*h['saved'].values(),h['independent']['held']]])


if __name__=='__main__':
    main()
