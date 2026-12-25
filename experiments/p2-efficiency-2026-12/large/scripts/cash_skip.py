"""Mirrored timing against an unchanged evaluator, including roundoff checks."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import re
from statistics import median
import subprocess as sp
import tempfile

import numpy as np

from screen import checksum
from walk_pairs import GAMES, SEEDS


def run(a):
    order=['control','exact','cash']
    report=dict(binary=checksum(a.binary),reference=checksum(a.reference),cases={})
    fixture=json.loads(a.reference.read_bytes())['cases']
    names=[(game,str(seed)) for game in GAMES for seed in SEEDS]
    with tempfile.TemporaryDirectory(dir=a.out.parent)as scratch:
        root=Path(scratch)
        for i,mode in enumerate(order+order[::-1]):
            out=root/str(i)
            out.mkdir()
            env=dict(os.environ,CASH_SKIP=mode,CASH_RESULT=str(out),RUST_TEST_THREADS='1',RAYON_NUM_THREADS='1')
            if i<3:
                sp.run([a.binary,'trunk::l0::three::tests::'],check=True,env=env)
            r=sp.run([a.binary,'leaf3_action_width_trial','--ignored','--nocapture'],env=env,
                     stdout=sp.PIPE,stderr=sp.STDOUT,check=True,text=True)
            rows=re.findall(r'three_case (\w+) (\d+) (\S+) ([a-f0-9]{64})',r.stdout)
            if 'test result: ok. 1 passed;' not in r.stdout or [(g,k)for g,k,_,_ in rows]!=names:
                raise ValueError('incomplete benchmark')
            counts=[int(v)for v in re.findall(r'CASH_COLLAPSED (\d+)',r.stdout)]
            if mode=='control':
                if counts:
                    raise ValueError('control unexpectedly changed')
                counts=[0]*len(rows)
            elif not any(counts):
                raise ValueError('optimization not exercised')
            for (game,key,sec,h),n in zip(rows,counts,strict=True):
                if mode!='cash' and h!=fixture[game]['hashes'][key]:
                    raise ValueError(('changed exact table',game,key,h))
                base=root/'0'/f'{game}-{key}.json'
                real=out/base.name
                x,y=[json.loads(f.read_bytes())for f in (base,real)]
                b,t=[np.asarray(d.pop('active'))for d in (x,y)]
                if x!=y or b.shape!=(3,169) or t.shape!=b.shape:
                    raise ValueError('mismatched diagnostic, folded seat, or incomplete table')
                np.testing.assert_allclose(b,t,atol=1e-11,rtol=0,equal_nan=False)
                item=report['cases'].setdefault(game,{}).setdefault(mode,dict(sites={},hashes={},timings=[],delta=0.,unequal=0))
                if item['hashes'].setdefault(key,h)!=h or item['sites'].setdefault(key,n)!=n:
                    raise ValueError('nondeterministic change')
                item['delta']=max(item['delta'],float(np.max(abs(t-b))))
                if i<3:
                    item['unequal']+=int((t!=b).sum())
                item['timings'].append(float(sec))
            print('CASH_SKIP_CASE',mode,sum(counts),flush=True)
    for game,items in report['cases'].items():
        for mode,item in items.items():
            times=item['timings']
            base=items['control']['timings']
            item['ratio']=median(times)/median(base)
            item['wins']=sum(x<y for x,y in zip(times,base,strict=True))
            if not min(times)>0:
                raise ValueError('invalid clock')
            print('CASH_RATIO',game,mode,item['ratio'],item['wins'],item['delta'],flush=True)
    with a.out.open('x',encoding='utf8')as f:
        json.dump(report,f,indent=2,allow_nan=False)
        f.write('\n')


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for name in ('binary','reference','out'):
        p.add_argument(name,type=Path)
    run(p.parse_args())
