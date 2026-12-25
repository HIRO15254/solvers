"""Paired release binaries. The timed solve includes creation of the extra card codes."""
from argparse import ArgumentParser
from functools import partial
import json
import os
from pathlib import Path

from active_rows import fixture
from holdout_transfer import CASES
from ordered_train import endpoint,load,write
from screen import checksum
from sync_run import trial


def pair(a):
    case,learner=a.case,a.learner
    root=a.study/'study137'/case
    root.mkdir(parents=True,exist_ok=True)
    game,_,_,_,_,start,draw=CASES['N'+case[1]]
    large=case[0]=='R'
    steps,boards=(8,32) if large else (12,6)
    seed=(13500+game.seats*100 if large else start)+'ab'.index(learner)*10
    order=['base','packed'] if learner=='a' else ['packed','base']
    hashes={k:checksum(getattr(a,k)) for k in order}
    if hashes['base']==hashes['packed']:
        raise ValueError('expected different binaries')
    proof=None
    if case!='R4':
        previous=load(a.records/f'active-rows-{case}-{learner}.json')
        if previous['binary']!=hashes['base']:
            raise ValueError('wrong baseline')
        proof=previous['proof']
    data=dict(case=case,seed=seed,learner=learner,boards=boards,steps=steps,eval_seed=draw,order=order,binaries=hashes,time={})
    for k in order:
        name=f'{learner}-{k}'
        d=root/name
        if not a.saved:
            os.environ.update(SYNC_PLANES='1',ACTIVE_ROWS='full')
            for key in ('SYNC_MATCH','SYNC_INITIAL','SIBLING'):
                os.environ.pop(key,None)
            trial(getattr(a,k),root,name,game.seats,steps,boards,16,2,seed,steps//4,'single',eval_seed=draw,
                  make_fixture=partial(fixture,game=game,large=large))
        r=load(d/'trial.json')
        if (r['binary']!=hashes[k] or r['config']!=checksum(d/'input.toml') or
                (r['first'],r['steps'],r['boards'],r['seed'],r['eval_seed'],r['threads'],r['eval_boards'])
                !=(2,steps,boards,seed,draw,3,16)):
            raise ValueError('incorrect input')
        current=endpoint(d,r)
        if proof is None:
            proof=current
        if current!=proof:
            raise ValueError(('different endpoint',case,name,[f for f,h in current['sha256'].items() if proof['sha256'][f]!=h]))
        phases=[json.loads(s[6:]) for s in (d/'stderr.log').read_text(encoding='utf-8').splitlines() if s.startswith('PROBE ')][-2:]
        if [v['iteration'] for v in phases]!=[2,steps]:
            raise ValueError('incorrect stages')
        t={field:sum(v['timings'][field] for v in phases) for field in ('board_preparation','postflop','evaluation','t3')}
        data['time'][k]=dict(**t,training=r['prefix_seconds']+r['time']['seconds'],wall=r['wall'])
    write(a.records/f'packed-train-{case}-{learner}.json',dict(**data,proof=proof))
    print('PACKED_MATCH',case,learner,{k:round(100*(data['time']['packed'][k]/v-1),3) for k,v in data['time']['base'].items() if v},flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for key in ('base','packed','study','records'):
        p.add_argument(key,type=Path)
    p.add_argument('case',choices=['P3','P4','R3','R4'])
    p.add_argument('learner',choices=['a','b'])
    p.add_argument('--saved',action='store_true')
    pair(p.parse_args())
