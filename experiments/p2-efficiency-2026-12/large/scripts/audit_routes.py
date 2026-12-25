"""Attribute frozen BTN Open EV to terminal paths before f32 price export. Rake is not added twice."""
from argparse import ArgumentParser
from pathlib import Path
import json
import os
import subprocess
import numpy as np

from audit_prices import FRESH, load, write, checksum
from audit_paths import Tree, ROUTES


def replay(a,home,case,ref):
    saved=home/'swaps'/f'{case}--{case}'
    output=home/'routes'/case
    cfg=load(home/case/'trial.json')
    profile=home/case/'pf-all.json'
    for k in ('input.toml','hu-all.bin.zst','frozen-tables.bin','prefix-8.json'):
        if checksum(saved/k)!=checksum(home/case/k):
            raise ValueError('modified research bank')
    meta=dict(reader=checksum(a.reader),pf=checksum(profile),case=checksum(home/case/'trial.json'))
    if a.action=='grade' and not (output/'inputs.json').is_file():
        output.mkdir(parents=True)
        env=dict(os.environ,BANK=str(saved),CACHE_ROOT=str(a.cache),PROBE_DIR=str(output),AUDIT_LEAVES=str(output),
                 PROBE_ARM=cfg['arm'],PROBE_SEED=str(cfg['seed']),PROBE_EVAL_SEED=str(FRESH),SYNC_VARIANT='native',
                 SYNC_MODE='single',SYNC_WINDOW=str(cfg['window']),RAYON_NUM_THREADS='2',SYNC_COMPARE=str(profile))
        for k in ('SYNC_SECONDS','SYNC_COMPLETE','SYNC_PLANES'):
            env.pop(k,None)
        with (output/'stderr.log').open('xb') as f:
            subprocess.run([a.reader,'replay_saved_continuation','--ignored','--nocapture'],env=env,stdout=f,stderr=subprocess.STDOUT,check=True)
        write(output/'inputs.json',meta)
    if load(output/'inputs.json')!=meta or 'test result: ok. 1 passed;' not in (output/'stderr.log').read_text(encoding='utf8'):
        raise ValueError('replay provenance')
    for i,expected in enumerate(ref):
        name=f'control0-all-{FRESH+i}.jsonl.zst'
        if checksum(output/name)!=expected or checksum(saved/name)!=expected:
            raise ValueError('instrumented replay changed a saved price')
    return output,Tree(load(profile),3),meta


def decompose(tree,leaves,ev,weights):
    keys={q for q,n in tree.index.items() if q and q[0]=='raise-to:3' and tree.terminal(n)}
    values={k:np.zeros((4,169)) for k in ROUTES}
    for rec in leaves:
        path=tuple(rec['path'])
        keys.remove(path)
        idx=tree.index[path]
        n=tree.nodes[idx]
        if n['active']!=rec['active']:
            raise ValueError('active identities differ')
        own=np.ones(169)
        for depth,action in enumerate(path[1:],1):
            prev=tree.nodes[tree.index[path[:depth]]]
            if prev['actor']==0:
                own*=prev['probs'][:,prev['labels'].index(action)]
        mass=own*np.asarray(rec['mass'])
        value=own*np.asarray(rec['value'])
        if len(n['active'])==1:
            lo=hi=0.
        elif rec['joint_rake'] is not None:
            lo,hi=rec['joint_rake']
        else:
            first,second=sorted(n['street'],reverse=True)[:2]
            matched=sum(n['invested'])-(first-second)
            lo=min(4,(matched+19)//20)
            hi=4.
        if not 0<=lo<=hi<=4:
            raise ValueError('invalid rake bounds')
        values[tree.route(idx)] += np.array([value,mass,mass*lo,mass*hi])
    if keys:
        raise ValueError('missing leaf')
    total=sum(values.values())
    if min(total[1])<=0:
        raise ValueError('undefined price')
    price=total[0]/total[1]
    if not np.array_equal(price.astype(np.float32),ev):
        raise ValueError(('different displayed prices',float(np.max(np.abs(price-ev)))))
    result={}
    for band,group in weights.items():
        w=np.zeros(169)
        for j,x in group:
            w[j]=x
        w/=w.sum()
        scores={route:dict(zip(('value','prob','rakeLow','rakeHigh'),map(float,(a/total[1])@w),strict=True)) for route,a in values.items()}
        gap=float(w@price)
        if abs(sum(x['value'] for x in scores.values())-gap)>1e-10 or abs(sum(x['prob'] for x in scores.values())-1)>1e-10:
            raise ValueError('incomplete decomposition')
        result[band]=dict(routes=scores,gap=gap,exportError=float(np.max(np.abs(price-ev))))
    return result


def main(a):
    from audit_prices import get_row
    home=a.study/'study201'
    groups=load(a.records/'audit-prices-arms.json')['cohorts']
    result=[]
    for r in load(a.records/'audit-swaps.json'):
        case=r['name']
        out,tree,meta=replay(a,home,case,r['prices'][0])
        file=out/'terminals.jsonl'
        leaves=[json.loads(x) for x in file.read_bytes().splitlines()]
        length=len(leaves)//2
        if 2*length!=len(leaves):
            raise ValueError('incomplete pair')
        blocks=[]
        for i in range(2):
            data=get_row(out/f'control0-all-{FRESH+i}.jsonl.zst')
            if any(v[0]!=0 for v in data['ev']):
                raise ValueError('unexpected Fold cost')
            ev=np.array([v[1] for v in data['ev']])
            blocks.append(decompose(tree,leaves[i*length:(i+1)*length],ev,groups))
        result.append(dict(case=case,inputs=meta,sha256=checksum(file),terminals=length,blocks=blocks))
        print(case,length,[round(sum(x['10']['routes'][k]['value'] for x in blocks)/2,5) for k in ROUTES],flush=True)
    path=a.records/'audit-routes.json'
    if a.action=='check':
        if load(path)!=result:
            raise ValueError('different routes')
    else:
        write(path,result)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('reader','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('action',choices=('grade','collect','check'))
    main(p.parse_args())
