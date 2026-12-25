"""Freeze final-regret matching before comparing horizons, redistribution and a real extra iteration."""
from argparse import ArgumentParser
from functools import partial
import json
import os
from pathlib import Path

import numpy as np

from balance_deep import PLANS
from bank_replay import replay
from ordered_train import inputs,load,write
from policy_curve import prepare,transform
from reduced_reply import propose
from screen import checksum
from sync_run import trial
from transfer_game import GAMES,build
from transfer_report import check
from transfer_scores import report


ORDER=('B','A','U','V','F')
SHORT={'B':('study69/B/{}','study106/B/{}-pure.json','pure-transfer-B.json'),
       'A':('study86/A/{}-all','study105/A/{}-pure.json','reduced-reply-A.json')}


def plan(c):
    return PLANS[c] if c!='F' else ('study69/F/{}','study69/F/bank',GAMES['F'],80,68000)


def comparison(d,ref,mode):
    return check({k:{'all':d[k][ref],mode:d[k][mode]} for k in ('paired','summary')},mode)


def grade(binary,cache,study,records,out,c):
    src,dest,game,steps,seed=plan(c)
    root=out/c
    root.mkdir(parents=True)
    bank=study/dest
    base=records/(f'balance-deep-{c}.json' if c!='F' else 'balance-clock-F.json')
    control=load(base)
    if control['bank']['binary']!=checksum(binary) or control['bank']['seed']!=load(bank/'trial.json')['seed']:
        raise ValueError('different price source')
    modes=('pure','both')+(('early','early_pure') if c in SHORT else ())
    files=[]
    fixed=[]
    training=[]
    for g,ref in zip('ab',control['training'],strict=True):
        folder=study/src.format(g)
        cfg=load(folder/'trial.json')
        f=folder/'pf-all.json'
        if (cfg['steps']!=steps or cfg['seed']!=ref['seed'] or inputs(folder)!=inputs(bank) or
                checksum(f)!=ref['before' if c!='F' else 'original'] or checksum(f)!=checksum(folder/f'{steps}.json')):
            raise ValueError('different control strategy')
        fixed.append(f)
        pure=root/f'{g}-pure.json'
        both=root/f'{g}-both.json'
        meta=propose(folder,steps,[pure],['pure'])['pure']
        pf=load(pure)
        balance=transform(pf,'redistribute')
        both.write_text(json.dumps(pf,separators=(',',':'),allow_nan=False),encoding='utf-8')
        if balance['largest_shift']>1e-10:
            raise ValueError('action mass changed during redistribution')
        files.extend([pure,both])
        t=dict(seed=cfg['seed'],steps=steps,seconds=cfg['time']['seconds'],prefix=cfg['prefix'],final=checksum(folder/'training.jsonl.zst'),
               pure=meta,both=dict(**balance,after=checksum(both)))
        if c in SHORT:
            short,target,origin=SHORT[c]
            early=study/short.format(g)
            prior=load(early/'trial.json')
            r=load(records/origin)['training']['ab'.index(g)]
            e=r['meta'] if c=='B' else r['edits']['pure']
            p=early/'pf-all.json'
            q=study/target.format(g)
            if (any(prior[k]!=cfg[k] for k in ('seed','first','prefix','arm','boards','seats')) or inputs(early)!=inputs(folder) or
                    checksum(p)!=e['source'] or checksum(q)!=e['after'] or prior['steps']>=steps or
                    checksum(early/'frozen-tables.bin')!=checksum(folder/'frozen-tables.bin')):
                raise ValueError('short and long learning not coupled')
            t['early']=dict(steps=prior['steps'],seconds=prior['time']['seconds'],before=checksum(p),after=checksum(q),record=checksum(records/origin))
            files.extend([p,q])
        training.append(t)
    scores=replay(binary,cache,bank,root/'prices',files,seed=seed)
    if any(scores[k]!=control['bank'][k] for k in ('binary','sha256','threads','eval_boards','eval_seed')):
        raise ValueError('different continuation or draws')
    write(root/'prices.json',scores)
    d=report(root,game,scores,modes=modes,prices_dir=root/'prices',fixed_paths=fixed)
    scores.pop('scores')
    for group in ('summary','paired'):
        d[group].update(control[group])
    fail={m:comparison(d,'all',m) for m in ('pure','both','adjusted')}
    fail['increment']=comparison(d,'adjusted','both')
    if c in SHORT:
        fail['short']=comparison(d,'early','early_pure')
    if c=='F':
        for m in ('pure','both'):
            fail['next_'+m]=comparison(d,'following',m)
    d.update(case=c,source=checksum(base),training=training,bank={**scores,'seed':control['bank']['seed']},fail=fail)
    write(root/'result.json',d)
    print('HORIZON',c,[(k,round(r['conv'],7)) for k,r in d['summary'].items()],fail,flush=True)


def timed(binary,study,records,out,g):
    root=out/'F'
    cfg=load(study/f'study69/F/{g}/trial.json')
    ref=load(records/'balance-clock-F.json')['training']['ab'.index(g)]
    os.environ.update(SYNC_PLANES='1',SYNC_MATCH='1')
    os.environ.pop('SYNC_INITIAL',None)
    row=trial(binary,root,g,3,cfg['steps'],cfg['boards'],cfg['eval_boards'],cfg['first'],cfg['seed'],cfg['window'],
              'single',arm=cfg['arm'],eval_seed=cfg['eval_seed'],make_fixture=partial(build,game=GAMES['F']))
    folder=root/g
    src=study/f'study69/F/{g}'
    if (row['prefix']!=ref['prefix'] or row['seed']!=ref['seed'] or checksum(folder/'pf-all.json')!=ref['original'] or
            (folder/'training.jsonl.zst').exists() or any(checksum(folder/f)!=checksum(src/f) for f in ('input.toml','hu-all.bin.zst','frozen-tables.bin'))):
        raise ValueError('different ordinary endpoint')
    q,_,_=prepare(load(folder/'pf-match-pure.json'))
    p,_,_=prepare(load(study/f'study106/F/{g}-pure.json'))
    error=max(float(abs(q[k]-p[k]).max()) for k in p)
    if error>1e-10 or p.keys()!=q.keys():
        raise ValueError('different correction')
    lines=(folder/'stderr.log').read_text(encoding='utf-8').splitlines()
    _,_,count,t,save=next(x.split() for x in lines if x.startswith('MATCH_REPLY pure '))
    write(root/f'{g}-time.json',dict(binary=row['binary'],seed=row['seed'],steps=row['steps'],training=row['time']['seconds'],
        seconds=float(t),save=float(save),changed=int(count),error=error,pure=checksum(study/f'study106/F/{g}-pure.json'),
        original=ref['original'],extra=ref['next_seconds']))
    print('HORIZON_TIME',g,t,save,ref['next_seconds'],error,flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records','out'):
        p.add_argument(k,type=Path)
    p.add_argument('case',choices=ORDER)
    p.add_argument('stage',choices=('grade','a','b'))
    a=p.parse_args()
    if a.stage=='grade':
        grade(a.binary,a.cache,a.study,a.records,a.out,a.case)
    elif a.case=='F':
        timed(a.binary,a.study,a.records,a.out,a.stage)
    else:
        p.error('extra iteration is available only for F')
