"""Check the unchanged 8-seat inputs and compare late RFI probabilities to the full-period price."""
from argparse import ArgumentParser
from math import fsum, isclose
from pathlib import Path
import numpy as np
from id_persistence import block, checksum, load, write


def audit(a):
    base=load(a.records/'large-overlap.json')
    prices=load(a.records/'id-large-curve.json')
    if base['source']!=checksum(a.records/'id-large-curve.json'):
        raise ValueError('inconsistent endpoints')
    active={}
    for name,dir in [('standard','protected'),('public','shelter')]:
        root=a.study/dir/'part1000-run'
        ref=base['inputs'][name+'1000']
        cfg=ref['inputs']
        if (cfg!=base['inputs']['standard1000']['inputs'] or any(checksum(root/k)!=v for k,v in cfg.items())
                or ref['sha']!=checksum(root/'solution.mwsol') or ref['report']!=checksum(root/'run.json')):
            raise ValueError('changed input, first pass or solution')
        report=load(root/'run.json')
        ev=report['evaluation']
        if (report['configHash']!=ref['head']['hash'] or report['pass1Iterations']!=1000 or report['iterations']!=2000
                or len(ev['seats'])!=8 or not isclose(fsum(r['gain'] for r in ev['seats'])/8,ref['conv'],abs_tol=1e-10)
                or not isclose(fsum(r['held_gain'] for r in ev['seats'])/8,ref['held'],abs_tol=1e-10)):
            raise ValueError('unmatched report')
        active[name]=dict(inputs=cfg,sha=ref['sha'],conv=ref['conv'],held=ref['held'],maxSeat=max(r['gain']for r in ev['seats']))
    shared=[base['hands'][i]for i in base['groups']['common']['keys']]
    counts=dict(common=len(shared),both=sum(r['ev'][1]>0 and r['ev'][3]>0 for r in shared))
    group=prices['subsets']['recent']['hands']
    if {(r['seat'],r['hand'])for r in group}!={(base['hands'][i]['seat'],base['hands'][i]['hand'])for i in base['groups']['recent']['keys']}:
        raise ValueError('different late set')
    p=np.array([h['prob']for h in group])
    first=block(p[:,3],p[:,4],800,900)
    last=block(p[:,4],p[:,5],900,1000)
    if any(((v<.1)|(v>.9)).any()for v in (first,last,p[:,5])):
        raise ValueError('not continuously mixed')
    rows=[]
    for h,x,y in zip(group,first,last,strict=True):
        rows.append(dict(seat=h['seat'],hand=h['hand'],prior=float(x),last=float(y),full=h['prob'][-1],gap=h['ev'][1],weight=h['w']))
    counts.update(n=len(rows),positive=sum(v['gap']>0 for v in rows),below=sum(v['last']<v['full'] for v in rows),
                  declining=sum(v['last']<v['prior']for v in rows),
                  mean=fsum(r['gap']*r['weight']for r in rows)/fsum(r['weight']for r in rows))
    if not isclose(counts['mean'],prices['subsets']['recent']['metrics'][1]['signed'],abs_tol=1e-12):
        raise ValueError('changed price weights')
    print(counts,active['public']['conv'],active['public']['held'])
    return dict(endpoints=active,counts=counts,hands=rows)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('study',type=Path)
    p.add_argument('records',type=Path)
    p.add_argument('action',choices=('grade','check'))
    a=p.parse_args()
    result=audit(a)
    output=a.records/'audit-endpoint.json'
    if a.action=='grade':
        write(output,result)
    elif load(output)!=result:
        raise ValueError('different endpoint')
