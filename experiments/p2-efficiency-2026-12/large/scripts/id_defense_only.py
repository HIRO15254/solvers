"""Restrict the monotone transport to the first blind decision against a single nonblind open."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from id_roles_grade import FIELDS,DRAWS,load,write,checksum,paths,replay,report,cohort,measure,rfi_rows


def run(a,c):
    _,game,selector=paths(a.study,c)
    fixed=selector/'pf-all.json'
    root=a.study/'study194'/c
    ref=a.records/f'id-grades-{c}.json'
    old=load(ref)
    common=a.study/'study178'/c/'bank'
    proofs=load(a.records/f'menu-transfer-{c}.json')
    if checksum(fixed)!=proofs['cohort'] or checksum(common/'trial.json')!=proofs['trial']:
        raise ValueError('different fixed profile or bank')
    files=[];cross=[];counts=[]
    for g in 'ab':
        home=root/g/'same'
        x,y=[home/f'pf-{key}.json' for key in ['all','drift']]
        other=a.study/'study181'/c/g/'pf-original.json'
        if (checksum(other)!=load(a.records/f'menu-train-{c}-{g}.json')['files']['original'] or
                [checksum(x),checksum(y)]!=[old['native'][g][k]['pf'] for k in ('native','drift')]):
            raise ValueError('changed input')
        cross.append(cohort(other,f'raise-to:{game.opening}'))
        left,right=load(x),load(y)
        changed={}
        for r,q in zip(left['nodes'],right['nodes'],strict=True):
            if any(r[k]!=q[k] for k in ('actor','actions','path')):
                raise ValueError('PF mismatch')
            p=r['actor']
            if p not in (1,2):
                continue
            n=game.seats-3+p
            for j in range(game.seats-2):
                if r['path']==['fold']*j+[f'raise-to:{game.opening}']+['fold']*(n-j-1):
                    changed[f'{j}:{p}']=sum(u!=v for u,v in zip(r['probabilities'],q['probabilities'],strict=True))
                    r['probabilities']=q['probabilities']
        if len(changed)!=2*(game.seats-2) or not sum(changed.values()):
            raise ValueError('missing blind defense')
        counts.append(changed)
        path=home/'pf-defense.json'
        if a.stage=='grade':
            path.write_text(json.dumps(left,separators=(',',':'),allow_nan=False),encoding='utf8')
        if load(path)!=left:
            raise ValueError('different PF')
        files.append(path)
    folder=root/'defense'
    dest=root/'defense.json'
    if a.stage=='grade':
        write(dest,replay(a.binary,a.cache,common,folder,files,seed=DRAWS[c]))
    prices=load(dest)
    if prices['profiles']!=[checksum(f) for f in files] or any(prices[k]!=old['bank'][k] for k in ('sha256','binary','eval_seed','threads','eval_boards')):
        raise ValueError('changed replay')
    pairs=report(root,game,prices,modes=['defense'],prices_dir=folder,fixed_paths=[fixed,fixed])['paired']['defense']
    for r,b in zip(pairs,old['paired']['native'],strict=True):
        i=r['learner'];path=folder/f"control{i}-all-{r['draw']}.jsonl.zst"
        r.pop('other')
        r.update(cross=measure(rfi_rows(path),cross[1-i]),prices=checksum(path))
        if r['draw']!=b['draw'] or i!=b['learner']:
            raise ValueError('wrong draw')
    for i in range(2):
        subset=[(r,b) for r,b in zip(pairs,old['paired']['native'],strict=True) if r['learner']==i]
        print(c,i,counts[i],[round(mean(r[k]-b[k] for r,b in subset),6) for k in FIELDS],
              [round(mean(r['cross'][k]-b['cross'][k] for r,b in subset),6) for k in FIELDS[2:]])
    prices.pop('scores')
    result=dict(reference=checksum(ref),bank=prices,counts=counts,paired=pairs)
    out=a.records/f'id-defense-only-{c}.json'
    if a.stage=='check':
        if load(out)!=json.loads(json.dumps(result,allow_nan=False)):
            raise ValueError('different defense results')
    else:
        write(out,result)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('grade','collect','check'))
    p.add_argument('case',choices=DRAWS)
    a=p.parse_args()
    run(a,a.case)
