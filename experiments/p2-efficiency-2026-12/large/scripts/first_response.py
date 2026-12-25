"""Test BB's first response only after an uncalled CO or BTN open.

Seats are ordered BTN, SB, BB, then the nonblinds in acting order. The two
histories are mutually exclusive. All subsequent actions use the base policy.
"""
import argparse
import json
from math import isfinite
from pathlib import Path

from compare import Document
from screen import checksum


def targets(seats, amount):
    if not 4 <= seats <= 9 or amount <= 1:
        raise ValueError('need CO, BTN and two blinds with a raise over one')
    opening = (f'raise-to:{amount}',)
    folds = ('fold',) * (seats-4)
    return {folds + opening + ('fold','fold'): seats-1,
            folds + ('fold',) + opening + ('fold',): 0}


def stream(path):
    with path.open(encoding='utf8') as source:
        yield from Document(source).nodes()


def passive_exchange(before, after, labels):
    """Exchange only the net fold/call flow of independent old/new draws."""
    f = labels.index('fold')
    c, = (i for i,label in enumerate(labels) if label.startswith('call:'))
    replaced = []
    for old,new in zip(before,after,strict=True):
        row = old.copy()
        flow = old[f]*new[c] - old[c]*new[f]
        row[c] += flow
        row[f] -= flow
        if min(row) < 0 or abs(sum(row)-1) > 1e-10:
            raise ValueError('invalid passive transfer')
        replaced.append(row)
    return replaced


def transfer(base, donor, dest, seats, amount, *, passive=False):
    paths = targets(seats,amount)
    expected = {path[:path.index(f'raise-to:{amount}')]: opener for path,opener in paths.items()}
    needed = dict(expected)
    needed.update(dict.fromkeys(paths,2))
    pending = set(needed)
    changes = []
    total = 0
    if dest.exists():
        raise FileExistsError(dest)
    temp = dest.with_suffix('.part')
    writer = temp.open('x',encoding='utf8')
    try:
        with writer as out:
            out.write('{"format":"p2-class-profile","version":1,"nodes":[')
            for old,new in zip(stream(base), stream(donor),strict=True):
                path = tuple(old['path'])
                if any(old[k] != new[k] for k in ('path','actor','actions')):
                    raise ValueError('tree, order or actor differs')
                if path in needed:
                    if path not in pending or old['actor'] != needed[path]:
                        raise ValueError('wrong actor or duplicate decision')
                    pending.remove(path)
                if path in paths:
                    labels = old['actions']
                    if 'fold' not in labels or not any(a.startswith('call:') for a in labels):
                        raise ValueError('expected a fold and a call')
                    for rows in (old['probabilities'],new['probabilities']):
                        if len(rows)!=169 or any(len(r)!=len(labels) or abs(sum(r)-1)>1e-10
                            or any(not isfinite(x) or x<0 for x in r) for r in rows):
                            raise ValueError('invalid hand distribution')
                    replacement = (passive_exchange(old['probabilities'],new['probabilities'],labels)
                                   if passive else new['probabilities'])
                    changes.append(dict(path=path,opener=paths[path],actions=labels,
                        moved=sum(a!=b for a,b in zip(old['probabilities'],replacement,strict=True))))
                    old['probabilities']=replacement
                if total:
                    out.write(',')
                out.write(json.dumps(old,allow_nan=False,separators=(',',':')))
                total+=1
            out.write(']}\n')
        if pending:
            raise ValueError('missing opening or response')
        for old,new,trial in zip(stream(base),stream(donor),stream(temp),strict=True):
            target = tuple(old['path']) in paths
            if target and passive:
                labels = old['actions']
                f = labels.index('fold')
                c, = (i for i,k in enumerate(labels) if k.startswith('call:'))
                for a,b,r in zip(old['probabilities'],new['probabilities'],trial['probabilities'],strict=True):
                    if (abs(r[c] - (a[c]*(1-b[f]) + a[f]*b[c])) > 1e-14 or
                            abs(r[c]+r[f]-a[c]-a[f]) > 1e-14 or
                            any(r[i]!=a[i] for i in range(len(a)) if i not in (c,f))):
                        raise ValueError('changed raises or wrong call probability')
                old['probabilities'] = trial['probabilities']
            if trial != (new if target and not passive else old):
                raise ValueError('unintended profile change')
        temp.rename(dest)
    finally:
        temp.unlink(missing_ok=True)
    return dict(base=checksum(base),donor=checksum(donor),trial=checksum(dest),nodes=total,changes=changes)


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['base','donor','dest','report']:
        p.add_argument(key,type=Path)
    p.add_argument('--seats',type=int,required=True)
    p.add_argument('--amount',type=int,required=True)
    p.add_argument('--passive',action='store_true',help='transfer fold/call flow only, keeping each raise fixed')
    a=p.parse_args()
    result=transfer(a.base,a.donor,a.dest,a.seats,a.amount,passive=a.passive)
    if a.passive:
        result['mode']='passive'
    a.report.write_text(json.dumps(result,indent=2)+'\n',encoding='utf8')
    print('FIRST_RESPONSES',result['nodes'],[r['moved'] for r in result['changes']])
