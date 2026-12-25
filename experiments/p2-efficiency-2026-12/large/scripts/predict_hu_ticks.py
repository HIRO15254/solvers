"""Score cheap HU premiums against unseen paid turns on an unchanged PF trajectory."""
from argparse import ArgumentParser
import json
from pathlib import Path
import struct

import numpy as np
from screen import checksum


ROW = np.dtype([('index','<u8',(4,)),('fields','<f8',(169,4)),('premium','<f8',(169,))])


def samples(path):
    with path.open('rb') as f:
        tag, seats, count = struct.unpack('<8sQQ',f.read(24))
        if tag != b'HU_PRICE' or seats not in (3,4) or not count:
            raise ValueError('unexpected log header')
        matrix = np.frombuffer(f.read(169*170),dtype='u1').reshape(169,170).astype(float)
        expected = 85*2*count*ROW.itemsize
        if path.stat().st_size != expected + f.tell():
            raise ValueError('wrong number of items')
        table = np.fromfile(f,dtype=ROW).reshape(85,2*count)
    index = table['index']
    if (not np.all(index[:,:,0] == np.arange(12,97)[:,None]) or not np.all(index[:,:,1:] == index[0,:,1:])
            or not np.all(index[:,:,2:] < seats)):
        raise ValueError('unaligned trajectory')
    sides = {tuple(x) for x in index[0,:,1:]}
    if len(sides) != 2*count or not all((z,q,p) in sides and p != q for z,p,q in sides):
        raise ValueError('missing or duplicate side')
    n,k = matrix[:,0],matrix[:,1:]
    if n.sum() != 1326 or not np.all(k.sum(axis=1)==1225) or not np.array_equal(n[:,None]*k,k.T*n):
        raise ValueError('invalid disjoint counts')
    if not np.isfinite(table['fields']).all() or not np.isfinite(table['premium']).all() or (table['fields'][...,:3]<0).any():
        raise ValueError('invalid teacher values')
    return n,k,index[0,:,2],table


def divide(a,b):
    return np.divide(a,b,out=np.zeros_like(a),where=b>0)


def predict(n,k,table):
    # t = 17,19,...,95. No odd teacher update is eligible as a price source.
    # This is one-step prediction, not a replay of diverging PF/board histories.
    current = table[5::2]
    rho,fold,own,_ = current['fields'].transpose(3,0,1,2)
    mass = (rho @ k.T)*fold
    total = (rho @ n)[...,None]
    blended = np.zeros_like(rho)
    weights = np.zeros_like(rho)
    forecasts = {'check':np.zeros_like(rho)}
    for j in range(3):
        past = table[4-2*j::2][:len(current)]
        old,old_fold = past['fields'][...,0],past['fields'][...,1]
        price = divide(past['premium'],(old @ k.T)*old_fold)
        # Reprice the overlapping part of the opponent's distribution. A
        # proportional increase in arrival frequency need not dilute the price.
        scaled = old*divide(total,(old @ n)[...,None])
        cover = (np.minimum(scaled,rho) @ k.T)*fold
        if j == 0:
            forecasts.update(raw=past['premium'], overlap=price*((np.minimum(old,rho) @ k.T)*fold),
                             adjusted=price*cover, unit=price*mass)
        w = cover * (0.5**j)
        w[old_fold==0]=0
        blended += price*w
        weights += w
    forecasts['pooled'] = divide(blended,weights)*mass
    # Constant space per hand, decaying only on paid even ticks. The
    # four-player run selects the multiplier before testing on three players.
    for decay in (0.25,0.5,0.625,0.75,0.875,0.9375,1.):
        numerator = np.zeros_like(mass[0])
        denominator = np.zeros_like(mass[0])
        forecast = np.empty_like(mass)
        for i, paid in enumerate(table[0:-1:2]):
            count = (paid['fields'][:,:,0] @ k.T) * paid['fields'][:,:,1]
            numerator *= decay
            denominator *= decay
            numerator += divide(paid['premium'],count)
            denominator += count>0
            if i >= 2:
                forecast[i-2] = divide(numerator,denominator)*mass[i-2]
        forecasts[f'ema{decay}'] = forecast
    if any(not np.isfinite(v).all() for v in forecasts.values()):
        raise ValueError('invalid predicted premium')
    return current['premium'],own,forecasts


def accumulated(error, exponent):
    """Hold the sign of a hypothetical regret fixed; paid steps add no error."""
    state = np.zeros_like(error[0])
    path = np.empty_like(error)
    for i,delta in enumerate(error):
        t = 17+2*i
        for q in (t-1,t):
            x = q**exponent
            state *= x/(1+x)
        state += delta
        path[i] = state
    return path


def memory_errors(actual, forecasts, n):
    # These are terminal-value errors. Subsequent strategy changes and
    # changes of regret sign are deliberately not modeled here.
    result = []
    for exponent in (0.,1.5):
        def measure(series):
            absolute = np.abs(accumulated(series, exponent))*n
            return np.array([absolute.sum(),absolute[-1].sum()])
        base = measure(actual)
        if not np.all(base>0):
            raise ValueError('zero cumulative reference error')
        result.append(dict(exponent=exponent, denominator=base.tolist(),
                           ratios={name:(measure(v-actual)/base).tolist()
                                   for name,v in forecasts.items()}))
    return result


def score(path):
    n,k,player,table = samples(path)
    actual,own,forecasts = predict(n,k,table)
    segments = []
    for start,end in [(17,95),(17,47),(49,95)]:
        section = slice((start-17)//2,(end-17)//2+1)
        for seat in [None,*sorted(map(int,set(player)))]:
            columns = slice(None) if seat is None else player==seat
            target = actual[section,columns]
            for visited in [False,True]:
                weight = n*own[section,columns] if visited else n
                base = float((np.abs(target)*weight).sum())
                if not base:
                    raise ValueError('zero reference error')
                ratios={name:float((np.abs(pred[section,columns]-target)*weight).sum()/base)
                        for name,pred in forecasts.items()}
                segments.append(dict(first=start,last=end,seat=seat,visited=visited,denominator=base,ratios=ratios))
    return dict(log=checksum(path), windows=len(actual), leaves=len(player)//2,
                results=segments, accumulated=memory_errors(actual, forecasts, n))


def verified(study, folder, seed):
    proof=json.loads(study.read_bytes())
    ctrl,=[e for e in proof['controls'] if e['seed']==seed] if 'controls' in proof else [
        e for run in proof['runs'] for e in run['cases'] if e['seed']==seed and e['arm'].endswith('+reuse=0')]
    source=json.loads((folder/f"added-{ctrl['arm']}.json").read_bytes())['cases'][1]
    if any(source[k]!=ctrl[k] for k in ('seed','arm','config','prefix','eval_seed')):
        raise ValueError('teacher setup differs')
    root=folder/f"{seed}-{ctrl['arm']}"
    def without_clock(point):
        return {k:v for k,v in point.items() if k!='seconds'}
    for x,y in zip(ctrl['points'],source['points'],strict=True):
        if (without_clock(x)!=without_clock(y) or
                checksum(root/f"{y['t']}.json")!=x['profile']):
            raise ValueError('changed training result')
    return dict(seed=seed,study=checksum(study),**score(root/'teacher.bin'))


if __name__ == '__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('study',type=Path)
    p.add_argument('folder',type=Path)
    p.add_argument('seed',type=int)
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    result=verified(a.study,a.folder,a.seed)
    with a.out.open('x',encoding='utf8') as f:
        json.dump(result,f,indent=2,allow_nan=False)
        f.write('\n')
    print('FORECAST',a.seed,result['results'][:2])
