"""Optimize only BB fold versus closing call after one open and one caller.

For each history keep every raise probability. Compare unrestricted changes
with a transfer preserving the mass of each physical card in the call range.
Requires full-range cash, SB and BB in seats 1 and 2, with BB last to act.
"""
from argparse import ArgumentParser
import json
from pathlib import Path
import subprocess

import numpy as np
from scipy.optimize import linprog

from checked_blinds import CLASS, COMBOS
from compare import Document
from screen import checksum


def incidence():
    # Each row counts combos containing one *specific* card. The other
    # three suits in the same rank have identical counts by symmetry.
    out = np.zeros((13,169), dtype=float)
    for i in range(13):
        card = 4*i
        out[i] = np.bincount(np.delete(CLASS[card],card),minlength=169)
    np.testing.assert_array_equal(2*out.sum(0), COMBOS)
    return out


CARDS = incidence()


def plan(p, edge, fold, call):
    if (p.shape[0] != 169 or edge.shape != (169,) or not np.isfinite(edge).all()
            or not np.allclose(p.sum(1),1.,rtol=0,atol=1e-6) or np.any(p < 0)):
        raise ValueError('invalid closing decision')
    # Every changed class must individually gain at its own saved prices.
    # Combo weights rank admissible trades; they are NOT opponent reaches.
    low = np.where(edge < 0,-p[:,call],0.)
    high = np.where(edge > 0,p[:,fold],0.)
    free = high+low
    # Tiny residual probabilities in late solutions are real bounds, not
    # fixed variables. Work in smaller units and avoid presolve reductions
    # which can declare even the feasible zero trade infeasible.
    scale = 2**16
    fit = linprog(-edge*COMBOS, A_eq=CARDS, b_eq=np.zeros(13),
                  bounds=scale*np.column_stack((low,high)), method='highs-ds',
                  options={'presolve':False,'primal_feasibility_tolerance':1e-9})
    if not fit.success:
        raise ValueError(fit.message)
    fixed = np.clip(fit.x/scale,low,high)
    if np.max(np.abs(CARDS@fixed)) > 1e-11 or (fixed*edge < 0).any():
        raise ValueError('rank mass or profitability violation')
    return fixed, free


def closing(path,n):
    # A full initial orbit, no limps or intervening raises. BB never acted.
    if len(path) != n-1:
        return False
    moves = [x.split(':',1)[0] for x in path if x != 'fold']
    return moves == ['raise-to','call']


def extract(reader,run,n):
    meta = json.loads((run/'run.json').read_bytes())
    if meta['utilityUnit'] != 'BB' or len(meta['evaluation']['seats']) != n:
        raise ValueError('wrong game or units')
    rows = {}
    with subprocess.Popen([reader,run/'solution.mwsol'],stdout=subprocess.PIPE) as child:
        header = json.loads(next(child.stdout))
        if (header['hash'],header['iterations'],header['first']) != (
                meta['configHash'],meta['iterations'],meta['pass1Iterations']):
            raise ValueError('different saved run')
        count = 0
        for line in child.stdout:
            count += 1
            path,actor,actions,_,p,ev = json.loads(line)
            if not closing(path,n) or not any(a.startswith('call:') for a in actions):
                continue
            key = tuple(path)
            if key in rows or actor != 2 or 'fold' not in actions:
                raise ValueError('not a BB closing response')
            q = np.asarray(ev,dtype=float)
            if q.shape != (169,len(actions)) or not np.isfinite(q).all():
                raise ValueError('missing action value')
            label, = [a for a in actions if a.startswith('call:')]
            call,fold = actions.index(label),actions.index('fold')
            if not np.all(q[:,fold]==q[0,fold]):
                raise ValueError('expected a constant fold cost')
            rows[key] = (actions,p,q[:,call]-q[:,fold],fold,call,-q[0,fold])
        if child.wait() or count != header['count'] or not rows:
            raise ValueError('incomplete closing sample')
    return header,rows


def candidates(reader,run,profile,n,folder):
    header,prices = extract(reader,run,n)
    outputs = [folder/f'{mode}.json' for mode in ('cards','free')]
    report = []
    count = 0
    closed = set()
    with profile.open(encoding='utf8') as f, outputs[0].open('x',encoding='utf8') as a, outputs[1].open('x',encoding='utf8') as b:
        for stream in (a,b):
            stream.write('{"format":"p2-class-profile","version":1,"nodes":[')
        for node in Document(f).nodes():
            key = tuple(node['path'])
            if key in closed:
                raise ValueError('call does not close the action')
            if count:
                a.write(',');b.write(',')
            count += 1
            if key not in prices:
                data = json.dumps(node,separators=(',',':'),allow_nan=False)
                a.write(data);b.write(data)
                continue
            actions,old,edge,fold,call,_ = prices.pop(key)
            if actions != node['actions'] or node['actor'] != 2:
                raise ValueError('profile and solution differ')
            p = np.asarray(node['probabilities'])
            np.testing.assert_allclose(old,p,rtol=0,atol=1e-4)
            closed.add(key+(actions[call],))
            tests = []
            for dest,delta in zip((a,b),plan(p,edge,fold,call),strict=True):
                x = p.copy()
                x[:,fold] -= delta
                x[:,call] += delta
                if x.min() < 0 or (delta*edge < 0).any():
                    raise ValueError('unprofitable change or invalid probability')
                np.testing.assert_allclose(p.sum(1),x.sum(1),rtol=0,atol=1e-12)
                node['probabilities'] = x.tolist()
                json.dump(node,dest,separators=(',',':'),allow_nan=False)
                tests.append(dict(moved=float(COMBOS@np.abs(delta)),net=float(COMBOS@delta),
                                  max_card=float(np.max(np.abs(CARDS@delta))),
                                  uniform_gain=float(COMBOS@(delta*edge)/1326)))
            report.append(dict(path=key,tests=tests))
        a.write(']}');b.write(']}')
    if prices or count != header['count']:
        raise ValueError('different tree')
    return dict(header=header, profile=checksum(profile), rows=report,
                variants=dict(zip(('cards','free'),map(checksum,outputs),strict=True)))


if __name__ == '__main__':
    ap = ArgumentParser(description=__doc__)
    for arg in ('reader','run','profile','folder'):
        ap.add_argument(arg,type=Path)
    ap.add_argument('--seats',type=int,required=True)
    args = ap.parse_args()
    args.folder.mkdir()
    result = candidates(args.reader,args.run,args.profile,args.seats,args.folder)
    with (args.folder/'closing.json').open('x',encoding='utf8') as out:
        json.dump(result,out,indent=2,allow_nan=False)
        out.write('\n')
    print('CLOSING_DECISIONS',len(result['rows']))
