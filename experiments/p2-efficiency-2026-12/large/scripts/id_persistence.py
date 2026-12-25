"""Split saved Large display prices by observed mixing persistence. No inferred training EV."""
from argparse import ArgumentParser
from math import isclose,fsum
from pathlib import Path

from checked_blinds import extract
from id_windows import CLASSES,COMBOS,load,write,checksum,stats
from reweight import mass


def block(x,y,left,right):
    # RFI is the actor's first turn: own realization is 1, independent of earlier folds.
    f=mass(left)/mass(right)
    v=(y-f*x)/(1-f)
    if v.min()<-1e-9 or v.max()>1+1e-9 or abs(f*x+(1-f)*v-y).max()>1e-10:
        raise ValueError('inconsistent RFI window')
    return v.clip(0,1)


def metrics(hands):
    if not hands:
        return None
    return dict(n=len(hands),weight=fsum(h['w'] for h in hands),pos=sum(h['ev']>0 for h in hands),
                close=sum(abs(h['ev'])<=.01 for h in hands),**stats(hands,lambda h:h['ev']))


def run(a):
    src=a.records/'split-eight-risk.json'
    proof=load(src)['profiles']['public']
    ref=a.study/'study172/public/predicted.json'
    paths=[a.study/'shelter'/f'2-{t}.json' for t in (800,900,1000)]
    if checksum(ref)!=proof['source'] or checksum(paths[2])!=load(a.records/'split-eight.json')['source']['public']['end']:
        raise ValueError('different Large solution')
    profiles=[]
    for path in paths:
        x,names=extract(path,8)
        if names[:6]!=[['fold','raise-to:3']]*6:
            raise ValueError('different opening menu')
        profiles.append(1-x[:6])
    x,y,z=profiles
    first,last=block(x,y,800,900),block(y,z,900,1000)
    stored={p:(op,ev) for p,op,ev in load(ref)['stored']}
    hands=[]
    for i,p in enumerate((3,4,5,6,7,0)):
        opens,ev=stored[p]
        if max(abs(z[i]-opens))>1e-10:
            raise ValueError('different final RFI')
        for j,f in enumerate(opens):
            if .1<=f<=.9:
                hands.append(dict(seat=proof['seats'][p],hand=CLASSES[j],p=f,w=COMBOS[j]*f*(1-f),ev=ev[j],
                                  early=float(first[i,j]),late=float(last[i,j])))
    parts={'all':hands,'both':[],'new':[],'out':[],'neither':[]}
    for h in hands:
        before=.1<=h['early']<=.9
        after=.1<=h['late']<=.9
        parts['both' if before and after else 'new' if after else 'out' if before else 'neither'].append(h)
    parts['late']=parts['both']+parts['new']
    result={k:metrics(v) for k,v in parts.items()}
    expected=proof['modes']['base']['cohorts']['public']
    if (any(not isclose(result['all'][k],expected[k],abs_tol=1e-12) for k in ('signed','absolute','positive')) or
            not isclose(result['all']['weight'],fsum(result[k]['weight'] for k in ('both','new','out','neither') if result[k]),abs_tol=1e-12)):
        raise ValueError('cohort split is not exhaustive')
    out=dict(source=checksum(src),profiles=[checksum(path) for path in paths],metrics=result,hands=hands)
    dest=a.records/'id-persistence.json'
    if a.stage=='check':
        if load(dest)!=out:
            raise ValueError('changed eight-player decomposition')
    else:
        write(dest,out)
    for k,v in result.items():
        print('LARGE',k,None if not v else [round(v[t],6) for t in ('n','pos','close','signed','absolute','positive','weight')])


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('collect','check'))
    run(p.parse_args())
