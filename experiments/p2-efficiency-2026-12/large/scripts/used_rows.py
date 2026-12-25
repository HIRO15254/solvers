"""Time conversion of the entire strategy vs rows reachable on a batch of boards."""
from argparse import ArgumentParser
import json
from pathlib import Path

from ordered_train import load, write
from real_sibling import run, times
from screen import checksum


def summary(rows):
    active=sum(r['used'] for r in rows)
    slots=sum(r['slots'] for r in rows)
    return dict(active=active,slots=slots,share=active/slots,shorter=sum(times([r])['delta']<0 for r in rows),
                **times(rows))


def collect(log,ref):
    lines=log.read_text(encoding='utf-8').splitlines()
    dims,=[list(map(int,s.partition('REAL_TREE ')[2].split())) for s in lines if 'REAL_TREE ' in s]
    if dims!=[ref[k] for k in ('decisions','nodes','hu')] or not any('test result: ok. 1 passed;' in s for s in lines):
        raise ValueError('incomplete trial')
    rows=[json.loads(s.partition('USED_ROWS ')[2]) for s in lines if s.startswith('USED_ROWS ')]
    expected={(r['z'],n,s):r for r in ref['samples'] for n in (8,32) for s in (13401,13402)}
    for r in rows:
        old=expected.pop((r['z'],r['count'],r['seed']))
        first=r['seed']-13401
        if (any(r[k]!=old[k] for k in ('slots','variant','spr','nodes')) or
                r['order']!=[first^i for i in (0,1,1,0,1,0,0,1)] or len(r['ns'])!=8 or min(r['ns'])<=0 or
                not 0<r['used']<=r['slots'] or len(r['digest'])!=64):
            raise ValueError('incorrect rows, sequence or elapsed time')
    if expected:
        raise ValueError('missing sample')
    totals={str(n):summary([r for r in rows if r['count']==n]) for n in (8,32)}
    print('USED_TIMES',totals,flush=True)
    return dict(samples=rows,by_boards=totals)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','root','log','records'):
        p.add_argument(k,type=Path)
    p.add_argument('--saved',action='store_true')
    a=p.parse_args()
    ref=load(a.records/'real-sibling.json')
    for filename,digest in ref['source'].items():
        directory=a.root if filename=='2-1000.json' else a.root/'part1000-run'
        if checksum(directory/filename)!=digest:
            raise ValueError('different Large configuration or strategy')
    if not a.saved:
        run(a.binary,a.cache,a.root,a.log)
    write(a.records/'used-rows.json',dict(binary=checksum(a.binary),source=ref['source'],**collect(a.log,ref)))
