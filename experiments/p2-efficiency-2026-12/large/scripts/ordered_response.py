"""Decompose the effect of later, uncontested BB defence on independently priced PF profiles."""
import argparse
from math import fsum, isclose
from pathlib import Path
from statistics import mean
from time import perf_counter
import json

from bank_replay import replay
from compare import COMBOS
from ordered_train import GAMES_TRAIN, load, write
from screen import checksum
from transfer_scores import report


MODES = ('only','rest','blend')
FIELDS = ('conv','held','absolute','signed','bias','worst','other_abs','other_bias')


def swap(early,late,game,root,g):
    opening=f'raise-to:{game.opening}'
    paths={tuple(['fold']*i+[opening]+['fold']*(game.seats-i-2)) for i in range(game.seats-1)}
    start=perf_counter()
    a,b=load(early),load(late)
    targets={}
    swaps=[]
    for x,y in zip(a['nodes'],b['nodes'],strict=True):
        if any(x[k]!=y[k] for k in ('actor','actions','path')):
            raise ValueError('different PF tree')
        if tuple(x['path']) not in paths:
            continue
        if x['actor']!=2 or x['actions'][0]!='fold' or len(x['actions'])<2:
            raise ValueError('not BB facing a single RFI')
        p,q=x['probabilities'],y['probabilities']
        mixed=[[.25*u+.75*v for u,v in zip(pa,pb,strict=True)] for pa,pb in zip(p,q,strict=True)]
        if any(not isclose(fsum(v),1,abs_tol=1e-12) or min(v)<0 for v in mixed):
            raise ValueError('invalid mixture')
        name='/'.join(x['path'])
        targets[name]=[fsum(c*r[0] for c,r in zip(COMBOS,probs,strict=True))/1326 for probs in (p,q,mixed)]
        swaps.append((x,y,p,q,mixed))
    if len(swaps)!=game.seats-1 or len(targets)!=len(swaps):
        raise ValueError('missing blind response')
    dest={m:root/f'{g}-{m}.json' for m in MODES}
    def dump(mode,pf):
        dest[mode].write_text(json.dumps(pf,allow_nan=False,separators=(',',':')),encoding='utf-8')
    for _,y,_,_,mixed in swaps:
        y['probabilities']=mixed
    dump('blend',b)
    seconds=perf_counter()-start
    for x,y,p,q,_ in swaps:
        x['probabilities'],y['probabilities']=q,p
    dump('only',a)
    dump('rest',b)
    return list(dest.values()),dict(seconds=seconds,fold=targets)


def attribute(paired):
    rows=[]
    for old,only,rest,new in zip(*(paired[k] for k in ('prior','only','rest','all')),strict=True):
        if len({(r['learner'],r['draw']) for r in (old,only,rest,new)})!=1:
            raise ValueError('unpaired samples')
        def effect(a,b,c,d):
            bb=((b-a)+(d-c))/2
            return [bb,d-a-bb]
        def compute(key,seat=None):
            return effect(*(r[key] if seat is None else r['seat'][seat][key] for r in (old,only,rest,new)))
        rows.append(dict(learner=old['learner'],draw=old['draw'],
                         seat={s:{k:compute(k,s) for k in ('absolute','signed')} for s in old['seat']},
                         **{k:compute(k) for k in ('conv','held','absolute','signed','bias')}))
    return rows


def run(binary,cache,banks,early,late,out,code,tag):
    root=out/code
    root.mkdir(parents=True,exist_ok=True)
    src=late/code/f'{tag}.json'
    old=load(src)
    bank=old['bank']
    folder=banks/('' if code=='A' else code)/bank['bank']
    if checksum(binary)!=bank['binary'] or any(checksum(folder/f)!=h for f,h in bank['sha256'].items()):
        raise ValueError('different continuation or evaluator')
    paths=[]
    fixed=[]
    changes=[]
    for i,g in enumerate('ab'):
        a=early/code/f'{g}-all'/'pf-all.json'
        b=late/code/g/'pf-clock.json'
        if [checksum(a),checksum(b)]!=bank['profiles'][2*i:2*i+2]:
            raise ValueError('different inputs')
        p,rec=swap(a,b,GAMES_TRAIN[code],root,g)
        fixed.append(a)
        paths.extend(p)
        changes.append(rec)
    dest=root/tag
    scores=replay(binary,cache,folder,dest,paths,seed=bank['eval_seed'])
    write(dest/'prices.json',scores)
    if any(scores[k]!=bank[k] for k in ('threads','eval_boards','binary','sha256','eval_seed')):
        raise ValueError('unmatched grading')
    d=report(root,GAMES_TRAIN[code],scores,modes=MODES,prices_dir=dest,fixed_paths=fixed)
    scores.pop('scores')
    for group in ('summary','paired'):
        d[group].update(prior=old[group]['all'],all=old[group]['expand'])
    for k,rows in d['paired'].items():
        for ref,x in zip(d['paired']['prior'],rows,strict=True):
            for v in (x,x['other']):
                v['seat']={str(s):row for s,row in v['seat'].items()}
            for u,v in ((ref,x),(ref['other'],x['other'])):
                if {s:(r['classes'],r['weight']) for s,r in u['seat'].items()}!={s:(r['classes'],r['weight']) for s,r in v['seat'].items()}:
                    raise ValueError('different fixed hands')
    d.update(code=code,tag=tag,source=checksum(src),bank=scores,changes=changes,attribution=attribute(d['paired']))
    write(root/f'{tag}.json',d)
    for mode in ('prior','only','rest','all','blend'):
        print(code,mode,[round(d['summary'][mode][k],5) for k in FIELDS],flush=True)
    print('BB_EFFECT',code,tag,[(k,round(mean(r[k][0] for r in d['attribution']),5)) for k in ('conv','absolute','signed','bias')],flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('binary','cache','banks','early','late','out'):
        p.add_argument(k,type=Path)
    p.add_argument('code',choices=('A','B'))
    p.add_argument('tag',choices=('base','dense'))
    run(**vars(p.parse_args()))
