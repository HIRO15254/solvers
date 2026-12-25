"""Score a repeated-window forecast on physical PF routes, without exporting any strategy."""
from argparse import ArgumentParser
import json
from pathlib import Path
import subprocess as sp

import numpy as np

from screen import checksum
from switches import ROUTES


def run(a):
    args=[a.binary,'--age-flow',str(a.start),str(a.end),str(a.seats),str(a.deals),*a.profiles]
    data=json.loads(sp.check_output(args))
    blocks=np.asarray(data.pop('blocks'))*4000/a.deals
    if blocks.shape!=(40,7,9) or not np.isfinite(blocks).all():
        raise ValueError('invalid sample')
    np.testing.assert_allclose(blocks[:,:,0].sum(1),100.,atol=1e-10,rtol=0.)
    np.testing.assert_allclose(blocks[:,:,3].sum(1),100.*data['checked'],atol=1e-10,rtol=0.)
    np.testing.assert_allclose(blocks[:,:,1]-blocks[:,:,0],blocks[:,:,4:].sum(2),atol=1e-9,rtol=0.)
    hashes=[checksum(f)for f in a.profiles]
    if len(set(hashes))==1:
        np.testing.assert_allclose(blocks[:,:,4:],0.,atol=1e-10,rtol=0.)
        if data['checked']:
            np.testing.assert_array_equal(blocks[:,:,0],blocks[:,:,3])
    groups={k:blocks[:,j,:]for j,k in enumerate(['preflop',*ROUTES])}
    groups.update(flop=blocks[:,1:,:].sum(1),multi=blocks[:,4:,:].sum(1))
    def estimate(v):
        return [v.mean(),v.std(ddof=1)/len(v)**.5]
    rows={}
    for key,x in groups.items():
        row=dict(current=estimate(x[:,0]),forecast=estimate(x[:,1]),change=estimate(x[:,1]-x[:,0]),
                 interaction=estimate(x[:,1]-x[:,2]),stages=[estimate(y)for y in x[:,4:].T])
        if data['checked']:
            row.update(actual=estimate(x[:,3]),hold_error=estimate(x[:,0]-x[:,3]),error=estimate(x[:,1]-x[:,3]))
        rows[key]=row
    data.update(profiles=hashes,binary=checksum(a.binary),rows=rows)
    with a.out.open('x',encoding='utf8')as f:
        json.dump(data,f,allow_nan=False,indent=2)
        f.write('\n')
    print('FLOW_FORECAST',a.out,[(k,[round(r[v][0],5)for v in ('current','forecast','actual')if v in r])for k,r in rows.items()if k in ('flop','multi','multi_0_1')],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path)
    p.add_argument('out',type=Path)
    for k in ('start','end','seats','deals'):
        p.add_argument(k,type=int)
    p.add_argument('profiles',type=Path,nargs='+')
    run(p.parse_args())
