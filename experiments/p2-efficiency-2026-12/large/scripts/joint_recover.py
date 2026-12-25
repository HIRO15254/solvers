"""Reconstruct post-Open PF choices at the same continuation. Diagnose direction, never optimize against held-out prices."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

import numpy as np

from bank_replay import replay
from compare import CLASSES
from joint_export import PATHS,setup
from ordered_train import load,write
from recover_open import solve,metrics,read_pair
from screen import checksum
from transfer_scores import cohort


def groups(src,ref,i,game):
    g='ab'[i]
    docs={}
    for k,f in PATHS.items():
        path=src/g/f
        if checksum(path)!=ref['training'][i]['profiles'][k]:
            raise ValueError('different PF')
        docs[k]={tuple(r['path']):r for r in load(path)['nodes']}
    hands=cohort(src/g/PATHS['all'],f'raise-to:{game.opening}')
    n=ref['training'][i]['steps']
    ratio=n*(2*n+1)/(6*(n+1))
    out={}
    for seat,(path,w) in hands.items():
        gap={}
        for h in w:
            a,b,z=[docs[k][tuple(path)]['probabilities'][h][1] for k in PATHS]
            # At the player's first decision, own reach is one, independent of all prior folds.
            play=z+ratio*(z-a)
            if not -1e-10<=play<=1+1e-10:
                raise ValueError('not a quadratic average')
            gap[h]=dict(hand=CLASSES[h],seat=seat,weight=w[h],original=a,both=b,next=min(1.,max(0.,play)))
        out[seat]=gap
    return hands,out


def run(a,c,kind):
    orig=a.records/f'joint-export-{c}.json'
    ref=load(orig)
    swap=a.records/f'joint-swap-{c}.json'
    alt=load(swap)
    if alt['source']!=checksum(orig):
        raise ValueError('different reference')
    game,base,_=setup(a.study,c)
    src=a.direct/c
    root=a.out/c/kind
    seed=ref['bank']['eval_seed']
    panels=[]
    diffs=[]
    for i,g in enumerate('ab'):
        target=root/g
        target.mkdir(parents=True,exist_ok=True)
        if kind=='base':
            history=src/'prices'
            prior=ref['bank']
            record=ref
            bank=base
        else:
            history=a.swap/c/kind/'prices'
            record=alt['arms'][kind]
            bank=a.swap/c/kind/g/'bank'
            prior=record['audit'][i]['receipt']
        profiles=[src/g/PATHS['both']]
        if a.task=='replay':
            r=replay(a.binary,a.cache,bank,target/'raw',profiles,seed=seed)
            write(target/'prices.json',r)
        r=load(target/'prices.json')
        if (r['profiles']!=[ref['training'][i]['profiles']['both']] or r['binary']!=checksum(a.binary) or
                any(r[k]!=prior[k] for k in ('sha256','threads','eval_seed','eval_boards'))):
            raise ValueError('different continuation, code, or PF')
        for d in (seed,seed+1):
            name=target/f'control0-all-{d}.jsonl.zst'
            if not name.exists():
                name.hardlink_to(history/f'control{3*i+1}-all-{d}.jsonl.zst')
        books=read_pair(target/'raw',target,0,seed)
        fixed,hands=groups(src,ref,i,game)
        refs=sorted((p for p in record['paired']['both'] if p['learner']==i),key=lambda p:p['draw'])
        parts=[]
        rows=[]
        for s in range(game.seats):
            gain,part=solve(books,s,fixed.get(s))
            expected=np.array([x['gains'][str(s)] for x in refs])
            diff=float(np.max(abs(gain[:2]-expected)))
            if diff>1e-5 or np.any(gain[2:]>expected[::-1]+1e-5):
                raise ValueError(f'could not reproduce {s}: {gain} vs {expected}')
            diffs.append(diff)
            if part is None:
                continue
            parts.append(part)
            w,before,_,after=part
            for j,t in enumerate(hands[s].values()):
                if w[j]!=t['weight'] or not np.array_equal(before[:2,j],before[2:,j][::-1]):
                    raise ValueError('mismatched recovery order')
                rows.append(dict(t,price=before[:2,j].tolist(),best=after[:2,j].tolist(),cross=after[2:,j][::-1].tolist()))
        total=metrics(parts)
        if any(abs(total[k]-mean(t[k] for t in refs))>1e-10 for k in ('signed','absolute')):
            raise ValueError('different fixed hand weights')
        weights=np.array([t['weight'] for t in rows])
        proposal={}
        for k in ('both','next'):
            movement=np.array([t[k]-t['original'] for t in rows])
            proposal[k]={name:float(np.average(movement*np.array([mean(t[name]) for t in rows]),weights=weights))
                         for name in ('price','cross')}
        panels.append(dict(learner=i,summary=total,signals=proposal,rows=rows))
        print('OPEN_RECOVERY',c,kind,i,*[round(x,6) for x in (total['negative'],total['same']['negative'],total['cross']['negative'],proposal['both']['price'],proposal['next']['price'])],flush=True)
    write(root/'result.json',dict(case=c,kind=kind,reference=checksum(orig),peer=checksum(swap),binary=checksum(a.binary),error=max(diffs),panels=panels))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for f in ('binary','cache','study','direct','swap','records','out'):
        p.add_argument(f,type=Path)
    p.add_argument('task',choices=('replay','score'))
    p.add_argument('case',choices=('B','I','A'))
    p.add_argument('kinds',choices=('base','peer'),nargs='+')
    a=p.parse_args()
    for kind in a.kinds:
        run(a,a.case,kind)
