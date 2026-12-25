"""Test the unchanged direct exporter on two new games, continuations and draw pairs."""
from argparse import ArgumentParser
from dataclasses import asdict
from functools import partial
import json
import os
from pathlib import Path

from joint_export import PATHS,grade,learn
from ordered_train import inputs,load,write
from screen import checksum
from sync_run import trial
from transfer_game import Game,GAMES,build
from transfer_scores import report


# No strategy or continuation generated before these choices. Never choose by replay score.
CASES={
    'N3':(Game(60,2,0,False,5,9,10,60),80,8,8,24,13103,73100),
    'N4':(Game(120,1,1,True,3,14,15,67,4),56,6,6,48,13143,73110),
}


def make_plan(c,root):
    game,steps,first,boards,n,start,draw=CASES[c]
    if game in GAMES.values():
        raise ValueError('existing transfer tree')
    cfg=dict(steps=steps,first=first,boards=boards,window=steps//4,eval_boards=n,eval_seed=draw,arm='seed3+shallow')
    return game,root/'bank',cfg,start


def summarize(c,root,records,binaries):
    game,bank,cfg,start=make_plan(c,root)
    data=load(root/'result.json')
    t=load(bank/'trial.json')
    prices=load(root/'prices.json')
    if (t['seed']!=start+20 or t['arm']!='base' or t['binary']!=checksum(binaries[0]) or
            any(t[k]!=v for k,v in cfg.items() if k!='arm') or t['config']!=checksum(bank/'input.toml') or
            prices['binary']!=checksum(binaries[2]) or any(checksum(bank/f)!=v for f,v in prices['sha256'].items())):
        raise ValueError('different holdout bank')
    for i,g in enumerate('ab'):
        x=data['training'][i]
        cfg_i=load(root/g/'trial.json')
        if (x['seed']!=start+10*i or x['steps']!=cfg['steps'] or x['binary']!=checksum(binaries[1]) or
                cfg_i['arm']!=cfg['arm'] or cfg_i['steps']!=cfg['steps']+1 or x['config']!=checksum(root/g/'input.toml') or
                inputs(root/g)!=inputs(bank) or x['prefix']==t['prefix'] or x['frozen']==prices['sha256']['frozen-tables.bin'] or
                [checksum(root/g/f) for f in PATHS.values()]!=prices['profiles'][3*i:3*i+3]):
            raise ValueError('different learner or reused continuation')
    if prices['eval_seed']!=cfg['eval_seed'] or prices['eval_boards']!=cfg['eval_boards']:
        raise ValueError('incorrect evaluation protocol')
    r=report(root,game,prices,modes=tuple(PATHS),prices_dir=root/'prices',fixed_paths=[root/g/PATHS['all'] for g in 'ab'])
    for k,v in json.loads(json.dumps(r,allow_nan=False)).items():
        if v!=data[k]:
            raise ValueError(f'inconsistent {k}')
    data.update(game=asdict(game),bank_settings={k:t[k] for k in ('seed','binary','config','arm','first','boards','steps','window')})
    write(records/f'holdout-transfer-{c}.json',data)
    print('HOLDOUT',c,data['summary'],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('standard','export','replay','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('case',choices=CASES)
    p.add_argument('tasks',nargs='+',choices=('bank','a','b','grade','score'))
    a=p.parse_args()
    c=a.case
    root=a.study/'study131'/c
    root.mkdir(parents=True,exist_ok=True)
    plan=make_plan(c,root)
    game,bank,cfg,start=plan
    for name in a.tasks:
        if name=='bank':
            for k in ('SYNC_PLANES','SYNC_MATCH','SYNC_INITIAL'):
                os.environ.pop(k,None)
            trial(a.standard,root,bank.name,game.seats,cfg['steps'],cfg['boards'],cfg['eval_boards'],cfg['first'],
                  start+20,cfg['window'],'single',arm='base',eval_seed=cfg['eval_seed'],make_fixture=partial(build,game=game))
        elif name in ('a','b'):
            learn(a.export,a.study,a.records,root,c,name,plan=plan)
        elif name=='grade':
            grade(a.replay,a.cache,a.study,a.records,root,c,plan=plan)
        else:
            summarize(c,root,a.records,(a.standard,a.export,a.replay))
