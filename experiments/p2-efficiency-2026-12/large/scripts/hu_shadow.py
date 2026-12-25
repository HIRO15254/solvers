"""Replay unchanged current-rank learners with before/after HU prices on two board streams."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path

from ordered_train import endpoint
from rank_train import LIMITS,checksum,load,write,trial


def run(a,c,g):
    source=a.records/f'rank-train-{c}-{g}-current.json'
    ref=load(source)
    base=a.study/'study184'/c/g/'current'
    prev=load(base/'trial.json')
    if (ref['trial']!=checksum(base/'trial.json') or ref['config']!=checksum(base/'input.toml') or
            prev['mode']!='single' or prev['variant']!='native' or prev['arm']!='seed3+shallow' or
            prev['steps']!=ref['steps'] or ref['binary']==checksum(a.binary)):
        raise ValueError('unexpected original training protocol')
    root=a.study/'study185'/c
    dest=root/g
    if a.stage=='learn':
        root.mkdir(parents=True,exist_ok=True)
        os.environ.update(SYNC_PLANES='1',ACTIVE_ROWS='full')
        for key in ('SYNC_MATCH','SYNC_INITIAL','SIBLING'):
            os.environ.pop(key,None)
        text=(base/'input.toml').read_text(encoding='utf8')
        trial(a.binary,root,g,prev['seats'],prev['steps'],prev['boards'],prev['eval_boards'],prev['first'],
              prev['seed'],prev['window'],'single',arm=prev['arm'],threads=prev['threads'],eval_seed=prev['eval_seed'],
              make_fixture=lambda *_:text)
    t=load(dest/'trial.json')
    proof=endpoint(base,prev)
    if (t['binary']!=checksum(a.binary) or endpoint(dest,t)!=proof or any(t[k]!=prev[k] for k in
            ('seed','eval_seed','config','prefix','first','seats','steps','boards','threads','variant','window','arm'))):
        raise ValueError('instrument changed a reference output')
    for old,new in zip(prev['scores'],t['scores'],strict=True):
        for rec in (old,new):
            rec['eval'].pop('evaluation_seconds')
        if old!=new:
            raise ValueError('different evaluation')
    price_count=0
    with (dest/'stderr.log').open(encoding='utf8') as stream:
        for line in stream:
            if line.startswith('SHADOW '):
                price_count+=1
    if not price_count or price_count%t['steps']:
        raise ValueError('missing measurements')
    result=dict(source=checksum(source),case=c,seed=t['seed'],binary=t['binary'],patch=checksum(a.records/'scripts/hu-shadow.patch'),
                proof=proof,log=checksum(dest/'stderr.log'),training=t['time']['seconds'],wall=t['wall'],count=price_count)
    file=a.records/f'hu-shadow-{c}-{g}.json'
    if a.stage=='check':
        if json.loads(json.dumps(result,allow_nan=False))!=load(file):
            raise ValueError('shadow receipt mismatch')
    else:
        write(file,result)
    print('UNCHANGED',c,g,len(proof['sha256']),'files, 2 full scores;',price_count,'price pairs',flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('learn','collect','check'))
    p.add_argument('case',choices=LIMITS)
    p.add_argument('learners',nargs='+',choices=('a','b'))
    a=p.parse_args()
    for g in a.learners:
        run(a,a.case,g)
