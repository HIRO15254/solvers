"""Hold earlier and later play fixed; pool each seat's mutually exclusive first overcalls.

Use only the actual preflop decision after an open and one previous call.
Only fold versus call moves. Side effects on opponents' payoffs are excluded.
"""
import argparse
from itertools import combinations
import json
from pathlib import Path

import numpy as np

from first_response import stream
from screen import checksum


def records(raw,seats,amount):
    order=[*range(3,seats),0,1,2]
    if seats<4 or seats>9 or amount<=1:
        raise ValueError('expected 4-9 players and an open above the blind')
    result={}
    for item in raw['actions']:
        h=tuple(item['path'])
        if item['seat']==2 or not any(s.startswith('call:') for s in h):
            continue
        other=[(i,s) for i,s in enumerate(h) if s!='fold']
        if (len(other)!=2 or other[0][1]!=f'raise-to:{amount}' or not other[1][1].startswith('call:')
             or len(h)>=seats-1 or order[len(h)]!=item['seat'] or not item['action'].startswith('call:') or h in result):
            raise ValueError('expected one open, one call and the first decision of a non-BB seat')
        a=np.asarray(item['rows'])
        if (a.shape!=(169,4) or not np.isfinite(a).all() or (a[:,:2]<0).any() or
            (a[:,:2].sum(1)>1+1e-12).any()):
            raise ValueError('invalid saved prices')
        result[h]=item['seat'],item['action'],a.T
    if len(result)!=len(list(combinations(range(seats-1),3))):
        raise ValueError('missing entry')
    return result


def policies(file,entries):
    known={}
    for row in stream(file):
        key=tuple(row['path'])
        if key not in entries:
            continue
        s,call,_=entries[key]
        labels=row['actions']
        if row['actor']!=s or 'fold' not in labels or call not in labels or key in known:
            raise ValueError('path, actor or action mismatch')
        p=np.asarray(row['probabilities'])
        if (p.shape!=(169,len(labels)) or not np.isfinite(p).all() or (p<0).any()
                or (abs(p.sum(1)-1)>1e-10).any()):
            raise ValueError('invalid policy')
        known[key]=p[:,[labels.index('fold'),labels.index(call)]].T
    if known.keys()!=entries.keys():
        raise ValueError('missing decision')
    return known


def score(raw,base,donors,seats,amount):
    items=records(raw,seats,amount)
    check=policies(base,items)
    profiles=[policies(p,items) for p in donors]
    values=[]
    for h,(s,call,rows) in items.items():
        f,c,q,delta=rows
        np.testing.assert_allclose(check[h],rows[:2],rtol=0.,atol=1e-12)
        edge=np.stack([q,q+delta])
        # The observed call mix is removed without changing any raise, or
        # exchanged with the donor's fold/call mix via paired independent draws.
        moves=[-c,np.where(q<0,-c,0.),np.where((edge<0).all(axis=0),-c,0.)]
        for other in profiles:
            df,dc=other[h]
            moves.append(f*dc-c*df)
        moves=np.stack(moves)
        if (moves < -c-1e-12).any() or (moves>f+1e-12).any():
            raise ValueError('changed a raise')
        gain=moves@edge.T
        if not np.allclose(gain,(moves+c)@edge.T-c@edge.T,atol=1e-12,rtol=0):
            raise ValueError('inconsistent call difference')
        values.append(dict(path=h,action=call,seat=s,gain=gain.tolist()))
    byseat=np.zeros((seats,3+len(profiles),2))
    for r in values:
        byseat[r['seat']]+=r['gain']
    return dict(rows=values,byseat=byseat.tolist(),total=byseat.sum(axis=0).tolist())


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['prices','profile','out']:
        p.add_argument(key,type=Path)
    p.add_argument('--donors',type=Path,nargs='*',default=[])
    p.add_argument('--seats',type=int,required=True)
    p.add_argument('--amount',type=int,required=True)
    a=p.parse_args()
    result=score(json.loads(a.prices.read_bytes()),a.profile,a.donors,a.seats,a.amount)
    result.update(prices=checksum(a.prices),profile=checksum(a.profile),donors=list(map(checksum,a.donors)))
    with a.out.open('x',encoding='utf8') as f:
        json.dump(result,f,indent=2,allow_nan=False)
        f.write('\n')
    print('OVERCALL',a.out,len(result['rows']),np.round(np.array(result['total'])*1000,5).tolist())


if __name__=='__main__':
    main()
