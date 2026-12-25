"""One-decision accounting by prior support. Does not claim reach-weighted seat attribution."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from compare import CLASSES,COMBOS
from confirmed_rfi import DRAWS
from ordered_train import load,write
from screen import checksum
from transfer_loss import price_rows


CATEGORIES=('single','revisited','rest')
METRICS=('original','direct','price','switch','after','at_new','volume')


def paths(dense,turn,c,i):
    if c=='G':
        if i==0:
            return [(dense/'both/prices',0),(turn/'G/a/prices',0)]
        return [(turn/'G/b/prices',j) for j in (0,1)]
    return [(turn/c/'prices',2*i+j) for j in (0,1)]


def split(a,b,h):
    p=a[0]['probabilities'][h][1]
    q=b[0]['probabilities'][h][1]
    if a[1]['probabilities'][h][1]!=p or b[1]['probabilities'][h][1]!=q:
        raise ValueError('inconsistent PF')
    x,y,u,v=[r['ev'][h][1]-r['ev'][h][0] for r in (*a,*b)]
    old=((int(y>0)-p)*x+(int(x>0)-p)*y)/2
    direct=(p-q)*(x+y)/2
    price=((int(y>0)-q)*(u-x)+(int(x>0)-q)*(v-y))/2
    switch=((int(v>0)-int(y>0))*u+(int(u>0)-int(x>0))*v)/2
    after=((int(v>0)-q)*u+(int(u>0)-q)*v)/2
    if abs(old+direct+price+switch-after)>1e-12:
        raise ValueError('unclosed RFI decomposition')
    return p,q,[old,direct,price,switch,after,(p-q)*(u+v)/2,abs(p-q)]


def run(dense,turn,records):
    out={}
    for c in DRAWS:
        ref=records/f'confirmed-rfi-{c}.json'
        code=load(ref)
        grades=code['methods']['lab'] if c=='G' else code
        learners=[]
        for i,t in enumerate(code['training']):
            first={'G':4,'A':6}.get(c,8)
            floor=3/(first*(first+1)*(2*first+1))
            seed=71510 if c=='G' and i else DRAWS[c]
            ab=[[price_rows(root/f'control{j}-all-{d}.jsonl.zst') for d in (seed,seed+1)] for root,j in paths(dense,turn,c,i)]
            seats={}
            for s,v in t['seats'].items():
                a,b=[[row[int(s)] for row in campaign] for campaign in ab]
                if any(r['actions']!=a[0]['actions'] or r['path']!=a[0]['path'] for r in [*a,*b]):
                    raise ValueError('different paths')
                changes={r['hand']:r for r in v['changes']}
                groups={name:dict(count=0,**dict.fromkeys(METRICS,0.)) for name in CATEGORIES}
                for h,(name,w) in enumerate(zip(CLASSES,COMBOS,strict=True)):
                    p,q,parts=split(a,b,h)
                    record=changes.pop(name,None)
                    category='rest'
                    if record is not None:
                        if abs(record['old']-p)>1e-12 or abs(record['new']-q)>1e-12:
                            raise ValueError('unmatched change')
                        init=record['initial'] if q>p else 1-record['initial']
                        category='single' if abs(init-floor)<1e-12 else 'revisited'
                    elif abs(p-q)>1e-12:
                        raise ValueError('unexpected change')
                    target=groups[category]
                    target['count']+=1
                    for key,value in zip(METRICS,parts,strict=True):
                        target[key]+=w/1326*value
                if changes or sum(v['count'] for v in groups.values())!=169:
                    raise ValueError('missing class')
                if abs(sum(g['volume'] for g in groups.values())*1326-v['up']-v['down'])>1e-9:
                    raise ValueError('different moved mass')
                def actual(k):
                    draw=grades['paired'][k][2*i:2*i+2]
                    if [r['draw'] for r in draw]!=[seed,seed+1]:
                        raise ValueError('changed draw')
                    return mean(r['gains'][int(s) if c=='G' else s] for r in draw)
                seats[s]=dict(groups=groups,gain_change=actual('confirmed')-actual('both'))
            learners.append(dict(seed=t['seed'],seats=seats))
            print(c,t['seed'],[(s,*[z['groups'][g]['count'] for g in CATEGORIES[:2]],*[round(z['groups'][g]['direct'],6) for g in CATEGORIES[:2]],
                               round(sum(g['after']-g['original'] for g in z['groups'].values()),6),round(z['gain_change'],6)) for s,z in seats.items()])
        out[c]=dict(source=checksum(ref),learners=learners)
    write(records/'confirmed-local.json',out)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for f in ('dense','turn','records'):
        p.add_argument(f,type=Path)
    a=p.parse_args()
    run(a.dense,a.turn,a.records)
