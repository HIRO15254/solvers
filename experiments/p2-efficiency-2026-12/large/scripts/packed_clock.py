"""Count completed iterations under an identical second-pass budget; reprice only those PFs."""
from argparse import ArgumentParser
from functools import partial
import os
from pathlib import Path

from active_rows import fixture
from bank_replay import replay
from holdout_transfer import CASES
from ordered_train import endpoint,inputs,load,measure,write
from screen import checksum
from sync_run import trial
from transfer_scores import report


# Fixed before training. Each pair continues to a common iteration for byte comparison only.
PLANS={'R3':(15,32,13831,73830),'R4':(35,20,13841,73840)}
MODES=('base','packed')


def learn(a,g):
    case=a.case
    game=CASES['N'+case[1]][0]
    budget,steps,start,draw=PLANS[case]
    seed=start+'ab'.index(g)
    binaries={k:checksum(getattr(a,k)) for k in MODES}
    previous=load(a.records/f'packed-train-{case}-{g}.json')
    if previous['binaries']!=binaries:
        raise ValueError('not the validated solvers')
    data=dict(case=case,learner=g,seed=seed,binaries=binaries,budget=budget,steps=steps,runs={})
    proof=None
    for k in MODES if g=='a' else reversed(MODES):
        os.environ.update(ACTIVE_ROWS='full',SYNC_PLANES='1')
        for key in ('SYNC_MATCH','SYNC_INITIAL','SIBLING'):
            os.environ.pop(key,None)
        name=f'{g}-{k}'
        d=a.root/name
        r=trial(getattr(a,k),a.root,name,game.seats,steps,32,16,2,seed,4,'single',eval_seed=draw+4,
                seconds=budget,make_fixture=partial(fixture,game=game,large=True))
        data['runs'][k]=measure(d,r,budget)
        other=endpoint(d,r)
        if proof is not None and proof!=other:
            raise ValueError('same-iteration outputs changed')
        proof=other
    write(a.root/f'{g}.json',dict(**data,endpoint=proof))
    print('PACKED_CLOCK',case,g,[(k,v['step'],v['seconds'],v['next_seconds']) for k,v in data['runs'].items()],flush=True)


def grade(a):
    c=a.case
    key='N'+c[1]
    game=CASES[key][0]
    budget,steps,start,draw=PLANS[c]
    bank=a.study/'study131'/key/'bank'
    fixed=bank/'pf-all.json'
    source=load(bank/'trial.json')
    ref=load(a.records/f'packed-sign-{c}.json')
    if source['seed']!=ref['seed'] or checksum(fixed)!=ref['source'] or source['seed'] in (start,start+1):
        raise ValueError('not the independent reference cohort')
    profiles=[]
    training=[]
    for i,g in enumerate('ab'):
        t=load(a.root/f'{g}.json')
        if t['seed']!=start+i or t['steps']!=steps or t['budget']!=budget or t['binaries']!=load(a.records/f'packed-train-{c}-{g}.json')['binaries']:
            raise ValueError('wrong training schedule')
        training.append(t)
        for mode in MODES:
            d=a.root/f'{g}-{mode}'
            p=d/'pf-clock.json'
            if (t['runs'][mode]!=measure(d,load(d/'trial.json'),budget) or inputs(d)!=inputs(bank) or
                    t['endpoint']!=endpoint(d,load(d/'trial.json'))):
                raise ValueError('clock or control mismatch')
            profiles.append(p)
    dest=a.root/'prices'
    if not a.saved:
        if dest.exists():
            raise ValueError('new price directory required')
        scores=replay(a.replay,a.cache,bank,dest,profiles,seed=draw)
        write(dest/'prices.json',scores)
    scores=load(dest/'prices.json')
    if (scores['profiles']!=[checksum(f) for f in profiles] or scores['eval_seed']!=draw or scores['binary']!=checksum(a.replay)
            or any(checksum(bank/k)!=v for k,v in scores['sha256'].items())):
        raise ValueError('independent continuation or PF changed')
    result=report(a.root,game,scores,modes=MODES,prices_dir=dest,fixed_paths=[fixed,fixed])
    for left,right in zip(*(result['paired'][k] for k in MODES),strict=True):
        t=training[left['learner']]
        if t['runs']['base']['step']==t['runs']['packed']['step'] and (left!=right or t['runs']['base']['strategy']!=t['runs']['packed']['strategy']):
            raise ValueError('same iteration did not reproduce')
    scores.pop('scores')
    write(a.records/f'packed-clock-{c}.json',dict(case=c,training=training,bank=scores,**result))
    print('PACKED_GRADE',c,result['summary'],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('base','packed','replay','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('case',choices=PLANS)
    p.add_argument('tasks',nargs='+',choices=['a','b','grade'])
    p.add_argument('--saved',action='store_true')
    a=p.parse_args()
    a.root=a.study/'study138'/a.case
    a.root.mkdir(parents=True,exist_ok=True)
    for task in a.tasks:
        if task=='grade':
            grade(a)
        elif a.saved:
            raise ValueError('only grade --saved is supported')
        else:
            learn(a,task)
