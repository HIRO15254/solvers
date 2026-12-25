"""Eight-player endpoints: which conclusions survive fixing the very same hands across learners?"""
from argparse import ArgumentParser
from collections import Counter
from math import fsum, isclose
from pathlib import Path

from id_large_curve import CLASSES, COMBOS, SEATS, checksum, extract, load, metrics, prices, write


ORDER = ('standard500', 'standard1000', 'public500', 'public1000')
SOURCE = {'standard': ('protected','steady'), 'public': ('shelter','harbor')}


def read_all(a):
    earlier = load(a.records/'id-large-curve.json')
    split = load(a.records/'split-eight.json')['source']
    profiles, evaluations, sources = {}, {}, {}
    for arm, (folder, pf) in SOURCE.items():
        identity = load(a.study/folder/'identity.json')
        for t in (500,1000):
            name = arm + str(t)
            root = a.study/folder/f'part{t}-run'
            path = a.study/('challenger' if name=='public500' else pf)/f'2-{t}.json'
            x, labels = extract(path,8)
            profile = 1-x[:6]
            proof, ev = prices(a.reader,root,t,profile)
            report = load(root/'run.json')
            hashes = {key:checksum(root/key) for key in ('run.toml','pass1.profile.json')}
            if (labels[:6] != [['fold','raise-to:3']]*6 or proof['head']['count'] != 24764
                    or proof['head']['hash'] != identity['config_hash'] or t not in identity['stop']
                    or (t==1000 and checksum(path)!=split[arm]['end'])):
                raise ValueError(('input mismatch',name))
            if arm=='public' and (earlier['reports'][str(t)]!=proof or earlier['profiles'][str(t)]!=checksum(path)):
                raise ValueError('changed public endpoint')
            sources[name] = dict(pf=checksum(path), build=identity['source'], trial=identity['trial'],
                                 wall=report['wallSecs'], inputs=hashes, **proof)
            profiles[name] = profile
            evaluations[name] = ev
            print(name, proof['conv'], proof['held'], flush=True)
    if (len({v['build'] for v in sources.values()})!=1 or len({v['head']['hash'] for v in sources.values()})!=1
            or any(v['inputs']!=sources[ORDER[0]]['inputs'] for v in sources.values())
            or list(sources)!=list(ORDER) or len({v['trial'] for v in sources.values()})!=2):
        raise ValueError('not a matched comparison')
    hands = []
    for i,seat in enumerate(SEATS):
        for j,hand in enumerate(CLASSES):
            p = [float(profiles[k][i,j]) for k in ORDER]
            ev = [evaluations[k][i][j] for k in ORDER]
            hands.append(dict(seat=seat,hand=hand,p=p,ev=ev,combos=COMBOS[j]))
    if len(hands)!=1014 or set(Counter(h['seat'] for h in hands).values())!={169} or sum(h['combos'] for h in hands)!=1326*6:
        raise ValueError('wrong hand population')
    return sources,hands,earlier


def inside(h,k):
    return .1 <= h['p'][k] <= .9


def local(h,k):
    # Gain in reported bb when only this first decision changes; later play stays fixed.
    p, v = h['p'][k], h['ev'][k]
    return max(v,0.)-p*v


def panel(hands,k):
    mass = fsum(h['w'] for h in hands)
    return dict(**metrics(hands,k), count=sum(inside(h,k) for h in hands), pos=sum(h['ev'][k]>0 for h in hands),
                loss=fsum(local(h,k)*h['w'] for h in hands)/mass)


def run(a):
    sources,hands,ref = read_all(a)
    recent = {(h['seat'],h['hand']) for h in ref['subsets']['recent']['hands']}
    groups = {}
    for name,idx in [('common',[0,1,2,3]), ('finals',[1,3]), ('firsts',[0,2]), ('recent',[3]),
                     *[(key,[k]) for k,key in enumerate(ORDER)]]:
        sample=[]
        for j,h in enumerate(hands):
            if not all(inside(h,k) for k in idx) or (name=='recent' and (h['seat'],h['hand']) not in recent):
                continue
            w=h['combos']*fsum(h['p'][k]*(1-h['p'][k]) for k in idx)/len(idx)
            sample.append(dict(h,w=w,index=j))
        if not sample:
            raise ValueError(('no shared hands',name))
        rows=[panel(sample,k) for k in range(4)]
        closer=[sum(abs(h['ev'][k+1])<abs(h['ev'][k]) for h in sample) for k in (0,2)]
        groups[name]=dict(keys=[h['index'] for h in sample],metrics=rows,closer=closer)
        print(name,len(sample),closer,[(r['pos'],*[round(r[k],5) for k in ('absolute','signed','loss')]) for r in rows])
    for key,prior in [('public500','early'),('public1000','late'),('recent','recent')]:
        for r,b in zip(groups[key]['metrics'][2:],ref['subsets'][prior]['metrics'],strict=True):
            if any(not isclose(r[k],b[k],abs_tol=1e-12) for k in ('absolute','signed','bias')):
                raise ValueError('changed public sample')
    loss=[]
    for k in range(4):
        by_seat={s:fsum(h['combos']*local(h,k) for h in hands if h['seat']==s)/1326 for s in SEATS}
        loss.append(dict(mean=fsum(by_seat.values())/6,by_seat=by_seat))
    print('All hands', [round(v['mean'],7) for v in loss])
    out=dict(source=checksum(a.records/'id-large-curve.json'),reader=checksum(a.reader),order=list(ORDER),
             inputs=sources,hands=hands,groups=groups,loss=loss)
    path=a.records/'large-overlap.json'
    if a.action=='check':
        if load(path)!=out:
            raise ValueError('changed comparison')
    else:
        write(path,out)


if __name__=='__main__':
    parser=ArgumentParser(description=__doc__)
    for key in ('reader','study','records'):
        parser.add_argument(key,type=Path)
    parser.add_argument('action',choices=('collect','check'))
    run(parser.parse_args())
