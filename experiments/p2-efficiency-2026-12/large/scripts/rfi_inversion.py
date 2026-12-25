"""Reorder first-in hands only when disjoint blocks of training agree. No grading inputs in propose()."""
from argparse import ArgumentParser
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from bank_replay import replay
from compare import COMBOS,CLASSES
from ordered_train import GAMES_TRAIN,inputs,load,write
from screen import checksum
from shadow_reply import MODES
from sync_report import opener,rows
from transfer_scores import report


POLICIES=('all','latest','raw','follow')
DRAWS={'D':72200,'B':72210}


def exchange(p,early,tail):
    # A higher counterfactual return in both blocks, yet a lower open probability.
    pair=(early[:,None]>early)&(tail[:,None]>tail)&(p[:,None]<p)
    active=pair|pair.T
    weights=np.asarray(COMBOS)
    degree=active@weights
    norm=int(degree.max())
    if not norm:
        return p.copy(),0,0
    # Symmetric convex averaging. The sum of incoming coefficients is at most 1/2.
    q=p+((active@(weights*p))-degree*p)/(2*norm)
    return q,int(pair.sum()),norm


def propose(folder,dest):
    src=folder/'pf-latest.json'
    history=folder/'training.jsonl.zst'
    cfg=load(folder/'trial.json')
    reg={tuple(v['path']):v for v in rows(history)}
    doc=load(src)
    nodes={tuple(r['path']):r for r in doc['nodes']}
    if not 0<cfg['window']<cfg['steps'] or not all(nodes[k]['actor']==r['actor'] and nodes[k]['actions']==r['actions'] for k,r in reg.items()):
        raise ValueError('not paired training')
    changes={'raw':{},'follow':{}}
    seats={}
    start=perf_counter()
    for path,r in nodes.items():
        if not opener(r):
            continue
        if len(r['actions'])!=2 or r['actions'][0]!='fold' or not r['actions'][1].startswith('raise-to:'):
            raise ValueError('expected one-size first-in spot')
        branch=path+(r['actions'][1],)
        seat=r['actor']
        p=np.array(r['probabilities'])[:,1]
        keys=('all_regret','recent_regret')
        base=np.array([np.diff(np.array(reg[path][k]),axis=1).ravel() for k in keys])
        revised=base.copy()
        count=0
        for h,u in reg.items():
            if h[:len(branch)]!=branch or u['actor']!=seat:
                continue
            # The trace ends at 2 raises. All recorded follow-ups here are the first
            # return to the original opener. No earlier own response to multiply in.
            if any(nodes[h[:i]]['actor']==seat for i in range(len(branch),len(h))):
                raise ValueError('requires realization weights for further decisions')
            a=np.array(nodes[h]['probabilities'])
            for i,key in enumerate(keys):
                revised[i]+=(a*np.array(u[key])).sum(axis=1)
            count+=1
        if not count or seat in seats or not np.isfinite(revised).all():
            raise ValueError('missing or ambiguous open')
        seats[seat]=dict(path=path,returns=count,before=p.tolist(),plans={})
        for name,(total,tail) in zip(changes,(base,revised),strict=True):
            early=total-tail
            q,pairs,norm=exchange(p,early,tail)
            changes[name][path]=q
            diff=q-p
            drift=abs(float(diff@COMBOS))
            if drift>1e-10 or not ((q>0)&(q<1)).all() or min((diff*COMBOS)@early,(diff*COMBOS)@tail)<-1e-5:
                raise ValueError('opening amount, support or in-sample direction changed')
            seats[seat]['plans'][name]=dict(pairs=pairs,norm=norm,drift=drift,combos=float(abs(diff)@COMBOS/2),
                                            largest=CLASSES[int(abs(diff).argmax())],after=q.tolist(),early=early.tolist(),tail=tail.tolist())
    seconds=perf_counter()-start
    if not seats:
        raise ValueError('no RFI')
    files={}
    for name,update in changes.items():
        for path,q in update.items():
            nodes[path]['probabilities']=np.column_stack((1-q,q)).tolist()
        target=dest/f'{folder.name}-{name}.json'
        target.write_text(json.dumps(doc,separators=(',',':'),allow_nan=False),encoding='utf-8')
        files[name]=checksum(target)
    return dict(seats=seats,seconds=seconds,seed=cfg['seed'],steps=cfg['steps'],window=cfg['window'],source=checksum(src),
                train=checksum(history),files=files)


def run(a):
    c=a.case
    root=a.out/c
    root.mkdir(exist_ok=True,parents=True)
    source=a.records/f'shadow-reply-{c}.json'
    ref=load(source)
    bank=a.study/f'study69/{c}/bank'
    profiles=[]
    fixed=[]
    training=[]
    for group,previous in zip('ab',ref['training'],strict=True):
        batch={}
        for m in MODES:
            name=f'{group}-{m}'
            folder=a.history/c/name
            trace=root/f'{name}.json'
            if a.task=='prepare':
                write(trace,propose(folder,root))
            v=load(trace)
            if (inputs(folder)!=inputs(bank) or v['source']!=previous[m]['sha']['latest'] or
                    v['train']!=checksum(folder/'training.jsonl.zst') or v['seed']!=previous[m]['seed'] or (v['steps'],v['window'])!=(80,20)):
                raise ValueError('different source')
            for k in POLICIES:
                path=folder/f'pf-{k}.json' if k in ('all','latest') else root/f'{name}-{k}.json'
                digest=previous[m]['sha'][k] if k in ('all','latest') else v['files'][k]
                if checksum(path)!=digest:
                    raise ValueError('changed policy')
                profiles.append(path)
                if k==m=='all':
                    fixed.append(path)
            batch[m]=v
            if a.task=='prepare':
                print('RECOVER_TRAIN',c,name,round(v['seconds']*1000,3),[[round(w['combos'],5) for w in u['plans'].values()] for u in v['seats'].values()],flush=True)
        training.append(batch)
    if a.task=='prepare':
        return
    if a.task=='grade':
        r=replay(a.binary,a.cache,bank,root/'prices',profiles,seed=DRAWS[c])
        write(root/'prices.json',r)
    else:
        r=load(root/'prices.json')
    if (r['profiles']!=[checksum(f) for f in profiles] or r['eval_seed']!=DRAWS[c] or
            any(r[k]!=ref['bank'][k] for k in ('sha256','binary','threads','eval_boards'))):
        raise ValueError('unmatched banks or evaluation seeds')
    labels=[f'{m}_{k}' for m in MODES for k in POLICIES]
    z=report(root,GAMES_TRAIN[c],r,modes=labels,prices_dir=root/'prices',fixed_paths=fixed)
    r.pop('scores')
    z.update(case=c,source=checksum(source),training=training,bank=dict(r,seed=ref['bank']['seed']))
    write(a.records/f'recover-open-{c}.json',z)
    for key,t in z['summary'].items():
        print('RECOVER_PRICE',c,key,[round(t[k],8) for k in ('conv','held','absolute','signed','bias','other_abs','other_bias')],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','history','records','out'):
        p.add_argument(k,type=Path)
    p.add_argument('case',choices=DRAWS)
    p.add_argument('task',choices=('prepare','grade','score'))
    run(p.parse_args())
