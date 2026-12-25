"""Put the current disjoint-deal showdown back before assessing stale tables."""
from argparse import ArgumentParser
from collections import defaultdict
import json
import math
from pathlib import Path

from compare import TOTAL_COMBOS
from screen import checksum


def measure(dump,showdown,current):
    tables=defaultdict(dict)
    with dump.open('rb')as f:
        for line in f:
            r=json.loads(line)
            group=tables[r['source']]
            if r['node']in group:
                raise ValueError('duplicate observation')
            group[r['node']]=r
    now=tables.pop(current)
    if not now or not tables or any(g.keys()!=now.keys()for g in tables.values()):
        raise ValueError('misaligned sample')
    check=defaultdict(dict)
    with showdown.open('rb')as f:
        for line in f:
            r=json.loads(line)
            node,seat=r['node'],r['seat']
            if r['path']!=now[node]['path'] or seat not in now[node]['active'] or seat in check[node]:
                raise ValueError('checkdown from a different tree')
            check[node][seat]=r
    if now.keys()!=check.keys() or any(len(v)!=3 for v in check.values()):
        raise ValueError('incomplete checkdown')
    result=defaultdict(list)
    for node,r in now.items():
        new=r['table']
        if not new:
            continue
        tag='short' if sorted(new['remaining'])[1]*4<=r['pot'] else 'deep'
        for source,group in tables.items():
            old=group[node]['table']
            if old is None:
                continue
            if group[node]['active']!=r['active'] or group[node]['path']!=r['path']:
                raise ValueError('mismatched policy')
            # Condition on a leaf and active seat. Weight by that seat's
            # class distribution, then give each represented seat one vote.
            for i,seat in enumerate(r['active']):
                row=check[node][seat]
                data=[]
                for w,t,a,b,x,y in zip(row['frequency'],row['values'],new['active'][i],old['active'][i],new['excess'][i],old['excess'][i],strict=True):
                    if w>0 and None not in (t,a,b,x,y):
                        data.append((w,abs(b-a),abs(t+y-a),abs(t+x-a),abs(t-a)))
                if not data:
                    continue
                mass=math.fsum(v[0]for v in data)
                if mass>TOTAL_COMBOS*(1+1e-6):
                    raise ValueError('invalid reach')
                result[tag,source].append([math.fsum(v[0]*v[k]for v in data)/mass for k in range(1,5)])
    for (tag,source),values in result.items():
        old,estimated,contemporaneous,plain=[math.fsum(row)/len(row)for row in zip(*values,strict=True)]
        yield dict(group=tag,source=source,seat_locations=len(values),stale=old,corrected=estimated,
                   fresh_correction=contemporaneous,checkdown_only=plain,improved=sum(v[1]<v[0]for v in values))


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument('dump',type=Path)
    p.add_argument('showdown',type=Path)
    p.add_argument('current')
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    result=list(measure(a.dump,a.showdown,a.current))
    if not result:
        raise ValueError('empty overlap')
    for row in result:
        print('REGRADE',row)
    doc=dict(dump=checksum(a.dump),showdown=checksum(a.showdown),current=a.current,results=result)
    a.out.write_text(json.dumps(doc,indent=2,allow_nan=False)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
