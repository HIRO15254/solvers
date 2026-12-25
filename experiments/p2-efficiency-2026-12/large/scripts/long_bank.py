"""Rebuild the 80-step independent pricing source with 240 steps and score the same four PF families."""
from argparse import ArgumentParser
from functools import partial
import os
from pathlib import Path

from joint_export import build,trial
from long_next import CASES,FILES,checksum,inputs,load,setup,write
from rebank import select


MODES=('all','following','full')
PERIODS=(80,240)


def strategies(study,c):
    return {(t,g,k):study/f'study{n}'/c/g/FILES[k] for t,n in zip(PERIODS,(150,151),strict=True)
            for g in 'ab' for k in MODES}


def train(a,c):
    game,old,_=setup(a.study,c)
    before=load(old/'trial.json')
    folder=a.study/'study152'/c
    bank=folder/'bank'
    evidence=load(a.records/f'ahead-flow-{c}.json')
    first=load(a.records/f'long-grade-{c}.json')
    prices=first['prices']
    if (prices['sha256']!=evidence['bank']['sha256'] or before['binary']!=checksum(a.binary) or
            before['steps']!=80 or before['arm']!='base' or before['mode']!='single' or
            before['seed'] in (prices['eval_seed'],prices['eval_seed']+1,*(t['seed'] for t in evidence['training']))):
        raise ValueError('mismatched continuation or evaluation')
    pf=strategies(a.study,c)
    for t,n in zip(PERIODS,('full','long'),strict=True):
        for g in 'ab':
            saved=load(a.records/f'{n}-next-{c}-{g}.json')
            for k in MODES:
                expected=saved['out'] if k=='full' and t==80 else saved['profiles'][k]
                if checksum(pf[t,g,k])!=expected:
                    raise ValueError('wrong PF export')
    if not a.saved:
        folder.mkdir(parents=True)
        for k in ('SYNC_INITIAL','SYNC_PLANES','SYNC_MATCH'):
            os.environ.pop(k,None)
        # The comparison exporters use a common draw. No postflop values enter PF training.
        compare=[]
        for i,p in enumerate(pf.values()):
            (folder/f'pf-{i}.json').hardlink_to(p)
            compare.append(('.',str(i)))
        trial(a.binary,folder,'bank',game.seats,240,before['boards'],before['eval_boards'],before['first'],
              before['seed'],before['window'],'single',arm='base',compare=compare,eval_seed=prices['eval_seed'],
              threads=before['threads'],make_fixture=partial(build,game=game))
    after=load(bank/'trial.json')
    if (inputs(old)!=inputs(bank) or after['steps']!=240 or after['eval_seed']!=prices['eval_seed'] or
            any(after[k]!=before[k] for k in ('boards','first','threads','seed','window','prefix','binary','arm','eval_boards','mode')) or
            checksum(bank/'frozen-tables.bin')!=prices['sha256']['frozen-tables.bin'] or
            checksum(bank/'hu-all.bin.zst')==prices['sha256']['hu-all.bin.zst'] or
            any(checksum(folder/f'pf-{i}.json')!=checksum(p) for i,p in enumerate(pf.values()))):
        raise ValueError('different prefix, fixed table or strategies')
    panels=[select(b,game) for b in (old,bank)]
    counts={s:[len(v) for v in sets]+[len(sets[0]&sets[1])] for s in set().union(*panels)
            for sets in [[set(p.get(s,([],{}))[1]) for p in panels]]}
    write(a.records/f'long-bank-{c}.json',dict(case=c,training=after['time'],wall=after['wall'],seed=after['seed'],
        start=after['prefix'],config=after['config'],binary=after['binary'],reference=checksum(a.records/f'long-grade-{c}.json'),
        steps=after['steps'],draw=after['eval_seed'],boards=after['eval_boards'],counts=counts,trial=checksum(bank/'trial.json'),
        hashes={k:checksum(bank/k) for k in ('pf-all.json','frozen-tables.bin','hu-all.bin.zst')},profiles=[checksum(p) for p in pf.values()]))
    print('LONG_BANK',c,counts,after['wall'],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('cases',nargs='+',choices=CASES)
    p.add_argument('--saved',action='store_true')
    a=p.parse_args()
    for c in a.cases:
        train(a,c)
