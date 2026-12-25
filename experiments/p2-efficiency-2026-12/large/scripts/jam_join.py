"""Compose cash policies on opposite sides of a leading-fold prefix.

A player who can act in both components has not yet acted at the cut. A
player who did act at the cut has folded for a fixed payment on its inside.
Do not apply this decomposition to a general non-fold subgame or ICM.
"""
from argparse import ArgumentParser
from contextlib import ExitStack
from pathlib import Path
import json
import os

import numpy as np

from first_response import stream
from jam_paths import score,expand
from panel import grade,gap
from screen import checksum


def change(folder,proof,prefix,plan):
    report=folder/'report.json'
    graph=folder/'graphs.json'
    data=json.loads(report.read_bytes())
    if proof['report']!=checksum(report) or proof['graphs']!=checksum(graph):
        raise ValueError('different reference graph')
    graphs=json.loads(graph.read_bytes())
    sites=data['sites']
    weights=plan['weights']
    if 'hands'in proof:
        source=folder/'hands.jsonl'
        if checksum(source)!=proof['hands']:
            raise ValueError('different interactions')
        with source.open('rb')as f:
            hands={r['site']:r for r in map(json.loads,f)}
        sites,graphs,groups=expand(data,graphs,hands)
        weights=[v for x in weights for v in (x if isinstance(x,list) else [x])]
        paths=[tuple(r['path'])for r in data['sites']]
        for g,path in zip(groups,paths,strict=True):
            if isinstance(g,slice):
                for r in sites[g]:
                    r['path']=path
    steps=np.asarray(weights)
    mask=np.array([tuple(r['path'][:len(prefix)])!=prefix for r in sites])
    gains=np.zeros((len(graphs),len(sites)))
    for i,r in enumerate(sites):
        gains[r['actor'],i]=r['gain']
        gains[r['other'],i]=r['opponent']
    full=score(graphs,steps,gains)
    outer=score(graphs,steps*mask,gains)
    inner=score(graphs,steps*~mask,gains)
    np.testing.assert_allclose(full,outer+inner,rtol=0.,atol=1e-10)
    np.testing.assert_allclose(full+data['scores'][0],plan['scores'],rtol=0.,atol=1e-10)
    return dict(full=full.tolist(),outer=outer.tolist(),inner=inner.tolist())


def write_parts(a,prefix):
    paths={'joined':a.output}
    if a.binary:
        paths.update(outside=a.output.with_suffix('.outside.json'),inside=a.output.with_suffix('.inside.json'))
    with ExitStack() as stack:
        writers={k:stack.enter_context(p.open('x',encoding='utf8'))for k,p in paths.items()}
        for f in writers.values():
            f.write('{"format":"p2-class-profile","version":1,"nodes":[')
        changes=[0,0]
        for i,rows in enumerate(zip(stream(a.base),stream(a.trial),stream(a.inner),strict=True)):
            old,outer,inner=rows
            if any(old[k]!=r[k]for k in ('actor','path','actions') for r in (outer,inner)):
                raise ValueError('different PF trees')
            hit=tuple(old['path'][:len(prefix)])==prefix
            if not hit and not a.binary and inner!=old:
                raise ValueError(('nonlocal change',old['path']))
            item=inner if hit else outer
            changes[int(hit)]+=int(item!=old)
            for k,f in writers.items():
                if i:
                    f.write(',')
                r=item if k=='joined'or (k=='inside')==hit else old
                f.write(json.dumps(r,allow_nan=False,separators=(',',':')))
        for f in writers.values():
            f.write(']}\n')
    if min(changes)==0:
        raise ValueError('empty policy change')
    for old,outer,inner,merged in zip(*(stream(t)for t in (a.base,a.trial,a.inner,a.output)),strict=True):
        if merged!=(inner if tuple(old['path'][:len(prefix)])==prefix else outer):
            raise ValueError('unexpected policy after composition')
    return paths,dict(changes=changes,decisions=i+1,profiles={k:checksum(p)for k,p in paths.items()})


def run(a):
    if a.folds<1:
        raise ValueError('need a leading fold')
    prefix=('fold',)*a.folds
    proof=json.loads(a.proof.read_bytes())
    plan=proof['plans'][a.plan]
    if checksum(a.base)!=proof['base'] or checksum(a.trial)!=plan['strategy']['profile']:
        raise ValueError('incorrect plan')
    delta=change(a.proof.parent,proof,prefix,plan)
    print('JAM_JOIN_DELTA',a.folds,np.array(delta['outer'])*1000,flush=True)
    paths,result=write_parts(a,prefix)
    result.update(changes_bb=delta,folds=a.folds,base=proof['base'],trial=checksum(a.trial),
                  donor=checksum(a.inner),proof=checksum(a.proof))
    if a.binary:
        os.environ.update(RAYON_NUM_THREADS='2',PANEL_VERIFY_FIRST='1')
        original,control,*values=grade(a.binary,a.checkpoint,[a.base,paths['outside'],paths['inside'],paths['joined']])
        if gap(original,control)>1e-10:
            raise ValueError('invalid checkpoint')
        fields=('value','value_a','value_b','gain','held_a_to_b','held_b_to_a')
        v=np.array([[[r[k]for k in fields]for r in sorted(p['seats'],key=lambda x:x['seat'])]for p in [control,*values]])
        error=v[3]-v[2]-v[1]+v[0]
        np.testing.assert_allclose(error,0.,atol=1e-10,rtol=0.)
        np.testing.assert_allclose(v[1,:,3]-v[0,:,3],delta['outer'],atol=1e-7,rtol=0.)
        result.update(binary=checksum(a.binary),checkpoint=checksum(a.checkpoint),fields=fields,
                      measured=v.tolist(),error=float(abs(error).max()))
        print('JAM_JOIN_REPLAY',v[:,:,3].mean(1),result['error'],flush=True)
    with a.report.open('x',encoding='utf8')as f:
        json.dump(result,f,allow_nan=False,indent=2)
        f.write('\n')
    print('JAM_JOIN_CHECKED',a.output,result['changes'],result['decisions'],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for field in ('base','proof','trial','inner','output','report'):
        p.add_argument(field,type=Path)
    p.add_argument('--folds',type=int,required=True)
    p.add_argument('--plan',choices=('safe','pareto','peak'),default='safe')
    p.add_argument('--binary',type=Path)
    p.add_argument('--checkpoint',type=Path)
    run(p.parse_args())
