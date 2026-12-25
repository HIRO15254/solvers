"""Test a prior pull only when the latest pure action conflicts with the recent regret difference."""
from argparse import ArgumentParser
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from bank_replay import replay
from compare import COMBOS,CLASSES
from joint_export import setup
from ordered_train import inputs,load,write
from policy_curve import transform
from pure_horizon import comparison
from reduced_reply import propose
from screen import checksum
from sync_report import rows,opener
from transfer_scores import report


DRAWS={'G':71400,'A':71520,'B':71530,'I':71540,'D':71550}


def change(src,both,target,trial):
    prefix=src/f"prefix-{trial['first']}.json"
    log=src/'training.jsonl.zst'
    if checksum(prefix)!=trial['prefix'] or trial['arm']!='seed3+shallow' or trial['steps']!=trial['window']*4:
        raise ValueError('changed training history')
    pf=load(both)
    prior={tuple(x['path']):x for x in load(prefix)['nodes'] if opener(x)}
    source={tuple(x['path']):x for x in rows(log) if opener(x)}
    if prior.keys()!=source.keys():
        raise ValueError('different initialization')
    start=perf_counter()
    n=trial['steps']
    share=4*n*n/(4*n*n+n*(n+1)*(2*n+1)/6)
    seats={}
    for r in pf['nodes']:
        if not opener(r):
            continue
        key=tuple(r['path'])
        old=prior[key]
        state=source[key]
        if any(r[k]!=x[k] for x in (old,state) for k in ('actor','actions')) or len(r['actions'])!=2 or r['actions'][0]!='fold':
            raise ValueError('different action layout')
        p=np.asarray(r['probabilities'])[:,1]
        q=np.asarray(old['probabilities'])[:,1]
        reg=np.asarray(state['dcfr'])
        d=np.diff(np.asarray(state['recent_regret']),axis=1)[:,0]
        gap=q-p
        take=((reg>0).sum(axis=1)==1)&((reg[:,1]-reg[:,0])*d<0)&(gap*d>0)
        shift=np.where(take,share*gap,0.)
        positive=negative=0.
        changed=[]
        for h in np.flatnonzero(take):
            f,o=r['probabilities'][h]
            pair=[f-float(shift[h]),o+float(shift[h])]
            if min(pair)<=0 or abs(sum(pair)-1)>1e-12:
                raise ValueError('invalid correction')
            r['probabilities'][h]=pair
            m=float(shift[h])*COMBOS[h]
            positive+=max(0.,m)
            negative+=max(0.,-m)
            changed.append(dict(hand=CLASSES[h],old=o,new=pair[1],initial=float(q[h]),late=float(d[h])))
        seats[r['actor']]=dict(up=positive,down=negative,changes=changed)
    seconds=perf_counter()-start
    if len(source)!=len(seats) or not any(x['changes'] for x in seats.values()):
        raise ValueError('no reversal or unmatched opening')
    target.write_text(json.dumps(pf,separators=(',',':'),allow_nan=False),encoding='utf-8')
    return dict(seed=trial['seed'],steps=n,share=share,seconds=seconds,history=checksum(log),prefix=checksum(prefix),
                base=checksum(src/'pf-all.json'),both=checksum(both),after=checksum(target),seats=seats)


def run(a):
    c=a.case
    root=a.out/c
    root.mkdir(parents=True,exist_ok=True)
    if c=='G':
        src=a.study/'study69/G'
        folder=root/a.g
        folder.mkdir()
        bank=a.dense/'base/bank'
        prior=load(a.records/'six-effect.json')
        rows0=prior['training']['ab'.index(a.g)]
        both=a.six/a.g/'both.json'
        if checksum(both)!=rows0['both'] or checksum(src/a.g/'pf-all.json')!=rows0['base']:
            raise ValueError('changed source')
        meta=change(src/a.g,both,folder/'confirmed.json',load(src/a.g/'trial.json'))
        files=[folder/'confirmed.json'] if a.g=='a' else [both,folder/'confirmed.json']
        seed=DRAWS[c] if a.g=='a' else 71510
        write(folder/'training.json',meta)
        print('CONFIRMED',c,a.g,[(s,len(t['changes']),round(t['up']-t['down'],4)) for s,t in meta['seats'].items()],flush=True)
        r=replay(a.binary,a.cache,bank,folder/'prices',files,seed=seed)
        if any(r[k]!=load(a.records/'six-early.json')['trial'][k] for k in ('binary','sha256','threads','eval_boards')):
            raise ValueError('different six-seat evaluation')
        write(folder/'prices.json',r)
        print('SIX_CONFIRMED',a.g,[s['eval']['nash_conv']/6 for s in r['scores']],flush=True)
        return
    game,bank,_=setup(a.study,c)
    files=[]
    history=[]
    fixed=[]
    for g in 'ab':
        folder=a.study/('study86/A/'+g+'-all' if c=='A' else f'study69/{c}/{g}')
        cfg=load(folder/'trial.json')
        if inputs(folder)!=inputs(bank) or cfg['seed']==load(bank/'trial.json')['seed']:
            raise ValueError('incompatible validation')
        pure=root/f'{g}-pure.json'
        both=root/f'{g}-both.json'
        confirmed=root/f'{g}-confirmed.json'
        propose(folder,cfg['steps'],[pure],['pure'])
        pf=load(pure)
        transform(pf,'redistribute')
        both.write_text(json.dumps(pf,separators=(',',':'),allow_nan=False),encoding='utf-8')
        meta=change(folder,both,confirmed,cfg)
        print('CONFIRMED',c,g,[(s,len(t['changes']),round(t['up']-t['down'],4)) for s,t in meta['seats'].items()],flush=True)
        history.append(meta)
        files.extend((both,confirmed))
        fixed.append(folder/'pf-all.json')
    r=replay(a.binary,a.cache,bank,root/'prices',files,seed=DRAWS[c])
    write(root/'prices.json',r)
    d=report(root,game,r,modes=('both','confirmed'),prices_dir=root/'prices',fixed_paths=fixed)
    r.pop('scores')
    d.update(case=c,training=history,bank={**r,'seed':load(bank/'trial.json')['seed']},fail=comparison(d,'both','confirmed'))
    write(root/'result.json',d)
    print('THREE_FOUR_CONFIRMED',c,d['fail'],[(x['conv'],x['absolute'],x['bias']) for x in d['summary'].values()],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for name in ('binary','cache','study','records','six','dense','out'):
        p.add_argument(name,type=Path)
    p.add_argument('case',choices=DRAWS)
    p.add_argument('g',choices='ab',nargs='?')
    a=p.parse_args()
    if (a.case=='G')!=(a.g is not None):
        p.error('G requires a learner, other cases run both')
    run(a)
