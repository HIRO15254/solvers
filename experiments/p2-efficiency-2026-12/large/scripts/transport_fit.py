"""Fixed-policy cash diagnostic. Fit on other leaves; no change to the tree or training."""
from argparse import ArgumentParser
from collections import defaultdict
import json
import math
from pathlib import Path

from anchored import load
from screen import checksum


def observations(a):
    states=[load(p,lambda row:(row['node'],row['seat'])) for p in (a.before,a.after)]
    if not states[0] or states[0].keys()!=states[1].keys():
        raise ValueError('inconsistent showdown sets')
    nodes={z for z,_ in states[0]}
    tables=[load(p,lambda r:r['node'],lambda r:r['node'] in nodes)for p in (a.first,a.last)]
    if any(t.keys()!=nodes for t in tables):
        raise ValueError('incomplete tables')
    groups=defaultdict(list)
    for z in sorted(nodes):
        left,right=(t[z] for t in tables)
        if any(left[k]!=right[k] for k in ('pot','path','active')) or len(left['active'])!=3:
            raise ValueError('different games')
        if left['table'] is None or right['table'] is None:
            raise ValueError('requires two absolute value estimates per node')
        block=[]
        for j,seat in enumerate(left['active']):
            s,t=(state[z,seat]for state in states)
            if not s['path']==t['path']==left['path']:
                raise ValueError('different path')
            values=[]
            for x,y,u,v,w in zip(left['table']['active'][j],right['table']['active'][j],
                                 s['values'],t['values'],t['frequency'],strict=True):
                if w>0 and None not in (x,y,u,v):
                    values.append((w,y-x,v-u))
            mass=math.fsum(w for w,_,_ in values)
            if not mass:
                raise ValueError('empty seat under the later policy')
            block.append([(w/mass,delta,step)for w,delta,step in values])
        group='high' if left['pot']>=a.threshold else 'low'
        groups[group].append(block)
    return groups


def fit(leaves):
    # Weighted median minimizes the weighted L1 loss through the origin.
    # Restrict to interpolation between stale and full transport.
    ratios=sorted((d/s,w*abs(s))for block in leaves for seat in block for w,d,s in seat if s)
    if not ratios:
        return 0.0
    half=math.fsum(v for _,v in ratios)*.5
    total=0.0
    for k,w in ratios:
        total+=w
        if total>=half:
            return min(1.0,max(0.0,k))
    raise ArithmeticError('invalid median')


def compare(leaves):
    if len(leaves)<2:
        raise ValueError('need at least two leaves per group')
    slopes=[fit(leaves[1::2]),fit(leaves[0::2])]
    groups=[]
    for i,block in enumerate(leaves):
        for seat in block:
            groups.append([math.fsum(w*abs(d-k*s)for w,d,s in seat)for k in (0,.5,1,slopes[i%2])])
    labels=['unchanged','half','full','other_leaves']
    return dict(leaves=len(leaves),seats=len(groups),coefficients=slopes,
                mae={key:math.fsum(col)/len(groups)for key,col in zip(labels,zip(*groups,strict=True),strict=True)},
                improved={key:sum(r[j]<r[0]for r in groups)for j,key in enumerate(labels)if j})


def main():
    p=ArgumentParser(description=__doc__)
    for k in ('first','last','before','after'):
        p.add_argument(k,type=Path)
    p.add_argument('--threshold',type=int,required=True,help='preselected starting pot in chips')
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    report={k:checksum(getattr(a,k))for k in ('first','last','before','after')}
    report['threshold']=a.threshold
    report['groups']={g:compare(rows)for g,rows in observations(a).items()}
    for g,r in report['groups'].items():
        print('TRANSPORT',g,r)
    a.out.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf8')


if __name__=='__main__':
    main()
