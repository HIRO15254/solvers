"""Does a local PF update approach later play? A behavior diagnostic, not an EV test."""
from argparse import ArgumentParser
import json
from pathlib import Path
import numpy as np
from checked_blinds import CLASS,draws
from forecast_direction import signed,KEYS
from screen import checksum
from suffix_flow import scope,replace


def visitation(rows,prefix,seats,count,seed):
    # Use only target reaches for all candidates. Repeated decisions by a
    # player reuse that player's actual cards. No betting lines are sampled.
    rng=np.random.default_rng(seed)
    weights={key:np.zeros(169) for key in rows if len(key)>=len(prefix)}
    arrays={path:np.array(node['probabilities']).T.copy() for path,node in rows.items()}
    for start in range(0,count,8192):
        size=min(8192,count-start)
        deck=draws(seats+2,rng,size)
        hands=CLASS[deck[:,::2],deck[:,1::2]].T.copy()
        def walk(key,reach):
            node=rows[key]
            ids=hands[node['actor']]
            if key in weights:
                weights[key]+=np.bincount(ids,reach,minlength=169)/count
            for action,prob in zip(node['actions'],arrays[key],strict=True):
                child=key+(action,)
                if child in rows:
                    walk(child,reach*prob[ids])
        walk((),np.ones(size))
    return weights


def check(a):
    if a.count<=0 or not 4<=a.seats<=9:
        raise ValueError('invalid physical deal count or players')
    prefix,saved=scope(a.base,a.seats)
    later=scope(a.later,a.seats)[1]
    if saved.keys()!=later.keys() or any(any(saved[k][s]!=later[k][s] for s in ('actor','actions')) for k in saved):
        raise ValueError('different tree')
    weights=visitation(later,prefix,a.seats,a.count,a.seed)
    groups=['root','after_fold','after_open','other']
    trials=[]
    for file in a.snapshot:
        new=replace(saved,prefix,file)
        totals=np.zeros((len(groups),a.seats,len(KEYS)))
        for path,w in weights.items():
            row=later[path]
            if path==prefix:
                g=0
            else:
                act=path[len(prefix)]
                g=1 if act=='fold' else 2 if act.startswith('raise-to:') else 3
            x=[np.array(b[path]['probabilities']) for b in (later,saved,new)]
            totals[g,row['actor']]+=signed(w,*x)
        if not np.allclose(totals[...,1]-totals[...,2],totals[...,3]-totals[...,4:].sum(-1),atol=1e-13,rtol=1e-12):
            raise ValueError('steps do not account for distance change')
        agg=totals.sum((0,1))
        print(file.name, 'distance', (agg[1:3]/agg[0]).tolist(), 'by branch', (totals[:,:,1]-totals[:,:,2]).sum(1).tolist(),flush=True)
        trials.append(dict(name=file.name,sha256=checksum(file),overall=agg.tolist(),
                           branches=dict(zip(groups,totals.sum(1).tolist(),strict=True)),by_seat=totals.sum(0).tolist()))
    return dict(base=checksum(a.base),later=checksum(a.later),count=a.count,seed=a.seed,keys=KEYS,seats=a.seats,decisions=len(weights),trials=trials)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('base',type=Path)
    p.add_argument('later',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('snapshot',type=Path,nargs='+')
    p.add_argument('--seats',type=int,required=True)
    p.add_argument('--seed',type=int,default=15499)
    p.add_argument('--count',type=int,default=80000)
    a=p.parse_args()
    a.out.write_text(json.dumps(check(a),indent=2,allow_nan=False)+'\n',encoding='utf8')
