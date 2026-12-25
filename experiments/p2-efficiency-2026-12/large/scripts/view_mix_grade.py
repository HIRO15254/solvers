"""Rescore only the two fixed-Fold hybrids; do not infer equilibrium changes from local Call EVs."""
from argparse import ArgumentParser
import json
from math import fsum
from pathlib import Path
from statistics import mean

from paired_grade import paths,report,replay,measure,rfi_rows,cohort,FIELDS
from view_mix import MODES,load,write,checksum,rows,target,DRAWS,COMBOS,TOTAL_COMBOS,price_rows


def conditional(row):
    return fsum(w*p*ev for w,probs,prices in zip(COMBOS,row['probabilities'],row['ev'],strict=True)
                for p,ev in zip(probs,prices,strict=True))/TOTAL_COMBOS


def grade(a,c):
    _,game,selector=paths(a.study,c)
    bank=a.study/'study178'/c/'bank'
    root=a.study/'study191'/c
    src=a.records/f'view-mix-{c}.json'
    basis=a.records/f'held-end-{c}.json'
    initial=a.records/f'paired-end-{c}.json'
    selected=selector/'pf-all.json'
    mix,ref,old=map(load,(src,basis,initial))
    if (mix['source']!=checksum(basis) or ref['source']!=checksum(initial) or ref['bank']['binary']!=checksum(a.binary) or
            checksum(selected)!=load(a.records/f'menu-transfer-{c}.json')['cohort'] or
            any(checksum(bank/k)!=v for k,v in ref['bank']['sha256'].items())):
        raise ValueError('different control or holdout')
    files=[root/g/f'{m}.json' for g in 'ab' for m in MODES]
    hashes=[v for item in mix['cases'] for v in item['hashes']]
    if [checksum(f) for f in files]!=hashes:
        raise ValueError('changed hybrid')
    cross=[]
    for g in 'ab':
        other=a.study/'study181'/c/g/'pf-original.json'
        if checksum(other)!=load(a.records/f'menu-train-{c}-{g}.json')['files']['original']:
            raise ValueError('wrong secondary selection')
        cross.append(cohort(other,f'raise-to:{game.opening}'))
    folder=root/'prices'
    if a.stage=='grade':
        write(root/'prices.json',replay(a.binary,a.cache,bank,folder,files,seed=DRAWS[c]))
    scores=load(root/'prices.json')
    if scores['profiles']!=hashes or any(scores[k]!=ref['bank'][k] for k in ('binary','sha256','eval_seed','eval_boards','threads')):
        raise ValueError('different evaluation')
    panel=report(root,game,scores,modes=MODES,prices_dir=folder,fixed_paths=[selected,selected])['paired']
    scores.pop('scores')
    for idx,m in enumerate(MODES):
        for i in range(2):
            control=price_rows(a,c,ref,old,i,m,game.seats)
            for j in range(2):
                r=panel[m][2*i+j]
                orig=ref['paired'][m][2*i+j]
                if r['learner']!=i or r['draw']!=orig['draw']:
                    raise ValueError('unpaired prices')
                path=folder/f"control{2*i+idx}-all-{r['draw']}.jsonl.zst"
                r.pop('other')
                r.update(cross=measure(rfi_rows(path),cross[1-i]),prices=checksum(path))
                for left,right in [(r,orig),(r['cross'],orig['cross'])]:
                    if {str(s):(v['classes'],v['weight']) for s,v in left['seat'].items()}!={s:(v['classes'],v['weight']) for s,v in right['seat'].items()}:
                        raise ValueError('fixed hands changed')
                actual={tuple(x['path']):x for x in rows(path) if target(x,game.seats)}
                if actual.keys()!=control[j].keys():
                    raise ValueError('different response paths')
                r['local']=[]
                r['mass_change']=[]
                for item in mix['cases'][i]['paths']:
                    key=tuple(item['path'])
                    x,y=control[j][key],actual[key]
                    if (x['actions']!=y['actions'] or any(abs(u[0]-v[0])>1e-12 for u,v in
                            zip(x['probabilities'],y['probabilities'],strict=True))):
                        raise ValueError('different Fold probability or action set')
                    # sync_study::masses backs up action-dependent terminal factors through the PF.
                    # Its serialized reach can change even when every earlier decision is identical.
                    if min(x['reach'])<=0 or min(y['reach'])<=0:
                        raise ValueError('undefined conditional EV')
                    r['mass_change'].append(max(abs(v/u-1) for u,v in zip(x['reach'],y['reach'],strict=True)))
                    r['local'].append(conditional(y)-conditional(x))
            pairs=list(zip(panel[m][2*i:2*i+2],ref['paired'][m][2*i:2*i+2],strict=True))
            print('REPRICE',c,i,m,[round(mean(x[k]-y[k] for x,y in pairs),6) for k in FIELDS],
                  'BB',round(mean(x['gains'][2]-y['gains']['2'] for x,y in pairs),6),
                  'conditional',[round(mean(x['local'][k] for x,y in pairs),6) for k in range(game.seats-1)],flush=True)
    result=dict(source=checksum(src),case=c,paired=panel,bank=scores)
    dest=a.records/f'view-reprice-{c}.json'
    if a.stage=='check':
        if load(dest)!=json.loads(json.dumps(result,allow_nan=False)):
            raise ValueError('hybrid receipt changed')
    else:
        write(dest,result)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('grade','collect','check'))
    p.add_argument('cases',nargs='+',choices=DRAWS)
    a=p.parse_args()
    for c in a.cases:
        grade(a,c)
