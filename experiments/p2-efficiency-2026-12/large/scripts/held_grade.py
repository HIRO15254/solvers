"""Price both update orders against the common continuation; reuse identical baseline PFs only."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from paired_grade import DRAWS,FIELDS,paths,checksum,load,write,report,replay,cohort,measure,rfi_rows,spot,summary
from held_train import design


def grade(a,c,stage):
    _,game,selector=paths(a.study,c)
    fixed=selector/'pf-all.json'
    study,tag,arms=design(c,a.depth)
    root=a.study/study/c
    folder=root/stage
    bank=a.study/'study178'/c/'bank'
    draw=DRAWS[c]
    ref=a.records/f'paired-{stage}-{c}.json'
    old=load(ref)
    menu=load(a.records/f'menu-transfer-{c}.json')
    if (checksum(fixed)!=menu['cohort'] or checksum(bank/'trial.json')!=menu['trial'] or menu['bank']!=old['bank']['sha256'] or
            any(checksum(bank/k)!=v for k,v in menu['bank'].items()) or checksum(a.binary)!=old['bank']['binary']):
        raise ValueError('different holdout')
    name='pf-clock.json' if stage=='clock' else 'pf-all.json'
    src=[a.records/f'{tag}-train-{c}-{g}.json' for g in 'ab']
    learners=list(map(load,src))
    cross=[]
    reuse=True
    for i,g in enumerate('ab'):
        origin=a.records/f'paired-train-{c}-{g}.json'
        saved=load(origin)
        t=learners[i]
        if (checksum(origin)!=t['reference'] or old['training'][i]!=t['reference'] or t['seed']!=saved['seed'] or
                t['limit']!=saved['limit'] or t['steps']!=saved['steps'] or t['binary']!=learners[0]['binary']):
            raise ValueError('different reference learners')
        other=a.study/'study181'/c/g/'pf-original.json'
        if checksum(other)!=load(a.records/f'menu-train-{c}-{g}.json')['files']['original']:
            raise ValueError('wrong secondary selector')
        cross.append(cohort(other,f'raise-to:{game.opening}'))
        for m in arms:
            if checksum(root/g/m/name)!=t['runs'][m]['hashes'][name]:
                raise ValueError('different saved PF')
        reuse &= t['runs']['normal']['hashes'][name]==saved['runs']['shared']['hashes'][name]
    if stage=='end' and not reuse:
        raise ValueError('normal endpoint changed')
    matched=a.depth and 'together' in arms and stage=='end'
    modes=arms[1:-1] if matched else arms[1:] if reuse else arms
    files=[root/g/m/name for g in 'ab' for m in modes]
    dest=root/f'{stage}.json'
    if a.stage=='grade':
        write(dest,replay(a.binary,a.cache,bank,folder,files,seed=draw))
    prices=load(dest)
    if (prices['profiles']!=[checksum(f) for f in files] or draw!=prices['eval_seed'] or
            any(prices[k]!=old['bank'][k] for k in ('sha256','binary','eval_seed','threads','eval_boards'))):
        raise ValueError('different replay settings')
    panel=report(root,game,prices,modes=modes,prices_dir=folder,fixed_paths=[fixed,fixed])['paired']
    prices.pop('scores')
    if reuse:
        panel['normal']=old['paired']['shared']
    if matched:
        prior=load(a.records/f'held-end-{c}.json')
        if prior['source']!=checksum(ref) or prior['paired']['normal']!=panel['normal']:
            raise ValueError('different end reference')
        for i,g in enumerate('ab'):
            path=a.records/f'held-train-{c}-{g}.json'
            if (prior['training'][i]!=checksum(path) or load(path)['runs']['together']['hashes'][name]!=
                    learners[i]['runs']['together']['hashes'][name]):
                raise ValueError('different full sharing control')
        panel['together']=prior['paired']['together']
    for m in modes:
        for row,base in zip(panel[m],old['paired']['shared'],strict=True):
            i=row['learner']
            path=folder/f"control{len(modes)*i+modes.index(m)}-all-{row['draw']}.jsonl.zst"
            row.pop('other')
            row.update(cross=measure(rfi_rows(path),cross[1-i]),prices=checksum(path),bb=summary(spot(path,c)['ev']))
            if (row['draw']!=base['draw'] or i!=base['learner'] or
                    any({str(s):(v['classes'],v['weight']) for s,v in x['seat'].items()}!=
                        {str(s):(v['classes'],v['weight']) for s,v in y['seat'].items()}
                        for x,y in [(row,base),(row['cross'],base['cross'])])):
                raise ValueError('different fixed class or price draw')
    result=dict(case=c,stage=stage,source=checksum(ref),training=[checksum(f) for f in src],reused=reuse,bank=prices,paired=panel)
    dst=a.records/f'{tag}-{stage}-{c}.json'
    if a.stage=='check':
        if load(dst)!=json.loads(json.dumps(result,allow_nan=False)):
            raise ValueError('price receipt changed')
    else:
        write(dst,result)
    for mode in arms[1:]:
        for i in range(2):
            paired=[(x,y) for x,y in zip(panel[mode],panel['normal'],strict=True) if x['learner']==i]
            print('HELD',c,stage,mode,i,'main',[round(mean(x[k]-y[k] for x,y in paired),6) for k in FIELDS],
                  'cross',[round(mean(x['cross'][k]-y['cross'][k] for x,y in paired),6) for k in FIELDS[2:]],
                  'BB',round(mean(x['gains']['2' if matched and mode=='together' else 2]-y['gains']['2' if reuse else 2]
                                  for x,y in paired),6),flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('grade','collect','check'))
    p.add_argument('case',choices=DRAWS)
    p.add_argument('budgets',nargs='+',choices=('clock','end'))
    p.add_argument('--depth',action='store_true')
    a=p.parse_args()
    for stage in a.budgets:
        grade(a,a.case,stage)
