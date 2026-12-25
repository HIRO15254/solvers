"""Compare folded-player shortcuts inside two complete 3-way refreshes."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import re
import subprocess as sp
import tempfile
from time import perf_counter

import numpy as np

from first_response import stream
from panel import gap
from rank_pairs import case_text
from screen import checksum


def compare(base,test):
    worst=0.
    tv=0.
    changed=0
    for a,b in zip(stream(base),stream(test),strict=True):
        if any(a[k]!=b[k]for k in ('actor','actions','path')):
            raise ValueError('different decision tree')
        d=abs(np.asarray(a['probabilities'])-np.asarray(b['probabilities']))
        if not np.all(np.isfinite(d)):
            raise ValueError('nonfinite strategy')
        worst=max(worst,float(d.max()))
        tv=max(tv,float(d.sum(1).max())/2)
        changed+=int((d!=0).sum())
    return dict(max_gap=worst,max_tv=tv,changed=changed)


def run(a):
    result=dict(binary=checksum(a.binary),original=checksum(a.original),runs=[])
    with tempfile.TemporaryDirectory(dir=a.report.parent)as t:
        root=Path(t)
        cfg=root/'input.toml'
        cfg.write_text(case_text('refresh'),encoding='utf8',newline='\n')
        result['config']=checksum(cfg)
        order=['original','control','row','cash']
        for i,mode in enumerate(order+order[::-1]):
            folder=root/str(i)
            folder.mkdir()
            env=dict(os.environ,LARGE_TELEMETRY=str(folder),RAYON_NUM_THREADS='1',FOLD_PROBE=mode)
            binary=a.original if mode=='original'else a.binary
            start=perf_counter()
            raw=sp.check_output([binary,'solve',cfg,'--out',folder/'run','--threads','1'],env=env,stderr=sp.STDOUT)
            wall=perf_counter()-start
            phases=[json.loads(line[8:])for line in raw.splitlines()if line.startswith(b'QUALITY ')]
            grades={}
            for p in phases:
                item=p['eval']
                item.pop('evaluation_seconds')
                grades[f"{p['phase']}-{p['t']}"]=item
            if len(grades)!=len(phases) or '1-3'not in grades or '2-4'not in grades:
                raise ValueError('incomplete two-pass run')
            refresh=[(int(k),int(n),int(f),float(x))for k,n,f,x in re.findall(rb'leaf3 refresh iteration=(\d+) solved=(\d+) fallbacks=(\d+) seconds=([\d.]+)',raw)]
            if [(k,n,f)for k,n,f,_ in refresh][-2:]!=[(1,17,0),(4,17,0)]:
                raise ValueError(('refresh mismatch',refresh))
            hits=list(map(int,re.findall(rb'FOLD_PROBE (\d+)',raw)))
            if bool(sum(hits))!=(mode in ('cash','row')):
                raise ValueError('missing or unexpected fold shortcuts')
            paths={f.stem:f for f in folder.glob('*.json') if re.fullmatch(r'[12]-\d+',f.stem)}
            ids={k:checksum(f) for k,f in paths.items()}
            writes=[json.loads(line[8:]) for line in raw.splitlines() if line.startswith(b'COMPUTE ')]
            expected={f"{p['phase']}-{p['t']}" for p in writes if p['save']}
            if ids.keys()!=expected or not {'1-1','1-3','2-1','2-4'}<=expected:
                raise ValueError(('missing PF snapshot',expected,ids.keys()))
            if not i:
                reference=grades
                baseline=paths
            if paths.keys()!=baseline.keys() or grades.keys()!=reference.keys():
                raise ValueError('different save schedule')
            diff={k:compare(baseline[k],f)for k,f in paths.items()if ids[k]!=checksum(baseline[k])}
            ev={k:gap(reference[k],g)for k,g in grades.items()}
            if mode!='cash'and (diff or grades!=reference):
                raise ValueError(('changed exact solve',mode,diff,ev))
            score=grades['2-4']['nash_conv']/3
            result['runs'].append(dict(mode=mode,wall=wall,refresh=refresh,hits=hits,profiles=ids,
                                       delta=diff,evaluation_error=ev,mean=score))
            print('FOLD_LIVE_CASE',mode,wall,sum(x[-1]for x in refresh),sum(hits),score,max(ev.values()),diff.get('2-4'),flush=True)
    with a.report.open('x',encoding='utf8')as f:
        json.dump(result,f,indent=2,allow_nan=False)
        f.write('\n')


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for field in ('original','binary','report'):
        p.add_argument(field,type=Path)
    run(p.parse_args())
