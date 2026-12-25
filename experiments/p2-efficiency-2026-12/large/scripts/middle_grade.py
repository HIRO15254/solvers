"""Paired generalization check for the two-draw BB call rule."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean
import json

import numpy as np

from bb_trace import load_seat
from menu_grade import DRAWS,FIELDS,load,write,checksum,paths,report,replay,cohort,measure,rfi_rows
from middle_call import MODES,targets
from sync_report import rows


def own_value(books,profile,files):
    # BB's new range may change which rows of the same HU policy are read.
    prices=[{tuple(r['path']):r for r in rows(f) if r['actor']==2} for f in files]
    values=[]
    for i in targets(profile,3):
        r=profile['nodes'][i]
        labels,m,p,q=books[tuple(r['path'])]
        if r['actions']!=labels:
            raise ValueError('different BB actions')
        revised=[group[tuple(r['path'])] for group in prices]
        if (revised[0]['probabilities']!=revised[1]['probabilities'] or
                any(x['actions']!=labels for x in revised)):
            raise ValueError('inconsistent BB draws')
        updated=np.asarray([x['ev'] for x in revised])
        # The replay normalizes imported decimal rows. Price the probabilities it used.
        new=np.asarray(revised[0]['probabilities'])
        np.testing.assert_array_max_ulp(new,np.asarray(r['probabilities']),maxulp=4)
        profit=(m*q*(new-p)).sum(axis=(1,2))
        reprice=(m*(updated-q)*new).sum(axis=(1,2))
        values.append(dict(path=r['path'],profit=profit.tolist(),reprice=reprice.tolist()))
    return values


def run(a,c):
    _,game,selector=paths(a.study,c)
    bank=a.study/'study178'/c/'bank'
    anchor=a.study/'study181'/c
    root=a.study/('study183' if a.exchange else 'study182')/c
    tag='exchange' if a.exchange else 'middle'
    source=a.records/f'menu-grade-{c}.json'
    base=load(source)
    common=selector/'pf-all.json'
    ref=load(a.records/f'menu-transfer-{c}.json')
    if (checksum(a.binary)!=base['bank']['binary'] or checksum(common)!=ref['cohort'] or
            checksum(bank/'trial.json')!=ref['trial'] or any(checksum(bank/k)!=v for k,v in base['bank']['sha256'].items())):
        raise ValueError('changed continuation or selector')
    files=[]
    refs=[]
    for i,g in enumerate('ab'):
        src=a.records/f'{tag}-call-{c}-{g}.json'
        t=load(src)
        refs.append(checksum(src))
        pair=[root/g/f'pf-{m}.json' for m in MODES]
        if (t['source']!=base['bank']['profiles'][3*i+1] or [checksum(f) for f in pair]!=t['profiles'] or
                checksum(anchor/g/'pf-original.json')!=base['bank']['profiles'][3*i]):
            raise ValueError('source PF changed')
        files.extend(pair)
    if a.stage=='grade':
        write(root/'prices.json',replay(a.binary,a.cache,bank,root/'prices',files,seed=DRAWS[c]))
    prices=load(root/'prices.json')
    if (any(prices[key]!=base['bank'][key] for key in ('binary','eval_seed','eval_boards','sha256','threads')) or
            prices['profiles']!=[checksum(f) for f in files]):
        raise ValueError('mismatched replay')
    panel=report(root,game,prices,modes=MODES,prices_dir=root/'prices',fixed_paths=[common,common])['paired']
    def seat_scores(scores):
        return {(s['name'],s['seed']):next(v for v in s['eval']['seats'] if v['seat']==2) for s in scores}
    bb=seat_scores(prices.pop('scores'))
    prev=seat_scores(load(anchor/'prices.json')['scores'])
    cross=[cohort(anchor/g/'pf-original.json',f'raise-to:{game.opening}') for g in 'ba']
    control=base['paired']['all']
    own={}
    if c=='N3':
        books=[load_seat(anchor/'bb',2*i+1,DRAWS[c],2) for i in range(2)]
    for k,mode in enumerate(MODES):
        if c=='N3':
            own[mode]=[own_value(b,load(files[2*i+k]),[root/'prices'/f'control{2*i+k}-all-{s}.jsonl.zst'
                       for s in (DRAWS[c],DRAWS[c]+1)]) for i,b in enumerate(books)]
        for r,old in zip(panel[mode],control,strict=True):
            i,d=r['learner'],r['draw']
            r.pop('other')
            f=root/'prices'/f'control{2*i+k}-all-{d}.jsonl.zst'
            r.update(prices=checksum(f),cross=measure(rfi_rows(f),cross[i]))
            if i!=old['learner'] or d!=old['draw']:
                raise ValueError('different draws')
            for x,y in ((r,old),(r['cross'],old['cross'])):
                for field in ('classes','weight'):
                    if {str(s):m[field] for s,m in x['seat'].items()}!={s:m[field] for s,m in y['seat'].items()}:
                        raise ValueError('different fixed hands')
            prior=prev[f'control{3*i+1}-all',d]
            now=bb[f'control{2*i+k}-all',d]
            r['value_change']=now['value']-prior['value']
            r['best_change']=now['best_response']-prior['best_response']
            if abs(r['best_change']-r['value_change']-r['gains'][2]+old['gains']['2'])>1e-10:
                raise ValueError('inconsistent BB deviation')
            if c=='N3':
                r['fixed']=sum(x['profit'][d-DRAWS[c]] for x in own[mode][i])
                r['reprice']=sum(x['reprice'][d-DRAWS[c]] for x in own[mode][i])
                r['bb_error']=abs(r['fixed']+r['reprice']-r['value_change'])
                if r['bb_error']>1e-6:
                    raise ValueError(('BB updated price differs',r['bb_error']))
        for i in range(2):
            pairs=[(x,y) for x,y in zip(panel[mode],control,strict=True) if x['learner']==i]
            print(c,mode,i,'quality',[round(mean(x[f]-y[f] for x,y in pairs),7) for f in FIELDS],
                  'gains',[round(mean(x['gains'][s]-y['gains'][str(s)] for x,y in pairs),7) for s in range(game.seats)],
                  'cross',[round(mean(x['cross'][f]-y['cross'][f] for x,y in pairs),7) for f in FIELDS[2:4]],flush=True)
    out=dict(case=c,source=checksum(source),profiles=refs,bank=prices,own=own,paired=panel)
    dest=a.records/f'{tag}-grade-{c}.json'
    if a.stage=='check':
        if load(dest)!=json.loads(json.dumps(out,allow_nan=False)):
            raise ValueError('grade mismatch')
    else:
        write(dest,out)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for key in ('binary','cache','study','records'):
        p.add_argument(key,type=Path)
    p.add_argument('stage',choices=('grade','collect','check'))
    p.add_argument('cases',nargs='+',choices=DRAWS)
    p.add_argument('--exchange',action='store_true')
    a=p.parse_args()
    for c in a.cases:
        run(a,c)
