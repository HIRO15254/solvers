"""Same hands, same strategies. Remove only the terminal cash charge, including T3 after freezing its policy."""
from argparse import ArgumentParser
from pathlib import Path
import json
import os
import subprocess
import numpy as np

from audit_prices import FRESH, get_row
from audit_training import load, write, checksum, trial, EVAL
from audit_routes import Tree, ROUTES, decompose


def capture(a,case,source,folder):
    t=load(source/'trial.json')
    root=folder/'capture'
    ranges=folder/'inputs'
    if a.action=='grade' and not (root/'trial.json').exists():
        ranges.mkdir(parents=True,exist_ok=True)
        os.environ['AUDIT_RANGES']=str(ranges)
        os.environ['ACTIVE_ROWS']='full'
        trial(a.recorder,folder,'capture',3,16,8,16,8,t['seed'],8,'single',arm=t['arm'],threads=2,eval_seed=EVAL)
    c=load(root/'trial.json')
    if (c['binary']!=checksum(a.recorder) or any(c[k]!=t[k] for k in ('arm','seed','prefix','first','boards'))
            or checksum(root/'frozen-tables.bin')!=checksum(source/'frozen-tables.bin')):
        raise ValueError(('different last refresh',case))
    return dict(case=case,inputs={k:checksum(source/k) for k in ('pf-all.json','prefix-8.json','input.toml','hu-all.bin.zst','frozen-tables.bin')},
                ranges={f.name:checksum(f) for f in sorted(ranges.glob('*.bin'))},recorder=c['binary'],reader=checksum(a.reader))


def grade(a,meta,source,folder,raked):
    output=folder/('charged' if raked else 'free')
    cfg=load(source/'trial.json')
    if a.action=='grade' and not (output/'inputs.json').exists():
        output.mkdir(parents=True)
        # Use the same exported PF as audit_routes, not the raw internal float mode.
        bank=source.parent/'swaps'/f"{meta['case']}--{meta['case']}"
        env=dict(os.environ,BANK=str(bank),CACHE_ROOT=str(a.cache),PROBE_DIR=str(output),AUDIT_LEAVES=str(output),
                 AUDIT_RANGES=str(folder/'inputs'),PROBE_ARM=cfg['arm'],PROBE_SEED=str(cfg['seed']),PROBE_EVAL_SEED=str(FRESH),
                 SYNC_VARIANT='native',SYNC_MODE='single',SYNC_WINDOW=str(cfg['window']),RAYON_NUM_THREADS='2',
                 SYNC_COMPARE=str(source/'pf-all.json'))
        for k in ('SYNC_SECONDS','SYNC_COMPLETE','SYNC_PLANES','AUDIT_NO_DROP'):
            env.pop(k,None)
        if not raked:
            env['AUDIT_NO_DROP']='1'
        with (output/'stderr.log').open('xb') as f:
            subprocess.run([a.reader,'replay_saved_continuation','--ignored','--nocapture'],env=env,stdout=f,stderr=subprocess.STDOUT,check=True)
        write(output/'inputs.json',meta)
    if load(output/'inputs.json')!=meta or 'test result: ok. 1 passed;' not in (output/'stderr.log').read_text(encoding='utf8'):
        raise ValueError('missing replay provenance')
    return output


def compare(a,r,groups):
    home=a.study/'study201'
    case=r['case']
    source=home/case
    folder=home/'fees'/case
    meta=capture(a,case,source,folder)
    for k,v in meta['inputs'].items():
        if k!='pf-all.json' and checksum(home/'swaps'/f'{case}--{case}'/k)!=v:
            raise ValueError('changed bank')
    charged,free=[grade(a,meta,source,folder,fee)for fee in (True,False)]
    if checksum(charged/'terminals.jsonl')!=r['sha256']:
        raise ValueError('different EV observations when charging the original rake')
    def leaves(d):
        return [json.loads(x) for x in (d/'terminals.jsonl').read_bytes().splitlines()]
    before,after=leaves(charged),leaves(free)
    n=r['terminals']
    if len(before)!=2*n or any(x[k]!=y[k] for x,y in zip(before,after,strict=True)for k in ('path','mass','active','pot')):
        raise ValueError('different route or probability')
    if any(max(abs(v)for v in x['joint_rake'])>1e-10 for x in after if x['joint_rake'] is not None):
        raise ValueError('nonzero HU charge after disabling rake')
    tree=Tree(load(source/'pf-all.json'),3)
    blocks=[]
    for i in (0,1):
        file=f'control0-all-{FRESH+i}.jsonl.zst'
        if checksum(charged/file)!=checksum(home/'routes'/case/file):
            raise ValueError('different baseline exported price')
        ev=np.array([x[1] for x in get_row(free/file)['ev']])
        raw=decompose(tree,after[n*i:n*(i+1)],ev,groups)
        data={}
        for key,other in raw.items():
            base=r['blocks'][i][key]
            diff={k:base['routes'][k]['value']-other['routes'][k]['value']for k in ROUTES}
            impact=base['gap']-other['gap']
            if diff['fold_out']!=0 or abs(sum(diff.values())-impact)>1e-10 or not -4<=impact<=0:
                raise ValueError('invalid payment balance')
            data[key]=dict(charged=base['gap'],free=other['gap'],impact=impact,routes=diff)
        blocks.append(data)
    print(case,[(round(x['10']['impact'],6),round(x['10']['free'],6))for x in blocks],flush=True)
    return dict(**meta,freeLog=checksum(free/'terminals.jsonl'),blocks=blocks)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('recorder','reader','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('action',choices=('grade','check'))
    a=p.parse_args()
    groups=load(a.records/'audit-prices-arms.json')['cohorts']
    data=[compare(a,r,groups)for r in load(a.records/'audit-routes.json')]
    dest=a.records/'audit-rake.json'
    if a.action=='check':
        if load(dest)!=data:
            raise ValueError('different fee estimates')
    else:
        write(dest,data)
