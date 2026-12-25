"""Test packed rank scans and paired settlement on the unchanged Large inputs."""
from argparse import ArgumentParser
from pathlib import Path
import json

from ordered_train import load,write
from real_sibling import run,times
from screen import checksum


def collect(log,ref):
    lines=log.read_text(encoding='utf-8').splitlines()
    dims,=[list(map(int,s.partition('REAL_TREE ')[2].split())) for s in lines if 'REAL_TREE ' in s]
    if dims!=[ref[k] for k in ('decisions','nodes','hu')] or not any('test result: ok. 1 passed;' in s for s in lines):
        raise ValueError('incomplete large replay')
    rows=[json.loads(s.partition('REAL_PACKED ')[2]) for s in lines if s.startswith('REAL_PACKED ')]
    old={(r['z'],r['seed']):r for r in ref['samples']}
    expected={(z,s+offset) for z,s in old for offset in (0,300)}
    for r in rows:
        key=r['z'],r['seed']
        expected.remove(key)
        historical=key in old
        prev=old[key] if historical else old[key[0],key[1]-300]
        if (any(prev[k]!=r[k] for k in ('slots','order','nodes')) or len(r['ns'])!=4 or min(r['ns'])<=0 or
                r['count']!=(8 if historical else 32) or len(r['digest'])!=64 or r['hits'][0]<=0 or
                (historical and r['digest']!=prev['digest'])):
            raise ValueError(('different subtree, order or prior output',key))
    if expected or not any(t['hits'][1] for t in rows):
        raise ValueError('incomplete coverage')
    def group(items):
        return dict(**times(items),faster=sum(times([r])['delta']<0 for r in items),
                    scans=sum(r['hits'][0] for r in items),pairs=sum(r['hits'][1] for r in items))
    draws={str(s):group([r for r in rows if r['seed']==s]) for s in (13301,13302,13601,13602)}
    counts={str(n):group([r for r in rows if r['count']==n]) for n in (8,32)}
    print('PACKED_TRANSFER',counts,flush=True)
    print('PACKED_DRAWS',draws,flush=True)
    return dict(samples=rows,draws=draws,counts=counts)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','root','log','records'):
        p.add_argument(k,type=Path)
    p.add_argument('--saved',action='store_true')
    a=p.parse_args()
    ref=load(a.records/'real-sibling.json')
    for name,digest in ref['source'].items():
        directory=a.root if name=='2-1000.json' else a.root/'part1000-run'
        if checksum(directory/name)!=digest:
            raise ValueError('different Large source')
    if not a.saved:
        run(a.binary,a.cache,a.root,a.log)
    write(a.records/'real-packed.json',dict(binary=checksum(a.binary),source=ref['source'],**collect(a.log,ref)))
