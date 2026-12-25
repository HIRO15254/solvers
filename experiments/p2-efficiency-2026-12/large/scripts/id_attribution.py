"""Bridge actual tail prices to native evaluation at fixed nonblind RFI classes, seat by seat."""
from argparse import ArgumentParser
import json
from math import fsum,isclose
from pathlib import Path
from statistics import mean

from id_windows import load,write,checksum,snapshot,stats,rfi,gap


def combine(seq,key,i):
    mass=fsum(r['mass'][i] for r in seq)
    if mass<=0:
        raise ValueError('missing open mass')
    return fsum(r[key][i] for r in seq)/mass


def components(v):
    # Two possible paths between the four corners. Split the interaction equally.
    return dict(history=v['raw']-v['tail'],boards=v['cc']-v['raw'],
                pf=((v['ac']-v['cc'])+(v['aa']-v['ca']))/2,
                hu=((v['ca']-v['cc'])+(v['aa']-v['ac']))/2,
                fit=v['display']-v['aa'])


def aggregate(hands,draw):
    def values(h):
        a,b=h['draws']
        return {k:(a[k]+b[k])/2 for k in a} if draw is None else h['draws'][draw]
    points=[]
    for h in hands:
        v=values(h)
        points.append(dict(w=h['w'],v=v,part=components(v)))
    stages={k:stats(points,lambda h:h['v'][k]) for k in points[0]['v']}
    effects={k:stats(points,lambda h:h['part'][k]) for k in points[0]['part']}
    signed=components({k:v['signed'] for k,v in stages.items()})
    absolute=components({k:v['absolute'] for k,v in stages.items()})
    for key,v in effects.items():
        if not isclose(v['signed'],signed[key],abs_tol=1e-12):
            raise ValueError('invalid attribution')
    for field,part in [('signed',signed),('absolute',absolute)]:
        if not isclose(fsum(part.values()),stages['display'][field]-stages['tail'][field],abs_tol=1e-12):
            raise ValueError('bridge does not close')
    return dict(count=len(hands),stages=stages,signed=signed,absolute=absolute,
                magnitude={k:v['absolute'] for k,v in effects.items()})


def collect(a,c,g):
    path=a.study/'study193'/c/g
    src=path/'stderr.log'
    base=snapshot(path)
    m=base['meta']
    train=rfi(path/'training.jsonl.zst')
    seq={p:{False:[],True:[]} for p in train}
    controls={}
    with src.open(encoding='utf8') as stream:
        for line in stream:
            if line.startswith('ID_BRIDGE '):
                r=json.loads(line[10:]);seq[r['actor']][r['pf']].append(r)
            if line.startswith('ID_NOSLOPE '):
                r=json.loads(line[11:]);controls[r['actor'],r['draw']]=r['ev']
    max_train=max_off=0.
    for p,books in seq.items():
        for rec in books.values():
            if [r['t'] for r in rec]!=list(range(m['steps']-m['window']+1,m['steps']+1)):
                raise ValueError('not a complete tail')
        current,final=books[False],books[True]
        if any(r['mass']!=final[0]['mass'] for r in final):
            raise ValueError('average reach drift')
        for i in range(169):
            x=combine(current,'fitted',i);y=gap(train[p]['recent_ev'][i])
            max_train=max(max_train,abs(x-y))
            if not isclose(x,y,rel_tol=1e-11,abs_tol=1e-11):
                raise ValueError(('training mismatch',p,i,x,y))
            for j,key in enumerate('ab'):
                x=combine(final[:1],key+'1',i);y=gap(controls[p,m['eval_seed']+j][i])
                max_off=max(max_off,abs(x-y))
                if not isclose(x,y,rel_tol=1e-6,abs_tol=1e-6):
                    raise ValueError(('native no-regression mismatch',p,i,x,y))
    hands=base.pop('hands')
    for h in hands:
        p,i=h['actor'],h['index']
        current,final=seq[p][False],seq[p][True]
        h['draws']=[dict(all=h['all'],tail=h['tail'],raw=combine(current,'train0',i),cc=combine(current,key+'0',i),
                         ac=combine(final,key+'0',i),ca=combine(current,key+'1',i),aa=combine(final[:1],key+'1',i),
                         display=h['prices']['all-all'][j]) for j,key in enumerate('ab')]
        del h['prices'],h['all'],h['tail']
    groups={'total':hands,**{s:[h for h in hands if h['seat']==s] for s in sorted({h['seat'] for h in hands})}}
    base.update(bridge=checksum(src),control=checksum(a.records/f'depth-train-{c}-{g}.json'),
                code=[checksum(a.records/'scripts'/k) for k in ('id_bridge.rs','id-bridge.patch')],
                binary=load(path/'trial.json')['binary'],max_train=max_train,max_off=max_off,
                groups={s:[aggregate(v,j) for j in (None,0,1)] for s,v in groups.items()})
    print('BRIDGE',c,g,'checks',max_train,max_off)
    for s,measures in base['groups'].items():
        x=measures[0]
        print(s,x['count'],'signed stages',[round(r['signed'],5) for r in x['stages'].values()],
              'effects',[round(r,5) for r in x['signed'].values()], 'absolute effects',[round(r,5) for r in x['absolute'].values()],flush=True)
    out=a.records/f'id-attribution-{c}-{g}.json'
    detail=path/'id-hands.json'
    if a.stage=='check':
        if load(out)!=base or load(detail)!=hands:
            raise ValueError('attribution changed')
    else:
        write(out,base)
        write(detail,hands)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('collect','check'))
    p.add_argument('case',choices=('N3','N4'))
    p.add_argument('learners',nargs='+',choices=('a','b'))
    a=p.parse_args()
    for g in a.learners:
        collect(a,a.case,g)
