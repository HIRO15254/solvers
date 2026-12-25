"""Second-pass PF study with common fast arithmetic and frozen pre-study RFI cohorts."""
from argparse import ArgumentParser
from functools import partial
import os
from pathlib import Path

from bank_replay import replay
from ordered_train import GAMES_TRAIN, endpoint, inputs, load, measure, write
from screen import checksum
from sync_fixture import fixture
from sync_run import trial
from transfer_game import build
from transfer_report import check
from transfer_scores import report


BUDGET = {'B':10.5,'D':8,'A':24}
ARMS = {'all':'seed3+shallow','centered':'seed3+shallow+centered'}


def learn(binary,root,history,code,g):
    game=GAMES_TRAIN[code]
    old=history/code/f'{g}-expand'
    cfg=load(old/'trial.json')
    reference=load(history/code/f'{g}.json')['endpoint']
    if cfg['arm']!=ARMS['all'] or cfg['mode']!='single' or reference!=endpoint(old,cfg):
        raise ValueError('changed source')
    os.environ['SYNC_PLANES']='1'
    record=dict(seed=cfg['seed'],steps=cfg['steps'],binary=checksum(binary),source=cfg['binary'],
                budget=BUDGET[code],runs={})
    for mode in ARMS if g=='a' else reversed(ARMS):
        name=f'{g}-{mode}'
        r=trial(binary,root,name,game.seats,cfg['steps'],cfg['boards'],cfg['eval_boards'],cfg['first'],
                cfg['seed'],cfg['window'],'single',arm=ARMS[mode],seconds=BUDGET[code],eval_seed=cfg['eval_seed'],
                make_fixture=fixture if code=='A' else partial(build,game=game))
        if r['config']!=cfg['config'] or r['prefix']!=cfg['prefix'] or r['threads']!=cfg['threads']:
            raise ValueError('controlled inputs changed')
        end=endpoint(root/name,r)
        if mode=='all' and end!=reference:
            raise ValueError('baseline diverged from previous trial')
        if mode!='all' and end['sha256']['pf-all.json']==reference['sha256']['pf-all.json']:
            raise ValueError('inactive intervention')
        t=measure(root/name,r,BUDGET[code])
        record['runs'][mode]=dict(**t,arm=r['arm'],sha256=end['sha256'])
        print('LEARN',code,name,t,flush=True)
    write(root/f'{g}.json',record)


def grade(binary,cache,root,banks,history,code,tag):
    if tag=='dense' and code!='A':
        raise ValueError('dense bank unavailable')
    bank=banks/(('frozen4' if tag=='base' else 'dense4') if code=='A' else f'{code}/bank')
    prior=load(history/code/f'{tag}.json')
    if any(checksum(bank/k)!=v for k,v in prior['bank']['sha256'].items()):
        raise ValueError('continuation changed')
    records=[load(root/f'{g}.json') for g in 'ab']
    if records[0]['binary']!=records[1]['binary'] or len({prior['bank']['seed'],*(r['seed'] for r in records)})!=3:
        raise ValueError('mismatched build or training seeds')
    paths=[]
    fixed=[]
    for g,r,t in zip('ab',records,prior['training'],strict=True):
        post=history/code/f'{g}-all'/'pf-all.json'
        if checksum(post)!=t['endpoint']['sha256']['pf-all.json'] or r['seed']!=t['seed']:
            raise ValueError('different reference')
        fixed.append(post)
        for mode in ARMS:
            path=root/f'{g}-{mode}'/'pf-clock.json'
            if checksum(path)!=r['runs'][mode]['strategy'] or inputs(path.parent)!=inputs(bank):
                raise ValueError('timed profile mismatch')
            paths.append(path)
    dest=root/tag
    seed=62000+10*list(BUDGET).index(code)+100*(tag=='dense')
    scores=replay(binary,cache,bank,dest,paths,seed=seed)
    write(dest/'prices.json',scores)
    data=report(root,GAMES_TRAIN[code],scores,modes=tuple(ARMS),prices_dir=dest,fixed_paths=fixed)
    scores.pop('scores')
    data.update(code=code,tag=tag,training=records,bank={**scores,'seed':prior['bank']['seed']},
                source=checksum(history/code/f'{tag}.json'),fail=check(data,'centered'))
    write(root/f'{tag}.json',data)
    print('CENTER',code,tag,data['fail'],data['summary'],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','banks','history','output'):
        p.add_argument(k,type=Path)
    p.add_argument('code',choices=BUDGET)
    p.add_argument('tasks',nargs='+',choices=('a','b','base','dense'))
    a=p.parse_args()
    root=a.output/a.code
    root.mkdir(parents=True,exist_ok=True)
    for task in a.tasks:
        if task in ('a','b'):
            learn(a.binary,root,a.history,a.code,task)
        else:
            grade(a.binary,a.cache,root,a.banks,a.history,a.code,task)
