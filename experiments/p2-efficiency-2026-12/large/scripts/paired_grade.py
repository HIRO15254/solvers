"""Hold the HU and 3-way continuation, mixed cohorts and draws fixed while varying training board overlap."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from rank_grade import DRAWS,FIELDS,paths,checksum,load,write,report,replay,cohort,measure,rfi_rows
from paired_train import MODES
from rank_signal import spot,summary


def score(a,c,stage):
    timed=stage=='clock'
    _,game,selector=paths(a.study,c)
    fixed=selector/'pf-all.json'
    root=a.study/'study186'/c
    folder=root/stage
    bank=a.study/'study178'/c/'bank'
    draw=DRAWS[c]
    ref=a.records/(f'rank-grade-{c}.json' if timed else f'rank-end-{c}.json')
    old=load(ref)
    origin=a.records/f'menu-transfer-{c}.json'
    data=load(origin)
    if (checksum(origin)!=old['source'] or checksum(fixed)!=data['cohort'] or checksum(a.binary)!=old['bank']['binary'] or
            checksum(bank/'trial.json')!=data['trial'] or any(checksum(bank/key)!=sha for key,sha in data['bank'].items())):
        raise ValueError('independent bank or cohort mismatch')
    src=[a.records/f'paired-train-{c}-{g}.json' for g in 'ab']
    learners=list(map(load,src))
    name='pf-clock.json' if timed else 'pf-all.json'
    cross=[]
    for i,g in enumerate('ab'):
        source=a.records/f'rank-train-{c}-{g}-current.json'
        prev=load(source)
        s=learners[i]
        if (old['training'][2*i]!=checksum(source) or s['source']!=checksum(source) or s['seed']!=prev['seed'] or
                s['limit']!=prev['limit'] or s['binary']!=learners[0]['binary'] or s['steps']!=prev['steps']):
            raise ValueError('mismatched learner, input or budget')
        other=a.study/'study181'/c/g/'pf-original.json'
        if checksum(other)!=load(a.records/f'menu-train-{c}-{g}.json')['files']['original']:
            raise ValueError('wrong secondary selector')
        cross.append(cohort(other,f'raise-to:{game.opening}'))
        for m in MODES:
            if checksum(root/g/m/name)!=s['runs'][m]['hashes'][name]:
                raise ValueError('saved PF changed')
    same=all(t['runs']['shared']['hashes'][name]==old['bank']['profiles'][2*i] for i,t in enumerate(learners))
    if not timed and not same:
        raise ValueError('same-count control changed')
    modes=MODES[1:] if same else MODES
    files=[root/g/m/name for g in 'ab' for m in modes]
    dest=root/f'{stage}.json'
    if a.stage=='grade':
        write(dest,replay(a.binary,a.cache,bank,folder,files,seed=draw))
    prices=load(dest)
    if (prices['profiles']!=[checksum(f) for f in files] or draw!=prices['eval_seed'] or
            any(prices[k]!=old['bank'][k] for k in ('sha256','binary','eval_seed','threads','eval_boards'))):
        raise ValueError('changed evaluation')
    panel=report(root,game,prices,modes=modes,prices_dir=folder,fixed_paths=[fixed,fixed])['paired']
    prices.pop('scores')
    if same:
        panel['shared']=old['paired']['current']
    for m in MODES:
        for row,base in zip(panel[m],old['paired']['current'],strict=True):
            i=row['learner']
            if m in modes:
                path=folder/f"control{len(modes)*i+modes.index(m)}-all-{row['draw']}.jsonl.zst"
                row.pop('other')
                row.update(cross=measure(rfi_rows(path),cross[1-i]),prices=checksum(path))
            else:
                path=a.study/'study184'/c/('prices' if timed else 'end-prices')/f"control{2*i}-all-{row['draw']}.jsonl.zst"
                if row['prices']!=checksum(path):
                    raise ValueError('different saved control prices')
            if (row['draw']!=base['draw'] or i!=base['learner'] or
                    any({str(s):(v['classes'],v['weight']) for s,v in x['seat'].items()}!=
                        {str(s):(v['classes'],v['weight']) for s,v in y['seat'].items()}
                        for x,y in [(row,base),(row['cross'],base['cross'])])):
                raise ValueError('different fixed class or price draw')
            row['bb']=summary(spot(path,c)['ev'])
    result=dict(case=c,stage=stage,source=checksum(ref),training=[checksum(f) for f in src],reused=same,bank=prices,paired=panel)
    dst=a.records/f'paired-{stage}-{c}.json'
    if a.stage=='check':
        if load(dst)!=json.loads(json.dumps(result,allow_nan=False)):
            raise ValueError('price receipt changed')
    else:
        write(dst,result)
    for i in range(2):
        for m in MODES[1:]:
            pair=list(zip(panel[m][2*i:2*i+2],panel['shared'][2*i:2*i+2],strict=True))
            print('SPLIT',c,stage,i,m,'main',[round(mean(x[k]-y[k] for x,y in pair),6) for k in FIELDS],
                  'cross',[round(mean(x['cross'][k]-y['cross'][k] for x,y in pair),6) for k in FIELDS[2:]],
                  'BB',round(mean(x['gains'][2]-y['gains']['2' if same else 2] for x,y in pair),6),flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('grade','collect','check'))
    p.add_argument('case',choices=DRAWS)
    p.add_argument('budgets',nargs='+',choices=('clock','end'))
    a=p.parse_args()
    for stage in a.budgets:
        score(a,a.case,stage)
