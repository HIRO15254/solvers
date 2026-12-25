"""Replace one uniform PF continuation sample, not the first decision, in sequence form."""
import argparse
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from bank_replay import replay
from centered_run import ARMS
from ordered_train import GAMES_TRAIN, load, write
from screen import checksum
from transfer_loss import price_rows
from transfer_scores import cohort, report


def replace(source,prior,steps,target):
    start=perf_counter()
    pf=load(source)
    initial=load(prior)
    nodes={tuple(r['path']):(r,u) for r,u in zip(pf['nodes'],initial['nodes'],strict=True)}
    total=steps*(steps+1)*(2*steps+1)/6
    first=follow=only=0
    residual=drift=0.
    # For each player carry the average sequence mass (in sum-of-squares units),
    # uniform first sequence mass, and proposed first sequence mass independently.
    chain={}
    def walk(path):
        nonlocal first,follow,only,residual,drift
        if path not in nodes:
            return
        r,u=nodes[path]
        if any(r[k]!=u[k] for k in ('path','actor','actions')):
            raise ValueError('game mismatch')
        seat=r['actor']
        act=r['actions']
        p=np.array(r['probabilities'])
        n=len(act)
        parent=chain.get(seat)
        if parent is None:
            first+=1
            base=total*p
            old=1/n
            new=np.full_like(p,old)
        else:
            follow+=1
            mass,uniform,substitute=parent
            base=mass[:,None]*p
            old=uniform/n
            new=substitute[:,None]*np.array(u['probabilities'])
            if not np.all(new>0):
                raise ValueError('prior not from a full-support initialization')
            rest=base-old
            residual=min(residual,float(rest.min()))
            if residual < -1e-10:
                raise ValueError('uniform start or quadratic weights not recoverable')
            only+=int(np.count_nonzero(np.abs(mass-uniform)<1e-12))
            adjusted=np.maximum(rest,0)+new
            denom=adjusted.sum(axis=1)
            q=adjusted/denom[:,None]
            drift=max(drift,float(np.max(np.abs((denom-(mass-uniform+substitute))/np.maximum(mass,1)))))
            if drift>1e-10 or not np.all(np.isfinite(q)) or np.max(abs(q.sum(axis=1)-1))>1e-12:
                raise ValueError('broken realization flow')
            r['probabilities']=q.tolist()
        for j,a in enumerate(act):
            key=path+(a,)
            if key in nodes:
                chain[seat]=(base[:,j],old,new[:,j])
                walk(key)
        if parent is None:
            del chain[seat]
        else:
            chain[seat]=parent
    walk(())
    if first+follow!=len(pf['nodes']) or not follow:
        raise ValueError('incomplete tree')
    target.write_text(json.dumps(pf,allow_nan=False,separators=(',',':')),encoding='utf-8')
    return dict(seconds=perf_counter()-start,first=first,follow=follow,initial_only=only,
                minimum=residual,drift=drift,steps=steps,source=checksum(source),prior=checksum(prior),after=checksum(target))


def local(prices,hands):
    loss=played=weight=0.
    for seat,(_,w) in hands.items():
        r=prices[seat]
        for i,m in w.items():
            d=r['ev'][i][1]-r['ev'][i][0]
            p=r['probabilities'][i][1]
            loss+=m*(max(d,0.)-p*d)
            played+=m*p*max(0.,-d)
            weight+=m
    return dict(loss=loss/weight,open_loss=played/weight)


def run(binary,cache,banks,history,source,out,code,task):
    src=source/code
    dest=out/code
    dest.mkdir(parents=True,exist_ok=True)
    ref=load(src/'base.json')
    game=GAMES_TRAIN[code]
    bank=banks/('frozen4' if code=='A' else f'{code}/bank')
    if checksum(binary)!=ref['bank']['binary'] or any(checksum(bank/f)!=v for f,v in ref['bank']['sha256'].items()):
        raise ValueError('different replay or bank')
    fixed=[]
    paths=[]
    edits=[]
    for g,t in zip('ab',ref['training'],strict=True):
        control=history/code/f'{g}-all'/'pf-all.json'
        if checksum(control)!=t['runs']['all']['sha256']['pf-all.json']:
            raise ValueError('changed reference')
        fixed.append(control)
        for mode in ARMS:
            folder=src/f'{g}-{mode}'
            r=t['runs'][mode]
            trial=load(folder/'trial.json')
            prior=folder/f"prefix-{trial['first']}.json"
            path=folder/'pf-clock.json'
            if (r['arm']!=ARMS[mode] or trial['arm']!=r['arm'] or checksum(path)!=r['strategy']
                    or checksum(prior)!=r['sha256'][prior.name]):
                raise ValueError('changed learner')
            target=dest/f'{g}-{mode}.json'
            edits.append(replace(path,prior,r['step'],target))
            paths.append(target)
    folder=dest/'base'
    seed=ref['bank']['eval_seed']
    if task=='replay':
        scores=replay(binary,cache,bank,folder,paths,seed=seed)
        write(folder/'prices.json',scores)
    scores=load(folder/'prices.json')
    if scores['profiles']!=[x['after'] for x in edits] or any(scores[k]!=ref['bank'][k] for k in ('sha256','eval_seed','eval_boards','binary','threads')):
        raise ValueError('unmatched samples')
    d=report(dest,game,scores,modes=tuple(ARMS),prices_dir=folder,fixed_paths=fixed)
    scores.pop('scores')
    measures=[]
    for i,control in enumerate(fixed):
        hands=cohort(control,f'raise-to:{game.opening}')
        for j,mode in enumerate(ARMS):
            for draw in (seed,seed+1):
                name=f'control{2*i+j}-all-{draw}.jsonl.zst'
                a=price_rows(src/'base'/name)
                b=price_rows(folder/name)
                if any(a[k]['probabilities']!=b[k]['probabilities'] for k in a):
                    raise ValueError('RFI changed')
                measures.append(dict(learner=i,draw=draw,mode=mode,before=local(a,hands),after=local(b,hands)))
    d.update(source=checksum(src/'base.json'),code=code,bank=scores,changes=edits,local=measures)
    write(dest/'result.json',d)
    for mode in ARMS:
        print('FOLLOW',code,mode,[round(d['summary'][mode][k]-v,7) for k,v in ref['summary'][mode].items()],flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('binary','cache','banks','history','source','out'):
        p.add_argument(k,type=Path)
    p.add_argument('code',choices=('A','B','D'))
    p.add_argument('task',choices=('replay','score'))
    run(**vars(p.parse_args()))
