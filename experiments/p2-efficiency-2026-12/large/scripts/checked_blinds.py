"""Probability of folds to SB, SB checks, BB checks (full-range cash).

Integrate both blinds jointly given the previous hands. Integrate the button
as well for three seats; otherwise use paired, disjoint draws for the earlier
seats. No postflop assumptions enter this calculation. Requires NumPy.
"""
from argparse import ArgumentParser
from itertools import combinations
import json
from math import comb
from pathlib import Path

import numpy as np

from compare import CLASSES, COMBOS, Document, RANKS, seat_names
from screen import checksum


def hand(a, b):
    high, low = sorted((a//4, b//4))
    suffix = '' if high == low else 's' if a%4 == b%4 else 'o'
    return CLASSES.index(RANKS[high]+RANKS[low]+suffix)


CLASS = np.zeros((52, 52), dtype=np.int16)
for a, b in combinations(range(52), 2):
    CLASS[a,b] = CLASS[b,a] = hand(a,b)
assert np.array_equal(np.bincount(CLASS[np.triu_indices(52,1)]), COMBOS)


def extract(profile, n):
    actors = [*range(3,n),0,1,2]
    actions = ['fold']*(n-2)+['check','check']
    paths = {tuple(actions[:i]):i for i in range(n)}
    out = np.empty((n,169))
    labels = [None]*n
    # The rest of each trusted policy is not needed for this one line.
    with profile.open(encoding='utf8') as f:
        for node in Document(f).nodes():
            key = tuple(node['path'])
            if key not in paths:
                continue
            i = paths.pop(key)
            x = np.asarray(node['probabilities'],dtype=float)
            if (node['actor'] != actors[i] or x.shape != (169,len(node['actions'])) or
                    not np.all(x>=0) or not np.allclose(x.sum(1),1.,atol=1e-6,rtol=0)):
                raise ValueError('not a full-range cash profile in the expected seat order')
            labels[i] = node['actions']
            out[i] = x[:,labels[i].index(actions[i])]/x.sum(1)
            if not paths:
                break
    if paths:
        raise ValueError('missing blind checks')
    return out, labels


def draws(n, seed, count):
    if n==3:
        return np.array(list(combinations(range(52),2)),dtype=np.int16)
    rng = np.random.default_rng(seed)
    deck = np.tile(np.arange(52,dtype=np.int16),(count,1))
    r = np.arange(count)
    for i in range(2*n-4):
        j = rng.integers(i,52,size=count)
        deck[:,i],deck[r,j] = deck[r,j],deck[:,i].copy()
    return deck[:,:2*n-4]


def prepare(policy, cards, live):
    prior = policy[:-2][np.arange(len(policy)-2),CLASS[cards[:,::2],cards[:,1::2]]]
    blinds = []
    for row in policy[-2:]:
        matrix = row[CLASS]
        np.fill_diagonal(matrix,0.)
        per_card = (live@matrix)*live
        blinds.append((matrix, per_card, per_card.sum(1)*0.5))
    return prior, *blinds


def joint(live, s, b):
    # Count pairs sharing a card, then put back the identical pair that
    # was subtracted twice. Hands are unordered; the seats are ordered.
    same = (live@(s[0]*b[0])*live).sum(1)*0.5
    values = s[2]*b[2] - (s[1]*b[1]).sum(1) + same
    if values.min() < -1e-8:
        raise ValueError('negative mass')
    return values.clip(min=0.)


def check_oracle():
    # Explicit enumeration on a small remaining deck with ties, zero rows,
    # shared cards and pairs that can never both be live.
    rng = np.random.default_rng(82)
    live = np.zeros((1,52));live[0,:9]=1
    pairs = list(combinations(range(9),2))
    for rows in (np.ones((3,169)),np.zeros((3,169)),rng.random((3,169)),np.eye(169)[[0,0,0]]):
        _,s,b = prepare(rows,np.array([[15,18]]),live)
        expected = sum(rows[1,CLASS[a,c]]*rows[2,CLASS[d,e]] for a,c in pairs for d,e in pairs
                       if a not in (d,e) and c not in (d,e))
        np.testing.assert_allclose(joint(live,s,b),[expected],rtol=1e-12,atol=1e-12)


def early_shares(first, second, blind):
    # Average fold-order effects inside the early-seat group. For actor i,
    # integrate the product of others' linear interpolations over [0,1].
    # The product has degree at most 6 (nine seats); four quadrature
    # points integrate it exactly, including when some reaches are zero.
    n = first.shape[1]
    result = np.zeros(n)
    nodes, weights = np.polynomial.legendre.leggauss(4)
    delta = second-first
    for x,w in zip(nodes,weights,strict=True):
        v = first+(0.5*x+0.5)*delta
        prefix = np.cumprod(v,axis=1)
        suffix = np.ones(len(v))
        for i in reversed(range(n)):
            factor = suffix if i==0 else suffix*prefix[:,i-1]
            result[i] += (0.5*w)*(blind*delta[:,i]*factor).mean()
            suffix *= v[:,i]
    return result


def measure(policies, cards):
    remaining = 52-cards.shape[1]
    live = np.ones((len(cards),52))
    live[np.arange(len(cards))[:,None],cards] = 0
    pre = [prepare(p,cards,live) for p in policies]
    # Replace, independently, all preceding folds, the SB and the BB.
    denominator = comb(remaining,2)*comb(remaining-2,2)
    amounts = [joint(live,pre[i&1][1],pre[i>>1][2])/denominator for i in range(4)]
    folds = [v[0].prod(1) for v in pre]
    rates = [folds[mask&1]*amounts[mask>>1] for mask in range(8)]
    values = [rates[0],rates[7],rates[7]-rates[0]]
    for bit in (1,2,4):
        values.append(sum((rates[i|bit]-rates[i])/(3*comb(2,i.bit_count())) for i in range(8) if not i&bit))
    for p,(_,s,_) in zip(folds,pre,strict=True):
        values.extend((p,p*s[2]/comb(remaining,2)))
    blind = (amounts[0]+amounts[3])/3+(amounts[1]+amounts[2])/6
    parts = early_shares(pre[0][0],pre[1][0],blind)
    if abs(parts.sum()-values[3].mean())>1e-12:
        raise ValueError('early attribution mismatch')
    return np.concatenate((np.array(values).mean(1),parts))


def analyze(left, right, n, seed=61931, count=65536):
    if not 3<=n<=9 or count<32 or count%32:
        raise ValueError('3-9 seats, positive sample multiple of 32 required')
    p, labels = extract(left,n)
    q, other = extract(right,n)
    if labels != other:
        raise ValueError('different blind line')
    cards = draws(n,seed,count)
    chunks = np.split(cards,1 if n==3 else 32)
    samples = np.array([measure([p,q],block) for block in chunks])
    mean = samples.mean(0)
    se = np.zeros_like(mean) if n==3 else samples.std(0,ddof=1)/len(samples)**.5
    if not np.isclose(mean[2],mean[3:6].sum(),atol=1e-12,rtol=0):
        raise ValueError('attribution mismatch')
    names = ['from','to','gap','early','sb','bb','reach_from','sb_check_from','reach_to','sb_check_to']
    names.extend('fold_'+seat_names(n)[s] for s in [*range(3,n),0])
    return dict(left=checksum(left),right=checksum(right),seats=n,exact=n==3,count=len(cards),
                seed=None if n==3 else seed,results={k:dict(value=v,se=e) for k,v,e in zip(names,mean,se,strict=True)})


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('seats',type=int)
    p.add_argument('left',type=Path);p.add_argument('right',type=Path)
    p.add_argument('--count',type=int,default=65536);p.add_argument('--seed',type=int,default=61931)
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();check_oracle();r=analyze(a.left,a.right,a.seats,a.seed,a.count)
    with a.out.open('x',encoding='utf8') as f:
        json.dump(r,f,indent=2,allow_nan=False);f.write('\n')
    print('CHECKED_BLINDS',a.out.name,r['seats'],r['exact'],[(k,round(float(x['value'])*100,5),round(float(x['se'])*100,5)) for k,x in r['results'].items()])
