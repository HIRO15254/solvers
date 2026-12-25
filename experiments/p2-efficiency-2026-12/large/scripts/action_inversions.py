"""Out-of-sample first-decision pair exchanges, broken down by RFI and other roles."""
from argparse import ArgumentParser
from functools import partial
from itertools import combinations
import json
import os
from pathlib import Path
from time import perf_counter

import numpy as np

from bank_replay import replay
from compare import COMBOS
from joint_export import setup
from ordered_train import inputs,load,write
from rfi_inversion import exchange
from screen import checksum
from sync_fixture import fixture
from sync_report import opener,rows
from sync_run import trial
from transfer_game import build
from transfer_scores import report


SEEDS={'I':(12303,72300),'A':(12323,72310)}
PLANS=('all','rfi','response','both')
COUNT=np.asarray(COMBOS,dtype=float)


def improve(p,early,tail):
    if p.shape!=early.shape or p.shape!=tail.shape or p.shape[0]!=169 or not (np.isfinite(early).all() and np.isfinite(tail).all()):
        raise ValueError('invalid regret panel')
    width=p.shape[1]
    if width==2:
        y,edges,_=exchange(p[:,1],early[:,1]-early[:,0],tail[:,1]-tail[:,0])
        return np.column_stack((1-y,y)),edges
    q=p.copy()
    edges=0
    for a,b in combinations(range(width),2):
        # Only the mass in these two actions can participate. Count every hand
        # in proportion to its share of that mass, retaining half of each action.
        mass=p[:,a]+p[:,b]
        r=p[:,a]/mass
        x=early[:,a]-early[:,b]
        y=tail[:,a]-tail[:,b]
        pairs=(x[:,None]>x)&(y[:,None]>y)&(r[:,None]<r)
        if not pairs.any():
            continue
        edges+=int(pairs.sum())
        links=pairs|pairs.T
        degree=links@(COUNT*mass)
        shift=mass*((links@(COUNT*p[:,a]))-r*degree)/(2*(width-1)*float(degree.max()))
        q[:,a]+=shift
        q[:,b]-=shift
    return q,edges


def by_role(folder,root,g):
    prof=folder/'pf-all.json'
    hist=folder/'training.jsonl.zst'
    doc=load(prof)
    nodes={tuple(r['path']):r for r in doc['nodes']}
    track={tuple(r['path']):r for r in rows(hist)}
    changes={}
    meta=[]
    start=perf_counter()
    for path,r in track.items():
        actor=r['actor']
        node=nodes[path]
        if (actor,r['actions'])!=(node['actor'],node['actions']):
            raise ValueError('wrong history')
        if len(r['actions'])<2 or any(nodes[path[:i]]['actor']==actor for i in range(len(path))):
            continue
        p=np.array(node['probabilities'])
        tail=np.array(r['recent_regret'])
        early=np.array(r['all_regret'])-tail
        q,edges=improve(p,early,tail)
        diff=q-p
        drift=float(abs(COUNT@diff).max())
        gains=[float(np.sum(COUNT[:,None]*diff*x)) for x in (early,tail)]
        if drift>1e-10 or not (q>0).all() or abs(q.sum(axis=1)-1).max()>1e-12 or min(gains)<-1e-4:
            raise ValueError(('invalid swap',path,drift,gains))
        role='rfi' if opener(r) else 'response'
        changes[path]=(role,p,q)
        meta.append(dict(path=path,seat=actor,role=role,width=p.shape[1],edges=edges,drift=drift,
                         combos=float(COUNT@abs(diff).sum(axis=1)/2),max_change=float(abs(diff).max())))
    elapsed=perf_counter()-start
    if not any(t['width']>2 and t['edges'] for t in meta) or not any(t['role']=='rfi' and t['edges'] for t in meta):
        raise ValueError('no multi-action or first-in plan')
    hashes={'all':checksum(prof)}
    for mode in PLANS[1:]:
        for path,(role,p,q) in changes.items():
            nodes[path]['probabilities']=(q if mode in (role,'both') else p).tolist()
        target=root/f'{g}-{mode}.json'
        target.write_text(json.dumps(doc,allow_nan=False,separators=(',',':')),encoding='utf-8')
        hashes[mode]=checksum(target)
    return dict(seconds=elapsed,history=checksum(hist),profiles=hashes,nodes=meta)


def learn(a,root,c,game,bank,base):
    g=a.task
    cfg=load(base/'trial.json')
    seed=SEEDS[c][0]+10*'ab'.index(g)
    os.environ['SYNC_PLANES']='1'
    for k in ('SYNC_INITIAL','SYNC_MATCH'):
        os.environ.pop(k,None)
    row=trial(a.binary,root,g,game.seats,cfg['steps'],cfg['boards'],cfg['eval_boards'],cfg['first'],seed,cfg['window'],
              'single',arm=cfg['arm'],eval_seed=cfg['eval_seed'],make_fixture=fixture if c=='A' else partial(build,game=game))
    if inputs(root/g)!=inputs(bank) or row['steps']!=4*row['window'] or row['arm']!='seed3+shallow':
        raise ValueError('different game or window')
    t=by_role(root/g,root,g)
    t.update(seed=seed,steps=row['steps'],boards=row['boards'],prefix=row['prefix'],config=row['config'],
             seconds_train=row['time']['seconds'],binary=row['binary'],first=row['first'])
    write(root/f'{g}.json',t)
    print('ACTION_TRAIN',c,g,seed,t['seconds_train'],t['seconds'],len(t['nodes']),max(x['drift'] for x in t['nodes']),flush=True)


def grade(a,root,c,game,bank):
    train=[]
    fixed=[]
    pf=[]
    start,draw=SEEDS[c]
    b=load(bank/'trial.json')
    if len({start,start+10,b['seed'],draw,draw+1})!=5:
        raise ValueError('overlapping seeds')
    for i,g in enumerate('ab'):
        t=load(root/f'{g}.json')
        if (t['seed']!=start+10*i or t['binary']!=checksum(a.binary) or t['history']!=checksum(root/g/'training.jsonl.zst') or
                inputs(root/g)!=inputs(bank) or t['config']!=checksum(root/g/'input.toml')):
            raise ValueError('unmatched training')
        train.append(t)
        fixed.append(root/g/'pf-all.json')
        for k in PLANS:
            path=fixed[-1] if k=='all' else root/f'{g}-{k}.json'
            if checksum(path)!=t['profiles'][k]:
                raise ValueError('different profile')
            pf.append(path)
    if a.task=='grade':
        prices=replay(a.replay,a.cache,bank,root/'prices',pf,seed=draw)
        write(root/'prices.json',prices)
    else:
        prices=load(root/'prices.json')
    if prices['profiles']!=[checksum(p) for p in pf] or prices['eval_seed']!=draw or prices['binary']!=checksum(a.replay):
        raise ValueError('different prices')
    z=report(root,game,prices,modes=PLANS,prices_dir=root/'prices',fixed_paths=fixed)
    prices.pop('scores')
    z.update(case=c,training=train,bank=dict(prices,seed=b['seed']))
    write(a.records/f'action-inversions-{c}.json',z)
    for m,v in z['summary'].items():
        print('ACTION_PRICE',c,m,[round(v[k],8) for k in ('conv','held','absolute','signed','bias','other_abs','other_bias')],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','replay','cache','study','records','out'):
        p.add_argument(k,type=Path)
    p.add_argument('case',choices=SEEDS)
    p.add_argument('task',choices=('a','b','grade','score'))
    a=p.parse_args()
    root=a.out/a.case
    root.mkdir(parents=True,exist_ok=True)
    game,bank,base=setup(a.study,a.case)
    if a.task in ('a','b'):
        learn(a,root,a.case,game,bank,base)
    else:
        grade(a,root,a.case,game,bank)
