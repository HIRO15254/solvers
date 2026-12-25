"""Redistribute the same number of opening combos toward the next regret-matching strategy."""
from argparse import ArgumentParser
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from bank_replay import replay
from compare import COMBOS
from joint_export import PATHS,setup
from joint_swap import make_bank
from ordered_train import load,write
from pure_horizon import comparison
from screen import checksum
from sync_report import opener
from transfer_scores import report


MODES=(*PATHS,'directed')


def change(folder,target,training):
    files={k:folder/v for k,v in PATHS.items()}
    if {k:checksum(v) for k,v in files.items()}!=training['profiles']:
        raise ValueError('unmatched PF sources')
    start=perf_counter()
    orig,adjusted,following=map(load,files.values())
    ready=perf_counter()
    combos=np.asarray(COMBOS,dtype=float)
    n=training['steps']
    scale=n*(2*n+1)/(6*(n+1))
    moved=[]
    for a,b,z in zip(orig['nodes'],adjusted['nodes'],following['nodes'],strict=True):
        if not opener(b):
            continue
        if any(a[k]!=b[k] or a[k]!=z[k] for k in ('actor','path','actions')) or len(a['actions'])!=2 or a['actions'][0]!='fold':
            raise ValueError('different opening menus')
        p,q,r=(np.array(t['probabilities'])[:,1] for t in (a,b,z))
        proposal=r+scale*(r-p)
        if np.min(proposal)<-1e-10 or np.max(proposal)>1+1e-10:
            raise ValueError('incompatible averaging rule')
        amount=float(combos@np.maximum(q-p,0.))
        delta=proposal.clip(0.,1.)-p
        up=np.maximum(delta,0.)
        down=np.maximum(-delta,0.)
        plus,minus=float(combos@up),float(combos@down)
        if min(plus,minus)<amount or amount<=0.:
            raise ValueError('not enough opposite flows to match volume')
        shift=amount*(up/plus-down/minus)
        new=p+shift
        error=max(abs(float(combos@(new-p))),abs(float(combos@(q-p))),abs(float(combos@abs(shift))-2*amount))
        if error>1e-10 or not (np.all(new>0.) and np.all(new<1.)) or np.any(shift*delta<0):
            raise ValueError('volume, direction or support mismatch')
        b['probabilities']=np.column_stack((1-new,new)).tolist()
        moved.append(dict(seat=b['actor'],combos=amount,up=plus,down=minus,error=error,max_shift=float(np.max(abs(shift)))))
    done=perf_counter()
    if not moved:
        raise ValueError('no opening decision')
    target.write_text(json.dumps(adjusted,allow_nan=False,separators=(',',':')),encoding='utf-8')
    return dict(moved=moved,seconds=done-ready,wall=perf_counter()-start,after=checksum(target))


def run(a,c):
    game,external,_=setup(a.study,c)
    doc=a.records/f'joint-export-{c}.json'
    ref=load(doc)
    root=a.out/c
    root.mkdir(parents=True)
    changes=[]
    fixed=[]
    prices=root/'prices'
    prices.mkdir()
    for i,g in enumerate('ab'):
        src=a.direct/c/g
        target=root/f'{g}-directed.json'
        changes.append(change(src,target,ref['training'][i]))
        fixed.append(src/PATHS['all'])
    print('DIRECTION',c,[[round(m['combos'],3) for m in x['moved']] for x in changes],flush=True)
    # Use the peer for all four conditions and new price draws; first use of the peer for F.
    seed={'B':71200,'I':71210,'A':71220,'F':71230}[c]
    banks=[]
    scores=[]
    for i,g in enumerate('ab'):
        folder=root/g
        bank=folder/'bank'
        meta=make_bank(external,a.direct/c/'ba'[i],bank,ref['training'][1-i],ref['bank'],'peer')
        profiles=[*(a.direct/c/g/f for f in PATHS.values()),root/f'{g}-directed.json']
        t=replay(a.binary,a.cache,bank,folder/'scored',profiles,seed=seed)
        if (t['profiles']!=[*[ref['training'][i]['profiles'][k] for k in PATHS],changes[i]['after']] or
                any(t[k]!=ref['bank'][k] for k in ('binary','threads','eval_boards')) or
                len({seed,seed+1,meta['seed'],meta['peer_seed'],ref['training'][i]['seed']})!=5):
            raise ValueError('unmatched sources')
        write(folder/'scores.json',t)
        for row in t.pop('scores'):
            key=row['name']
            j=int(key.split('-')[0].removeprefix('control'))
            name=f'control{i*len(MODES)+j}-all'
            (prices/f"{name}-{row['seed']}.jsonl.zst").hardlink_to(folder/'scored'/f"{key}-{row['seed']}.jsonl.zst")
            scores.append(dict(row,name=name))
        banks.append(dict(manifest=meta,receipt=t))
    d=report(root,game,dict(scores=scores,eval_seed=seed),modes=MODES,prices_dir=prices,fixed_paths=fixed)
    d.update(case=c,source=checksum(doc),changes=changes,banks=banks,seed=seed,fail={k:comparison(d,k,'directed') for k in PATHS})
    write(root/'result.json',d)
    print('NEXT_DONE',c,[(k,round(x['conv'],6),round(x['absolute'],6),round(x['bias'],6)) for k,x in d['summary'].items()],d['fail'],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for name in ('binary','cache','study','direct','records','out'):
        p.add_argument(name,type=Path)
    p.add_argument('cases',nargs='+',choices=('B','I','A','F'))
    a=p.parse_args()
    for c in a.cases:
        run(a,c)
