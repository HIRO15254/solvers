"""Check a PF continuation's two blocks in realization space, not as row averages."""
import argparse
import json
from pathlib import Path
import numpy as np
from reweight import mass
from screen import checksum
from suffix_flow import scope, replace


def check(saved, folder, seats):
    result = json.loads((folder/'result.json').read_bytes())
    age,steps = result['hu_age'],result['iteration']
    if result['start']!='history' or age<=0 or steps<=0 or result['seats']!=seats:
        raise ValueError('expected history transfer')
    prefix,base = scope(saved,seats)
    block = folder/f'rows-{steps}.json'
    cumulative = folder/'cumulative.json'
    policies = [base,replace(base,prefix,block),replace(base,prefix,cumulative)]
    old = mass(age)/mass(age+steps)
    count = 0
    deepest = 0
    discrepancy = 0.
    reach = {prefix:[np.ones((3,169)) for _ in range(seats)]}
    for key,node in base.items():
        if key[:len(prefix)]!=prefix:
            continue
        count += 1
        deepest = max(deepest,len(key)-len(prefix))
        p = node['actor']
        prior = reach.pop(key)
        if p not in (0,1,2,seats-1):
            raise ValueError('a prior folder acted inside the suffix')
        x = np.array([rows[key]['probabilities'] for rows in policies])
        if not np.all(x>=0) or not np.allclose(x.sum(2),1.,atol=1e-10,rtol=0):
            raise ValueError('invalid action probabilities')
        own = prior[p][:,:,None]*x
        discrepancy = max(discrepancy,float(abs(old*own[0]+(1-old)*own[1]-own[2]).max()))
        for j,label in enumerate(node['actions']):
            child = key+(label,)
            if child in base:
                after = prior.copy()
                after[p] = own[:,:,j]
                reach[child] = after
    if reach or count==0 or discrepancy>1e-10:
        raise ValueError(f'inconsistent cumulative realization mass: {discrepancy}')
    return dict(saved=checksum(saved),new=checksum(block),cumulative=checksum(cumulative),
                age=age,steps=steps,retained=old,decisions=count,depth=deepest,discrepancy=discrepancy)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('saved',type=Path)
    p.add_argument('folder',type=Path)
    p.add_argument('seats',type=int)
    a=p.parse_args()
    print(json.dumps(check(a.saved,a.folder,a.seats),allow_nan=False))
