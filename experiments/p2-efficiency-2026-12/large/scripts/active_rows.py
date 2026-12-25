"""Compare two real solves, retaining the original controls when the inputs match study 132."""
from argparse import ArgumentParser
from functools import partial
import json
import os
from pathlib import Path

from holdout_transfer import CASES
from ordered_train import endpoint,load,write
from screen import checksum
from sibling_bucket import make
from sync_run import trial


def fixture(*args,game,large):
    text=make(*args,game=game,levels=True)
    if large:
        text=text.replace('buckets = 4','buckets = 16').replace('flop_groups = "none"','flop_groups = "recommended"')
    return text


def pair(a):
    case,learner=a.case,a.learner
    directory=a.study/'study135'/case
    directory.mkdir(parents=True,exist_ok=True)
    game,_,_,_,_,start,draw=CASES['N'+case[1]]
    large=case.startswith('R')
    steps,boards=(8,32) if large else (12,6)
    seed=(start if not large else 13500+game.seats*100)+'ab'.index(learner)*10
    order=['full','subset'] if learner=='a' else ['subset','full']
    ref=None if large else load(a.records/f'sibling-bucket-{case}-{learner}.json')['proof']
    data=dict(case=case,learner=learner,order=order,seed=seed,eval_seed=draw,boards=boards,steps=steps,
              binary=checksum(a.binary),time={})
    for mode in order:
        name=f'{learner}-{mode}'
        folder=directory/name
        if not a.saved:
            os.environ.update(ACTIVE_ROWS=mode,SYNC_PLANES='1')
            for key in ('SYNC_MATCH','SYNC_INITIAL','SIBLING'):
                os.environ.pop(key,None)
            trial(a.binary,directory,name,game.seats,steps,boards,16,2,seed,steps//4,'single',eval_seed=draw,
                  make_fixture=partial(fixture,game=game,large=large))
        r=load(folder/'trial.json')
        if (r['binary']!=data['binary'] or r['config']!=checksum(folder/'input.toml') or
                (r['first'],r['steps'],r['boards'],r['seed'],r['eval_seed'],r['threads'],r['eval_boards'])
                !=(2,steps,boards,seed,draw,3,16)):
            raise ValueError('wrong run parameters')
        lines=(folder/'stderr.log').read_text(encoding='utf-8').splitlines()
        markers=[list(map(int,s.split()[1:])) for s in lines if s.startswith('ACTIVE_ROWS ')]
        if mode=='subset':
            (used,total),=markers
            if not 0<used<total:
                raise ValueError('no reduction')
            data['first_sparse']=[used,total]
        elif markers:
            raise ValueError('optimization active on control')
        proof=endpoint(folder,r)
        if ref is None:
            ref=proof
        if ref!=proof:
            raise ValueError((case,name,'changed result',[f for f,h in ref['sha256'].items() if h!=proof['sha256'][f]]))
        phases=[json.loads(s[6:]) for s in lines if s.startswith('PROBE ')][-2:]
        if [v['iteration'] for v in phases]!=[2,steps]:
            raise ValueError('missing training phase')
        data['time'][mode]=dict(hu=sum(v['timings']['postflop'] for v in phases),
                               train=r['prefix_seconds']+r['time']['seconds'],wall=r['wall'])
    data['proof']=ref
    write(a.records/f'active-rows-{case}-{learner}.json',data)
    print('ACTIVE_MATCH',case,learner,data['first_sparse'],data['time'],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for key in ('binary','study','records'):
        p.add_argument(key,type=Path)
    p.add_argument('case',choices=['P3','P4','R3','R4'])
    p.add_argument('learner',choices=['a','b'])
    p.add_argument('--saved',action='store_true')
    pair(p.parse_args())
