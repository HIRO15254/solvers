"""Joint overcall training in full-range 1/1/1 cash. BB paid two chips.

Generate the fold outside option in units of the three-way call branch.
Export only BB fold/call changes; old, independent and co-trained continuations
all use the same fixed PF opponents and hero-hand masses.
"""
import argparse
import json
from pathlib import Path

import numpy as np

from closing_reach import read_states, read_table
from first_response import stream
from screen import checksum


def target(profile, bank, seats, amount):
    if not 3 <= seats <= 9 or amount <= 1:
        raise ValueError('expected 3-9 players and an open greater than the blind')
    states = {h: v for h, v in read_states(profile, seats).items() if f'raise-to:{amount}' in h}
    if len(states) != (seats-1)*(seats-2)//2:
        raise ValueError('expected one history per opener and caller')
    tables = read_table(bank, states)
    result = []
    for h, (_, _, _, _, wc, wf) in states.items():
        if min(wc) <= 0 or min(wf) <= 0 or not np.isfinite([wc,wf]).all():
            raise ValueError('missing or invalid reach')
        result.append(dict(node=tables[h][0],path=h,fold=(-2*wf/wc).tolist()))
    return states, tables, result


def read_holdout(doc, states, tables):
    if len(doc['leaves']) != 3*len(doc['tables']) or len(doc['tables']) != doc['n']:
        raise ValueError('incomplete continuation bank')
    leaves = {}
    for leaf in doc['leaves']:
        leaves.setdefault(leaf['node'], []).append(leaf)
    if len(leaves) != doc['n']:
        raise ValueError('repeated or missing node')
    result = {}
    # flat_fit emits fresh tables in ascending tree-node order but payoff
    # changes by seat. First encounter is not DFS order with four or more seats.
    for (node, group), fresh in zip(sorted(leaves.items()),doc['tables'],strict=True):
        h = tuple(group[0]['path'])
        if len(group)!=3 or any(r['path']!=list(h) for r in group):
            raise ValueError('inconsistent terminal')
        if h not in states:
            continue
        active, p, f, c, wc, wf = states[h]
        if sorted(r['seat'] for r in group)!=active or node!=tables[h][0] or h in result:
            raise ValueError('bank terminal does not match')
        v = np.asarray(fresh['active'][active.index(2)])
        row, = [r for r in doc['actions'] if r['path']==list(h[:-1]) and r['action']==h[-1] and r['seat']==2]
        saved = np.asarray(row['rows']).T
        if v.shape!=(169,) or not np.isfinite(v).all() or saved.shape!=(4,169):
            raise ValueError('invalid action values')
        np.testing.assert_allclose(saved[:2],p[:,[f,c]].T,atol=1e-12,rtol=1e-12)
        np.testing.assert_allclose(saved[2],wc*tables[h][2]+2*wf,atol=1e-9,rtol=1e-6)
        np.testing.assert_allclose(saved[3],wc*(v-tables[h][2]),atol=1e-11,rtol=1e-8)
        result[h] = v
    if result.keys()!=states.keys():
        raise ValueError('missing holdout')
    return result


def assess(states, tables, data, other):
    if data['options']['seed']==other['options']['seed']:
        raise ValueError('reused training boards')
    independent = read_holdout(other, states, tables)
    swaps, details = {}, []
    for r in data['rows']:
        h = tuple(r['path'])
        if h[:-1] in swaps or r['node']!=tables[h][0]:
            raise ValueError('mismatched entry')
        _, p, f, c, wc, wf = states[h]
        values = np.asarray(r['values'])
        if values.shape!=(169,2) or not np.isfinite(values).all() or (values[:,1]<0).any():
            raise ValueError('invalid postflop payoffs')
        base = p[:,c]
        passive = p[:,f]+base
        edge = wc*np.stack([tables[h][2],values[:,0],independent[h]])+2*wf
        visits = np.asarray(r['visits'])
        if visits.shape!=(169,) or min(visits)<0 or len(r['snapshots'])!=3:
            raise ValueError('missing progress')
        for i, step in enumerate(r['snapshots']):
            t = data['options']['iterations']//(4>>i)
            candidate = np.asarray(step['call'])
            if (step['t']!=t or candidate.shape!=(169,) or not np.isfinite(candidate).all()
                    or (candidate<0).any() or (candidate>passive+1e-13).any()):
                raise ValueError('invalid participation')
            change = np.minimum(candidate,passive)-base
            if i==2:
                if (abs(change[visits==0])>1e-12).any():
                    raise ValueError('moved an unobserved class')
                swaps[h[:-1]]=(p,f,c,base+change)
            details.append(dict(node=r['node'],path=h,t=t,gain=(edge@change).tolist(),
                                moved=float(wc@abs(change)),calls=float(wc@change),
                                base=float(wc@base),available=float(wc@passive),
                                own_eval_se=float(np.linalg.norm(wc*change*values[:,1]))))
    if len(swaps)!=len(states):
        raise ValueError('missing entry')
    totals=[]
    for t in sorted({r['t'] for r in details}):
        group=[r for r in details if r['t']==t]
        totals.append(dict(t=t,gain=np.sum([r['gain']for r in group],axis=0).tolist(),
                           **{k:sum(r[k]for r in group)for k in ('moved','calls','base','available')},
                           own_eval_se=float(np.linalg.norm([r['own_eval_se']for r in group]))))
    return swaps,dict(details=details,totals=totals)


def export(src, dst, moves):
    if dst.exists() or dst==src:
        raise FileExistsError(dst)
    temp=dst.with_suffix('.partial')
    seen=set()
    with temp.open('x',encoding='utf8') as out:
        out.write('{"format":"p2-class-profile","version":1,"nodes":[')
        for i,row in enumerate(stream(src)):
            h=tuple(row['path'])
            if h in moves:
                p,f,c,new=moves[h]
                a=row['actions']
                if row['actor']!=2 or h in seen or a[f]!='fold' or not a[c].startswith('call:'):
                    raise ValueError('not a unique BB closing call')
                np.testing.assert_allclose(p,row['probabilities'],rtol=0,atol=1e-13)
                for old,v in zip(row['probabilities'],new,strict=True):
                    old[f]=max(0.,old[c]+old[f]-float(v))
                    old[c]=float(v)
                    if min(old)<0 or abs(sum(old)-1)>1e-10:
                        raise ValueError('invalid updated row')
                seen.add(h)
            if i:
                out.write(',')
            out.write(json.dumps(row,separators=(',',':'),allow_nan=False))
        out.write(']}\n')
    if seen!=moves.keys():
        raise ValueError('not all histories replaced')
    temp.rename(dst)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('profile','bank','out'):
        p.add_argument(name,type=Path)
    p.add_argument('--seats',type=int,required=True)
    p.add_argument('--amount',type=int,required=True)
    p.add_argument('--grade',type=Path,nargs=2,metavar=('LEARN','HOLDOUT'))
    p.add_argument('--export',type=Path)
    a=p.parse_args()
    if a.out.exists() or (a.export and not a.grade):
        raise ValueError('expected a fresh output, grade required for export')
    states,tables,result=target(a.profile,a.bank,a.seats,a.amount)
    if a.grade:
        moves,result=assess(states,tables,*(json.loads(path.read_bytes()) for path in a.grade))
        result.update(profile=checksum(a.profile),bank=checksum(a.bank),learn=checksum(a.grade[0]),holdout=checksum(a.grade[1]))
        if a.export:
            export(a.profile,a.export,moves)
            result['trial']=checksum(a.export)
        print('ENTRY_GRADE',result['totals'],flush=True)
    with a.out.open('x',encoding='utf8') as out:
        json.dump(result,out,allow_nan=False,indent=2)
        out.write('\n')
    print('ENTRY_READY',a.out,len(states),flush=True)


if __name__=='__main__':
    main()
