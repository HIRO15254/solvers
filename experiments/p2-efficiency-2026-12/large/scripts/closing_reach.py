"""Estimate BB fold/call changes in full-range cash using saved absolute T3 prices.

For one open and one caller with BB last, reuse the reach of the fixed prefix
for all continuation tables. This measures only BB against fixed opponents,
not the change in other seats' incentives or retrained three-way payoffs.
"""
from argparse import ArgumentParser
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from closing_exchange import closing, plan
from closing_mass import masses
from compare import Document
from screen import checksum


def read_states(profile,n):
    order = [*range(3,n),0,1,2]
    policies = {}
    ends = {}
    with profile.open(encoding='utf8') as f:
        for node in Document(f).nodes():
            path = tuple(node['path'])
            if len(path)>n-1 or any('all-in' in a for a in path):
                continue
            moves = [a.split(':')[0] for a in path if a!='fold']
            if moves!=['raise-to','call'][:len(moves)] or node['actor'] != order[len(path)]:
                continue
            menu = node['actions']
            p = np.array(node['probabilities'],dtype=float)
            if p.shape!=(169,len(menu)) or p.min()<0 or not np.allclose(p.sum(1),1.,atol=1e-12,rtol=0):
                raise ValueError('not a full-range strategy')
            if closing(path,n):
                labels = [a for a in menu if a.startswith('call:') and 'all-in' not in a]
                if labels:
                    label, = labels
                    ends[path+(label,)] = (p,menu.index('fold'),menu.index(label))
            elif len(path)<n-1:
                policies[path] = (menu,p)
    if not ends:
        raise ValueError('no BB calls')
    result = {}
    for key,(p,fold,call) in sorted(ends.items()):
        folds,active,actors = [],[],[2]
        for i,a in enumerate(key[:-1]):
            menu,row = policies[key[:i]]
            (folds if a=='fold' else active).append(row[:,menu.index(a)])
            if a!='fold':
                actors.append(order[i])
        wc,wf = masses(folds,*active)
        result[key] = (sorted(actors),p,fold,call,wc,wf)
    return result


def read_table(path,states):
    rows = {}
    with path.open('rb') as f:
        for line in f:
            data = json.loads(line)
            key = tuple(data['path'])
            if key not in states:
                continue
            if key in rows or data['active']!=states[key][0]:
                raise ValueError('inconsistent active seats or repeated row')
            table = data['table']
            if not table or table.get('excess') or table.get('checkdown_weight',0):
                raise ValueError('requires an absolute three-player price')
            v = np.asarray(table['active'][data['active'].index(2)],dtype=float)
            if v.shape!=(169,) or not np.isfinite(v).all():
                raise ValueError('missing class price')
            rows[key] = (data['node'],data['pot'],v)
    if rows.keys()!=states.keys():
        raise ValueError('mismatched closing paths')
    return rows


def analyze(states,tables,fit,paid):
    if not 1<=fit<len(tables) or not np.isfinite(paid) or paid<=0:
        raise ValueError('need a fit, a separate sensitivity case and the BB contribution')
    result = []
    for key,(_,p,fold,call,wc,wf) in states.items():
        data = [t[key] for t in tables]
        if len({r[:2] for r in data})!=1:
            raise ValueError('changed node or pot')
        v = np.stack([r[2] for r in data])
        # Fold loses the dead ante as well as the blind. Its coefficient in
        # chip EV differs from the jointly dealt three-way call coefficient.
        edge = wc*v+wf*paid
        fixed,free = plan(p,v[0]+paid,fold,call)
        agree = np.where(np.all(edge[:fit]>0,axis=0),p[:,fold],
                         np.where(np.all(edge[:fit]<0,axis=0),-p[:,call],0.))
        if (edge[:fit]*agree<0).any():
            raise ValueError('disagreement on the fitted prices')
        tests = {}
        for mode,d in (('cards',fixed),('free',free),('agree',agree)):
            tests[mode] = dict(gains=(edge@d).tolist(),movement=float(wc@np.abs(d)),
                               calls=float(wc@d),correction=float(paid*((wf-wc)@d)))
        result.append(dict(path=key,tests=tests))
    totals = {m:dict(gains=np.sum([row['tests'][m]['gains'] for row in result],axis=0).tolist(),
                     **{k:sum(row['tests'][m][k] for row in result) for k in ('movement','calls','correction')})
              for m in ('cards','free','agree')}
    return dict(rows=result,totals=totals)


if __name__ == '__main__':
    ap = ArgumentParser(description=__doc__)
    ap.add_argument('profile',type=Path)
    ap.add_argument('tables',type=Path,nargs='+')
    ap.add_argument('--fit',type=int,required=True)
    ap.add_argument('--seats',type=int,required=True)
    ap.add_argument('--paid',type=float,required=True,help='blind plus ante in chips')
    ap.add_argument('--out',type=Path,required=True)
    a = ap.parse_args()
    start = perf_counter()
    src = read_states(a.profile,a.seats)
    setup = perf_counter()
    prices = [read_table(f,src) for f in a.tables]
    ready = perf_counter()
    data = analyze(src,prices,a.fit,a.paid)
    end = perf_counter()
    data.update(profile=checksum(a.profile),tables=list(map(checksum,a.tables)),fit=a.fit,
                paid=a.paid,seats=a.seats,seconds=[setup-start,ready-setup,end-ready])
    with a.out.open('x',encoding='utf8') as f:
        json.dump(data,f,indent=2,allow_nan=False)
        f.write('\n')
    print('CLOSING_REACH',len(src),data['totals'],data['seconds'],flush=True)
