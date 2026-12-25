"""Explain a route gap by PF history. Keep exact integer counts until the final display."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
import json
from math import isclose
from pathlib import Path

from first_response import stream
from screen import checksum
from switches import STAGES, ROUTES


def explain(doc, path):
    if checksum(path)!=doc['left'] or set(doc['rows'])!=set(ROUTES) or doc['deals']<=0:
        raise ValueError('wrong profile or route metrics')
    detail=doc['line_parts']
    if detail['scale']!=24:
        raise ValueError('expected 24 orderings')
    nodes=[(tuple(n['path']),n['actor'],n['actions']) for n in stream(path)]
    actors={hist:actor for hist,actor,_ in nodes}
    if len(actors)!=len(nodes):
        raise ValueError('duplicate path')
    visits=defaultdict(lambda:[0,0])
    def check(bit,z,actor,*ids):
        if z not in range(len(nodes)):
            raise ValueError('missing decision')
        hist,seat,labels=nodes[z]
        raises=sum(k.startswith('raise-to:') for k in hist)
        if actor!=seat or bit!=1<<min(raises,3) or any(i not in range(len(labels)) for i in ids):
            raise ValueError('changed actor, stage or actions')
        return hist,labels
    for (bit,z,actor,k),pair in detail['visits']:
        check(bit,z,actor,k)
        for a,count in enumerate(pair):
            visits[z][a]+=count
    if visits[next(i for i,(key,_,_) in enumerate(nodes) if not key)]!=[doc['deals']]*2:
        raise ValueError('missing root visits')
    groups=Counter()
    totals=defaultdict(lambda:[0]*6)
    kinds=Counter()
    role=Counter()
    prior=Counter()
    contributions=Counter()
    for (bit,z,actor,a,b),values in detail['changes']:
        route,labels=check(bit,z,actor,a,b)
        if len(values)!=6 or a==b:
            raise ValueError('invalid change')
        stage=STAGES[bit.bit_length()-1]
        for j,v in enumerate(values):
            totals[stage][j]+=v
        effect=sum(values[3:])
        if not effect:
            continue
        raises=[j for j,k in enumerate(route) if k.startswith('raise-to:')]
        own=[k for j,k in enumerate(route) if actors[route[:j]]==actor]
        last=raises[-1] if raises else -1
        callers=sum(k.startswith('call:') for k in route[last+1:])
        if any(k.startswith('raise-to:') for k in own):
            group='opener' if actors[route[:raises[0]]]==actor else 'reraiser'
        elif any(k.startswith('call:') for k in own):
            group='caller'
        elif own:
            group='checked'
        else:
            group='first'
        # Grouping is independent of the direction of the comparison.
        actions=tuple(sorted(label.split(':')[0] for label in (labels[a],labels[b])))
        groups[stage]+=effect
        kinds[stage,*actions]+=effect
        role[stage,group]+=effect
        prior[stage,int(callers>0)]+=effect
        contributions[z]+=effect
    unit=100/(24*doc['deals'])
    for stage in STAGES:
        for i,key in enumerate(ROUTES):
            if not isclose(unit*totals[stage][i],100*doc['rows'][key][stage]['value'],abs_tol=1e-10):
                raise ValueError('different stage total')
        for view in [role,kinds,prior]:
            if sum(v for k,v in view.items() if k[0]==stage)!=groups[stage]:
                raise ValueError('lost a multiway contribution')
    if sum(contributions.values())!=sum(groups.values()):
        raise ValueError('unreconciled decisions')
    def records(counter):
        return [[*k,v*unit] for k,v in sorted(counter.items())]
    def describe(z):
        key,actor,labels=nodes[z]
        return dict(path=key,actor=actor,actions=labels,visits=visits[z],effect=unit*contributions[z])
    ranked=sorted((z for z,v in contributions.items() if v),key=lambda z:(-abs(contributions[z]),z))
    top={stage:[describe(z) for z in ranked if min(3,sum(k.startswith('raise-to:') for k in nodes[z][0]))==index][:6]
         for index,stage in enumerate(STAGES)}
    return dict(left=doc['left'],right=doc['right'],binary=doc['binary'],deals=doc['deals'],
                unit='percentage points',stages=[unit*groups[k] for k in STAGES],
                roles=records(role),actions=records(kinds),prior=records(prior),top=top)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for name in ('run','profile','out'):
        p.add_argument(name,type=Path)
    args=p.parse_args()
    doc=explain(json.loads(args.run.read_bytes()),args.profile)
    args.out.write_text(json.dumps(doc,indent=2,allow_nan=False)+'\n',encoding='utf8')
    print('LINE_GROUPS',doc['stages'],doc['roles'])
