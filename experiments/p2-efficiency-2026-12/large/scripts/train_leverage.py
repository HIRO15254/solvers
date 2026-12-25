"""Compare HU training-only regressions using identical prefixes, two time horizons and fixed RFI cohorts."""
from argparse import ArgumentParser
from functools import partial
import math
import os
from pathlib import Path

from bank_replay import replay
from ordered_train import BUDGET,GAMES_TRAIN,endpoint,inputs,load,measure,write
from screen import checksum
from sync_fixture import fixture
from sync_run import trial
from transfer_game import build
from transfer_scores import report


SEEDS={'B':71900,'D':71910,'A':71920}
MODES=('all','leverage')


def learning(binary,study,root,c,g):
    old=study/f'study86/{c}/{g}-all'
    ref=load(old/'trial.json')
    game=GAMES_TRAIN[c]
    os.environ['SYNC_PLANES']='1'
    for key in ('SYNC_INITIAL','SYNC_MATCH'):
        os.environ.pop(key,None)
    runs={}
    for m in MODES if g=='a' else reversed(MODES):
        name=f'{g}-{m}'
        arm=ref['arm']+('' if m=='all' else '+'+m)
        r=trial(binary,root,name,game.seats,ref['steps'],ref['boards'],ref['eval_boards'],ref['first'],
                ref['seed'],ref['window'],'single',arm=arm,seconds=BUDGET[c],eval_seed=ref['eval_seed'],
                make_fixture=fixture if c=='A' else partial(build,game=game))
        folder=root/name
        if inputs(old)!=inputs(folder) or any(r[k]!=ref[k] for k in ('seed','prefix','config','first','steps','boards','threads')):
            raise ValueError('different training conditions')
        results=endpoint(folder,r)
        timing=measure(folder,r,BUDGET[c])
        lines=[line.split() for line in (folder/'stderr.log').read_text(encoding='utf-8').splitlines() if line.startswith('LEVERAGE_FITS ')]
        if m=='all':
            if lines or results!=endpoint(old,ref):
                raise ValueError('control did not reproduce')
        else:
            (_,num,half,worst),=lines
            if not (0<=int(half)<=int(num) and int(num)>0 and math.isfinite(float(worst)) and float(worst)>0.):
                raise ValueError('invalid fit diagnostics')
            timing.update(fits=int(num),halved=int(half),max_ratio=float(worst))
        runs[m]=dict(**timing,endpoint=results['sha256'])
        print('LEVERAGE_TRAIN',c,g,m,r['seed'],timing['step'],round(timing['final'],4),lines,flush=True)
    if runs['all']['endpoint']['pf-all.json']==runs['leverage']['endpoint']['pf-all.json']:
        raise ValueError('unchanged trained strategy')
    write(root/f'{g}.json',dict(seed=ref['seed'],steps=ref['steps'],budget=BUDGET[c],prefix=ref['prefix'],
                              binary=checksum(binary),config=ref['config'],oracle=checksum(old/'trial.json'),runs=runs))


def score(a,root,c,recompute):
    bank=a.study/('study37/dense4' if c=='A' else f'study69/{c}/bank')
    seed=load(bank/'trial.json')['seed']
    training=[load(root/f'{g}.json') for g in 'ab']
    if len({seed,SEEDS[c],SEEDS[c]+1,*(t['seed'] for t in training)})!=5:
        raise ValueError('overlapping seeds')
    files=[]
    fixed=[]
    for g,t in zip('ab',training,strict=True):
        if t['binary']!=checksum(a.binary) or t['oracle']!=checksum(a.study/f'study86/{c}/{g}-all/trial.json'):
            raise ValueError('changed program or control')
        for m in MODES:
            path=root/f'{g}-{m}'
            cfg=load(path/'trial.json')
            if cfg['prefix']!=t['prefix'] or cfg['config']!=t['config'] or inputs(path)!=inputs(bank):
                raise ValueError('different settings')
            saved=t['runs'][m]
            if any(saved[k]!=v for k,v in measure(path,cfg,t['budget']).items()) or endpoint(path,cfg)['sha256']!=saved['endpoint']:
                raise ValueError('unmatched training or timing')
            files.extend((path/'pf-clock.json',path/'pf-all.json'))
            if m=='all':
                fixed.append(files[-1])
    if recompute:
        r=replay(a.replay,a.cache,bank,root/'prices',files,seed=SEEDS[c])
        write(root/'prices.json',r)
    else:
        r=load(root/'prices.json')
    if r['profiles']!=[checksum(f) for f in files] or r['binary']!=checksum(a.replay) or r['eval_seed']!=SEEDS[c]:
        raise ValueError('different PF prices')
    labels=[f'{m}_{h}' for m in MODES for h in ('clock','end')]
    raw=report(root,GAMES_TRAIN[c],r,modes=labels,prices_dir=root/'prices',fixed_paths=fixed)
    r.pop('scores')
    out=dict(case=c,training=training,bank=dict(r,seed=seed))
    for h in ('clock','end'):
        out[h]={key:{m:raw[key][f'{m}_{h}'] for m in MODES} for key in ('paired','summary')}
        print('LEVERAGE_RESULT',c,h,[[round(z[k],7) for k in ('conv','held','absolute','signed','bias','other_abs','other_bias')] for z in out[h]['summary'].values()],flush=True)
    write(a.records/f'train-leverage-{c}.json',out)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','replay','cache','study','records','out'):
        p.add_argument(k,type=Path)
    p.add_argument('case',choices=SEEDS)
    p.add_argument('task',choices=('a','b','grade','score'))
    a=p.parse_args()
    root=a.out/a.case
    root.mkdir(parents=True,exist_ok=True)
    if a.task in ('a','b'):
        learning(a.binary,a.study,root,a.case,a.task)
    else:
        score(a,root,a.case,a.task=='grade')
