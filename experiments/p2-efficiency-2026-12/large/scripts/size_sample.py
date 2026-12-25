"""Weight repeated paired observations by the actual HU site population, not PF reach."""
from argparse import ArgumentParser
import json
from pathlib import Path

from ordered_train import load,write
from real_sibling import run,times
from screen import checksum


DRAWS=(14301,14302)


def estimate(bins,rows,panel=None,seed=None,by_nodes=False):
    total=[0.,0.]
    for group in bins:
        picks=group['selected']
        if panel is not None:
            picks=[picks[panel%len(picks)]]
        visits=[r for r in rows if (seed is None or r['seed']==seed) and [r['nodes'],r['z']] in picks]
        if len(visits)!=len(picks)*(2 if seed is None else 1):
            raise ValueError('missing sample')
        # Every mode is timed twice per visit. The alternative ratio estimate
        # matches the total node count rather than the number of sites.
        population=sum((int(n) if by_nodes else 1)*v for n,v in group['sizes'].items())
        observed=sum(r['nodes'] if by_nodes else 1 for r in visits)
        t=times(visits)
        for k,name in enumerate(('base_ns','reuse_ns')):
            total[k]+=t[name]*population/(2*observed)
    return dict(base_ns=total[0],reuse_ns=total[1],delta=100*(total[1]/total[0]-1))


def collect(log,ref):
    lines=log.read_text(encoding='utf-8').splitlines()
    dims,=[list(map(int,x.partition('REAL_TREE ')[2].split())) for x in lines if 'REAL_TREE ' in x]
    if dims!=[ref[k] for k in ('decisions','nodes','hu')] or not any('test result: ok. 1 passed;' in x for x in lines):
        raise ValueError('different Large tree or incomplete replay')
    bins=[json.loads(x.partition('REAL_BIN ')[2]) for x in lines if x.startswith('REAL_BIN ')]
    rows=[json.loads(x.partition('REAL_PACKED ')[2]) for x in lines if x.startswith('REAL_PACKED ')]
    expected=set()
    ids=set()
    for b in bins:
        sizes=b['sizes']
        count=sum(sizes.values())
        if len(b['selected'])!=min(2,count) or any(1<<(int(n)-1).bit_length()!=b['cap'] for n in sizes):
            raise ValueError('incorrect size stratum')
        for n,z in b['selected']:
            if z in ids or str(n) not in sizes:
                raise ValueError('wrong selected site')
            ids.add(z)
            expected.update((n,z,s) for s in DRAWS)
        b['sites']=count
        b['nodes']=sum(int(n)*v for n,v in sizes.items())
    if sum(b['sites'] for b in bins)!=ref['hu'] or len({b['cap'] for b in bins})!=len(bins):
        raise ValueError('incomplete census')
    for r in rows:
        expected.remove((r['nodes'],r['z'],r['seed']))
        order=[0,1,1,0] if r['seed']==DRAWS[0] else [1,0,0,1]
        if (r['count']!=32 or len(r['ns'])!=4 or min(r['ns'])<=0 or r['order']!=order or
                len(r['digest'])!=64 or r['hits'][0]<=0):
            raise ValueError('invalid timing pair')
    if expected or not any(r['hits'][1] for r in rows):
        raise ValueError('missing coverage')
    earlier={r['z'] for r in ref['samples']}
    result=dict(bins=bins,samples=rows,overlap=sorted(ids&earlier),sites=len(ids),
                quicker=sum(times([r])['delta']<0 for r in rows),raw=times(rows),weighted=estimate(bins,rows),
                nodes=estimate(bins,rows,by_nodes=True),panels=[estimate(bins,rows,panel=j) for j in (0,1)],
                draws=[estimate(bins,rows,seed=s) for s in DRAWS],
                split=[[estimate(bins,rows,panel=j,seed=s) for s in DRAWS] for j in (0,1)])
    for b in bins:
        b['timing']=estimate([b],rows)
        b['share']=b['timing']['base_ns']/result['weighted']['base_ns']
        print('BIN',b['cap'],b['sites'],b['selected'],round(b['share'],4),round(b['timing']['delta'],3))
    print('CENSUS',result['sites'],result['overlap'],result['quicker'],result['weighted'],result['nodes'])
    print('PANELS',[[round(t['delta'],4) for t in g] for g in result['split']])
    return result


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
    write(a.records/'size-sample.json',dict(binary=checksum(a.binary),source=ref['source'],**collect(a.log,ref)))
