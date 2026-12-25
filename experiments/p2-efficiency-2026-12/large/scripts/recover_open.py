"""Counterfactual PF recovery after Open. Select on one draw, play on the other."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

import numpy as np

from bank_replay import replay
from ordered_train import GAMES_TRAIN, load, write
from screen import checksum
from sync_report import rows
from transfer_scores import cohort, measure


def read_pair(folder,original,idx,seed):
    books=[]
    for draw in (seed,seed+1):
        name=f'control{idx}-all-{draw}.jsonl.zst'
        book={tuple(r['path']):r for r in rows(folder/name)}
        for ref in rows(original/name):
            r=book[tuple(ref['path'])]
            if any(v!=r[k] for k,v in ref.items()):
                raise ValueError('not the same action prices or strategies')
        books.append(book)
    if books[0].keys()!=books[1].keys():
        raise ValueError('unmatched histories')
    return books


def solve(books,seat,fixed):
    # Each subtree returns improvement over the stored policy, not total utility.
    # Action mass includes the hand prior, but not own realization.
    out=None
    def visit(path):
        nonlocal out
        r=books[0].get(path)
        if r is None:
            return None
        s=books[1][path]
        if any(r[k]!=s[k] for k in ('path','actor','actions','mass','probabilities','reach')):
            raise ValueError('policies or reaches differ across draws')
        children=[visit(path+(a,)) for a in r['actions']]
        if r['actor']!=seat:
            parts=[v for v in children if v is not None]
            return sum(parts) if parts else None
        m=np.array(r['mass']).T
        p=np.array(r['probabilities'])
        # Columns 0/1 are in-sample optimizations. Columns 2/3 price the
        # same policies on the opposite sample, including all descendants.
        q=np.array([r['ev'],s['ev']],dtype=float)
        if q.shape!=(2,*m.shape) or not np.isfinite(q).all() or np.any(m<=0):
            raise ValueError(f'undefined price {path}')
        q=q[[0,1,1,0]]
        base=q*m
        old=(p*base).sum(axis=2)
        value=base.copy()
        mass=np.broadcast_to(m,value.shape).copy()
        for i,child in enumerate(children):
            if child is not None:
                value[:,:,i]+=child[0]
                mass[:,:,i]+=child[1]
        if np.any(mass<=0):
            raise ValueError('no continuation mass')
        if fixed and tuple(fixed[0])==path:
            if len(r['actions'])!=2 or r['actions'][0]!='fold' or children[0] is not None:
                raise ValueError('different RFI menu')
            w=fixed[1]
            ids=list(w)
            before=q[:,ids,1]-q[:,ids,0]
            frozen=(value[:,ids,1]-base[:,ids,1])/m[ids,1]+before
            after=value[:,ids,1]/mass[:,ids,1]-q[:,ids,0]
            out=(np.array(list(w.values())),before,frozen,after)
        best=np.argmax(value[:2],axis=2)
        act=best[[0,1,0,1],:,None]
        gain=np.take_along_axis(value,act,axis=2)[:,:,0]-old
        delta=np.take_along_axis(mass,act,axis=2)[:,:,0]-(p*m).sum(axis=1)
        return np.stack((gain,delta))
    gain=visit(())[0].sum(axis=1)
    if fixed and out is None:
        raise ValueError('missing opening')
    return gain,out


def metrics(parts):
    w,before,frozen,after=[np.concatenate(v,axis=-1) for v in zip(*parts,strict=True)]
    def avg(x):return float(np.average(x,axis=1,weights=w).mean())
    loss=avg(np.maximum(0,-before))
    result=dict(signed=avg(before),absolute=avg(abs(before)),negative=loss,negative_mass=avg(before<0))
    for key,sl in [('same',slice(0,2)),('cross',slice(2,4))]:
        cap=frozen[sl]
        actual=after[sl]
        result[key]=dict(signed=avg(actual),absolute=avg(abs(actual)),negative=avg(np.maximum(0,-actual)),
                         frozen_gain=avg(cap-before[sl]),frozen_negative=avg(np.maximum(0,-cap)),
                         flips=avg((before[sl]<0)&(actual>=0)))
    return result


def run(binary,cache,banks,history,source,out,code,study,task):
    root=source/code
    record=root/'base.json'
    ref=load(record)
    bank=ref['bank']
    game=GAMES_TRAIN[code]
    folder=banks/('frozen4' if code=='A' else f'{code}/bank')
    dest=out/study/code
    controls=[history/code/f'{g}-all'/'pf-all.json' for g in 'ab']
    modes=('all','expand') if study=='late' else ('all','centered')
    paths=[]
    for g,fixed in zip('ab',controls,strict=True):
        if study=='late':
            paths.extend([fixed,root/g/'pf-clock.json'])
        else:
            paths.extend(root/f'{g}-{m}'/'pf-clock.json' for m in modes)
    if [checksum(p) for p in paths]!=bank['profiles']:
        raise ValueError('changed profiles')
    if task=='replay':
        scores=replay(binary,cache,folder,dest,paths,seed=bank['eval_seed'])
        write(dest/'prices.json',scores)
    scores=load(dest/'prices.json')
    if any(scores[k]!=bank[k] for k in ('sha256','profiles','eval_seed','eval_boards','threads')):
        raise ValueError('different continuation or inputs')
    samples=[]
    for idx in range(4):
        learner,mode=idx//2,modes[idx%2]
        fixed=cohort(controls[learner],f'raise-to:{game.opening}')
        books=read_pair(dest,root/'base',idx,bank['eval_seed'])
        refs=ref['paired'][mode][2*learner:2*learner+2]
        for x,book in zip(refs,books,strict=True):
            prices={s:book[tuple(path)] for s,(path,_) in fixed.items()}
            if any(x[k]!=v for k,v in measure(prices,fixed).items() if k!='seat'):
                raise ValueError('different fixed cohort')
        checks=[]
        parts={}
        for seat in range(game.seats):
            gain,part=solve(books,seat,fixed.get(seat))
            expected=np.array([x['gains'][str(seat)] for x in refs])
            errors=abs(gain[:2]-expected)
            if errors.max()>1e-5 or np.any(gain[2:]>expected[::-1]+1e-5):
                raise ValueError(f'could not recover seat {seat} gains: {gain}, expected {expected}')
            checks.append(dict(seat=seat,expected=expected.tolist(),br=gain[:2].tolist(),cross=gain[2:].tolist()))
            if part is not None:
                parts[seat]=part
        row=metrics(parts.values())
        if abs(row['signed']-mean(r['signed'] for r in refs))>1e-10:
            raise ValueError('different gap')
        samples.append(dict(learner=learner,mode=mode,checks=checks,seat={s:metrics([p]) for s,p in parts.items()},**row))
        print('RECOVER',study,code,learner,mode,*(round(v,6) for v in (row['negative'],row['same']['negative'],row['cross']['negative'],row['cross']['frozen_gain'])),flush=True)
    write(dest/'result.json',dict(source=checksum(record),binary=scores['binary'],samples=samples,wall=scores['wall']))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','banks','history','source','out'):
        p.add_argument(k,type=Path)
    p.add_argument('code',choices=('A','B','D'))
    p.add_argument('study',choices=('late','centered'))
    p.add_argument('task',choices=('replay','score'))
    run(**vars(p.parse_args()))
