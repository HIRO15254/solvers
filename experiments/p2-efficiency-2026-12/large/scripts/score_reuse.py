"""Score actual full vs. cached refreshes on two fixed cash snapshots."""
from argparse import ArgumentParser
import json
import math
from pathlib import Path

from refresh_budget import change
from screen import checksum


def score(folder,plan):
    doc=json.loads(plan.read_bytes())
    if 'guard'in doc:
        raise ValueError('grade on a single held-out profile')
    nodes=json.loads((folder/'sample.json').read_bytes())
    kept=set(json.loads((folder/'reuse.json').read_bytes()))
    if len(nodes)!=doc['count'] or {int(k) for k in doc['risk']}!={n for n,_ in nodes}:
        raise ValueError('wrong sample')
    path=folder/'full.jsonl'
    with path.open('rb') as f:
        prior={}
        sources=set()
        for n,_ in nodes:
            r=json.loads(next(f))
            if n!=r['node']:
                raise ValueError('prior node order')
            prior[n]=r
            sources.add(r['source'])
        if len(sources)!=1:
            raise ValueError('multiple starting profiles')
        old=sources.pop()
        risk={}
        for n,_ in nodes:
            r=json.loads(next(f))
            if n!=r['node'] or any(r[k]!=prior[n][k] for k in ('active','path','pot')):
                raise ValueError('unaligned replay')
            def get(row,j):
                return row['table']['active'][j] if row['table'] is not None else None
            # The reference plan stores the sum over seats, so use their
            # maximum change rather than inferring unavailable seat weights.
            delta=max(change(get(r,i),get(prior[n],i),doc['chips'])for i in range(3))
            if not 0<=delta<=doc['chips']:
                raise ValueError('unexpected cash value spread')
            risk[n]=delta/doc['chips']*doc['risk'][str(n)]
            sources.add(r['source'])
        if len(sources)!=1 or old in sources or f.read(1):
            raise ValueError('expected one distinct later profile')
    new=sources.pop()
    lines=(folder/'log.txt').read_text(encoding='utf-8').splitlines()
    # The first measurement follows the libtest name on the same line.
    events=[line.partition('MEASURE ')[2].split()for line in lines if 'MEASURE 'in line]
    if [(name,int(skipped)) for name,skipped,_ in events]!=[(old,0),(new,0),(new,len(kept))]:
        raise ValueError('incorrect measurement order')
    if f'REPLAY_VERIFIED {len(nodes)} {len(kept)}' not in lines:
        raise ValueError('unverified native outputs')
    full,cached=[float(r[2])for r in events[1:]]
    def exposure(ids):
        return math.fsum(risk[n]for n in ids)
    actual=next(p for p in doc['plans']if set(p['chosen']['protected'])==kept)
    if not math.isclose(actual['stats']['protected']['risk'],math.fsum(doc['risk'][str(n)]for n in kept)):
        raise ValueError('inconsistent plan')
    return dict(earlier=old,later=new,n=len(nodes),reused=len(kept),full=full,cached=cached,
                ratio=cached/full,limit=actual['limit'],bound=actual['stats']['protected']['risk'],
                measured_bound=exposure(kept),ordinary_bound=exposure(actual['chosen']['ordinary']),
                alternatives=[dict(limit=p['limit'],measured_bound=exposure(p['chosen']['protected']))
                            for p in doc['plans']],tables=checksum(path),profile=doc['profile'])


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument('folder',type=Path)
    p.add_argument('plan',type=Path)
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    report=score(a.folder,a.plan)
    print('CACHE',report['reused'],report['ratio'],report['measured_bound'],report['ordinary_bound'])
    a.out.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
