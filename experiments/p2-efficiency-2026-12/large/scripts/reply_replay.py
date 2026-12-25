"""Reprice joint counterfactual reply changes against independent saved continuations."""
import argparse
from pathlib import Path

import numpy as np

from bank_replay import replay
from ordered_train import GAMES_TRAIN,inputs,load,write
from reply_prior import apply,policies
from screen import checksum
from transfer_report import check
from transfer_scores import report


PLAN={'B':('B',70200),'D':('D',70210),'A':('A',70220),'X':('D',70230)}
MODES=('all','last')


def run(binary,cache,study,records,out,case):
    code,seed=PLAN[case]
    base=study/('study86' if code=='A' else 'study101')/code
    bank=study/('study37/dense4' if code=='A' else f'study69/{code}/bank')
    ref=records/(f'centered-{code}-base.json' if code=='A' else f'blind-train-{code}.json')
    bank_trial=load(bank/'trial.json')
    root=out/case
    root.mkdir(parents=True,exist_ok=True)
    mode='blinds' if case=='X' else 'all'
    fixed=[]
    files=[]
    revisions=[]
    seed_set={bank_trial['seed']}
    for g,t in zip('ab',load(ref)['training'],strict=True):
        src=base/f'{g}-{mode}'
        trial=load(src/'trial.json')
        ex=t['runs'][mode]
        target=root/f'{g}-last.json'
        key=(lambda a:a['sha256']['pf-all.json']) if code=='A' else (lambda a:a['endpoint'])
        fixed.append(base/f'{g}-all/pf-all.json')
        if (inputs(src)!=inputs(bank) or trial['seed']!=t['seed'] or t['steps']!=trial['steps']
                or key(t['runs']['all'])!=checksum(fixed[-1]) or trial['time']['seconds']!=ex['final']):
            raise ValueError('wrong control or time')
        meta=apply(src,'last',target)
        if meta['source']!=key(ex) or meta['source']==meta['after']:
            raise ValueError('different training profile or inactive intervention')
        if code!='A':
            if meta['after']!=checksum(out/'fresh'/code/f'{g}-{mode}-last.json'):
                raise ValueError('not the screened strategy')
        else:
            # All first decisions must stay byte-for-byte equal at the float level.
            original=policies(src/'pf-all.json')
            edited=policies(target)
            seen={}
            for n in sorted(load(target)['nodes'],key=lambda x:len(x['path'])):
                path=tuple(n['path'])
                actor=n['actor']
                if not any(seen.get(path[:j])==actor for j in range(len(path))):
                    if not np.array_equal(original[path],edited[path]):
                        raise ValueError('changed first move')
                seen[path]=actor
        files.extend([src/'pf-all.json',target])
        seed_set.add(t['seed'])
        revisions.append(dict(**meta,learner=t['seed'],steps=t['steps'],training=ex['final'],fixed=key(t['runs']['all'])))
    if len(seed_set)!=3:
        raise ValueError('training overlaps bank')
    dest=root/'prices'
    data=replay(binary,cache,bank,dest,files,seed=seed)
    write(root/'prices.json',data)
    scores=report(root,GAMES_TRAIN[code],data,modes=MODES,prices_dir=dest,fixed_paths=fixed)
    data.pop('scores')
    scores.update(case=case,code=code,source=checksum(ref),bank={**data,'seed':bank_trial['seed']},training=revisions,
                  fail=check(scores,'last'))
    write(root/'result.json',scores)
    print('REPLY_REPLAY',case,scores['fail'],scores['summary'],flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records','out'):
        parser.add_argument(k,type=Path)
    parser.add_argument('case',choices=PLAN)
    run(**vars(parser.parse_args()))
