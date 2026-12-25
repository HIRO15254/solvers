"""Compare an absolute three-way value, a control variate and an anchored update.

Only reads existing diagnostics. Each seat + leaf gets one vote; classes are
weighted by that seat's frequency under the later policy. Cash, full ranges.
"""
from argparse import ArgumentParser
from collections import defaultdict
import json
import math
from pathlib import Path

from screen import checksum


def load(path,key,accept=lambda _:True):
    data={}
    with path.open('rb')as f:
        for line in f:
            row=json.loads(line)
            if not accept(row):
                continue
            k=key(row)
            if k in data:
                raise ValueError(f'duplicate {k}')
            data[k]=row
    return data


def measure(dump,first,last,old,new):
    if first==last:
        raise ValueError('choose distinct endpoints')
    old_values,new_values=(load(dump,lambda r:r['node'],lambda r:r['source']==label)for label in [first,last])
    a,b=(load(path,lambda r:(r['node'],r['seat']))for path in (old,new))
    if (not a or old_values.keys()!=new_values.keys() or a.keys()!=b.keys() or
        set(b)!={(z,s)for z,d in new_values.items()for s in d['active']}):
        raise ValueError('unaligned inputs')
    groups=defaultdict(list)
    for key,row in b.items():
        z,seat=key
        p,q=old_values[z],new_values[z]
        if not (a[key]['path']==row['path']==p['path']==q['path'] and p['active']==q['active'] and p['pot']==q['pot']):
            raise ValueError('different trees')
        i=q['active'].index(seat)
        before,after=p['table'],q['table']
        if not before or not after:
            continue
        tag='short' if sorted(after['remaining'])[1]*4<=q['pot'] else 'deep'
        samples=[]
        for weight,x,y,delta,v,w in zip(row['frequency'],before['active'][i],after['active'][i],
                                        before['excess'][i],a[key]['values'],row['values'],strict=True):
            if weight and None not in (x,y,delta,v,w):
                # Recenter the old MC value by the change in the model's own
                # T3 expectation. The full adjustment equals the old absolute
                # MC value when the two opponent ranges have not changed.
                fresh=w+delta
                anchored=x+(w-v)
                predictions=(x,fresh,anchored,(x+anchored)/2,(fresh+anchored)/2)
                samples.append((weight,[abs(t-y)for t in predictions]))
        if samples:
            total=math.fsum(s[0]for s in samples)
            groups[tag].append([math.fsum(r[k]*mass for mass,r in samples)/total for k in range(5)])
    if not groups:
        raise ValueError('no comparable seats')
    for tag,obs in groups.items():
        cols=['stale','residual','anchored','half_step','mixed']
        yield dict(group=tag,n=len(obs),
                   mae={name:math.fsum(col)/len(col)for name,col in zip(cols,zip(*obs,strict=True),strict=True)},
                   better={name:sum(row[i]<row[0]for row in obs)for i,name in enumerate(cols)if i})


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument('dump',type=Path)
    p.add_argument('first')
    p.add_argument('last')
    p.add_argument('old',type=Path)
    p.add_argument('new',type=Path)
    p.add_argument('--out',type=Path,required=True)
    args=p.parse_args()
    result=dict(first=args.first,last=args.last,dump=checksum(args.dump),old=checksum(args.old),
                new=checksum(args.new),results=list(measure(args.dump,args.first,args.last,args.old,args.new)))
    for item in result['results']:
        print('ANCHOR',item)
    args.out.write_text(json.dumps(result,indent=2,allow_nan=False)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
