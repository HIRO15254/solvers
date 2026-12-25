"""Validate common-deal chip sums. Only for 5% flop-dealt, integer ceil rake.

Weight the stored table's joint draws by physical terminal counts. This is
not a replay of the solver's action-value integration or of every postflop.
"""
from argparse import ArgumentParser
from collections import Counter
import json
import math
from pathlib import Path
import subprocess

from played import classify
from screen import checksum


def charges(lines,ends,cap):
    seen={};stats=Counter();max_error=0.
    for item in lines:
        path=tuple(item['path']);pot,k,_,locked=ends[path]
        if path in seen or k!=3 or pot!=item['pot']:
            raise ValueError('incorrect three-way terminal')
        table=item['table'];low=min(cap,(pot+19)//20)
        if table is None:
            seen[path]=low;stats['fallback']+=1
            continue
        if len(table['range_means'])!=3:
            raise ValueError('incomplete common-deal result')
        # Class-by-class estimates do not share deals, and must not be summed.
        loss=-math.fsum([*table['range_means'],*(v for _,v in table['folded'])])
        high=low if locked else cap
        err=max(0.,low-loss,loss-high)
        if not math.isfinite(loss) or err>1e-6:
            raise ValueError('chip sum outside physical rake bounds')
        max_error=max(max_error,err)
        seen[path]=loss
        stats['capped' if low==cap else 'below']+=1
    if not seen:
        raise ValueError('empty table cache')
    return seen,dict(counts=stats,maximum_violation=max_error)


def check(a):
    ends=classify(a.profile,a.live,a.ante,a.stack,None)
    with a.tables.open('rb')as f:
        amounts,doc=charges(map(json.loads,f),ends,a.cap)
    total=Counter();used=set()
    with subprocess.Popen([a.binary,'--terminals',str(len(a.live)),str(a.deals),a.profile],stdout=subprocess.PIPE)as proc:
        for line in proc.stdout:
            prefix,action,n=json.loads(line);path=tuple(prefix)+(action,)
            if path in used or n<0:
                raise ValueError('invalid sampling record')
            used.add(path);pot,k,_,locked=ends[path]
            total['deals']+=n
            if k<2:
                continue
            low=min(a.cap,(pot+19)//20)
            total['flop']+=n;total['floor']+=n*low
            total['ceiling']+=n*(low if locked else a.cap)
            if k==3:
                total['three']+=n
                if path in amounts:
                    total['covered']+=n;total['joint']+=n*amounts[path];total['covered_floor']+=n*low
        if proc.wait() or ends.keys()!=used or total['deals']!=a.deals:
            raise ValueError('incomplete physical sample')
    doc.update(profile=checksum(a.profile),tables=checksum(a.tables),sampler=checksum(a.binary),totals=total,
               live=a.live,ante=a.ante,stack=a.stack,cap=a.cap,
               minimum=total['floor']/a.deals,maximum=total['ceiling']/a.deals,
               additional_three=(total['joint']-total['covered_floor'])/a.deals)
    return doc


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path);p.add_argument('profile',type=Path);p.add_argument('tables',type=Path)
    p.add_argument('--live',type=int,nargs='+',required=True);p.add_argument('--ante',type=int,nargs='+',required=True)
    p.add_argument('--stack',type=int,required=True);p.add_argument('--cap',type=int,required=True)
    p.add_argument('--deals',type=int,default=1000000);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    if min(a.deals,a.cap)<=0 or any(x<0 or y<0 or x+y>=a.stack for x,y in zip(a.live,a.ante,strict=True)):
        raise ValueError('invalid cash inputs')
    doc=check(a)
    with a.out.open('x',encoding='utf8')as f:
        json.dump(doc,f,indent=2,allow_nan=False);f.write('\n')
    print('CASH',doc['counts'],doc['maximum_violation'],doc['minimum'],doc['maximum'],doc['additional_three'],doc['totals'])
