"""Use the same total unnetted pairwise flow as the per-action agreement gate."""
from argparse import ArgumentParser
import json
from pathlib import Path

from bank_replay import replay
from cross_pass import GAMES
from holdout_transfer import CASES
from joint_export import setup
from ordered_train import load,write
from policy_curve import prepare
from screen import checksum
from transfer_scores import report


def uniform(source,t,z,dest):
    pure=source/'pf-pure.json'
    full=source/'pf-both.json'
    if checksum(pure)!=z['pure'] or checksum(full)!=t['profiles']['both'] or not 0<z['fraction']<1:
        raise ValueError('wrong endpoints or scale')
    out=load(pure)
    before,w,_=prepare(out)
    after,_,_=prepare(load(full))
    for row in out['nodes']:
        k=tuple(row['path'])
        row['probabilities']=(before[k]+z['fraction']*(after[k]-before[k])).tolist()
    dest.write_text(json.dumps(out,allow_nan=False,separators=(',',':')),encoding='utf-8')
    p,_,_=prepare(load(dest))
    if max(float(abs(w[k]@(p[k]-before[k])).max()) for k in p)>1e-10:
        raise ValueError('action mass changed')
    return [pure,dest]


def evaluate(a,c):
    gate=load(a.records/f'cross-pass-{c}.json')
    old=load(a.records/'fixed-bank-cohorts.json')[c]
    if checksum(a.records/old['source'])!=gate['control']:
        raise ValueError('changed baseline')
    orig=load(a.records/old['source'])
    if c in CASES:
        source=a.study/'study131'/c
        game=CASES[c][0]
        bank=source/'bank'
    else:
        source=a.study/'study108'/c
        game,bank,_=setup(a.study,c)
    root=a.study/'study140'/c
    folder=root/'control'
    files=[]
    for g,t,z in zip('ab',orig['training'],gate['training'],strict=True):
        files.extend(uniform(source/g,t,z,root/f'{g}-uniform.json'))
    if not a.saved:
        write(root/'control.json',replay(a.binary,a.cache,bank,folder,files,seed=orig['bank']['eval_seed']))
    scores=load(root/'control.json')
    if (any(scores[k]!=gate['bank'][k] for k in ('sha256','binary','threads','eval_seed','eval_boards')) or
            scores['profiles']!=[checksum(f) for f in files] or checksum(bank/'pf-all.json')!=old['cohort']):
        raise ValueError('different controls')
    results=report(root,game,scores,modes=('pure','uniform'),prices_dir=folder,fixed_paths=[bank/'pf-all.json']*2)
    for k,v in results['paired'].items():
        for x,y in zip(v,gate['samples'],strict=True):
            if (x['learner']!=y['learner'] or x['draw']!=y['draw'] or
                    any(s['classes']!=y['seat'][str(i)]['classes'] for i,s in x['seat'].items())):
                raise ValueError('different fixed cohort')
    scores.pop('scores')
    write(a.records/f'cross-pass-controls-{c}.json',dict(case=c,bank=scores,gate=checksum(a.records/f'cross-pass-{c}.json'),**results))
    print('CROSS_CONTROL',c,[(k,*[round(v[k],6) for v in [results['summary']['pure'],results['summary']['uniform'],gate['averages']]])
                              for k in ('conv','held','absolute','signed','bias')],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('cases',nargs='+',choices=GAMES)
    p.add_argument('--saved',action='store_true')
    args=p.parse_args()
    for c in args.cases:
        evaluate(args,c)
