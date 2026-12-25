"""Compare previous single-HU-menu training with multi-menu training at the same iteration count."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from menu_grade import DRAWS,SEEDS,FIELDS,paths,checksum,load,write,replay,report,cohort,rfi_rows,measure


def compare(a,c):
    _,game,selector=paths(a.study,c)
    old=a.study/'study163'/c
    root=a.study/'study181'/c
    bank=a.study/'study178'/c/'bank'
    src=a.records/f'menu-transfer-{c}.json'
    ref=load(src)
    common=selector/'pf-all.json'
    if (checksum(common)!=ref['cohort'] or checksum(bank/'trial.json')!=ref['trial'] or
            checksum(a.binary)!=load(a.records/f'split-rebank-{c}.json')['bank']['binary'] or
            any(checksum(bank/k)!=v for k,v in ref['bank'].items())):
        raise ValueError('wrong bank or selector')
    files=[old/g/'pf-all.json' for g in 'ab']
    if [checksum(f) for f in files]!=ref['profiles'][::2]:
        raise ValueError('single-menu PF mismatch')
    if a.stage=='grade':
        write(root/'baseline.json',replay(a.binary,a.cache,bank,root/'baseline',files,seed=DRAWS[c]))
    receipts=[a.records/f'split-native-{c}-{g}.json' for g in 'ab']
    trials=[load(p) for p in receipts]
    prices=load(root/'baseline.json')
    if (prices['binary']!=checksum(a.binary) or prices['sha256']!=ref['bank'] or prices['eval_seed']!=DRAWS[c] or
            prices['profiles']!=[t['control'] for t in trials] or prices['eval_boards']!=ref['eval_boards']):
        raise ValueError('wrong prior evaluation')
    rows=report(root,game,prices,modes=('all',),prices_dir=root/'baseline',fixed_paths=[common,common])['paired']['all']
    path=a.records/f'menu-grade-{c}.json'
    current=load(path)
    for g,p,h in zip('ab',trials,current['training'],strict=True):
        f=a.records/f'menu-train-{c}-{g}.json'
        t=load(f)
        if (checksum(f)!=h or any(t[k]!=p[k] for k in ('seed','end','binary','cut','control')) or
                checksum(root/g/'pf-original.json')!=t['files']['original']):
            raise ValueError('not a matched learner')
    if any(prices[k]!=current['bank'][k] for k in ('binary','eval_seed','eval_boards','sha256','threads')):
        raise ValueError('not the same grading inputs')
    cross=[cohort(root/g/'pf-original.json',f'raise-to:{game.opening}') for g in 'ba']
    prices.pop('scores')
    for r,b in zip(rows,current['paired']['all'],strict=True):
        i,d=r['learner'],r['draw']
        file=root/'baseline'/f'control{i}-all-{d}.jsonl.zst'
        r.pop('other')
        r.update(prices=checksum(file),cross=measure(rfi_rows(file),cross[i]))
        if (b['learner'],b['draw'])!=(i,d):
            raise ValueError('draw mismatch')
        for left,right in ((r,b),(r['cross'],b['cross'])):
            for k in ('weight','classes'):
                if {str(s):z[k] for s,z in left['seat'].items()}!={s:z[k] for s,z in right['seat'].items()}:
                    raise ValueError('different selection')
    result=dict(case=c,source=checksum(path),training=[checksum(p) for p in receipts],bank=prices,rows=rows)
    dest=a.records/f'menu-baseline-{c}.json'
    if a.stage=='check':
        if load(dest)!=json.loads(json.dumps(result,allow_nan=False)):
            raise ValueError('receipt mismatch')
    else:
        write(dest,result)
    print('BASELINE',c,round(prices['wall'],2),flush=True)
    for i in range(2):
        pairs=[(x,y) for x,y in zip(rows,current['paired']['all'],strict=True) if x['learner']==i]
        print(c,i,'multi - single',[round(mean(y[k]-x[k] for x,y in pairs),7) for k in FIELDS],
              'seats',[round(mean(y['gains'][str(s)]-x['gains'][s] for x,y in pairs),7) for s in range(game.seats)],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for key in ('binary','cache','study','records'):
        p.add_argument(key,type=Path)
    p.add_argument('stage',choices=('grade','collect','check'))
    p.add_argument('cases',nargs='+',choices=SEEDS)
    a=p.parse_args()
    for c in a.cases:
        compare(a,c)
