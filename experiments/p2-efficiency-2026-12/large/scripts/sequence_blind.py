"""Compare actual BB policy swaps with a genuinely fixed continuation counterfactual."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

import numpy as np

from bank_replay import replay
from ordered_train import load,write
from recover_open import read_pair,solve
from screen import checksum
from sequence_run import GAMES_COMPARE,modes
from transfer_scores import report


def swap(a,b,out,g):
    left,right=load(a),load(b)
    n=0
    for x,y in zip(left['nodes'],right['nodes'],strict=True):
        if any(x[k]!=y[k] for k in ('actor','path','actions')):
            raise ValueError('not the same menu')
        if x['actor']==2:
            x['probabilities'],y['probabilities']=y['probabilities'],x['probabilities']
            n+=1
    if not 0<n<len(left['nodes']):
        raise ValueError('no BB split')
    files=[out/f'{g}-{m}.json' for m in ('only','rest')]
    for path,pf in zip(files,(left,right),strict=True):
        path.write_text(json.dumps(pf,allow_nan=False,separators=(',',':')),encoding='utf-8')
    return files,n


def seat(prices,i,j):
    x=prices['scores'][2*i+j]
    if x['name']!=f'control{i}-all' or x['seed']!=prices['eval_seed']+j:
        raise ValueError('not paired')
    r,=[s for s in x['eval']['seats'] if s['seat']==2]
    if abs(r['value']+r['gain']-r['best_response'])>1e-10:
        raise ValueError('incorrect BR gain')
    return {k:r[k] for k in ('best_response','value','gain','held_gain')}


def _fixed(books,target,actor,expected):
    # Counterfactual action masses already include private-card and opponent
    # weights. Propagate only the proposed player's own sequence probability.
    total=np.zeros(2)
    def visit(path,reach):
        if path not in books[0]:
            return
        x=books[0][path]
        if x['actor']==actor:
            p=np.asarray(x['probabilities'])
            q=np.asarray(target[path]['probabilities'])
            m=np.asarray(x['mass']).T
            values=np.asarray([book[path]['ev'] for book in books])
            total[:]+=np.sum(values*m*(q-p)*reach[:,None],axis=(1,2))
        for i,action in enumerate(x['actions']):
            child=path+(action,)
            if child in books[0]:
                visit(child,reach*q[:,i] if x['actor']==actor else reach)
    if books[0].keys()!=target.keys():
        raise ValueError('different strategic histories')
    gains,_=solve(books,actor,None)
    visit((),np.ones(169))
    errors=np.abs(gains[:2]-expected)
    if errors.max()>1e-6 or not np.isfinite(total).all() or np.any(total>gains[:2]+1e-8):
        raise ValueError('fixed policy exceeded BR, or BR could not be reconstructed')
    return total,errors


def run(binary,mass,cache,banks,study,out,code,task):
    root=study/code
    source=root/'dense.json'
    ref=load(source)
    old=load(root/'dense'/'prices.json')
    bank=ref['bank']
    if any(old[k]!=v for k,v in bank.items() if k!='seed') or bank['bank']!='dense4':
        raise ValueError('wrong control prices')
    width=len(modes(code))
    dest=out/code
    dest.mkdir(parents=True,exist_ok=task!='replay')
    profiles=[]
    original=[]
    controls=[]
    counts=[]
    for i,g in enumerate('ab'):
        a=root/f'{g}-all'/'pf-clock.json'
        b=root/f'{g}-centered'/'pf-initial.json'
        c=root/f'{g}-all'/'pf-all.json'
        if ([checksum(a),checksum(b)]!=bank['profiles'][width*i:width*i+2]
                or checksum(c)!=ref['training'][i]['runs']['all']['endpoint']):
            raise ValueError('wrong PF')
        if task=='replay':
            files,n=swap(a,b,dest,g)
        else:
            files=[dest/f'{g}-{m}.json' for m in ('only','rest')]
            n=sum(r['actor']==2 for r in load(a)['nodes'])
        original.extend([a,b])
        controls.append(c)
        counts.append(n)
        profiles.extend(files)
    if counts[0]!=counts[1]:
        raise ValueError('different BB nodes')
    directory=dest/'replay'
    if task=='replay':
        prices=replay(binary,cache,banks/'dense4',directory,profiles,seed=bank['eval_seed'])
        write(directory/'prices.json',prices)
    prices=load(directory/'prices.json')
    if prices['profiles']!=[checksum(p) for p in profiles]:
        raise ValueError('wrong swaps')
    detailed=dest/'masses'
    all_paths=[root/f'{g}-{m}'/('pf-clock.json' if m=='all' else 'pf-initial.json')
               for g in 'ab' for m in modes(code)]
    if task!='score':
        full=replay(mass,cache,banks/'dense4',detailed,all_paths,seed=bank['eval_seed'])
        write(detailed/'prices.json',full)
    full=load(detailed/'prices.json')
    if (full['binary']!=checksum(mass) or any(full[k]!=bank[k] for k in ('threads','profiles','sha256','eval_seed','eval_boards'))
            or any(x['eval']['seats']!=y['eval']['seats'] for x,y in zip(old['scores'],full['scores'],strict=True))):
        raise ValueError('mass evaluator changed the original game or values')
    if any(bank[k]!=prices[k] for k in ('threads','binary','sha256','eval_seed','eval_boards')):
        raise ValueError('not matched')
    d=report(root,GAMES_COMPARE[code],prices,modes=('only','rest'),prices_dir=directory,fixed_paths=controls)
    effects=[]
    errors=[]
    for i in (0,1):
        frozen={}
        for direction in (0,1):
            idx=width*i+direction
            books=read_pair(detailed,root/'dense',idx,bank['eval_seed'])
            target={tuple(r['path']):r for r in load(original[2*i+1-direction])['nodes']}
            for actor in range(4):
                expected=np.array([ref['paired'][modes(code)[direction]][2*i+j]['gains'][str(actor)] for j in (0,1)])
                gain,err=_fixed(books,target,actor,expected)
                frozen[actor,direction]=(-gain if direction else gain)
                errors.extend(err.tolist())
        for j in (0,1):
            a=seat(old,width*i,j)
            b=seat(prices,2*i,j)
            c=seat(prices,2*i+1,j)
            e=seat(old,width*i+1,j)
            fixed={s:[float(frozen[s,h][j]) for h in (0,1)] for s in range(4)}
            own=-mean(fixed[2])
            repriced=((b['gain']-a['gain'])+(e['gain']-c['gain']))/2
            opp=((c['gain']-a['gain'])+(e['gain']-b['gain']))/2
            if abs(repriced+opp-e['gain']+a['gain'])>1e-10:
                raise ValueError('non-additive allocation')
            effects.append(dict(learner=i,draw=bank['eval_seed']+j,fixed=fixed,
                                own=own,repricing=repriced-own,opponents=opp,seats=[a,b,c,e]))
    prices.pop('scores')
    d.update(code=code,bank=prices,source=checksum(source),nodes=counts[0],effects=effects,
             mass_binary=full['binary'],checks=len(errors),max_error=max(errors))
    write(dest/'result.json',d)
    print('BLIND',code,counts[0],max(errors),{k:mean(x[k] for x in effects) for k in ('own','repricing','opponents')},flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for name in ('binary','mass','cache','banks','study','out'):
        p.add_argument(name,type=Path)
    p.add_argument('code',choices=('A','A2'))
    p.add_argument('task',choices=('replay','masses','score'))
    run(**vars(p.parse_args()))
