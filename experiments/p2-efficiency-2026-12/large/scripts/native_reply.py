"""Time the in-memory response adjustment separately from serialization. Compare all rows and replay."""
from argparse import ArgumentParser
from functools import partial
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from bank_replay import replay
from compare import COMBOS
from ordered_train import GAMES_TRAIN,endpoint,inputs,load,write
from policy_curve import prepare
from reply_match import balance
from reply_prior import policies
from reply_replay import PLAN
from screen import checksum
from sync_fixture import fixture
from sync_run import trial
from transfer_game import build
from transfer_report import check
from transfer_scores import report


CASES=('B','D','A')
MODES=('one','four')


def check_native(folder,study,c,g,steps,base):
    original=folder/'pf-all.json'
    pf=load(original)
    src,weights,_=prepare(pf)
    last=study/f'study102/{c}/{g}-last.json'
    if checksum(last)!=base['raw'] or checksum(original)!=base['source']:
        raise ValueError('different training data')
    proposal=load(last)
    # Independently scale the unconstrained probability changes by the ratio
    # of the two pseudocount shares, then rebalance the enlarged proposals.
    for node in proposal['nodes']:
        k=tuple(node['path'])
        mass=weights[k]/COMBOS*(steps*(steps+1)*(2*steps+1)/6)
        factor=4*(mass+steps**2)/(mass+4*steps**2)
        node['probabilities']=(src[k]+factor[:,None]*(np.asarray(node['probabilities'])-src[k])).tolist()
    results={}
    with TemporaryDirectory(dir=folder) as temp:
        raw=Path(temp)/'wide.json'
        raw.write_text(json.dumps(proposal,allow_nan=False,separators=(',',':')),encoding='utf-8')
        expected=Path(temp)/'wide-balanced.json'
        balance(original,raw,expected,False)
        standard=study/f'study103/{c}/{g}-matched.json'
        if checksum(standard)!=base['after']:
            raise ValueError('different matched strategy')
        lines=(folder/'stderr.log').read_text(encoding='utf-8').splitlines()
        for m,ref,label in ((1,standard,'one'),(4,expected,'four')):
            _,_,count,seconds,save=next(x.split() for x in lines if x.startswith(f'MATCH_REPLY {m} '))
            path=folder/f'pf-match-{m}.json'
            candidate=load(path)
            if any((r['actor'],r['actions'],r['path'])!=(s['actor'],s['actions'],s['path'])
                   for r,s in zip(pf['nodes'],candidate['nodes'],strict=True)):
                raise ValueError('different tree')
            q,_,_=prepare(candidate)
            other=policies(ref)
            error=max(float(np.max(abs(q[k]-other[k]))) for k in src)
            drift=max(float(np.max(abs(weights[k]@(q[k]-src[k])))) for k in src)
            if not 0<float(seconds) or not 0<float(save) or int(count)<=0 or error>1e-10 or drift>1e-10:
                raise ValueError((c,g,m,count,seconds,error,drift))
            results[label]=dict(count=int(count),seconds=float(seconds),save=float(save),max_error=error,
                                drift=drift,profile=checksum(path),nodes=len(q))
            print('NATIVE_MATCH',c,g,m,count,seconds,save,error,drift,flush=True)
    return results


def learn(binary,study,records,root,c,g):
    game=GAMES_TRAIN[c]
    old=study/('study86' if c=='A' else 'study101')/c/f'{g}-all'
    cfg=load(old/'trial.json')
    os.environ['SYNC_MATCH']='1'
    os.environ['SYNC_PLANES']='1'
    os.environ.pop('SYNC_INITIAL',None)
    row=trial(binary,root,g,game.seats,cfg['steps'],cfg['boards'],cfg['eval_boards'],cfg['first'],
              cfg['seed'],cfg['window'],'single',arm=cfg['arm'],eval_seed=cfg['eval_seed'],
              make_fixture=fixture if c=='A' else partial(build,game=game))
    folder=root/g
    proof=endpoint(folder,row)
    if proof!=endpoint(old,cfg):
        raise ValueError('changed training, HU, tables or action prices')
    prior=load(records/f'reply-match-{c}.json')['training']['ab'.index(g)]['matched']
    timed=check_native(folder,study,c,g,cfg['steps'],prior)
    write(root/f'{g}.json',dict(seed=row['seed'],steps=row['steps'],binary=row['binary'],training=row['time']['seconds'],
                                prefix=row['prefix_seconds'],sha256=proof['sha256'],timed=timed))


def grade(replayer,cache,study,records,root,c):
    bank=study/('study37/dense4' if c=='A' else f'study69/{c}/bank')
    src=records/f'reply-match-{c}.json'
    ref=load(src)
    prior=load(records/f'reply-{c}.json')
    training=[load(root/f'{g}.json') for g in 'ab']
    files=[]
    fixed=[]
    for g,t in zip('ab',training,strict=True):
        if inputs(root/g)!=inputs(bank) or t['binary']!=training[0]['binary']:
            raise ValueError('wrong evaluation or training tree')
        fixed.append(root/g/'pf-all.json')
        for mode,w in zip(MODES,(1,4),strict=True):
            f=root/g/f'pf-match-{w}.json'
            if checksum(f)!=t['timed'][mode]['profile']:
                raise ValueError('different input policy')
            files.append(f)
    data=replay(replayer,cache,bank,root/'prices',files,seed=PLAN[c][1])
    if any(data[k]!=ref['bank'][k] for k in ('sha256','binary','threads','eval_seed','eval_boards')):
        raise ValueError('changed independent prices')
    write(root/'prices.json',data)
    d=report(root,GAMES_TRAIN[c],data,modes=MODES,prices_dir=root/'prices',fixed_paths=fixed)
    data.pop('scores')
    for key in ('paired','summary'):
        d[key]['all']=ref[key]['all']
    error=max(abs(x[k]-y[k]) for x,y in zip(d['paired']['one'],ref['paired']['matched'],strict=True)
              for k in ('conv','held','signed','absolute','bias'))
    d.update(code=c,training=training,bank={**data,'seed':prior['bank']['seed']},source=checksum(src),
             price_difference=error,fail={m:check(d,m) for m in MODES})
    write(root/'result.json',d)
    print('NATIVE_SCORE',c,error,d['fail'],[d['summary'][k]['conv'] for k in ('all',*MODES)],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','replayer','cache','study','records','out'):
        p.add_argument(k,type=Path)
    p.add_argument('case',choices=CASES)
    p.add_argument('tasks',nargs='+',choices=('a','b','grade'))
    a=p.parse_args()
    root=a.out/a.case
    root.mkdir(parents=True,exist_ok=True)
    for task in a.tasks:
        if task=='grade':
            grade(a.replayer,a.cache,a.study,a.records,root,a.case)
        else:
            learn(a.binary,a.study,a.records,root,a.case,task)
