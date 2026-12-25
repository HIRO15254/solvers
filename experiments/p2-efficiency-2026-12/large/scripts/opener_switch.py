"""Attribute a four-seat profile change to three disjoint first-entry groups."""
from argparse import ArgumentParser
from itertools import takewhile
import json
from math import comb
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import numpy as np

from extend_reuse import measure
from panel import gap, grade
from screen import checksum


def split(base, candidate):
    if any(base[k]!=candidate[k] for k in ('format','version')):
        raise ValueError('different profile format')
    groups=[]
    for a,b in zip(base['nodes'], candidate['nodes'], strict=True):
        if any(a[k]!=b[k] for k in ('path','actor','actions')):
            raise ValueError('different trees')
        groups.append(sum(1 for _ in takewhile(lambda action:action=='fold',a['path'])))
    if set(groups)!={0,1,2}:
        raise ValueError('expected CO, BTN and blind blocks')
    return groups


def contribution(values):
    if len(values)!=8:
        raise ValueError('incomplete cube')
    x=np.asarray(values)
    parts=[]
    for bit in (1,2,4):
        parts.append(sum((x[i|bit]-x[i])/(3*comb(2,i.bit_count())) for i in range(8) if not i&bit))
    np.testing.assert_allclose(sum(parts),x[7]-x[0],rtol=0,atol=1e-12)
    return [part.tolist() for part in parts]


def run(a, tmp):
    proof=json.loads(a.proof.read_bytes())
    checkpoint=a.bank/'run/checkpoint.mwckpt'
    ref=a.bank/'2-96.json'
    for path,key in ((a.binary,'binary'),(checkpoint,'checkpoint'),(ref,'reference')):
        if checksum(path)!=proof[key]:
            raise ValueError('different grading setup')
    files=[ref]
    tests=[]
    for ext,control,cand in zip(proof['extensions'],a.controls,a.extensions,strict=True):
        seed=ext['seed']
        pair=[r for r in proof['rows'] if r['seed']==seed and r['matched']]
        if [r['control'] for r in pair]!=[True,False]:
            raise ValueError('missing matched pair')
        paths=[p/f"{r['t']}.json" for p,r in zip((control,cand),pair,strict=True)]
        if any(checksum(p)!=r['profile'] for p,r in zip(paths,pair,strict=True)):
            raise ValueError('incorrect profile')
        left,right=[json.loads(p.read_bytes()) for p in paths]
        groups=split(left,right)
        tests.append(dict(seed=seed,counts=[groups.count(i) for i in range(3)],pair=pair))
        for mask in range(8):
            if mask in (0,7):
                files.append(paths[int(mask==7)])
                continue
            rows=[(right if mask&(1<<g) else left)['nodes'][j] for j,g in enumerate(groups)]
            path=tmp/f'{seed}-{mask}.json'
            path.write_text(json.dumps(dict(left,nodes=rows),separators=(',',':'),allow_nan=False),encoding='utf8')
            files.append(path)
    os.environ['PANEL_VERIFY_FIRST']='1'
    values=grade(a.binary,checkpoint,files,['--seed',str(proof['seed']),'--eval-boards',str(proof['boards'])])
    if gap(*values[:2])!=0 or measure(values[0],4)!=proof['stored']:
        raise ValueError('stored evaluation changed')
    metrics=['conv','worst','held','aux']
    for i,test in enumerate(tests):
        records=values[2+i*8:10+i*8]
        for expected,row in zip(test.pop('pair'),(records[0],records[7]),strict=True):
            if any(expected[k]!=v for k,v in measure(row,4).items()):
                raise ValueError('endpoint score mismatch')
        matrix=[[m[k] for k in metrics]+[s['gain'] for s in row['seats']] for row in records for m in [measure(row,4)]]
        test.update(matrix=matrix,contributions=contribution(matrix))
    return dict(source=checksum(a.proof),groups=['CO','BTN','blinds'],metrics=metrics+[s['seat'] for s in values[0]['seats']],tests=tests)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path)
    p.add_argument('bank',type=Path)
    p.add_argument('proof',type=Path)
    p.add_argument('--controls',nargs='+',type=Path,required=True)
    p.add_argument('--extensions',nargs='+',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    args=p.parse_args()
    with TemporaryDirectory(dir=args.out.parent) as tmp:
        report=run(args,Path(tmp))
    with args.out.open('x',encoding='utf8') as f:
        json.dump(report,f,allow_nan=False,indent=2)
        f.write('\n')
    print('OPENER_SWITCH',[(t['seed'],t['counts']) for t in report['tests']])
