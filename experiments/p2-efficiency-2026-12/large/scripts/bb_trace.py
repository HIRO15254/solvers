"""Allocate changes in the BB best-response gain to disjoint first decisions and hands."""
import argparse
from pathlib import Path

import numpy as np

from compare import CLASSES
from ordered_train import load,write
from screen import checksum
from sync_report import rows


def load_seat(folder,idx,seed,actor):
    files=[folder/f'control{idx}-all-{s}.jsonl.zst' for s in (seed,seed+1)]
    books={}
    for x,y in zip(*(rows(f) for f in files),strict=True):
        if x['actor']!=actor:
            continue
        if any(x[k]!=y[k] for k in ('path','actions','actor','reach','mass','probabilities')):
            raise ValueError('different strategies or reaches')
        k=tuple(x['path'])
        m=np.asarray(x['mass']).T
        p=np.asarray(x['probabilities'])
        q=np.asarray([x['ev'],y['ev']],dtype=float)
        if k in books or q.shape!=(2,*p.shape) or m.shape!=p.shape or not np.isfinite(q).all() or m.min()<=0:
            raise ValueError('unavailable seat actions')
        books[k]=(x['actions'],m,p,q)
    return books


def trace(books,other):
    # For each BB action, propagate improvements from the next BB decisions
    # back to their nearest BB parent. Mass includes the class prior, not
    # own realization. Branches without another BB decision need no correction.
    children={}
    first={}
    for k in sorted(books,key=len,reverse=True):
        actions,m,p,q=books[k]
        a2,_,p2,_=other[k]
        if actions!=a2:
            raise ValueError('changed tree')
        # 0 and 1 optimize each price draw; 2 and 3 run the response chosen
        # on the opposite draw; 4 and 5 play the alternative BB policy.
        values=q*m
        base=(values*p).sum(axis=2)
        options=np.tile(values,(3,1,1))
        for j,a in enumerate(actions):
            child=children.pop(k+(a,),None)
            if child is not None:
                options[:,:,j]+=child
        best=options[:2].argmax(axis=2)
        gains=np.empty((6,169))
        gains[:4]=np.take_along_axis(options[:4],best[[0,1,1,0],:,None],axis=2)[:,:,0]
        gains[4:]=(options[4:]*p2).sum(axis=2)
        gains-=np.tile(base,(3,1))
        if np.any(gains[:2]<-1e-11) or np.any(gains[:2]+1e-11<np.maximum(gains[2:4],gains[4:])):
            raise ValueError('inconsistent best response')
        for i in range(len(k)-1,-1,-1):
            if k[:i] in books:
                path=k[:i+1]
                if path in children:
                    children[path]+=gains
                else:
                    children[path]=gains
                break
        else:
            first[k]=gains,best
    if children:
        raise ValueError('unmatched own-decision subtree')
    return first


def analyze(folder,reference):
    data=load(folder/'prices.json')
    ref=load(reference)
    seed=data['eval_seed']
    if (any(data[k]!=ref[k] for k in ('sha256','threads','eval_seed','eval_boards')) or
            data['profiles']!=ref['profiles'][:2] or len(data['scores'])!=4):
        raise ValueError('different six-player study')
    for x,y in zip(data['scores'],ref['scores'][:4],strict=True):
        for s in (x,y):
            s['eval'].pop('evaluation_seconds')
        if x!=y:
            raise ValueError('changed scores')
    books=[load_seat(folder,i,seed,2) for i in range(2)]
    if books[0].keys()!=books[1].keys():
        raise ValueError('different BB nodes')
    first=[trace(books[i],books[1-i]) for i in range(2)]
    checks=[]
    for i,entries in enumerate(first):
        totals=sum(x.sum(axis=1) for x,_ in entries.values())
        expected=np.array([r['eval']['seats'][2]['gain'] for r in data['scores'][i*2:i*2+2]])
        if abs(totals[:2]-expected).max()>1e-5:
            raise ValueError((totals,expected))
        checks.append(dict(expected=expected.tolist(),br=totals[:2].tolist(),cross=totals[2:4].tolist(),
                           switch=totals[4:].tolist()))
    cases=[]
    for draw in range(2):
        by_path=[]
        by_hand=[]
        for k in first[0]:
            a,b=[x[k][0] for x in first]
            movement=b[draw]-a[draw]
            own=-a[4+draw]
            cross=b[2+draw]-a[2+draw]
            by_path.append(dict(path=k,change=float(movement.sum()),own=float(own.sum()),cross=float(cross.sum())))
            for c in np.argsort(-abs(movement))[:5]:
                views=[]
                for i,book in enumerate(books):
                    actions,m,p,q=book[k]
                    best=first[i][k][1][:,c]
                    views.append(dict(choice=actions[best[draw]],other_choice=actions[best[1-draw]],
                                      ev=q[draw,c].tolist(),other_ev=q[1-draw,c].tolist(),p=p[c].tolist(),
                                      mass=m[c].tolist(),gain=float(first[i][k][0][draw,c])))
                by_hand.append(dict(path=k,actions=books[0][k][0],hand=CLASSES[c],change=float(movement[c]),
                                    own=float(own[c]),cross=float(cross[c]),views=views))
        by_path.sort(key=lambda x:-abs(x['change']))
        by_hand.sort(key=lambda x:-abs(x['change']))
        sums={key:sum(row[key] for row in by_path) for key in ('change','own','cross')}
        cases.append(dict(draw=seed+draw,totals=sums,paths=by_path,hands=by_hand[:10]))
        print(seed+draw,sums,by_path[:3],by_hand[0])
    return dict(source=checksum(reference),binary=data['binary'],nodes=len(books[0]),first=len(first[0]),checks=checks,cases=cases)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('folder','reference','output'):
        p.add_argument(key,type=Path)
    a=p.parse_args()
    write(a.output,analyze(a.folder,a.reference))
