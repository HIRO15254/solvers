"""Measure BB-only changes as increments, not as gains inherited from PF lookahead."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from closing_live import ARMS, CASES, PERIODS, audit, checksum, load, setup, strategies, write
from closing_shape_grade import compact, delta, price_rows, score
from closing_support import verify
from long_bank import MODES, select
from transfer_scores import cohort


def collect(a,c):
    root=a.study/f'study207/{c}'
    game,_,_=setup(a.study,c)
    bank=a.study/f'study152/{c}/bank'
    control=load(bank/'trial.json')
    reference=load(a.records/f'long-cross-{c}.json')['matrix']['240']['240']
    paths=strategies(a.study,c)
    prices=load(root/'prices.json')
    meta=load(a.records/f'long-bank-{c}.json')
    if (meta['trial']!=checksum(bank/'trial.json') or meta['profiles']!=[checksum(f) for f in paths.values()] or
            prices['profiles']!=[checksum(root/f'{t}-{g}-{tag}.json') for t in PERIODS for g in 'ab' for tag in ARMS]+[checksum(paths[240,'a','all'])]):
        raise ValueError('wrong controls or reports')
    training=load(root/'training.json')
    fixed=select(bank,game)
    for u,t in enumerate(PERIODS):
        for j,g in enumerate('ab'):
            idx=u*2+j
            source=training[idx]
            if source['t']!=t or source['g']!=g:
                raise ValueError('wrong learner')
            groups={'old':fixed,'own':cohort(paths[t,g,'all'],f'raise-to:{game.opening}')}
            draws=[]
            for rep in range(2):
                stamp=meta['draw']+rep
                panel={}
                for tag in (*MODES,*ARMS):
                    if tag in ARMS:
                        i=idx*len(ARMS)+list(ARMS).index(tag)
                        raw,folder=prices,root/'prices'
                    else:
                        i=list(paths).index((t,g,tag))
                        raw,folder=control,bank
                    data=score(raw,folder,i,stamp,groups,game)
                    actions=price_rows(folder/f'control{i}-all-{stamp}.jsonl.zst')
                    panel[tag]=compact(data,actions,groups)
                    if tag in MODES:
                        archived=reference[str(t)][tag][2*j+rep]
                        for key in ('conv','held','absolute','signed','bias'):
                            verify(data[key] if key in data else data['old'][key],archived[key])
                draws.append(dict(draw=stamp,arms=panel))
            yield dict(code=c,seed=source['seed'],t=t,bank=meta['seed'],boards=meta['boards'],training=source,
                       counts={k:sum(len(w) for _,w in group.values()) for k,group in groups.items()},draws=draws)


def describe(records):
    for group in ('own','old'):
        for t in PERIODS:
            sample=[r for r in records if r['t']==t]
            for method,base in [('mix','all'),('joint','full'),('joint','following')]:
                values=[delta(r,method,base,group) for r in sample]
                cols=list(zip(*values,strict=True))
                print(t,group,method,base,[sum(y<0 for y in v) for v in cols],[round(mean(v),7) for v in cols])
                if group=='own' and method=='joint' and base=='full':
                    for r,v in zip(sample,values,strict=True):
                        print(r['seed'],[round(x,7) for x in v])


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('study',type=Path)
    p.add_argument('records',type=Path)
    p.add_argument('--check',action='store_true')
    a=p.parse_args()
    data=dict(audit=audit(a.study),records=[r for c in CASES for r in collect(a,c)])
    out=a.records/'closing-live.json'
    if a.check:
        if load(out)!=data:
            raise ValueError('unmatched prices')
    else:
        write(out,data)
    describe(data['records'])
