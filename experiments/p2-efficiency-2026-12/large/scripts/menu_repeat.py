"""Estimate paired evaluation noise without treating hands or PF learners as independent draws."""
from argparse import ArgumentParser
from math import isclose,fsum,sqrt
from pathlib import Path
import json

from menu_components import MODES,SEEDS,load,checksum


# Each column is fixed across both evaluation draws. A=single, X=only three-way swapped, B=both.
CONTRASTS={'hu':(1,2),'all':(0,2),'first_hu':(4,5),'first_all':(3,5),'pf_single':(0,3),'pf_multi':(2,5)}


def pairs(records,c):
    src=records/f'menu-components-{c}.json'
    receipt=load(src)
    original=records/f'menu-hands-{c}.json'
    if receipt['case']!=c or receipt['source']!=checksum(original):
        raise ValueError('different source')
    _,draw=SEEDS[c]
    rows={}
    for s in receipt['samples']:
        k=(s['learner'],s['draw'],s['mode'])
        by_hand={(r['seat'],r['hand']):r for r in s['hands']}
        if k in rows or len(by_hand)!=len(s['hands']) or set(s['seats'])!={str(seat) for seat,_ in by_hand}:
            raise ValueError('duplicate group or hand')
        rows[k]=by_hand
    fixed=rows[0,draw,'control']
    if len(rows)!=8 or any(x.keys()!=fixed.keys() for x in rows.values()):
        raise ValueError('changed hand set')
    for i in range(2):
        for (s,h),r in fixed.items():
            w=r['weight']
            if not w>0 or any(x[s,h]['weight']!=w for x in rows.values()):
                raise ValueError('changed weights')
            values=[[p for m in MODES for p in rows[i,d,m][s,h]['values']] for d in [draw,draw+1]]
            yield dict(learner=i,seat=s,hand=h,weight=w,values=values)


def stats(rows,j,k):
    w=fsum(r['weight'] for r in rows)
    points=[(r['weight']/w,a[j],b[j],a[k],b[k]) for r in rows for a,b in [r['values']]]
    def avg(op):
        return fsum(m*op(a,b,x,y) for m,a,b,x,y in points)
    full=avg(lambda a,b,x,y:((x-a)**2+(y-b)**2)/2)
    cross=avg(lambda a,b,x,y:(x-a)*(y-b))
    noise=avg(lambda a,b,x,y:((x-a)-(y-b))**2/2)
    independent=avg(lambda a,b,x,y:((a-b)**2+(x-y)**2)/2)
    if not isclose(full,cross+noise,rel_tol=1e-11,abs_tol=1e-16):
        raise ValueError('inconsistent second moments')
    flip=avg(lambda a,b,x,y:((a*x<0)+(b*y<0))/2)
    repeat=avg(lambda a,b,x,y:a*x<0 and b*y<0 and a*b>0)
    return dict(n=len(rows),mse=full,cross=cross,noise=noise,independent=independent,
                rms=sqrt(full),draw_rms=sqrt(noise),shared_fraction=noise/independent if independent else None,
                mean_abs=avg(lambda a,b,x,y:(abs(x-a)+abs(y-b))/2),pooled_abs=avg(lambda a,b,x,y:abs((x-a+y-b)/2)),
                signed=avg(lambda a,b,x,y:(x-a+y-b)/2),agree=avg(lambda a,b,x,y:(x-a)*(y-b)>0),
                flip=flip,repeat=repeat,conditional=repeat/flip if flip else None)


def analyze(records,c):
    rows=list(pairs(records,c))
    groups={'all':rows,**{str(s):[r for r in rows if r['seat']==s] for s in sorted({r['seat'] for r in rows})}}
    result={}
    for name,(j,k) in CONTRASTS.items():
        result[name]={label:[stats(rs,j,k) for rs in (group,*([r for r in group if r['learner']==i] for i in (0,1)))]
                      for label,group in groups.items()}
    return dict(case=c,source=checksum(records/f'menu-components-{c}.json'),results=result)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    p.add_argument('--check',action='store_true')
    a=p.parse_args()
    for c in SEEDS:
        data=analyze(a.records,c)
        for key,group in data['results'].items():
            for label,(s,*_) in group.items():
                if label=='all' or key in ('hu','all'):
                    print(c,key,label,' '.join(f'{f}={v:.6f}' if v is not None else f'{f}=NA' for f,v in s.items() if f not in ('n','independent')))
        path=a.records/f'menu-repeat-{c}.json'
        if a.check:
            if load(path)!=data:
                raise ValueError(path)
        else:
            path.write_text(json.dumps(data,allow_nan=False,indent=2)+'\n',encoding='utf8')
