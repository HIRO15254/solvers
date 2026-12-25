"""Complete the 24-board two-learner comparison with just one replay."""
from argparse import ArgumentParser
from pathlib import Path

from bank_replay import replay
from ordered_train import load,write
from screen import checksum
from six_effect import ESTIMATORS,parse,summarize
from transfer_scores import cohort


def control(a):
    files=[a.records/k for k in ('six-early.json','confirmed-rfi-G.json','six-effect.json')]
    first,scores,before=map(load,files)
    if first['reference']!=checksum(files[2]) or scores['reference']!=checksum(files[0]):
        raise ValueError('wrong origin')
    src=a.study/'study69/G'
    paths=[src/g/'pf-all.json' for g in 'ab']
    ref=dict(first['trial'],eval_seed=71510)
    if (checksum(a.binary)!=ref['binary'] or ref['eval_boards']!=24 or ref['seed']!=1623 or
            [t['seed'] for t in scores['training']]!=[1603,1613] or
            [checksum(f) for f in paths]!=[t['base'] for t in scores['training']]):
        raise ValueError('different setup')
    if a.task=='replay':
        data=replay(a.binary,a.cache,a.dense/'base/bank',a.out/'prices',[paths[1]],seed=71510)
        write(a.out/'prices.json',data)
    fixed=[cohort(p,'raise-to:3') for p in paths]
    paired=[dict(all=first['paired']['base'],both=first['paired']['both'])]
    other=parse(a.out/'prices',a.out/'prices.json',ref,fixed,1,{'all':checksum(paths[1])})
    other['both']=[{},{}]
    for k in ESTIMATORS:
        for j,row in enumerate(scores['methods'][k]['paired']['both'][2:]):
            if row['learner']!=1 or row['draw']!=71510+j:
                raise ValueError('different learner or draw')
            other['both'][j][k]=row
            old=other['all'][j][k]
            old['seat']={str(s):r for s,r in old['seat'].items()}
            if (old['seat'].keys()!=row['seat'].keys() or any(x[f]!=row['seat'][s][f] for s,x in old['seat'].items() for f in ('classes','weight'))):
                raise ValueError('different cohort')
    paired.append(other)
    summary={k:{m:summarize(paired,k,m) for m in ('all','both')} for k in ESTIMATORS}
    for k,t in summary.items():
        print('SIX_CONTROL',k,[[round(r[f],7) for f in ('conv','held','absolute','signed','bias','other_abs','other_bias','worst','outside')] for r in t.values()],flush=True)
    write(a.records/'six-control.json',dict(sources={p.name:checksum(p) for p in files},seeds=[71400,71510],data=paired,summary=summary))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for f in ('binary','cache','study','dense','records','out'):
        p.add_argument(f,type=Path)
    p.add_argument('task',choices=('score','replay'))
    control(p.parse_args())
