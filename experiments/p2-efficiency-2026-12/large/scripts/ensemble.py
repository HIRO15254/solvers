"""Compare independent half-budget realization mixtures and single-run prefix blends.

No training. Uses two seeds with matching trees and one fixed continuation bank.
Each seat mixes independently, not under a common hidden coin for all seats.
"""
from argparse import ArgumentParser
import json
from pathlib import Path
import tempfile
import time

import numpy as np

from compare import Document
from panel import grade,gap
from screen import checksum,movement
from time_panel import select


def mix(left,right,out,*,right_weight=.5):
    if not 0<right_weight<1:
        raise ValueError('expected a strict mixture')
    stack=[];count=0;missing=0
    with left.open(encoding='utf8')as a,right.open(encoding='utf8')as b,out.open('x',encoding='utf8')as f:
        f.write('{"format":"p2-class-profile","version":1,"nodes":[')
        for x,y in zip(Document(a).nodes(),Document(b).nodes(),strict=True):
            path,seat,labels=(x[k]for k in ('path','actor','actions'))
            if any(x[k]!=y[k]for k in ('path','actor','actions')):
                raise ValueError('unmatched public tree')
            del stack[len(path):]
            if not count and not path:
                reach=np.ones((2,9,169))
            elif not path or len(stack)!=len(path) or stack[-1][0]!=path[:-1]:
                raise ValueError('expected DFS order')
            else:
                _,actor,actions,prior,joint=stack[-1]
                reach=prior.copy();reach[:,actor]=joint[:,:,actions.index(path[-1])]
            probs=np.asarray([x['probabilities'],y['probabilities']])
            if (probs.shape!=(2,169,len(labels)) or not np.isfinite(probs).all() or probs.min()<0 or
                    np.max(np.abs(probs.sum(axis=2)-1))>1e-8):
                raise ValueError('invalid strategy')
            joint=reach[:,seat,:,None]*probs
            stack.append((path,seat,labels,reach,joint))
            if right_weight==.5:
                summed=joint.sum(axis=0)
            else:
                summed=(1-right_weight)*joint[0]+right_weight*joint[1]
            mass=summed.sum(axis=1,keepdims=True)
            missing+=int((mass==0).sum())
            result=np.divide(summed,mass,out=probs[0],where=mass>0)
            x['probabilities']=result.tolist()
            if count:
                f.write(',')
            json.dump(x,f,separators=(',',':'),allow_nan=False);count+=1
        f.write(']}')
    if not count:
        raise ValueError('empty tree')
    return missing


def run(a,root):
    proof=json.loads((a.bank/'scores.json').read_bytes());model=a.bank/'run/checkpoint.mwckpt';ref=a.bank/'2-512.json'
    if checksum(model)!=proof['checkpoint'] or checksum(ref)!=proof['rows'][0]['profile']:
        raise ValueError('wrong bank')
    chosen={};seeds=set();paths=[ref];cases=[]
    source=a.records[0].parent
    if any(p.parent!=source for p in a.records):
        raise ValueError('all records must be from the same study')
    for path,r in select(source,a.records,[.5,1.],256):
        if r['config']!=proof['control']:
            raise ValueError('incompatible game')
        seeds.add(r['seed']);chosen[r['arm'],r['seed'],r['fraction']]=(path,r)
    x,y=sorted(seeds)
    def add(arm,kind,first,second=None):
        file,r=first;components=[r];total=r['seconds'];limit=r['limit'];overhead=0.;missing=None
        if second:
            other,s=second;components.append(s);out=root/f'{len(cases)}.json'
            start=time.perf_counter();missing=mix(file,other,out);overhead=time.perf_counter()-start
            file=out
            if r['seed']==s['seed']:
                limit=max(r['limit'],s['limit']);total=max(total,s['seconds'])
            else:
                total+=s['seconds'];limit+=s['limit']
        cases.append(dict(arm=arm,kind=kind,parts=components,budget=limit,seconds=total,mix_seconds=overhead,
                          within=total+overhead<=limit,empty=missing,profile=checksum(file),tv=movement(ref,file)['tv']))
        paths.append(file)
    for arm in a.arms:
        for seed in (x,y):
            add(arm,'single',chosen[arm,seed,1])
            add(arm,'prefix',chosen[arm,seed,.5],chosen[arm,seed,1])
        add(arm,'pair',chosen[arm,x,.5],chosen[arm,y,.5])
    report=dict(binary=checksum(a.binary),bank=proof['checkpoint'],boards=a.boards,cases=cases,scores=[])
    for seed in a.seeds:
        result=grade(a.binary,model,paths,['--seed',str(seed),'--eval-boards',str(a.boards)])
        if gap(result[0],result[1])>1e-10 or len(result)!=len(cases)+2:
            raise ValueError('invalid common evaluation')
        scores=[]
        for case,e in zip(cases,result[2:],strict=True):
            r=dict(conv=e['nash_conv']/3,held=e['held_nash_conv']/3,worst=max(s['gain']for s in e['seats']),aux=e['auxiliary_nash_conv']/3)
            scores.append(r)
            print('BLEND',seed,case['arm'],case['kind'],[c['t']for c in case['parts']],round(r['conv'],5),round(r['held'],5),flush=True)
        report['scores'].append(dict(seed=seed,rows=scores))
    return report


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path);p.add_argument('bank',type=Path);p.add_argument('records',nargs='+',type=Path)
    p.add_argument('--arms',nargs='+',default=['base','seed3','seed3+shallow+launch=8'])
    p.add_argument('--seeds',type=int,nargs='+',default=[12071,12072]);p.add_argument('--boards',type=int,default=32)
    p.add_argument('--out',type=Path,required=True)
    args=p.parse_args()
    with tempfile.TemporaryDirectory(dir=args.out.parent)as tmp:
        doc=run(args,Path(tmp))
    with args.out.open('x',encoding='utf8')as file:
        json.dump(doc,file,indent=2,allow_nan=False);file.write('\n')
