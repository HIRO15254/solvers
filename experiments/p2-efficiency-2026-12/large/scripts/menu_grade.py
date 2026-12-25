"""Grade multi-menu training on unused common boards and two independent hand selectors."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from menu_transfer import SEEDS,FIELDS,paths,load,write,checksum,report
from bank_replay import replay
from sync_report import rfi_rows
from transfer_scores import measure,cohort


DRAWS={'N3':181031,'N4':181041}
MODES=('original','all','first')


def score(a,c):
    _,game,selector=paths(a.study,c)
    root=a.study/'study181'/c
    bank=a.study/'study178'/c/'bank'
    source=a.records/f'menu-transfer-{c}.json'
    ref=load(source)
    cfg=load(bank/'trial.json')
    common=selector/'pf-all.json'
    seed,old=SEEDS[c]
    draw=DRAWS[c]
    if (checksum(bank/'trial.json')!=ref['trial'] or cfg['seed']!=seed or ref['cohort']!=checksum(common) or
            any(checksum(bank/k)!=v for k,v in ref['bank'].items()) or
            checksum(a.binary)!=load(a.records/f'split-rebank-{c}.json')['bank']['binary']):
        raise ValueError('different independent grader or cohort')
    seeds=[seed,old,old+1,draw,draw+1,load(selector/'trial.json')['seed']]
    files=[]
    sources=[]
    for g in 'ab':
        path=a.records/f'menu-train-{c}-{g}.json'
        r=load(path)
        sources.append(checksum(path))
        seeds.append(r['seed'])
        for mode in MODES:
            file=root/g/f'pf-{mode}.json'
            if r['files'][mode]!=checksum(file):
                raise ValueError('different strategy')
            files.append(file)
    if len(set(seeds))!=len(seeds):
        raise ValueError('reused seed')
    if a.stage=='grade':
        write(root/'prices.json',replay(a.binary,a.cache,bank,root/'prices',files,seed=draw))
    prices=load(root/'prices.json')
    if (prices['binary']!=checksum(a.binary) or prices['profiles']!=[checksum(f) for f in files] or
            prices['eval_seed']!=draw or prices['sha256']!=ref['bank'] or
            prices['eval_boards']!=cfg['eval_boards'] or prices['threads']!=cfg['threads']):
        raise ValueError('wrong bank, PF or sampling')
    panel=report(root,game,prices,modes=MODES,prices_dir=root/'prices',fixed_paths=[common,common])['paired']
    cross=[cohort(root/g/'pf-original.json',f'raise-to:{game.opening}') for g in 'ba']
    prices.pop('scores')
    for k,mode in enumerate(MODES):
        for row,before in zip(panel[mode],ref['paired']['control'],strict=True):
            row.pop('other')
            i,d=row['learner'],row['draw']
            if (before['learner']!=i or d-draw!=before['draw']-old or
                    any({str(s):m[key] for s,m in row['seat'].items()}!={s:m[key] for s,m in before['seat'].items()}
                        for key in ('classes','weight'))):
                raise ValueError('fixed-hand mismatch')
            file=root/'prices'/f'control{len(MODES)*i+k}-all-{d}.jsonl.zst'
            row.update(cross=measure(rfi_rows(file),cross[i]),prices=checksum(file))
    result=dict(case=c,training=sources,reference=checksum(source),seed=seed,draw=draw,bank=prices,paired=panel)
    dest=a.records/f'menu-grade-{c}.json'
    if a.stage=='check':
        if load(dest)!=json.loads(json.dumps(result,allow_nan=False)):
            raise ValueError('score mismatch')
    else:
        write(dest,result)
    print('SCORED',c,round(prices['wall'],2),flush=True)
    for i in range(2):
        for mode in MODES:
            group=panel[mode][2*i:2*i+2]
            print(c,i,mode,[round(mean(r[k] for r in group),7) for k in FIELDS],
                  'cross',[round(mean(r['cross'][k] for r in group),7) for k in FIELDS[2:]],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for key in ('binary','cache','study','records'):
        p.add_argument(key,type=Path)
    p.add_argument('stage',choices=('grade','collect','check'))
    p.add_argument('cases',nargs='+',choices=SEEDS)
    a=p.parse_args()
    for c in a.cases:
        score(a,c)
