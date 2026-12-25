"""Blind responses to the actual 3-open, fixing hero cards and otherwise uniform blind hands."""
from argparse import ArgumentParser
from math import comb
from pathlib import Path
import numpy as np

from checked_blinds import CLASS,Document,check_oracle,joint,prepare
from id_persistence import CLASSES,block,load,write,checksum,stats


SEATS=('UTG','UTG1','LJ','HJ','CO','BTN')


def read(path):
    wanted={tuple(['fold']*i+['raise-to:3']+['fold']*(j-i-1)):(i,j-6) for i in range(6) for j in (6,7)}
    tables=np.empty((6,2,3,169))
    with path.open(encoding='utf8') as f:
        for row in Document(f).nodes():
            slot=wanted.pop(tuple(row['path']),None)
            if slot is None:
                continue
            i,b=slot
            a=row['actions']
            if (row['actor']!=b+1 or a[0]!='fold' or not a[1].startswith('call:') or len(a)<3 or
                    any(not x.startswith('raise-to:') and not x.startswith('all-in') for x in a[2:])):
                raise ValueError(('unexpected defense menu',a))
            probs=np.array(row['probabilities']).T
            if probs.shape!=(len(a),169) or probs.min()<0 or abs(probs.sum(axis=0)-1).max()>1e-10:
                raise ValueError('not a normalized full range')
            tables[i,b]=[probs[0],probs[1],probs[2:].sum(axis=0)]
            if not wanted:
                return tables
    raise ValueError('missing response')


def price(tables,seat,hs):
    hero=[]
    for h in hs:
        a,b=np.nonzero(np.triu(CLASS==CLASSES.index(h['hand']),k=1))
        hero.append([a[0],b[0]])
    cards=np.array(hero)
    live=np.ones((len(hs),52));live[np.arange(len(hs))[:,None],cards]=0
    def prob(s,b):
        policy=np.array([np.ones(169),s,b])
        _,left,right=prepare(policy,cards,live)
        return joint(live,left,right)/(comb(50,2)*comb(48,2))
    def scores(x):
        s,b=x
        f,call,raise_=s
        fields=dict(fold=prob(f,b[0]),bbcall=prob(f,b[1]),bbraise=prob(f,b[2]),
                    sbcall=prob(call,np.ones(169)),sbraise=prob(raise_,np.ones(169)))
        if max(abs(sum(fields.values())-1))>1e-10:
            raise ValueError('missing mass')
        return fields
    all_,early,late=[x[seat] for x in tables]
    p,q,r=map(scores,(all_,early,late))
    sb=(prob(late[0,0],all_[1,0])-p['fold']+r['fold']-prob(all_[0,0],late[1,0]))/2
    for i,h in enumerate(hs):
        for k,x in [('full',p),('early',q),('late',r)]:
            h[k+'Defense']={name:float(v[i]) for name,v in x.items()}
        h['sbDelta']=float(sb[i]);h['bbDelta']=float(r['fold'][i]-p['fold'][i]-sb[i])


def run(a):
    check_oracle()
    src=a.records/'id-persistence.json'
    past=load(src)
    files=[a.study/'shelter'/f'2-{t}.json' for t in (800,900,1000)]
    if [checksum(x) for x in files]!=past['profiles']:
        raise ValueError('different saved policies')
    x,y,z=map(read,files)
    tables=(z,block(x,y,800,900),block(y,z,900,1000))
    fixed=[h for h in past['hands'] if .1<=h['early']<=.9 and .1<=h['late']<=.9]
    groups={s:[h for h in fixed if h['seat']==s] for s in SEATS}
    for i,h in enumerate(groups.values()):
        price(tables,i,h)
    groups['total']=fixed
    summary={}
    for name,hs in groups.items():
        avg=lambda f:stats(hs,f)['signed']
        row={k:{act:avg(lambda h:h[k+'Defense'][act]) for act in hs[0]['fullDefense']} for k in ('full','early','late')}
        row.update(n=len(hs),less=sum(h['lateDefense']['fold']<h['fullDefense']['fold'] for h in hs),
                   sb=avg(lambda h:h['sbDelta']),bb=avg(lambda h:h['bbDelta']))
        summary[name]=row
        print(name,len(hs),row['less'],[round(100*row[k]['fold'],3) for k in ('full','early','late')],
              [round(100*row[k],3) for k in ('sb','bb')],flush=True)
    dest=a.records/'id-large-defense.json'
    result=dict(source=checksum(src),groups=summary,hands=fixed)
    if a.stage=='check':
        if load(dest)!=result:
            raise ValueError('response changed')
    else:
        write(dest,result)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('collect','check'))
    run(p.parse_args())
