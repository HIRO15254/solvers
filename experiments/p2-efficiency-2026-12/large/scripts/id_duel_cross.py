"""Reprice only the new live policies using the independent HU streams from 187."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from id_duel import checksum,load,write,validate_prices,rfi,paths,replay,report,measure,cohort,rfi_rows


def run(a,c):
    ref=a.records/f'id-duel-{c}.json'
    base=a.records/f'paired-bank-{c}.json'
    proof=load(ref);old=load(base)
    if (old['source']!=checksum(a.records/f'menu-transfer-{c}.json') or old['reference']!=checksum(a.records/f'paired-end-{c}.json')
            or proof['bank']['binary']!=checksum(a.reader) or proof['bank']['eval_seed']!=old['draw']):
        raise ValueError('incompatible baselines')
    _,game,selector=paths(a.study,c)
    fixed=selector/'pf-all.json'
    bank=a.study/'study187'/c/'bank'
    root=a.study/'study195'/c
    if (checksum(bank/'trial.json')!=old['trial'] or checksum(fixed)!=load(a.records/f'menu-transfer-{c}.json')['cohort'] or
        any(checksum(bank/p)!=v for p,v in old['bank'].items())):
        raise ValueError('changed bank')
    files=[];cross=[]
    for i,g in enumerate('ab'):
        f=root/g/'duel'/'pf-all.json'
        if (checksum(f)!=proof['bank']['profiles'][i] or
                checksum(bank.parent/f'pf-{3*i}.json')!=proof['training'][g]['native']['proof']['sha256']['pf-all.json']):
            raise ValueError('different training')
        files.append(f)
        other=a.study/'study181'/c/g/'pf-original.json'
        if checksum(other)!=load(a.records/f'menu-train-{c}-{g}.json')['files']['original']:
            raise ValueError('changed selector')
        cross.append(cohort(other,f'raise-to:{game.opening}'))
    dest=root/'alt.json';folder=root/'alt'
    if a.stage=='grade':
        write(dest,replay(a.reader,a.cache,bank,folder,files,seed=old['draw']))
    prices=load(dest)
    if prices['sha256']!=old['bank'] or any(prices[k]!=proof['bank'][k] for k in ('profiles','binary','eval_seed','threads','eval_boards')):
        raise ValueError('different evaluation')
    paired=report(root,game,prices,modes=['duel'],prices_dir=folder,fixed_paths=[fixed,fixed])['paired']['duel']
    prices.pop('scores')
    native=old['separated']['shared']
    for row,b in zip(paired,native,strict=True):
        i,d=row['learner'],row['draw']
        x=bank/f'control{3*i}-all-{d}.jsonl.zst';y=folder/f'control{i}-all-{d}.jsonl.zst'
        if (b['learner'],b['draw'])!=(i,d) or checksum(x)!=b['prices']:
            raise ValueError('changed control')
        validate_prices(rfi(x),rfi(y),c)
        row.pop('other')
        row.update(prices=checksum(y),cross=measure(rfi_rows(y),cross[1-i]))
        if {str(k):(v['classes'],v['weight'])for k,v in row['seat'].items()}!={k:(v['classes'],v['weight'])for k,v in b['seat'].items()}:
            raise ValueError('cohort changed')
    result=dict(reference=checksum(ref),source=checksum(base),bank=prices,paired=paired)
    target=a.records/f'id-duel-alt-{c}.json'
    if a.stage=='check':
        if load(target)!=json.loads(json.dumps(result,allow_nan=False)):
            raise ValueError('score changed')
    else:
        write(target,result)
    for i in range(2):
        print('ALT',c,i,[round(mean(x[k]-b[k] for x,b in zip(paired,native) if x['learner']==i),6) for k in ('conv','held','absolute','bias')],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('reader','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('grade','collect','check'))
    p.add_argument('case',choices=('N3','N4'))
    a=p.parse_args()
    run(a,a.case)
