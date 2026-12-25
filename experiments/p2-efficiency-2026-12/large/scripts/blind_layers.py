"""Which blind decisions contribute to the value of a full deviation?

At each decision in a subset, optimize all 169 classes while leaving every
other decision unchanged. Use the same opponent and continuation throughout.
"""
from argparse import ArgumentParser
from math import comb
from pathlib import Path
import json
import numpy as np
from blind_prices import load


def coalitions(plan, leaves, hero):
    paths = [path for path,row in plan.items() if row['actor']==hero]
    n=len(paths)
    if not 1<=n<=10:
        raise ValueError('need 1 to 10 decisions for this seat')
    # Columns: pooled optimum, two in-sample optima, and the two out-of-sample
    # values using each other half's recommendations at every unlocked node.
    values={key:np.concatenate([v.mean(axis=0,keepdims=True),v,v])[None] for key,v in leaves.items()}
    mask=np.arange(1<<n)
    for key,row in reversed(plan.items()):
        children=[values.pop((*key,a)) for a in row['actions']]
        if row['actor']!=hero:
            values[key]=sum(children)
            continue
        x=np.stack(np.broadcast_arrays(*children),axis=-1)
        fixed=(x*np.asarray(row['probabilities'])).sum(axis=-1)
        choice=x[:,:3].max(axis=-1)
        pick=x[:,2:0:-1].argmax(axis=-1,keepdims=True)
        held=np.take_along_axis(x[:,3:],pick,axis=-1)[...,0]
        active=(mask & (1<<paths.index(key)))!=0
        values[key]=np.where(active[:,None,None],np.concatenate([choice,held],axis=1),fixed)
    if values.keys()!={()}:
        raise ValueError('incomplete decision tree')
    total=values[()].sum(axis=-1)
    delta=total[:,[0,3,4]]-total[0,[0,3,4]]
    return paths,delta


def layers(plan, leaves, hero, native):
    paths,score=coalitions(plan,leaves,hero)
    np.testing.assert_allclose(score[-1], [native['gain'],*native['held'][::-1]],rtol=0,atol=1e-10)
    masks=np.arange(len(score))
    n=len(paths)
    count=np.array([i.bit_count() for i in range(len(score))])
    mass=np.array([1/(n*comb(n-1,j)) for j in range(n)])
    result=[]
    for i,key in enumerate(paths):
        bit=1<<i
        before=masks[(masks&bit)==0]
        marginal=score[before|bit]-score[before]
        if marginal[:,0].min() < -1e-10:
            raise ValueError('unlocking decisions decreased the optimum')
        share=mass[count[before]] @ marginal
        result.append(dict(path=key,alone=score[bit].tolist(),last=marginal[-1].tolist(),share=share.tolist()))
    np.testing.assert_allclose(np.sum([r['share'] for r in result],axis=0),score[-1],rtol=0,atol=1e-10)
    return dict(hero=hero,subsets=len(score),total=score[-1].tolist(),decisions=result)


def report(folder):
    doc,plans,banks,proof=load(folder)
    rows=[]
    for i,(plan,source) in enumerate(zip(plans,doc['scores'],strict=True)):
        cases=[layers(plan,banks[h-1][i],h,source['scores'][h-1]) for h in (1,2)]
        rows.append(dict(method=source['method'],seats=cases))
    return dict(source=proof['source'],max_native_error=proof['error'],seats=doc['seats'],boards=doc['boards'],rows=rows)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('folder',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    result=report(a.folder)
    with a.out.open('x',encoding='utf8')as out:
        json.dump(result,out,allow_nan=False,indent=2)
        out.write('\n')
    print('BLIND_LAYERS',result['seats'],len(result['rows']),result['max_native_error'])
