"""Compare final-regret decisions without any extra training accumulator to the three-way agreement rule."""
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
from reply_replay import PLAN
from screen import checksum
from sync_fixture import fixture
from sync_report import rows
from sync_run import trial
from transfer_game import GAMES,build
from transfer_report import check
from transfer_scores import report


FRESH={'C':70500,'E':70510,'V':70520}
CASES=('B','D','A',*FRESH)
REDUCED=('max','pure')
MODES=('all','four',*REDUCED)


def source(study,c):
    if c in 'AV':
        return GAMES_TRAIN['A'],study/('study86/A' if c=='A' else 'study89/A2'),study/'study37/dense4'
    return GAMES[c],study/(f'study69/{c}' if c in FRESH else f'study101/{c}'),study/f'study69/{c}/bank'


def propose(src,steps,dest,modes):
    f=src/'pf-all.json'
    pf=load(f)
    policy,weights,_=prepare(pf)
    observations={tuple(r['path']):r for r in rows(src/'training.jsonl.zst')}
    edits={}
    total=steps*(steps+1)*(2*steps+1)/6
    visited={}
    eligible={}
    for n in sorted(pf['nodes'],key=lambda n:len(n['path'])):
        key=tuple(n['path'])
        seen=visited[key[:-1]] if key else 0
        actor=1<<n['actor']
        visited[key]=seen|actor
        if seen&actor and len(n['actions'])>1 and sum(a.startswith('raise-to:') for a in key)<=2:
            eligible[key]=n
    for m,file in zip(modes,dest,strict=True):
        for key,n in eligible.items():
            p=policy[key]
            obs=observations[key]
            if obs['actor']!=n['actor'] or obs['actions']!=n['actions']:
                raise ValueError('different response menu')
            # Archives are only a source of the final solver state for the two reduced variants.
            r=np.array(obs['dcfr'])
            winner=r.argmax(axis=1)
            ok=(r==r.max(axis=1,keepdims=True)).sum(axis=1)==1
            if m=='pure':
                ok&=(r>0).sum(axis=1)==1
            elif m=='four':
                for k in ('all_regret','recent_regret'):
                    v=np.array(obs[k])
                    ok&=(v.argmax(axis=1)==winner)&((v==v.max(axis=1,keepdims=True)).sum(axis=1)==1)
            elif m!='max':
                raise ValueError('bad mode')
            idx,=np.nonzero(ok)
            mass=total*(weights[key]/COMBOS)
            share=4*steps**2/(mass[idx]+4*steps**2)
            q=p.copy()
            q[idx]*=1-share[:,None]
            q[idx,winner[idx]]+=share
            n['probabilities']=q.tolist()
        with TemporaryDirectory(dir=file.parent) as folder:
            path=Path(folder)/'unbalanced.json'
            path.write_text(json.dumps(pf,separators=(',',':'),allow_nan=False),encoding='utf-8')
            edits[m]=balance(f,path,file,False)
        out,_,_=prepare(load(file))
        for k in out:
            if k not in eligible and not np.array_equal(out[k],policy[k]):
                raise ValueError('changed first decision or ineligible response')
    return edits


def grade(binary,cache,study,records,root,c):
    game,src,bank=source(study,c)
    fresh=c in FRESH
    ref=records/(f'reply-match-{c}.json' if fresh else f'native-reply-{c}.json')
    old=load(ref)
    modes=MODES if fresh else REDUCED
    seed=FRESH[c] if fresh else PLAN[c][1]
    training=[]
    files=[]
    fixed=[]
    for g,t in zip('ab',old['training'],strict=True):
        folder=src/(g if c in 'CE' else f'{g}-all')
        cfg=load(folder/'trial.json')
        control=folder/'pf-all.json'
        check_ref=t['first'] if fresh else t['sha256']
        if (inputs(folder)!=inputs(bank) or cfg['steps']!=t['steps'] or cfg['seed']!=t['learner' if fresh else 'seed'] or
                checksum(control)!=check_ref['source' if fresh else 'pf-all.json'] or
                checksum(folder/'training.jsonl.zst')!=check_ref['train' if fresh else 'training.jsonl.zst']):
            raise ValueError('different training, rules or continuation')
        fixed.append(control)
        edits=modes[1:] if fresh else modes
        paths=[root/f'{g}-{m}.json' for m in edits]
        meta=propose(folder,cfg['steps'],paths,edits)
        if fresh:
            files.append(control)
        files.extend(paths)
        training.append(dict(seed=cfg['seed'],steps=cfg['steps'],source=checksum(control),
                             final_state=checksum(folder/'training.jsonl.zst'),edits=meta))
    if len({old['bank']['seed'],*(t['seed'] for t in training)})!=3:
        raise ValueError('same training and bank')
    data=replay(binary,cache,bank,root/'prices',files,seed=seed)
    if (any(data[k]!=old['bank'][k] for k in ('binary','sha256','eval_boards','threads')) or
            (abs(old['bank']['eval_seed']-seed)<2 if fresh else old['bank']['eval_seed']!=seed)):
        raise ValueError('unexpected comparison bank')
    write(root/'prices.json',data)
    d=report(root,game,data,modes=modes,prices_dir=root/'prices',fixed_paths=fixed)
    data.pop('scores')
    if not fresh:
        for k in ('paired','summary'):
            for m in ('all','four'):
                d[k][m]=old[k][m]
    d.update(case=c,training=training,source=checksum(ref),bank={**data,'seed':old['bank']['seed']},
             fail={m:check(d,m) for m in MODES[1:]})
    write(root/'result.json',d)
    print('REDUCED_SCORE',c,[round(d['summary'][m]['conv'],7) for m in MODES],d['fail'],flush=True)


def native(binary,study,root,c):
    game,src,_=source(study,c)
    if c in FRESH:
        raise ValueError('native check uses the original three training trees')
    old=src/'a-all'
    cfg=load(old/'trial.json')
    os.environ.update(SYNC_MATCH='1',SYNC_PLANES='1')
    os.environ.pop('SYNC_INITIAL',None)
    row=trial(binary,root,'native',game.seats,cfg['steps'],cfg['boards'],cfg['eval_boards'],cfg['first'],cfg['seed'],
              cfg['window'],'single',arm=cfg['arm'],eval_seed=cfg['eval_seed'],
              make_fixture=fixture if c=='A' else partial(build,game=game))
    folder=root/'native'
    proof=endpoint(old,cfg)
    del proof['sha256']['training.jsonl.zst']
    if (any(checksum(folder/k)!=v for k,v in proof['sha256'].items()) or (folder/'training.jsonl.zst').exists() or
            proof['scores']!=[{k:s['eval'][k] for k in ('nash_conv','held_nash_conv','seats')} for s in row['scores']]):
        raise ValueError('unexpected endpoint artifact or additional training history')
    scores=load(root/'result.json')
    result={}
    for m in REDUCED:
        expected=root/f'a-{m}.json'
        if checksum(expected)!=scores['training'][0]['edits'][m]['after']:
            raise ValueError('not the scored profile')
        f=folder/f'pf-match-{m}.json'
        out,_,_=prepare(load(f))
        other,_,_=prepare(load(expected))
        error=max(float(abs(out[k]-other[k]).max()) for k in other)
        lines=(folder/'stderr.log').read_text(encoding='utf-8').splitlines()
        _,_,n,t,w=next(s.split() for s in lines if s.startswith(f'MATCH_REPLY {m} '))
        if not (out.keys()==other.keys() and error<1e-10 and int(n)>0 and float(t)>0 and float(w)>0):
            raise ValueError('reference and native paths differ')
        result[m]=dict(error=error,after=checksum(f),seconds=float(t),save=float(w),count=int(n))
    write(root/'proof.json',dict(case=c,seed=cfg['seed'],binary=row['binary'],training=row['time']['seconds'],
                                 sha256=proof['sha256'],native=result,source=checksum(root/'result.json')))
    print('REDUCED_NATIVE',c,result,flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records','out'):
        p.add_argument(k,type=Path)
    p.add_argument('case',choices=CASES)
    p.add_argument('stage',choices=('grade','native'))
    a=p.parse_args()
    root=a.out/a.case
    root.mkdir(parents=True,exist_ok=True)
    if a.stage=='grade':
        grade(a.binary,a.cache,a.study,a.records,root,a.case)
    else:
        native(a.binary,a.study,root,a.case)
