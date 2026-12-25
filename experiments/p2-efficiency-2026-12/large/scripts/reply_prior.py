"""Improve later decisions using already observed counterfactual regret, with first decisions locked."""
from argparse import ArgumentParser
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from bb_trace import load_seat,trace
from first_follow import replace
from ordered_train import load,write
from pool_train import MODES,SCOPES
from screen import checksum
from sync_report import rows


METHODS=('prefix','unit','last')


def policies(file):
    return {tuple(x['path']):np.array(x['probabilities']) for x in load(file)['nodes']}


def apply(folder,mode,target):
    cfg=load(folder/'trial.json')
    source=folder/'pf-all.json'
    prior=folder/f"prefix-{cfg['first']}.json"
    steps=cfg['steps']
    if mode=='prefix':
        meta=replace(source,prior,steps,target)
        return dict(seconds=meta['seconds'],changed=meta['follow']*169,source=meta['source'],after=meta['after'])
    if mode not in ('unit','last'):
        raise ValueError('unexpected intervention')
    start=perf_counter()
    doc=load(source)
    nodes={tuple(x['path']):x for x in doc['nodes']}
    train={tuple(x['path']):x for x in rows(folder/'training.jsonl.zst')}
    total=steps*(steps+1)*(2*steps+1)/6
    weight=1 if mode=='unit' else steps**2
    change=0
    first=later=0
    def visit(path,history):
        nonlocal first,later,change
        node=nodes[path]
        seat=node['actor']
        p=np.array(node['probabilities'])
        parent=history.get(seat)
        if parent is None:
            mass=np.full(169,total)
            first+=1
        else:
            later+=1
            mass=parent
            if path in train and len(node['actions'])>1:
                t=train[path]
                if (t['actor'],t['actions'])!=(seat,node['actions']):
                    raise ValueError('training data from a different game')
                # The counterfactual values already include opponents' reach, not the actor's.
                evidence=np.array([t[k] for k in ('all_regret','recent_regret','dcfr')])
                if not np.isfinite(evidence).all():
                    raise ValueError('non-finite regret')
                winners=evidence.argmax(axis=2)
                unique=(evidence==evidence.max(axis=2,keepdims=True)).sum(axis=2)==1
                agree=unique.all(axis=0)&(winners==winners[0]).all(axis=0)
                idx,=np.nonzero(agree)
                alpha=weight/(mass[idx]+weight)
                q=p.copy()
                q[idx]*=(1-alpha[:,None])
                q[idx,winners[0,idx]]+=alpha
                if np.min(q)<=0 or np.max(abs(q.sum(axis=1)-1))>1e-12:
                    raise ValueError('changed support')
                node['probabilities']=q.tolist()
                change+=len(idx)
        for i,a in enumerate(node['actions']):
            k=path+(a,)
            if k in nodes:
                # Use the original sequence mass for every update, even after a previous own repair.
                history[seat]=mass*p[:,i]
                visit(k,history)
        if parent is not None:
            history[seat]=parent
        else:
            del history[seat]
    visit((),{})
    if first+later!=len(nodes) or not change or not train.keys()<=nodes.keys():
        raise ValueError('missing training decisions')
    target.write_text(json.dumps(doc,separators=(',',':'),allow_nan=False),encoding='utf-8')
    return dict(seconds=perf_counter()-start,changed=change,source=checksum(source),train=checksum(folder/'training.jsonl.zst'),after=checksum(target))


def screen(study,out,code,fresh):
    source=study/('study101' if fresh else 'study100')/code
    raw=study/'study101'/(f'{code}/prices' if fresh else f'mass/{code}')
    prices=load((source if fresh else raw)/'prices.json')
    modes=SCOPES if fresh else MODES
    dest=out/('fresh' if fresh else 'original')/code
    dest.mkdir(parents=True,exist_ok=True)
    result=[]
    for g,group in enumerate('ab'):
        for i,mode in enumerate(modes):
            folder=source/f'{group}-{mode}'
            idx=g*len(modes)+i
            if fresh:
                idx=2*idx+1
            item=dict(learner=g,mode=mode,edits={})
            alternatives={}
            original=policies(folder/'pf-all.json')
            for method in METHODS:
                path=dest/f'{group}-{mode}-{method}.json'
                meta=apply(folder,method,path)
                if meta['source']!=prices['profiles'][idx]:
                    raise ValueError('wrong baseline')
                item['edits'][method]=dict(**meta,gains=[])
                alternatives[method]=policies(path)
            for actor in range(3):
                book=load_seat(raw,idx,prices['eval_seed'],actor)
                if any(np.max(abs(v[2]-original[k]))>1e-14 for k,v in book.items()):
                    raise ValueError('replayed a different training profile')
                expected=[s['eval']['seats'][actor]['gain'] for s in prices['scores'][2*idx:2*idx+2]]
                for method,policy in alternatives.items():
                    other={k:(v[0],None,policy[k],None) for k,v in book.items()}
                    switched=trace(book,other)
                    if any(not np.array_equal(original[k],policy[k]) for k in switched):
                        raise ValueError('changed first decision')
                    gains=sum(v.sum(axis=1) for v,_ in switched.values())
                    if np.max(abs(gains[:2]-expected))>1e-6:
                        raise ValueError('incorrect baseline gain')
                    item['edits'][method]['gains'].append(gains[4:].tolist())
            result.append(item)
    for method in METHODS:
        x=np.array([s['edits'][method]['gains'] for s in result]);y=x.mean(axis=(1,2))
        print(code,'fresh' if fresh else 'original',method,'positive',int((y>0).sum()),len(y),'mean by seat',x.mean(axis=(0,2)),
              'ordinary',y[::len(modes)],'per run',y)
    return dict(binary=prices['binary'],seed=prices['eval_seed'],runs=result)


if __name__=='__main__':
    parser=ArgumentParser(description=__doc__)
    for k in ('study','out','result'):
        parser.add_argument(k,type=Path)
    args=parser.parse_args()
    write(args.result,{f'{c}-{f}':screen(args.study,args.out,c,f) for c in 'BD' for f in (False,True)})
