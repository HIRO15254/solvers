"""Charge balanced extraction to measured second-pass time and re-use only matched controls."""
from argparse import ArgumentParser
from functools import partial
import json
import os
from pathlib import Path

import numpy as np

from bank_replay import replay
from ordered_train import GAMES_TRAIN,inputs,load,write
from policy_curve import transform
from screen import checksum
from sync_run import trial
from transfer_game import GAMES,build
from transfer_report import check
from transfer_scores import report


CASES=('F','B','D','A','B-long','A-long')


def learn(binary,study,out,code,g):
    if code!='F':
        raise ValueError('clocked profiles already available for this game')
    old=study/'study69'/code/g
    cfg=load(old/'trial.json')
    mark=cfg['steps']
    os.environ['SYNC_PLANES']='1'
    os.environ['SYNC_MARK']=str(mark)
    os.environ.pop('SYNC_INITIAL',None)
    r=trial(binary,out,g,3,mark+1,cfg['boards'],cfg['eval_boards'],cfg['first'],cfg['seed'],cfg['window'],
            'single',arm=cfg['arm'],eval_seed=cfg['eval_seed'],make_fixture=partial(build,game=GAMES[code]))
    folder=out/g
    original=folder/'pf-original.json'
    if (r['prefix']!=cfg['prefix'] or inputs(folder)!=inputs(old) or checksum(original)!=checksum(old/'pf-all.json')
            or checksum(folder/'frozen-tables.bin')!=checksum(old/'frozen-tables.bin')):
        raise ValueError('changed training prefix, frozen table or entire PF endpoint')
    adjusted=folder/'pf-adjusted.json'
    ref=load(study/f'study94/{code}/{g}-redistribute.json')
    error=0.
    for x,y in zip(load(adjusted)['nodes'],ref['nodes'],strict=True):
        if any(x[k]!=y[k] for k in ('path','actions','actor')):
            raise ValueError('different menu')
        p=np.asarray(x['probabilities'])
        if np.min(p)<=0. or not np.allclose(p.sum(axis=1),1.,atol=1e-12,rtol=0.):
            raise ValueError('bad normalization')
        error=max(error,float(np.max(abs(p-np.asarray(y['probabilities'])))))
    if error>1e-12:
        raise ValueError('direct row weights differ from sequence product')
    lines=(folder/'stderr.log').read_text(encoding='utf-8').splitlines()
    event,=[s for s in lines if s.startswith('SYNC_MARK ')]
    _,step,seconds,copy,next_time,cost=event.split()
    seconds,copy,next_time,cost=map(float,(seconds,copy,next_time,cost))
    if int(step)!=mark or min(seconds,next_time,cost)<=0 or copy<0:
        raise ValueError('missing measurement')
    row=dict(seed=r['seed'],steps=mark,binary=checksum(binary),seconds=seconds,extra=cost,copy=copy,
             budget=seconds+next_time,next_seconds=next_time,error=error,prefix=r['prefix'],
             adjusted=checksum(adjusted),original=checksum(original),following=checksum(folder/'pf-all.json'))
    write(out/f'{g}.json',row)
    print('CLOCK_EXPORT',code,g,seconds,cost,next_time,error,flush=True)


def existing(study,out,code):
    key=code[0]
    late=code.endswith('-long')
    src=study/('study82' if late else 'study89' if code=='A' else 'study86')/key
    record=src/('dense.json' if key=='A' else 'base.json')
    ref=load(record)
    fixed=[]
    training=[]
    for i,g in enumerate('ab'):
        t=ref['training'][i]
        time=t['clock'] if late else t['runs']['all']
        folder=src/(g if late else f'{g}-all')
        f=folder/'pf-clock.json'
        cohort=study/f'study86/{key}/{g}-all/pf-all.json' if late else folder/'pf-all.json'
        if (checksum(f)!=time['strategy'] or checksum(cohort)!=(t['source'] if late else
                t['runs']['all']['endpoint'] if key=='A' else t['runs']['all']['sha256']['pf-all.json'])):
            raise ValueError('changed timed checkpoint or fixed cohort')
        fixed.append(cohort)
        dest=out/g
        dest.mkdir()
        pf=load(f)
        change=transform(pf,'redistribute')
        path=dest/'pf-adjusted.json'
        path.write_text(json.dumps(pf,allow_nan=False,separators=(',',':')),encoding='utf-8')
        training.append(dict(seed=t['seed'],steps=time['step'],seconds=time['seconds'],budget=t['budget'],
                             extra=change['seconds'],adjusted=checksum(path),original=checksum(f),
                             fixed=checksum(cohort),balance=change['largest_shift']))
    return record,ref,training,fixed


def grade(binary,cache,banks,study,out,code):
    key=code[0]
    game=GAMES['F'] if code=='F' else GAMES_TRAIN[key]
    bank=banks/('dense4' if key=='A' else f'{key}/bank')
    source=load(bank/'trial.json')
    if code=='F':
        training=[load(out/f'{g}.json') for g in 'ab']
        fixed=[out/g/'pf-original.json' for g in 'ab']
        files=[out/g/p for g in 'ab' for p in ('pf-original.json','pf-adjusted.json','pf-all.json')]
        if [x[k] for x in training for k in ('original','adjusted','following')]!=[checksum(f) for f in files]:
            raise ValueError('changed next-iteration inputs')
        ref=None
        seed=68000
        modes=('all','adjusted','following')
    else:
        record,ref,training,fixed=existing(study,out,code)
        seed=ref['bank']['eval_seed']
        modes=('adjusted',)
        files=[out/g/'pf-adjusted.json' for g in 'ab']
    if len({source['seed'],*(r['seed'] for r in training)})!=3:
        raise ValueError('correlated continuation')
    scores=replay(binary,cache,bank,out/'prices',files,seed=seed)
    write(out/'prices.json',scores)
    d=report(out,game,scores,modes=modes,prices_dir=out/'prices',fixed_paths=fixed)
    scores.pop('scores')
    if ref is not None:
        if any(ref['bank'][k]!=scores[k] for k in ('sha256','binary','threads','eval_seed','eval_boards')):
            raise ValueError('different control prices')
        control='expand' if code.endswith('-long') else 'all'
        for group in ('paired','summary'):
            d[group]['all']=ref[group][control]
        d.update(source=checksum(record))
    else:
        other={k:{'all':d[k]['following'],'adjusted':d[k]['adjusted']} for k in ('paired','summary')}
        d['against_next']=check(other,'adjusted')
    fail=check(d,'adjusted')
    if any(t['seconds']+t['extra']>t['budget'] for t in training):
        fail.append('時間超過')
    d.update(code=code,bank={**scores,'seed':source['seed']},training=training,fail=fail)
    write(out/'result.json',d)
    print('CLOCK_GRADE',code,fail,d.get('against_next'),[r['conv'] for r in d['summary'].values()],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for key in ('binary','cache','banks','study','root'):
        p.add_argument(key,type=Path)
    p.add_argument('code',choices=CASES)
    p.add_argument('task',choices=('a','b','grade'))
    a=p.parse_args()
    root=a.root/a.code
    root.mkdir(parents=True,exist_ok=True)
    if a.task=='grade':
        grade(a.binary,a.cache,a.banks,a.study,root,a.code)
    else:
        learn(a.binary,a.study,root,a.code,a.task)
