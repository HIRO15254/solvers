"""Use the original 8p PF and its two profiles, never allocate all HU strategy rows."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import subprocess as sp

import psutil

from ordered_train import write
from screen import checksum


def run(binary,cache,root,log):
    if psutil.virtual_memory().available<8*2**30:
        raise RuntimeError('insufficient host reserve')
    env=dict(os.environ,SIBLING_ROOT=str(root),CACHE_ROOT=str(cache),RAYON_NUM_THREADS='3')
    with log.open('xb') as stream,sp.Popen([binary,'real_sibling_sample','--ignored','--nocapture'],
                                             env=env,stdout=stream,stderr=sp.STDOUT) as task:
        while True:
            try:
                status=task.wait(timeout=0.5)
                break
            except sp.TimeoutExpired:
                if psutil.virtual_memory().available<3.5*2**30:
                    task.kill()
                    raise RuntimeError('memory reserve reached')
    if status!=0:
        raise RuntimeError(log.read_text(encoding='utf-8')[-1600:])


def times(rows):
    a,b=[sum(t for r in rows for k,t in zip(r['order'],r['ns'],strict=True) if k==i) for i in (0,1)]
    return dict(base_ns=a,reuse_ns=b,delta=100*(b/a-1))


def collect(log):
    lines=log.read_text(encoding='utf-8').splitlines()
    if not any('test result: ok. 1 passed;' in x for x in lines):
        raise ValueError('failed benchmark')
    # libtest writes the first record after the test name with one thread.
    dims,=[list(map(int,s.partition('REAL_TREE ')[2].split())) for s in lines if 'REAL_TREE ' in s]
    hits=max(int(s.split()[-1]) for s in lines if s.startswith('SIBLING 1 '))
    rows=[json.loads(s.split(' ',1)[1]) for s in lines if s.startswith('REAL_SIBLING ')]
    nodes=sorted({r['z'] for r in rows})
    if dims[0]!=24764 or len(nodes)!=8 or len(rows)!=16 or not hits:
        raise ValueError('changed game or incomplete sampling')
    for node in nodes:
        a,b=[r for r in rows if r['z']==node]
        if (a['seed']!=13301 or b['seed']!=13302 or a['order']!=[0,1,1,0] or b['order']!=[1,0,0,1] or
                any(a[k]!=b[k] for k in ('nodes','slots','variant','path','spr')) or
                any(len(r['digest'])!=64 or len(r['ns'])!=4 or min(r['ns'])<=0 for r in (a,b))):
            raise ValueError('incorrect board or ordering')
    by_seed={str(seed):times([r for r in rows if r['seed']==seed]) for seed in (13301,13302)}
    by_leaf={str(z):times([r for r in rows if r['z']==z]) for z in nodes}
    print('LARGE_SIBLING',dims,hits,times(rows),by_seed,'improved',sum(times([r])['delta']<0 for r in rows),flush=True)
    return dict(decisions=dims[0],nodes=dims[1],hu=dims[2],checked_at_least=hits,samples=rows,
                total=times(rows),by_seed=by_seed,by_leaf=by_leaf)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','root','log','out'):
        p.add_argument(k,type=Path)
    p.add_argument('--saved',action='store_true')
    a=p.parse_args()
    run_dir=a.root/'part1000-run'
    known={k:digest for digest,k in (s.split() for s in (run_dir/'hashes.sha256').read_text().splitlines())}
    files={k:checksum(run_dir/k) for k in ('run.toml','pass1.profile.json')}
    if any(known[k]!=v for k,v in files.items()):
        raise ValueError('different run configuration or first strategy')
    files['2-1000.json']=checksum(a.root/'2-1000.json')
    if not a.saved:
        run(a.binary,a.cache,a.root,a.log)
    data=collect(a.log)
    write(a.out,dict(source=files,binary=checksum(a.binary),**data))
