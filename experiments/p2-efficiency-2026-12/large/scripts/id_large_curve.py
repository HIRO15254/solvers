"""Measure the same public Large training at saved endpoints. No inferred intermediate action prices."""
from argparse import ArgumentParser
import json
from math import fsum,isclose
from pathlib import Path
import subprocess
import numpy as np

from id_persistence import extract,CLASSES,COMBOS,checksum,load,write,stats,block
from id_large_defense import SEATS
from id_windows import gap


def prices(reader,home,t,profile):
    report=load(home/'run.json')
    src=home/'solution.mwsol'
    table={}
    with subprocess.Popen([reader,src],stdout=subprocess.PIPE) as proc:
        head=json.loads(next(proc.stdout))
        if (head['hash']!=report['configHash'] or head['iterations']!=report['iterations'] or
            head['first']!=report['pass1Iterations'] or head['first']!=1000 or head['iterations']!=t+1000 or
            head['boards']!=1024 or head['bb']!=1 or report['utilityUnit']!='BB'):
            raise ValueError(('unmatched run',head))
        for n,line in enumerate(proc.stdout,1):
            if len(table)==6:
                continue
            path,actor,acts,pot,prob,ev=json.loads(line)
            if len(path)>=6 or path!=['fold']*len(path):
                continue
            k=len(path)
            # mwsol stores binary action frequencies as a 16-bit partition.
            # Compare integer units, not the original f64 vs. dequantized f32.
            units=np.rint(65535*np.array(prob))
            if (actor!=(3,4,5,6,7,0)[k] or pot!=3 or acts!=['fold','raise-to:3'] or len(ev)!=169 or
                not np.all(units.sum(1)==65535) or not np.array_equal(np.rint(profile[k]*65535),units[:,1]) or k in table):
                raise ValueError(('wrong node',k,actor,pot,acts))
            table[k]=[float(np.float32(gap(v))) for v in ev]
        if proc.wait() or n!=head['count'] or len(table)!=6:
            raise ValueError('incomplete dump')
    m=report['evaluation']
    if len(m['seats'])!=8 or not isclose(fsum(s['gain'] for s in m['seats']),m['nash_conv'],abs_tol=1e-9):
        raise ValueError('wrong seat gain')
    return dict(sha=checksum(src),report=checksum(home/'run.json'),head=head,conv=m['nash_conv']/8,held=m['held_nash_conv']/8),table


def metrics(hands,index):
    vals=stats(hands,lambda h:h['ev'][index])
    groups=[[h for h in hands if h['seat']==s] for s in SEATS]
    vals['bias']=fsum(abs(fsum(h['w']*h['ev'][index] for h in hs)) for hs in groups)/fsum(h['w'] for h in hands)
    return vals


def run(a):
    old=a.records/'id-persistence.json';z=load(old)
    homes={t:a.study/'shelter'/f'part{t}-run' for t in (500,1000)}
    for name in ('run.toml','pass1.profile.json'):
        if checksum(homes[500]/name)!=checksum(homes[1000]/name):
            raise ValueError('different inputs')
    times=range(500,1001,100)
    profiles={};hashes={}
    for t in times:
        path=a.study/('challenger' if t==500 else 'harbor')/f'2-{t}.json'
        x,labels=extract(path,8)
        hashes[str(t)]=checksum(path)
        if labels[:6]!=[['fold','raise-to:3']]*6 or (t>=800 and hashes[str(t)]!=z['profiles'][(t-800)//100]):
            raise ValueError('different curve')
        profiles[t]=1-x[:6]
    reports={};values={}
    for t,home in homes.items():
        reports[str(t)],values[t]=prices(a.reader,home,t,profiles[t])
        print(t,'NC, Held:',reports[str(t)]['conv'],reports[str(t)]['held'],flush=True)
    if reports['500']['head']['hash']!=reports['1000']['head']['hash']:
        raise ValueError('different config hash')
    p,q=profiles[500],profiles[1000]
    inside=lambda y:.1<=y<=.9
    weights=np.array(COMBOS)/sum(COMBOS)/6
    history={};last=None
    for t in times:
        r=profiles[t]
        row=dict(count=int(np.sum((r>=.1)&(r<=.9))),toEnd=float(np.sum(weights*abs(r-q))))
        if t>500:
            window=block(profiles[t-100],r,t-100,t)
            row['toAverage']=float(np.sum(weights*abs(window-r)))
            if last is not None:
                row['successive']=float(np.sum(weights*abs(window-last)))
            last=window
        history[str(t)]=row
        print(t,row,flush=True)
    subsets={}
    for key in ('early','late','common','recent','stable'):
        hands=[]
        for i,seat in enumerate(SEATS):
            for j,name in enumerate(CLASSES):
                left,right=p[i,j],q[i,j]
                if not (inside(left) if key=='early' else inside(right)):
                    continue
                if key=='common' and not inside(left):
                    continue
                if key=='recent' and not all(inside(block(profiles[t-100][i:i+1,j:j+1],profiles[t][i:i+1,j:j+1],t-100,t)[0,0]) for t in (900,1000)):
                    continue
                if key=='stable' and not all(inside(r[i,j])for r in profiles.values()):
                    continue
                x=left if key=='early' else right
                hands.append(dict(seat=seat,hand=name,w=float(COMBOS[j]*x*(1-x)),ev=[values[t][i][j] for t in homes],
                                  prob=[float(profiles[t][i,j])for t in times]))
        data=[metrics(hands,k)for k in range(2)]
        subsets[key]=dict(n=len(hands),metrics=data,closer=sum(abs(h['ev'][1])<abs(h['ev'][0]) for h in hands),hands=hands)
        print(key,len(hands),subsets[key]['closer'],[tuple(round(x[k],6)for k in ('absolute','signed','bias','positive')) for x in data],flush=True)
    if any(not isclose(subsets[k]['metrics'][1]['absolute'],z['metrics'][m]['absolute'],abs_tol=1e-8) for k,m in [('late','all'),('recent','both')]):
        raise ValueError('wrong endpoint')
    out=dict(source=checksum(old),reader=checksum(a.reader),profiles=hashes,history=history,reports=reports,subsets=subsets)
    target=a.records/'id-large-curve.json'
    if a.stage=='check':
        if load(target)!=out:
            raise ValueError('mismatched curve')
    else:
        write(target,out)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('reader','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('collect','check'))
    run(p.parse_args())
