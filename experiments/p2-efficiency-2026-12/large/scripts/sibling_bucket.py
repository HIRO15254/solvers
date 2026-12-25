"""Replay each unadjusted holdout training seed with and without sibling percentile reuse."""
from argparse import ArgumentParser
from functools import partial
import json
import os
from pathlib import Path

from holdout_transfer import CASES
from ordered_train import endpoint,load,write
from screen import checksum
from sync_run import trial
from transfer_game import build


def make(*args,game,levels):
    text=build(*args,game=game)
    if not levels:
        return text
    return (text.replace('levels = 1','levels = 4').replace('low_spr_levels = "none"','low_spr_levels = "2.5:2"')
            .replace('hand = "none"','hand = "draws,pairs"').replace('opponent_levels = "none"','opponent_levels = "flop,turn,river"'))


def run(a,mode):
    c=a.case
    game,steps,first,boards,n,start,draw=CASES['N'+c[1]]
    levels=c.startswith('P')
    root=a.study/'study132'/c
    root.mkdir(exist_ok=True,parents=True)
    if levels:
        first,steps,boards,n=2,12,6,16
    i='ab'.index(a.learner)
    seed=start+i*10
    name=f'{a.learner}-{mode}'
    folder=root/name
    check=mode=='check'
    if not a.saved:
        os.environ.update(SYNC_PLANES='1',SIBLING=mode)
        for k in ('SYNC_MATCH','SYNC_INITIAL'):
            os.environ.pop(k,None)
        trial(a.binary,root,name,game.seats,4 if check else steps,2 if check else boards,16 if check else n,
              2 if check else first,seed,2 if check else steps//4,'single',eval_seed=draw,
              make_fixture=partial(make,game=game,levels=levels))
    r=load(folder/'trial.json')
    if (r['binary']!=checksum(a.binary) or r['config']!=checksum(folder/'input.toml') or r['seed']!=seed or
            r['steps']!=(4 if check else steps) or r['eval_seed']!=draw or r['threads']!=3):
        raise ValueError('stored case did not match the experiment')
    lines=(folder/'stderr.log').read_text(encoding='utf-8').splitlines()
    seen=[int(x.split()[-1]) for x in lines if x.startswith(f'SIBLING {int(levels)} ')]
    if check and not seen:
        raise ValueError('did not exercise expected sibling type')
    if not check and seen:
        raise ValueError('verification inside measured solve')
    q=[json.loads(s[6:]) for s in lines if s.startswith('PROBE ')][-2:]
    if [x['iteration'] for x in q]!=[r['first'],r['steps']]:
        raise ValueError('incorrect phase endpoints')
    tm=dict(hu=sum(x['timings']['postflop'] for x in q),train=r['prefix_seconds']+r['time']['seconds'],wall=r['wall'])
    proof=endpoint(folder,r)
    if not levels and not check:
        old=a.study/'study131'/c/a.learner
        ref=load(a.records/f'holdout-transfer-{c}.json')
        for f,digest in [('pf-original.json',ref['training'][i]['profiles']['all']),
                         ('frozen-tables.bin',ref['training'][i]['frozen']),
                         (f'prefix-{first}.json',ref['training'][i]['prefix'])]:
            if not digest==checksum(old/f)==proof['sha256']['pf-all.json' if f=='pf-original.json' else f]:
                raise ValueError(f'different original training: {f}')
    print('SIBLING_RESULT',c,name,tm,max(seen,default=0),flush=True)
    return dict(mode=mode,seed=seed,steps=r['steps'],boards=r['boards'],eval_boards=r['eval_boards'],eval_seed=draw,
                binary=r['binary'],time=tm,checked_at_least=max(seen,default=0),endpoint=proof)


def pair(a):
    c,g=a.case,a.learner
    order=('base','reuse') if g=='a' else ('reuse','base')
    rows=[run(a,name) for name in order]
    base,reuse=rows if g=='a' else rows[::-1]
    if base['endpoint']!=reuse['endpoint']:
        raise ValueError(('different solver output',[k for k,v in base['endpoint']['sha256'].items() if reuse['endpoint']['sha256'][k]!=v]))
    z=dict(case=c,learner=g,order=order,proof=base['endpoint'],time={x['mode']:x['time'] for x in rows},
           ratio={k:v/reuse['time'][k] for k,v in base['time'].items()},
           **{k:v for k,v in base.items() if k not in ('mode','time','endpoint','checked_at_least')})
    if c[0]=='N':
        ref=a.records/f'holdout-transfer-{c}.json'
        z.update(holdout=checksum(ref),independent=[t for t in load(ref)['paired']['all'] if t['learner']=='ab'.index(g)])
    write(a.records/f'sibling-bucket-{c}-{g}.json',z)
    print('SIBLING_MATCH',c,g,z['ratio'],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('case',choices=('N3','N4','P3','P4'))
    p.add_argument('learner',choices=('a','b'))
    p.add_argument('tasks',nargs='+',choices=('check','pair'))
    p.add_argument('--saved',action='store_true')
    a=p.parse_args()
    for t in a.tasks:
        if t=='check':
            z=run(a,'check')
            write(a.records/f'sibling-bucket-{a.case}-{a.learner}-check.json',z)
        else:
            pair(a)
