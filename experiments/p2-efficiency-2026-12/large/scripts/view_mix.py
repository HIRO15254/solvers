"""Isolate per-hand Call/3bet substitutions from changes in how often BB defends at all."""
from argparse import ArgumentParser
import json
from math import fsum,isclose
from pathlib import Path
from statistics import mean

from compare import COMBOS,TOTAL_COMBOS
from held_train import MODES,load,write,checksum,rows
from paired_bank import DRAWS,original_price


def target(n,seats):
    seq=n['path']
    return (n['actor']==2 and len(seq)==seats-1 and seq.count('fold')==seats-2 and
            sum(x.startswith('raise-to:') for x in seq)==1)


def opposing(a,b):
    return min(max(a,0),max(-b,0))-min(max(-a,0),max(b,0))


def shift(p,q):
    # Move only as much Call as the same hand gives up in raises, or conversely.
    dc,dr=q[1]-p[1],q[2]-p[2]
    x=opposing(dc,dr)
    y=opposing(dc,q[0]-p[0])
    out=[p[0],p[1]+x,p[2]-x]
    if (min(out)<-1e-14 or max(out)>1+1e-14 or abs(fsum(out)-1)>1e-12 or abs(x+y-dc)>1e-12 or
            any(not min(a,b)-1e-14<=z<=max(a,b)+1e-14 for z,a,b in zip(out,p,q,strict=True))):
        raise ValueError('invalid share change')
    return x,y,out


def price_rows(a,c,ref,old,i,m,seats):
    groups=[]
    for j in range(2):
        entry=ref['paired'][m][2*i+j]
        d=entry['draw']
        path=(original_price(a.study,c,old,'shared',i,d) if m=='normal' else
              a.study/'study189'/c/'end'/f'control{i}-all-{d}.jsonl.zst')
        if entry['learner']!=i or d!=DRAWS[c]+j or checksum(path)!=entry['prices']:
            raise ValueError('price mismatch')
        groups.append({tuple(r['path']):r for r in rows(path) if target(r,seats)})
    if groups[0].keys()!=groups[1].keys() or len(groups[0])!=seats-1:
        raise ValueError('missing isolated BB defense')
    return groups


def frequency(probs):
    return [fsum(w*p for w,p in zip(COMBOS,v,strict=True))/TOTAL_COMBOS for v in zip(*probs,strict=True)]


def direct(z,probs,changed):
    if any(abs(x-y)>1e-12 for p,q in zip(z['probabilities'],probs,strict=True) for x,y in zip(p,q,strict=True)):
        raise ValueError('wrong probabilities at BB response')
    # Same unconditional 1,326-combo weights as the price diagnostic. Do not sum these across paths.
    return fsum((v-u)*price*w for p,q,e,w in zip(probs,changed,z['ev'],COMBOS,strict=True)
                for u,v,price in zip(p,q,e,strict=True))/TOTAL_COMBOS


def analyze(a,c):
    seats=int(c[1])
    src=a.records/f'held-end-{c}.json'
    ref=load(src)
    old=a.records/f'paired-end-{c}.json'
    if not ref['reused'] or ref['source']!=checksum(old):
        raise ValueError('different pricing base')
    previous=load(old)
    root=a.study/'study191'/c
    cases=[]
    for i,g in enumerate('ab'):
        t=a.records/f'held-train-{c}-{g}.json'
        if checksum(t)!=ref['training'][i]:
            raise ValueError('different training')
        trial=load(t)
        files=[a.study/'study189'/c/g/m/'pf-all.json' for m in MODES]
        if [checksum(p) for p in files]!=[trial['runs'][m]['hashes']['pf-all.json'] for m in MODES]:
            raise ValueError('different endpoints')
        prices=[price_rows(a,c,ref,previous,i,m,seats) for m in MODES]
        docs=list(map(load,files))
        paths=[]
        for left,right in zip(*(d['nodes'] for d in docs),strict=True):
            if any(left[k]!=right[k] for k in ('actor','actions','path')):
                raise ValueError('different PF tree')
            if not target(left,seats):
                continue
            key=tuple(left['path'])
            actions=left['actions']
            if (len(actions)!=3 or actions[0]!='fold' or not actions[1].startswith('call:') or not actions[2].startswith('raise-to:')
                    or any(p[key]['actions']!=actions for group in prices for p in group)):
                raise ValueError('different response menu')
            x,y=left['probabilities'],right['probabilities']
            changes=[shift(p,q) for p,q in zip(x,y,strict=True)]
            a1=[v[2] for v in changes]
            b1=[shift(q,p)[2] for p,q in zip(x,y,strict=True)]
            direct_gains=[[direct(p[key],v,z) for p in group] for group,v,z in zip(prices,(x,y),(a1,b1),strict=True)]
            def amount(j,sign):
                return fsum(w*max(0,sign*change[j]) for w,change in zip(COMBOS,changes,strict=True))/TOTAL_COMBOS
            raise_in,raise_out,fold_in,fold_out=[amount(j,s) for j in (0,1) for s in (1,-1)]
            before,after=frequency(x),frequency(y)
            if not isclose(after[1]-before[1],raise_in-raise_out+fold_in-fold_out,abs_tol=1e-12):
                raise ValueError('unaccounted Call change')
            paths.append(dict(path=key,actions=actions,before=before,after=after,raise_in=raise_in,raise_out=raise_out,
                              fold_in=fold_in,fold_out=fold_out,direct=direct_gains))
            left['probabilities'],right['probabilities']=a1,b1
        if len(paths)!=seats-1:
            raise ValueError('wrong path count')
        hashes=[]
        for m,doc in zip(MODES,docs,strict=True):
            path=root/g/f'{m}.json'
            if a.stage=='make':
                path.parent.mkdir(parents=True,exist_ok=True)
                write(path,doc)
            if load(path)!=doc:
                raise ValueError('different fixed-Fold hybrid')
            hashes.append(checksum(path))
        cases.append(dict(seed=trial['seed'],hashes=hashes,paths=paths))
        print('MIX',c,g,'direct',[[round(mean(v),6) for v in r['direct']] for r in paths],
              'Call change from raise / fold pp',[(r['path'],round(100*(r['raise_in']-r['raise_out']),3),
              round(100*(r['fold_in']-r['fold_out']),3)) for r in paths],flush=True)
    out=dict(case=c,source=checksum(src),cases=cases)
    file=a.records/f'view-mix-{c}.json'
    if a.stage=='check':
        if load(file)!=json.loads(json.dumps(out,allow_nan=False)):
            raise ValueError('changed substitution')
    else:
        write(file,out)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for key in ('study','records'):
        p.add_argument(key,type=Path)
    p.add_argument('stage',choices=('make','check'))
    p.add_argument('cases',nargs='+',choices=DRAWS)
    a=p.parse_args()
    for c in a.cases:
        analyze(a,c)
