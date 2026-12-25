"""One BB-only change of the saved mean. No scores, prices from other runs or fitted constants."""
from argparse import ArgumentParser
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from middle_call import WEIGHT,targets
from rfi_fit import NEW, PLANS, checksum, load, replay, write
from sync_report import rows


MODES = ('last','agree')
PARTS = ('volume','composition')


def change(p, dcfr, tail, mode):
    # Within Fold+Call, two independent selections disagree in either order.
    # One orientation moves probability toward the action preferred in training.
    f,c = p[:,0],p[:,1]
    up = dcfr[:,1]-dcfr[:,0]
    if tail is not None:
        up = np.where(np.sign(tail[:,1]-tail[:,0])==np.sign(up),up,0.)
    w = np.divide(f*c, f+c, out=np.zeros_like(f), where=(f+c)>0)
    d = w*np.sign(up)
    if mode in PARTS:
        total = WEIGHT@w
        if total:
            net = w*((WEIGHT@d)/total)
            d = net if mode=='volume' else (d-net)/2
    q = p.copy()
    q[:,0] -= d
    q[:,1] += d
    return q


def candidate(doc, data, ids, mode):
    changed = []
    elapsed = 0
    for i in ids:
        node = doc['nodes'][i]
        signal = data[tuple(node['path'])]
        if signal['actor']!=2 or signal['actions']!=node['actions']:
            raise ValueError('different training decision')
        p = np.array(node['probabilities'])
        dcfr = np.array(signal['dcfr'])
        tail = np.array(signal['recent_regret']) if mode=='agree' else None
        start = perf_counter()
        q = change(p,dcfr,tail,mode)
        elapsed += perf_counter()-start
        if (not np.isfinite(q).all() or q.min()<0 or not np.array_equal(p[:,2:],q[:,2:]) or
                max(abs(q.sum(axis=1)-1))>1e-12):
            raise ValueError('invalid reallocation')
        if mode in PARTS:
            f,c=p[:,:2].T
            expected=change(p,dcfr,None,'last')
            net=q if mode=='volume' else change(p,dcfr,None,'volume')
            mix=q if mode=='composition' else change(p,dcfr,None,'composition')
            anchor=int(np.argmax(f*c))
            scale=(net[anchor,1]-c[anchor])*(f[anchor]+c[anchor])
            cross=(net[:,1]-c)*(f+c)*f[anchor]*c[anchor]-f*c*scale
            if (max(abs(WEIGHT@(mix-p)))>1e-10 or max(abs(WEIGHT@(net-expected)))>1e-10 or
                    abs(expected-net-2*(mix-p)).max()>1e-12 or abs(cross).max()>1e-12):
                raise ValueError('not a matched volume/composition split')
        else:
            check_direction(p,q,dcfr,tail)
        node['probabilities'] = q.tolist()
        dc = q[:,1]-p[:,1]
        changed.append(dict(path=node['path'],call=float(WEIGHT@p[:,1]/1326),
                            add=float(WEIGHT@np.maximum(dc,0)/1326),remove=float(WEIGHT@np.maximum(-dc,0)/1326),
                            plus=int((dc>0).sum()),minus=int((dc<0).sum())))
    return changed,elapsed


def check_direction(p,q,dcfr,tail):
    # The losing probability after two draws is its conditional square.
    for h,(a,b) in enumerate(zip(p,q,strict=True)):
        sign = np.sign(dcfr[h,1]-dcfr[h,0])
        if tail is not None and sign!=np.sign(tail[h,1]-tail[h,0]):
            sign = 0
        if sign == 0 or not a[0]+a[1]:
            if not np.array_equal(a,b):
                raise ValueError('moved an unqualified hand')
        else:
            loser = int(sign<0)
            if abs(b[loser]-a[loser]**2/(a[0]+a[1]))>1e-12:
                raise ValueError('wrong direction or amount')


def build(a,c):
    src,bank,game,steps,_ = PLANS[c]
    root = a.study/'study203'/c
    modes = MODES
    if a.split:
        root = root/'parts'
        modes = PARTS
    learn = a.stage=='run'
    if learn:
        root.mkdir(parents=True)
    proof = load(a.records/f'balance-deep-{c}.json')
    files=[]
    info=[]
    for j,g in enumerate('ab'):
        folder = a.study/src.format(g)
        profile = folder/'pf-all.json'
        cfg = load(folder/'trial.json')
        old = proof['training'][j]
        if (checksum(profile)!=old['before'] or cfg['seed']!=old['seed'] or cfg['steps']!=steps or
                cfg['window']*4!=steps or cfg['config']!=old['input']):
            raise ValueError('training mismatch')
        original = load(profile)
        ids = targets(original,game.seats)
        keys = {tuple(original['nodes'][i]['path']) for i in ids}
        training = folder/'training.jsonl.zst'
        data = {tuple(r['path']):r for r in rows(training) if tuple(r['path']) in keys}
        if data.keys()!=keys:
            raise ValueError('missing first response')
        for mode in modes:
            doc = load(profile)
            trial,seconds = candidate(doc,data,ids,mode)
            file = root/f'{g}-{mode}.json'
            encoded = json.dumps(doc,separators=(',',':'),allow_nan=False).encode()
            if learn:
                file.write_bytes(encoded)
            if file.read_bytes()!=encoded or any(x!=y for i,(x,y) in enumerate(zip(original['nodes'],doc['nodes'],strict=True)) if i not in ids):
                raise ValueError('different saved strategy')
            files.append(file)
            info.append(dict(seed=cfg['seed'],mode=mode,source=checksum(profile),signal=checksum(training),
                             profile=checksum(file),steps=steps,window=cfg['window'],train=cfg['time']['seconds'],
                             kernel=seconds,moved=trial))
    target = root/'training.json'
    if learn:
        write(target,info)
        result = replay(a.binary,a.cache,a.study/bank,root/'prices',files,seed=NEW[c][0])
        write(root/'prices'/'prices.json',result)
        print(c,'replay seconds',round(result['wall'],2),flush=True)
    else:
        for x,y in zip(info,load(target),strict=True):
            if x.pop('kernel')<0 or y.pop('kernel')<0 or x!=y:
                raise ValueError('changed selection')
        print(c,'probabilities, shifts and signals verified')


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('study','records','binary','cache'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('run','check'))
    p.add_argument('cases',choices=NEW,nargs='+')
    p.add_argument('--split',action='store_true')
    a=p.parse_args()
    for code in a.cases:
        build(a,code)
