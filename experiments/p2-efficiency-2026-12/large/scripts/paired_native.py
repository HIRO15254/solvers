"""Use already saved endpoint holdout samples with each arm's own postflop strategy. Not an independent learner."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from paired_train import MODES,LIMITS,load,checksum,write
from rank_grade import paths,cohort,own_prices,FIELDS
from rank_signal import spot,summary


def run(a,c):
    _,game,selector=paths(a.study,c)
    fixed=selector/'pf-all.json'
    if checksum(fixed)!=load(a.records/f'menu-transfer-{c}.json')['cohort']:
        raise ValueError('wrong fixed cohort')
    root=a.study/'study186'/c
    sources=[a.records/f'paired-train-{c}-{g}.json' for g in 'ab']
    data={m:[] for m in MODES}
    seeds=[]
    refresh=[]
    for i,g in enumerate('ab'):
        rec=load(sources[i])
        other=a.study/'study181'/c/'ba'[i]/'pf-original.json'
        if checksum(other)!=load(a.records/f"menu-train-{c}-{'ba'[i]}.json")['files']['original']:
            raise ValueError('different secondary selector')
        cross=cohort(other,f'raise-to:{game.opening}')
        for m in MODES:
            path=root/g/m
            item=rec['runs'][m]
            t=load(path/'trial.json')
            if (checksum(path/'trial.json')!=item['trial'] or checksum(path/'pf-all.json')!=item['hashes']['pf-all.json'] or
                    t['seed']!=rec['seed'] or t['seed'] in (t['eval_seed'],t['eval_seed']+1)):
                raise ValueError('different native strategy or draw')
            ev=own_prices(path,item,fixed,cross,game)
            refresh.append(dict(learner=i,mode=m,timed=ev['timed'],end=ev['end']))
            if m=='shared':
                seeds.append(t['eval_seed'])
            if t['eval_seed']!=seeds[i]:
                raise ValueError('unpaired native draw')
            for row in ev['rows']:
                file=path/f"all-all-{row['draw']}.jsonl.zst"
                row.update(learner=i,bb=summary(spot(file,c)['ev']))
                data[m].append(row)
    result=dict(case=c,eval_boards=8,draws=seeds,training=[checksum(p) for p in sources],refresh=refresh,paired=data)
    dest=a.records/f'paired-native-{c}.json'
    if a.stage=='check':
        if load(dest)!=json.loads(json.dumps(result,allow_nan=False)):
            raise ValueError('native receipt mismatch')
    else:
        write(dest,result)
    for m in MODES[1:]:
        for i in (0,1):
            pairs=[(x,y) for x,y in zip(data[m],data['shared'],strict=True) if x['learner']==i]
            print('NATIVE',c,m,i,[round(mean(x[k]-y[k] for x,y in pairs),5) for k in FIELDS],
                  'BB',round(mean(x['gains'][2]-y['gains'][2] for x,y in pairs),5),flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('study',type=Path)
    p.add_argument('records',type=Path)
    p.add_argument('stage',choices=('collect','check'))
    p.add_argument('cases',nargs='+',choices=LIMITS)
    a=p.parse_args()
    for c in a.cases:
        run(a,c)
