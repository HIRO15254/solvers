"""Decompose cross-chosen local RFI gains, preserving each original hand weight."""
from argparse import ArgumentParser
from math import fsum,isclose
from pathlib import Path
from statistics import mean

from compare import CLASSES
from joint_export import SEEDS,PATHS,setup
from ordered_train import load,write
from screen import checksum
from transfer_loss import price_rows
from transfer_scores import cohort,measure


def read_prices(folder,src,ref,c):
    seed=SEEDS[c][1]
    game=setup(src,c)[0]
    profiles=[]
    fixed=[]
    for g,t in zip('ab',ref['training'],strict=True):
        paths=[folder/g/f for f in PATHS.values()]
        hashes=list(map(checksum,paths))
        if hashes!=[t['profiles'][k] for k in PATHS]:
            raise ValueError('different PF profile')
        profiles.extend(hashes)
        fixed.append(cohort(paths[0],f'raise-to:{game.opening}'))
    if profiles!=ref['bank']['profiles'] or ref['bank']['eval_seed']!=seed:
        raise ValueError('unmatched prices')
    prices=[]
    for i in range(2):
        block={}
        for j,k in enumerate(PATHS):
            block[k]=[]
            for d in (seed,seed+1):
                p=price_rows(folder/'prices'/f'control{i*len(PATHS)+j}-all-{d}.jsonl.zst')
                row,=[x for x in ref['paired'][k] if x['learner']==i and x['draw']==d]
                for f,target in ((fixed[i],row),(fixed[1-i],row['other'])):
                    scores=measure(p,f)
                    if any(scores[key]!=target[key] for key in ('absolute','signed','bias')):
                        raise ValueError('different hand or price')
                block[k].append(p)
        prices.append(block)
    return fixed,prices


def one(block,seat,path,h):
    choices={}
    for k,draws in block.items():
        a,b=[d[seat] for d in draws]
        if (a['probabilities'][h]!=b['probabilities'][h] or a['actions']!=b['actions'] or a['actions'][0]!='fold' or
                len(a['actions'])!=2 or path!=a['path'] or path!=b['path']):
            raise ValueError('different RFI decision')
        p=a['probabilities'][h][1]
        x,y=(r['ev'][h][1]-r['ev'][h][0] for r in (a,b))
        choices[k]=(p,x,y)
    p,x,y=choices['all']
    # The alternative action is chosen on the OTHER draw, never on its own realized payoff.
    def gain(p,x,y):
        return ((int(y>0)-p)*x+(int(x>0)-p)*y)*0.5
    old=gain(p,x,y)
    result={}
    for k,(q,u,v) in choices.items():
        new=gain(q,u,v)
        direct=(p-q)*(x+y)*0.5
        price=((int(y>0)-q)*(u-x)+(int(x>0)-q)*(v-y))*0.5
        switch=((int(v>0)-int(y>0))*u+(int(u>0)-int(x>0))*v)*0.5
        if not isclose(fsum([old,direct,price,switch]),new,abs_tol=1e-12):
            raise ValueError('gain does not telescope')
        result[k]=dict(open=q,first=u,second=v,loss=new,probability=direct,price=price,switch=switch,
                       negative=int(max(u,v)<0),positive=int(min(u,v)>0),absolute=(abs(u)+abs(v))*0.5,
                       signed=(u+v)*0.5,negative_loss=-q*(u+v)*0.5 if max(u,v)<0 else 0.,
                       positive_loss=(1-q)*(u+v)*0.5 if min(u,v)>0 else 0.)
    return result


def summarize(rows):
    total=fsum(t['weight'] for t in rows)
    return {k:{f:fsum(t['weight']*t[k][f] for t in rows)/total for f in rows[0][k]} for k in PATHS}


def run(study,folder,records,c):
    ref=records/f'joint-export-{c}.json'
    record=load(ref)
    fixed,prices=read_prices(folder/c,study,record,c)
    learners=[]
    for i,block in enumerate(prices):
        report={}
        for name,j in (('same',i),('other',1-i)):
            rows=[dict(hand=CLASSES[h],seat=seat,weight=w,**one(block,seat,path,h))
                  for seat,(path,weights) in fixed[j].items() for h,w in weights.items()]
            seats={seat:summarize([r for r in rows if r['seat']==seat]) for seat in fixed[j]}
            report[name]=dict(hands=rows,summary=summarize(rows),seats=seats)
        learners.append(report)
    combined={}
    for group in ('same','other'):
        result={}
        for k in PATHS:
            a,b=[t[group]['summary'][k] for t in learners]
            result[k]={f:mean((a[f],b[f])) for f in a}
            ref_key='absolute' if group=='same' else 'other_abs'
            if not isclose(result[k]['absolute'],record['summary'][k][ref_key],abs_tol=1e-12):
                raise ValueError('source average not recovered')
        combined[group]=result
        for k,t in result.items():
            print(c,group,k,*[round(t[f],7) for f in ('loss','probability','price','switch','positive','negative','positive_loss','negative_loss')])
    return dict(source=checksum(ref),learners=learners,summary=combined)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for arg in ('study','folder','records','out'):
        p.add_argument(arg,type=Path)
    a=p.parse_args()
    write(a.out,{c:run(a.study,a.folder,a.records,c) for c in 'BIA'})
