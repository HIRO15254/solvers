"""Hold current HU, replace PF groups along opposite paths, retaining separate price denominators."""
from argparse import ArgumentParser
from collections import defaultdict
import json
from math import isclose,fsum
from pathlib import Path
from statistics import mean

from id_attribution import combine,load,write,stats,checksum


NAMES=['open','follow','blinds','other']


def decompose(v):
    # No fourth role at a three-handed table.
    if 7 not in v:
        v=dict(v);v[7]=v[15];v[8]=v[0]
    paths=[[0,1,3,7,15],[15,14,12,8,0]]
    forward,reverse=[[v[b]-v[a] for a,b in zip(path,path[1:])] for path in paths]
    # 193 uses the live reaches. The fold-card factors on a later seat's turn
    # are still those from the iteration start. Even mask 0 refreshes them.
    refresh=v[0]-v[-1]
    effects=[(x-y)/2 for x,y in zip(forward,reverse)]
    if not isclose(refresh+fsum(effects),v[15]-v[-1],abs_tol=1e-11):
        raise ValueError('incomplete ownership attribution')
    return dict(current=v[-1],average=v[15],parts=dict(refresh=refresh,**dict(zip(NAMES,effects))),
                first=[refresh,*forward],last=[refresh,*(-x for x in reverse)])


def summary(hands,j):
    def price(h,m):
        return mean(h['ev'][m]) if j is None else h['ev'][m][j]
    v={mask:stats(hands,lambda h:price(h,mask)) for mask in hands[0]['ev']}
    return {field:decompose({m:x[field] for m,x in v.items()}) for field in ('signed','absolute')}


def run(a,c,g):
    src=a.study/'study194'/c/g/'roles'
    former=a.study/'study193'/c/g
    ref=a.records/f'id-attribution-{c}-{g}.json'
    old=load(ref)
    if checksum(former/'stderr.log')!=old['bridge']:
        raise ValueError('changed original log')
    data=defaultdict(list)
    with (src/'stderr.log').open(encoding='utf8') as stream:
        for line in stream:
            if line.startswith('ROLE '):
                r=json.loads(line[5:]);data[r['actor'],r['mask']].append(r)
    n=int(c[1]);m=old['meta']
    actors=set(range(n))-{1,2}
    masks=(0,1,3,7,15,14,12,8) if n==4 else (0,1,3,15,14,12)
    if set(data)!={(p,k) for p in actors for k in masks} or any([r['t'] for r in rs]!=list(range(m['steps']-m['window']+1,m['steps']+1)) for rs in data.values()):
        raise ValueError('incomplete path')
    hands=load(former/'id-hands.json')
    err=0.
    # Compare every endpoint with the same reach convention for every class.
    # BTN acts first, so its current cards are identical after recomputation.
    seen=set()
    with (former/'stderr.log').open(encoding='utf8') as stream:
        for line in stream:
            if not line.startswith('ID_BRIDGE '):
                continue
            r=json.loads(line[10:])
            if not r['pf'] and r['actor']!=0:
                continue
            k=(r['actor'],15 if r['pf'] else 0)
            q=data[k][r['t']-m['steps']+m['window']-1]
            if q['t']!=r['t'] or any(q[x]!=r[y] for x,y in [('mass','mass'),('a','a0'),('b','b0')]):
                raise ValueError('different endpoint under identical reach convention')
            seen.add((*k,q['t']))
    if len(seen)!=(len(actors)+1)*m['window']:
        raise ValueError('missing paired endpoints')
    for h in hands:
        h['ev']={k:[combine(data[h['actor'],k],key,h['index']) for key in 'ab'] for k in masks}
        draws=h.pop('draws')
        h['ev'][-1]=[x['cc'] for x in draws]
        for j,x in enumerate(draws):
            err=max(err,abs(h['ev'][15][j]-x['ac']))
    if err>1e-10:
        raise ValueError(('changed endpoints',err))
    groups={'total':hands,**{s:[h for h in hands if h['seat']==s] for s in sorted({h['seat'] for h in hands})}}
    result=dict(reference=checksum(ref),patch=checksum(a.records/'scripts/id-roles.patch'),trial=checksum(src/'trial.json'),
                log=checksum(src/'stderr.log'),max_error=err,meta=m,groups={})
    for k,hs in groups.items():
        values=[summary(hs,j) for j in (None,0,1)]
        for i,r in enumerate(values):
            for field in r:
                for key,label in [('current','cc'),('average','ac')]:
                    if not isclose(r[field][key],old['groups'][k][i]['stages'][label][field],abs_tol=1e-10):
                        raise ValueError('changed weighted price')
        result['groups'][k]=dict(n=len(hs),values=values)
        for field,v in values[0].items():
            print(c,g,k,field,[round(x,5) for x in (v['current'],v['average'],*v['parts'].values())],flush=True)
    dest=a.records/f'id-roles-{c}-{g}.json'
    detail=src/'roles.json'
    if a.stage=='check':
        if load(dest)!=result or load(detail)!=json.loads(json.dumps(hands)):
            raise ValueError('different roles')
    else:
        write(dest,result);write(detail,hands)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('collect','check'))
    p.add_argument('case',choices=('N3','N4'))
    p.add_argument('groups',nargs='+',choices=['a','b'])
    a=p.parse_args()
    for g in a.groups:
        run(a,a.case,g)
