"""Charge the PF first-visit correction to the clock, cross-check with exported sequence form."""
from argparse import ArgumentParser
from functools import partial
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from bank_replay import replay
from first_follow import replace
from ordered_train import GAMES_TRAIN, endpoint, inputs, load, measure, write
from screen import checksum
from sync_fixture import fixture
from sync_run import trial
from transfer_game import GAMES, build
from transfer_report import check
from transfer_scores import report


GAMES_COMPARE={'D':GAMES['D'],'C':GAMES['C'],'A':GAMES_TRAIN['A'],'A2':GAMES_TRAIN['A']}
BUDGET={'D':8.,'C':10.5,'A':24.,'A2':24.}
ARMS={'all':'seed3+shallow','centered':'seed3+shallow+centered','later':'seed3+shallow+return_only'}
FRESH={'C':(9203,9213),'A2':(9311,9321)}


def modes(code):
    return ('all','centered') if code=='A2' else tuple(ARMS)


def compare(folder,first,step):
    file=folder/'pf-initial.json'
    with TemporaryDirectory(dir=folder) as tmp:
        dest=Path(tmp)/'rebuild.json'
        proof=replace(folder/'pf-clock.json',first,step,dest)
        other=load(dest)
    delta=0.
    for a,b in zip(load(file)['nodes'],other['nodes'],strict=True):
        if any(a[k]!=b[k] for k in ('path','actions','actor')):
            raise ValueError('different menu')
        p=np.asarray(a['probabilities'])
        if np.min(p)<=0 or not np.isfinite(p).all() or np.max(abs(p.sum(axis=1)-1))>1e-12:
            raise ValueError('invalid replacement')
        delta=max(delta,float(np.max(abs(p-np.asarray(b['probabilities'])))))
    if delta>1e-9:
        raise ValueError(f'sequence reconstruction mismatch: {delta}')
    lines=(folder/'stderr.log').read_text(encoding='utf-8').splitlines()
    seconds,=[float(x.split()[1]) for x in lines if x.startswith('INITIAL_REALIZATION ')]
    marked=[int(x.split()[1]) for x in lines if x.startswith('RETURN_ROWS ')]
    if marked and marked!=[proof['follow']]:
        raise ValueError('incorrect return mask')
    return dict(seconds=seconds,python=proof['seconds'],max_error=delta,returns=proof['follow'],
                strategy=checksum(file),marked=marked)


def learn(binary,old,root,code,g):
    game=GAMES_COMPARE[code]
    original=old/({'C':'D','A2':'A'}.get(code,code))
    cfg=load(original/f'{g}-all'/'trial.json')
    seed=FRESH[code]['ab'.index(g)] if code in FRESH else cfg['seed']
    steps=cfg['steps']
    budget=BUDGET[code]
    os.environ['SYNC_PLANES']='1'
    os.environ['SYNC_INITIAL']='1'
    record=dict(seed=seed,steps=steps,binary=checksum(binary),budget=budget,runs={})
    for mode in modes(code) if g=='a' else reversed(modes(code)):
        name=f'{g}-{mode}'
        r=trial(binary,root,name,game.seats,steps,cfg['boards'],cfg['eval_boards'],cfg['first'],seed,
                cfg['window'],'single',arm=ARMS[mode],seconds=budget,eval_seed=cfg['eval_seed'],
                make_fixture=fixture if game.seats==4 else partial(build,game=game))
        folder=root/name
        if code=='A2' and inputs(folder)!=inputs(original/f'{g}-all'):
            raise ValueError('different game for replication')
        if mode!='later' and code not in FRESH:
            ref=original/name
            if endpoint(folder,r)!=endpoint(ref,load(ref/'trial.json')):
                raise ValueError('changed existing training or endpoint')
        if record.setdefault('prefix',r['prefix'])!=r['prefix'] or record.setdefault('config',r['config'])!=r['config']:
            raise ValueError('different prefixes or games')
        t=measure(folder,r,budget)
        proof=compare(folder,folder/f"prefix-{cfg['first']}.json",t['step'])
        if bool(proof['marked'])!=(mode=='later'):
            raise ValueError('wrong update rule')
        used=t['seconds']+(0. if mode=='all' else proof['seconds'])
        record['runs'][mode]=dict(**t,correction=proof,used=used,endpoint=checksum(folder/'pf-all.json'))
        print('SEQUENCE',code,name,t['step'],used,budget,proof,flush=True)
    write(root/f'{g}.json',record)


def grade(binary,cache,banks,root,code,tag):
    if (tag=='dense' and code not in ('A','A2')) or (code=='A2' and tag!='dense'):
        raise ValueError('wrong continuation for this case')
    bank=banks/(('dense4' if tag=='dense' else 'frozen4') if code in ('A','A2') else f'{code}/bank')
    source=load(bank/'trial.json')
    records=[load(root/f'{g}.json') for g in 'ab']
    if len({source['seed'],*(r['seed'] for r in records)})!=3 or records[0]['binary']!=records[1]['binary']:
        raise ValueError('unmatched learners')
    paths=[]
    fixed=[]
    for g,record in zip('ab',records,strict=True):
        fixed.append(root/f'{g}-all'/'pf-all.json')
        if checksum(fixed[-1])!=record['runs']['all']['endpoint']:
            raise ValueError('different fixed cohort')
        for mode in modes(code):
            t=record['runs'][mode]
            d=root/f'{g}-{mode}'
            f=d/('pf-clock.json' if mode=='all' else 'pf-initial.json')
            if inputs(d)!=inputs(bank) or checksum(f)!=(t if mode=='all' else t['correction'])['strategy']:
                raise ValueError('different training or PF file')
            paths.append(f)
    seed=65020 if code=='A2' else 64000+10*list(GAMES_COMPARE).index(code)+100*(tag=='dense')
    dest=root/tag
    scores=replay(binary,cache,bank,dest,paths,seed=seed)
    write(dest/'prices.json',scores)
    result=report(root,GAMES_COMPARE[code],scores,modes=modes(code),prices_dir=dest,fixed_paths=fixed)
    scores.pop('scores')
    fail={m:check(result,m) for m in modes(code)[1:]}
    for m,issues in fail.items():
        if any(r['runs'][m]['used']>r['budget'] for r in records):
            issues.append('時間超過')
    result.update(code=code,tag=tag,bank={**scores,'seed':source['seed']},training=records,fail=fail)
    write(root/f'{tag}.json',result)
    print('SEQUENCE_RESULT',code,tag,fail,result['summary'],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','banks','old','out'):
        p.add_argument(k,type=Path)
    p.add_argument('code',choices=GAMES_COMPARE)
    p.add_argument('tasks',nargs='+',choices=('a','b','base','dense'))
    a=p.parse_args()
    root=a.out/a.code
    root.mkdir(parents=True,exist_ok=True)
    for task in a.tasks:
        if task in ('a','b'):
            learn(a.binary,a.old,root,a.code,task)
        else:
            grade(a.binary,a.cache,a.banks,root,a.code,task)
