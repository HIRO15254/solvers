"""Overcall price transfer for three-player full-range cash, absolute deep tables only.

BTN opens, SB calls, BB ends PF by folding or calling. All raises stay fixed.
Calling uses joint card removal. Folding uses a sequential estimate of card
availability. Test both weights against actual evaluated policies. Never carry
prices across a showdown, a residual table, or an earlier decision.
"""
from argparse import ArgumentParser
import json
from pathlib import Path

import numpy as np

from closing_mass import masses
from closing_exchange import extract, plan
from compare import Document
from defend_call import update
from extend_pair import WARM
from screen import checksum


def decision(reader,game,profile,key):
    head,values = extract(reader,game,3)
    actions,prob,edge,fold,call,paid = values[key]
    if paid!=2.:
        raise ValueError('expected BB 1 and BB ante 1')
    if any('all-in' in act for act in (*key,actions[call])):
        raise ValueError('need an absolute three-player flop payoff, not a showdown')
    targets = {key[:s]:s for s in range(3)}
    policy = np.ones((3,169))
    p = None
    with profile.open(encoding='utf8') as f:
        for node in Document(f).nodes():
            path = tuple(node['path'])
            if path not in targets:
                continue
            pos = targets.pop(path)
            row = np.asarray(node['probabilities'])
            if node['actor'] != pos or row.min() < 0 or not np.allclose(row.sum(1),1.,atol=1e-12,rtol=0):
                raise ValueError('incompatible profile')
            if pos < 2:
                policy[pos] = row[:,node['actions'].index(key[pos])]
            else:
                if actions != node['actions']:
                    raise ValueError('missing BB menu')
                np.testing.assert_allclose(prob,row,atol=1e-4,rtol=0)
                p = row
    if targets:
        raise ValueError('incomplete path')
    weights,folded = masses([],policy[0],policy[1])
    # Here BB has already paid the blind and a one-BB ante.
    return head,actions,p,edge,fold,call,weights,paid*(folded-weights)


def transfers(p,edges,fold,call):
    # A trade must help for every fitted continuation; compare to using
    # the price from our own run only. Exclude the held-out banks entirely.
    signed = np.sign(edges)
    unanimous = np.all(signed == signed[0],axis=0)
    own = edges[0]
    fixed,free = plan(p,own,fold,call)
    return {'cards':fixed,'free':free,'agree':free*unanimous}


def build(a):
    key = tuple(a.path)
    if len(key)!=2 or not key[0].startswith('raise-to:') or not key[1].startswith('call:'):
        raise ValueError('need a raise followed by a call')
    own = [(src/arm/'run',src/arm/'512.json') for src in a.origins for arm in ('base',WARM)]
    saved = [decision(a.reader,run,profile,key) for run,profile in own]
    if len({tuple(row[1]) for row in saved}) != 1:
        raise ValueError('different actions')
    cases = []
    a.out.mkdir()
    for j,((run,file),(header,menu,p,edge,fold,call,w,adjust)) in enumerate(zip(own,saved,strict=True)):
        cfg = [e[3] for e in saved]
        cfg[0],cfg[j] = cfg[j],cfg[0]
        trades = transfers(p,np.stack(cfg),fold,call)
        rows = {}
        for mode,shift in trades.items():
            x = p.copy()
            x[:,call] += shift
            x[:,fold] -= shift
            np.testing.assert_allclose(x.sum(1),p.sum(1),atol=1e-12,rtol=0)
            if x.min()<0 or (mode=='agree' and (np.asarray(cfg)*shift<0).any()):
                raise ValueError('invalid closing policy')
            dest = a.out/f'{j}-{mode}.json'
            if update(file,dest,key,menu,p,x) != header['count']:
                raise ValueError('incomplete strategy')
            rows[mode] = dict(profile=checksum(dest),gain=float((w*edge+adjust)@shift),
                              fold_correction=float(adjust@shift),
                              movement=float(w@np.abs(shift)),extra_calls=float(w@shift),
                              changes=shift)
        cases.append(dict(profile=checksum(file),solution=checksum(run/'solution.mwsol'),
                          mass=float(w.sum()),trades=rows))
    # Only now open the additional price sources. No fitting on these files.
    banks = []
    for folder in a.banks:
        run = folder/'run'
        _,menu,_,price,_,_,_,_ = decision(a.reader,run,folder/'2-512.json',key)
        if menu != saved[0][1]:
            raise ValueError('other menu')
        gains = []
        for c,src in zip(cases,saved,strict=True):
            gains.append({mode:float((src[-2]*price+src[-1])@v['changes']) for mode,v in c['trades'].items()})
        banks.append(dict(solution=checksum(run/'solution.mwsol'),checkpoint=checksum(run/'checkpoint.mwckpt'),gains=gains))
    for c in cases:
        for v in c['trades'].values():
            del v['changes']
    result = dict(reader=checksum(a.reader),path=key,cases=cases,banks=banks)
    with (a.out/'prices.json').open('x',encoding='utf8') as f:
        json.dump(result,f,indent=2,allow_nan=False)
        f.write('\n')
    for bank in banks:
        print('PRICE_GAINS',bank['gains'],flush=True)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('reader',type=Path)
    for name in ('origins','banks'):
        parser.add_argument('--'+name,type=Path,nargs=2,required=True)
    parser.add_argument('--path',nargs=2,required=True)
    parser.add_argument('--out',type=Path,required=True)
    build(parser.parse_args())
