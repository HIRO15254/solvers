"""BTN open outcomes with both blinds integrated exactly after earlier cards."""
from argparse import ArgumentParser
import json
from math import comb
from pathlib import Path
import numpy as np

from blind_focus import baseline, branch, match
from checked_blinds import CLASS, check_oracle, draws, extract, joint
from screen import checksum


CATEGORIES = ('uncontested', 'bb_only', 'sb_only', 'both_call', 'bb_reraise', 'sb_reraise')


def prob(row, action):
    a=np.asarray(row['probabilities'])
    mask=np.array([v.split(':')[0]==action for v in row['actions']])
    return a[:,mask].sum(axis=1)/a.sum(axis=1)


def parts(rows, opening):
    if not opening.startswith('raise-to:') or opening.endswith(':all-in'):
        raise ValueError('expected an ordinary BTN raise')
    root=rows[()]
    a=np.array(root['probabilities'])
    opening_mass=a[:,root['actions'].index(opening)]/a.sum(axis=1)
    sb=rows[(opening,)]
    if sb['actor']!=1:
        raise ValueError('unexpected SB')
    routes=[]
    for act in ('fold','call'):
        label,=[x for x in sb['actions'] if x.split(':')[0]==act]
        bb=rows[(opening,label)]
        if bb['actor']!=2:
            raise ValueError('unexpected BB')
        replies=[prob(bb,k) for k in ('fold','call','raise-to')]
        np.testing.assert_allclose(sum(replies),1.,rtol=0,atol=1e-10)
        routes.append((prob(sb,act),*replies[:2]))
    raise_sb=prob(sb,'raise-to')
    np.testing.assert_allclose(sum(r[0] for r in routes)+raise_sb,1.,rtol=0,atol=1e-10)
    return opening_mass,routes,raise_sb


def integrate(prefix, cards, plan):
    opening,routes,raise_sb=plan
    hands=CLASS[cards[:,::2],cards[:,1::2]]
    earlier=prefix[np.arange(len(prefix)),hands[:,:-1]].prod(axis=1)
    weight=earlier*opening[hands[:,-1]]
    remain=52-cards.shape[1]
    count=comb(remain,2)
    pair=count*comb(remain-2,2)
    live=np.ones((len(cards),52))
    live[np.arange(len(cards))[:,None],cards]=0.
    def sums(row):
        matrix=row[CLASS]
        np.fill_diagonal(matrix,0.)
        per_card=(live@matrix)*live
        return matrix,per_card,per_card.sum(axis=1)*0.5
    amounts=[]
    bb_raise=np.zeros(len(cards))
    for sb,fold,call in routes:
        s=sums(sb)
        go=[joint(live,s,sums(x))/pair for x in (fold,call)]
        amounts.extend(go)
        bb_raise+=s[2]/count-sum(go)
    amounts.extend([bb_raise,sums(raise_sb)[2]/count])
    if np.min(amounts)<-1e-10:
        raise ValueError('negative response mass')
    np.testing.assert_allclose(sum(amounts),1.,rtol=0,atol=1e-10)
    return np.array([earlier.sum(),weight.sum(),*(weight@v for v in amounts)])


def measure(prefix,cards,rows,opening):
    plan=parts(rows,opening)
    totals=sum(integrate(prefix,cards[i:i+1024],plan) for i in range(0,len(cards),1024))
    at,opened=totals[:2]
    if at<=0. or opened<=0.:
        raise ValueError('unreachable BTN open')
    shares=totals[2:].clip(min=0.)/opened
    np.testing.assert_allclose(shares.sum(),1.,rtol=0,atol=1e-10)
    return dict(btn=at/len(cards),opening=opened/at,shares=dict(zip(CATEGORIES,shares,strict=True)))


def run(a):
    check_oracle()
    prefix=extract(a.base,a.seats)[0][:-3]
    cards=draws(a.seats,a.seed,a.count)
    ref=baseline(a.base,a.seats,button=True)
    result=[]
    for src in [a.base,a.other,*a.snapshots]:
        rows=ref if src==a.base else baseline(src,a.seats,button=True) if src==a.other else branch(json.loads(src.read_bytes()),a.seats,button=True)
        match(ref,rows)
        result.append(dict(source=checksum(src),**measure(prefix,cards,rows,a.opening)))
    return dict(seats=a.seats,opening=a.opening,deals=len(cards),seed=None if a.seats==3 else a.seed,profiles=result)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('base',type=Path)
    p.add_argument('other',type=Path)
    p.add_argument('snapshots',type=Path,nargs='+')
    p.add_argument('--seats',type=int,choices=range(3,10),required=True)
    p.add_argument('--opening',required=True)
    p.add_argument('--seed',type=int,default=62003)
    p.add_argument('--count',type=int,default=32768)
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    result=run(a)
    with a.out.open('x',encoding='utf8') as f:
        json.dump(result,f,allow_nan=False,indent=2)
        f.write('\n')
    print('BUTTON_ROUTES',result['deals'],len(result['profiles']))
