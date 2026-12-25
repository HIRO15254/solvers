"""Compare three-way absolute values and their same-deal checkdown residuals."""
from argparse import ArgumentParser
from collections import defaultdict
import json
import math
from pathlib import Path

from compare import COMBOS,TOTAL_COMBOS,index,rows_at
from screen import checksum


def measure(rows,by_name,profile):
    buckets=defaultdict(list)
    with index(profile)as (nodes,stream):
        seats=max(r[0]for r in nodes.values())+1
        for item in rows:
            path=tuple(item['path'])
            if path in nodes:
                raise ValueError('expected terminal')
            weights=[list(COMBOS)for _ in range(seats)]
            for i,label in enumerate(path):
                actor,labels,pos=nodes[path[:i]]
                a=labels.index(label)
                row=rows_at(stream,pos,len(labels))
                for c in range(169):
                    weights[actor][c]*=row[c*len(labels)+a]
            masses=list(map(math.fsum,weights))
            reach=math.prod(x/TOTAL_COMBOS for x in masses)
            paired=[by_name[name][item['node']]for name in by_name]
            if any(r[k]!=item[k]for r in paired for k in ('active','pot','path')):
                raise ValueError('different tree')
            if not reach or any(r['table'] is None for r in paired):
                continue
            base=item['table']
            stack=sorted(base['remaining'])[1]
            tag='short' if stack*4<=item['pot'] else 'deep'
            for name in by_name:
                other=by_name[name][item['node']]['table']
                if other is base:
                    continue
                if other['remaining']!=base['remaining']:
                    raise ValueError('different stacks')
                records=[]
                for j,s in enumerate(item['active']):
                    for c,w in enumerate(weights[s]):
                        x,y,a,b=(r[key][j][c]for key in ('active','excess')for r in (base,other))
                        if w and None not in (x,y,a,b):
                            records.append((reach*w/(3*masses[s]),abs(x-y),abs(a-b),abs(a)))
                if records:
                    buckets[tag,name].append((stack,records))
    for (tag,name),leaves in buckets.items():
        def weighted(i):
            return math.fsum(r[0]*r[i] for _,group in leaves for r in group)/mass
        mass=math.fsum(r[0] for _,group in leaves for r in group)
        yield dict(group=tag,source=name,n=len(leaves),mass=mass,absolute=weighted(1),residual=weighted(2),
                   current_excess=weighted(3),max_middle_stack=max(x[0] for x in leaves),
                   improved=sum(math.fsum(w*(x-y) for w,x,y,_ in group)>0 for _,group in leaves))


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument('profile',type=Path)
    p.add_argument('diagnostic',type=Path)
    p.add_argument('prior',type=Path,nargs='+',help='independent uniform reference dumps')
    p.add_argument('--out',type=Path,required=True)
    args=p.parse_args()
    tables=defaultdict(dict)
    with args.diagnostic.open('rb')as f:
        for line in f:
            r=json.loads(line)
            group=tables[r['source']]
            if r['node']in group:
                raise ValueError('duplicate node')
            group[r['node']]=r
    expected={}
    for src in args.prior:
        with src.open('rb')as f:
            for line in f:
                r=json.loads(line)
                if r['source']=='uniform':
                    expected[r['node']]=r['table']
    if len(tables)!=3 or any(v.keys()!=expected.keys()for v in tables.values()):
        raise ValueError('different samples')
    for n,ref in expected.items():
        actual=tables['uniform'][n]['table']
        if ref is None:
            if actual is not None:
                raise ValueError('unmatched fallback')
        elif any(actual[k]!=v for k,v in ref.items()):
            raise ValueError('changed uniform value')
    result=list(measure(tables[args.profile.stem].values(),tables,args.profile))
    if not result:
        raise ValueError('no common observations')
    report=dict(profile=checksum(args.profile),paired=checksum(args.diagnostic),verified=len(expected),groups=result)
    args.out.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    for row in result:
        print('DRIFT',row)


if __name__=='__main__':
    main()
