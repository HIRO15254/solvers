"""Price a switch at only SB after folds, or only BB after SB checks.

Hold every other action fixed to the source solution, including the other
blind's. Bucket the mass moving into check by whether it paid at that earlier
point, not by whether it agrees with a desired answer. Full-range cash only.
"""
from argparse import ArgumentParser
import json
from math import comb
from pathlib import Path
import subprocess

import numpy as np

from checked_blinds import CLASS, COMBOS, check_oracle, draws, extract, joint, prepare
from compare import Document
from screen import checksum


def weights(policy, cards):
    # Use one representative per class, summed over every legal hand for the
    # other blind. Suit symmetry makes this exact over a complete button deck.
    # With sampled earlier hands the representative is an unbiased estimator.
    live = np.ones((len(cards),52))
    live[np.arange(len(cards))[:,None],cards] = 0
    prior, sb, bb = prepare(policy,cards,live)
    remain = 52-cards.shape[1]
    blind_hands = comb(remain,2)
    after_sb = comb(remain-2,2)
    prob = prior.prod(1)/blind_hands
    a,b = np.triu_indices(52,1)
    classes,ix = np.unique(CLASS[a,b],return_index=True)
    if not np.array_equal(classes,np.arange(169)):
        raise ValueError('missing class')
    a,b = a[ix],b[ix]
    sb_at = live[:,a]*live[:,b]
    bb_at = sb_at * (sb[2][:,None]-sb[1][:,a]-sb[1][:,b]+sb[0][a,b])/after_sb
    if bb_at.min() < -1e-12:
        raise ValueError('negative conditional mass')
    values = np.stack([prob@sb_at,prob@bb_at.clip(min=0.)])*COMBOS/len(cards)
    exact = np.array([prior.prod(1).mean(),prob@sb[2]/len(cards),
                      prob@joint(live,sb,bb)/after_sb/len(cards)])
    return values,exact


def reach(policy,seed,count):
    n = len(policy)
    if n!=3 and (count<32 or count%32):
        raise ValueError('use a multiple of 32 earlier-seat deals')
    cards = draws(n,seed,count)
    blocks = np.split(cards,1 if n==3 else 32)
    per = []
    for block in blocks:
        # Bound temporary matrices independent of the deal count.
        chunks = np.array_split(block, (len(block)+2047)//2048)
        masses, totals = zip(*(weights(policy,c) for c in chunks),strict=True)
        sizes = [len(c) for c in chunks]
        mass = np.average(masses,axis=0,weights=sizes)
        total = np.average(totals,axis=0,weights=sizes)
        if n==3:
            np.testing.assert_allclose([mass[0].sum(),mass[0]@policy[-2],mass[1].sum(),mass[1]@policy[-1]],
                                       total[[0,1,1,2]],atol=2e-12,rtol=0)
        per.append(mass)
    return np.stack(per)


def line(n):
    sb = ('fold',)*(n-2)
    return [sb,sb+('check',)]


def rows(path,n):
    paths = line(n); result = {}
    with path.open(encoding='utf8') as f:
        for node in Document(f).nodes():
            key = tuple(node['path'])
            if key not in paths:
                continue
            if node['actor']!=1+paths.index(key):
                raise ValueError('wrong actor')
            x = np.asarray(node['probabilities'])
            if x.shape!=(169,len(node['actions'])) or np.any(x<0) or not np.allclose(x.sum(1),1,atol=1e-6,rtol=0):
                raise ValueError('not a full-range policy')
            result[key]=(node['actions'],x/x.sum(1,keepdims=True))
            if len(result)==2:
                break
    return [result[key] for key in paths]


def read_solution(reader,run,profile,n):
    meta = json.loads((run/'run.json').read_bytes())
    if meta['utilityUnit']!='BB' or len(meta['evaluation']['seats'])!=n:
        raise ValueError('wrong game')
    source = rows(profile,n); paths = line(n)
    match = {}
    with subprocess.Popen([reader,run/'solution.mwsol'],stdout=subprocess.PIPE) as child:
        header = json.loads(next(child.stdout))
        if (header['hash'],header['iterations'],header['first'])!=(meta['configHash'],meta['iterations'],meta['pass1Iterations']):
            raise ValueError('solution and run differ')
        count=0
        for data in child.stdout:
            count+=1
            path,actor,actions,_,p,ev=json.loads(data)
            key=tuple(path)
            if key not in paths:
                continue
            i=paths.index(key);labels,x=source[i]
            if key in match or actor!=1+i or actions!=labels:
                raise ValueError('different blind decision')
            np.testing.assert_allclose(x,p,rtol=0,atol=1e-4)
            if len(ev)!=169:
                raise ValueError('missing EV rows')
            match[key]=ev
        if child.wait() or count!=header['count'] or len(match)!=2:
            raise ValueError('incomplete action values')
    return source,[match[k] for k in paths],header


def stats(per):
    return dict(value=float(per.mean()),se=0. if len(per)==1 else float(per.std(ddof=1)/len(per)**.5))


def price(w,source,other,values):
    labels,p=source
    if labels!=other[0]:
        raise ValueError('different action menu')
    q=other[1]; check=labels.index('check')
    known=np.array([bool(v) for v in values])
    ev=np.array([v or [0.]*len(labels) for v in values])
    if ev.shape!=p.shape or not np.isfinite(ev).all():
        raise ValueError('invalid EV')
    gain=((q-p)*ev).sum(1)
    into=(q[:,check]-p[:,check]).clip(min=0.)
    away=(p[:,check]-q[:,check]).clip(min=0.)
    diff=ev[:,check]-np.delete(ev,check,axis=1).max(1)
    parts=dict(at=w.sum(1),missing=w@(~known).astype(float),before=w@p[:,check],after=w@q[:,check],
               into=w@into,away=w@away,into_best=w@(into*known*(diff>=0)),
               into_advantage=w@(into*diff),gain=w@gain,opportunity=w@(ev.max(1)-(ev*p).sum(1)))
    np.testing.assert_allclose(parts['into']-parts['away'],parts['after']-parts['before'],rtol=0,atol=1e-12)
    if np.any(parts['gain']>parts['opportunity']+1e-12):
        raise ValueError('one-move ceiling exceeded')
    return {k:stats(v) for k,v in parts.items()}


def main(a):
    check_oracle()
    source,values,header=read_solution(a.reader,a.run,a.source,a.n)
    policy,_=extract(a.source,a.n)
    samples=reach(policy,a.seed,a.count)
    out=dict(seats=a.n,exact=a.n==3,seed=None if a.n==3 else a.seed,count=1326 if a.n==3 else a.count,
             header=header,reader=checksum(a.reader),solution=checksum(a.run/'solution.mwsol'),source=checksum(a.source),rows=[])
    for path in [a.source,*a.targets]:
        row=dict(profile=checksum(path))
        for i,other in enumerate(rows(path,a.n)):
            k=['SB','BB'][i]; v=price(samples[:,i],source[i],other,values[i]);row[k]=v
            if path==a.source and any(v[key]['value'] for key in ['gain','into','away']):
                raise ValueError('nonzero self switch')
            print('BLIND_PRICE',path.parent.name,path.name,k,*(round(v[x]['value'],8) for x in
                  ['at','missing','before','after','into','into_best','gain','opportunity']),flush=True)
        out['rows'].append(row)
    with a.out.open('x',encoding='utf8') as f:
        json.dump(out,f,indent=2,allow_nan=False);f.write('\n')


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('reader',type=Path);p.add_argument('run',type=Path)
    p.add_argument('n',type=int,choices=range(3,10));p.add_argument('source',type=Path)
    p.add_argument('targets',nargs='+',type=Path);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--seed',type=int,default=62003);p.add_argument('--count',type=int,default=65536)
    main(p.parse_args())
