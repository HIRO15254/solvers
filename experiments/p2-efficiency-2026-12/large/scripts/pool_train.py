"""Past-only class shrinkage during iteration. Keep all independent scoring settings fixed."""
import argparse
from functools import partial
import os
from pathlib import Path

from bank_replay import replay
from ordered_train import BUDGET,GAMES_TRAIN,endpoint,inputs,load,measure,write
from screen import checksum
from sync_fixture import fixture
from sync_run import trial
from transfer_game import build
from transfer_report import check
from transfer_scores import report


SEEDS={'B':70000,'D':70010,'A':70020}
MODES=('all','pool')
SCOPES=(*MODES,'blinds')
FRESH={'B':(10103,10113),'D':(10123,10133)}
TERMS={'all':'','pool':'+pool_prior','blinds':'+pool_blinds'}


def learn(binary,study,root,code,g,scoped):
    src=study/f'study86/{code}/{g}-all'
    cfg=load(src/'trial.json')
    game=GAMES_TRAIN[code]
    os.environ['SYNC_PLANES']='1'
    os.environ.pop('SYNC_INITIAL',None)
    timing={}
    modes=SCOPES if scoped else MODES
    seed=FRESH[code]['ab'.index(g)] if scoped else cfg['seed']
    for mode in modes if g=='a' else reversed(modes):
        name=f'{g}-{mode}'
        arm=cfg['arm']+TERMS[mode]
        record=trial(binary,root,name,game.seats,cfg['steps'],cfg['boards'],cfg['eval_boards'],cfg['first'],
                     seed,cfg['window'],'single',arm=arm,seconds=BUDGET[code],eval_seed=cfg['eval_seed'],
                     make_fixture=fixture if code=='A' else partial(build,game=game))
        dest=root/name
        if not timing:
            first=record if scoped else cfg
        if any(first[k]!=record[k] for k in ('config','prefix','seed','threads','boards','first','steps')) or inputs(dest)!=inputs(src):
            raise ValueError('trial changed common configuration or first pass')
        if not scoped and mode=='all' and endpoint(dest,record)!=endpoint(src,cfg):
            raise ValueError('ordinary training did not reproduce saved solution and prices')
        timing[mode]=dict(**measure(dest,record,BUDGET[code]),endpoint=checksum(dest/'pf-all.json'),
                          hu=checksum(dest/'hu-all.bin.zst'),tables=checksum(dest/'frozen-tables.bin'))
        print('PRIOR_TRAIN',code,name,timing[mode]['step'],timing[mode]['seconds'],flush=True)
    if len({t['endpoint'] for t in timing.values()})!=len(modes):
        raise ValueError('candidate did not modify the trained PF')
    write(root/f'{g}.json',dict(seed=seed,binary=checksum(binary),prefix=first['prefix'],config=first['config'],
                                steps=cfg['steps'],budget=BUDGET[code],runs=timing))


def grade(binary,cache,study,root,code,scoped):
    modes=SCOPES if scoped else MODES
    target=study/('study37/dense4' if code=='A' else f'study69/{code}/bank')
    bank=load(target/'trial.json')
    records=[load(root/f'{g}.json') for g in 'ab']
    if len({bank['seed'],*(t['seed'] for t in records)})!=3 or records[0]['binary']!=records[1]['binary']:
        raise ValueError('not independent training')
    files=[]
    fixed=[]
    for g,rec in zip('ab',records,strict=True):
        for mode in modes:
            folder=root/f'{g}-{mode}'
            if inputs(folder)!=inputs(target):
                raise ValueError('different scoring tree')
            timing=rec['runs'][mode]
            for label,key in [('clock','strategy'),('all','endpoint')]:
                f=folder/f'pf-{label}.json'
                if checksum(f)!=timing[key]:
                    raise ValueError('different training file')
                files.append(f)
                if mode=='all' and label=='all':
                    fixed.append(f)
    prices=replay(binary,cache,target,root/'prices',files,seed=SEEDS[code]+(100 if scoped else 0))
    write(root/'prices.json',prices)
    labels=[f'{mode}_{k}' for mode in modes for k in ('clock','end')]
    raw=report(root,GAMES_TRAIN[code],prices,modes=labels,prices_dir=root/'prices',fixed_paths=fixed)
    prices.pop('scores')
    result=dict(code=code,training=records,bank={**prices,'seed':bank['seed']})
    for k in ('clock','end'):
        panel={key:{mode:raw[key][f'{mode}_{k}'] for mode in modes} for key in ('paired','summary')}
        panel['fail']={m:check(panel,m) for m in modes[1:]} if scoped else check(panel,'pool')
        result[k]=panel
        print('PRIOR_GRADE',code,k,panel['fail'],[x['conv'] for x in panel['summary'].values()],flush=True)
    write(root/'result.json',result)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('binary','replay','cache','study','out'):
        p.add_argument(key,type=Path)
    p.add_argument('code',choices=SEEDS)
    p.add_argument('tasks',nargs='+',choices=('a','b','grade'))
    p.add_argument('--scoped',action='store_true',help='new seeds; compare ordinary, full and blinds only')
    a=p.parse_args()
    if a.scoped and a.code not in FRESH:
        p.error('no held-out pair for this tree')
    root=a.out/a.code
    root.mkdir(parents=True,exist_ok=True)
    for task in a.tasks:
        if task=='grade':
            grade(a.replay,a.cache,a.study,root,a.code,a.scoped)
        else:
            learn(a.binary,a.study,root,a.code,task,a.scoped)
