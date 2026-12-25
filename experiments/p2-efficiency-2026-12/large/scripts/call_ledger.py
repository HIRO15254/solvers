"""Compare the actual two-way receipts with checking down on the same ranges."""
from argparse import ArgumentParser
import json
from pathlib import Path

import numpy as np

from bunched_calls import adjustments, fold_weights, rank_slope
from call_transport import equity_table
from checked_blinds import COMBOS, extract
from compare import Document
from played import terminal
from screen import checksum


def counterfactual(record, profile, n, stack, table, tilt):
    # Both blinds remain live. Their first-order fit to earlier folds enters
    # once per hand, with the two live hands disjoint. No PF edits or re-deals.
    prefix = ('fold',)*(n-2)
    prior = extract(profile,n)[0][:-2]
    fit,_ = fold_weights(prior)
    _,den,equity,ties = adjustments(prior,table,tilt)[-1]
    joint = den*(fit*COMBOS)[:,None]
    joint_equity = equity*(fit*COMBOS)[:,None]
    joint_tie = ties*(fit*COMBOS)[:,None]
    np.testing.assert_allclose(joint,joint.T,atol=1e-12,rtol=0)
    np.testing.assert_allclose(joint_equity+joint_equity.T,joint,atol=1e-12,rtol=0)
    np.testing.assert_allclose(joint_tie,joint_tie.T,atol=1e-12,rtol=0)
    actors = {}
    strategies = {}
    with profile.open(encoding='utf8') as f:
        for node in Document(f).nodes():
            path = tuple(node['path'])
            if len(path)>=len(prefix) and path[:len(prefix)]!=prefix:
                break
            actors[path] = node['actor']
            if len(path)>=len(prefix):
                strategies[path] = dict(zip(node['actions'],np.asarray(node['probabilities']).T,strict=True))
    live,ante = [0]*n,[0]*n
    live[1] = live[2] = ante[2] = 1
    result = []
    for row in record['rows']:
        path = prefix+tuple(row['line'])
        pot,count,_,locked = terminal(path,actors,live,ante,stack)
        if count!=2 or pot%2!=1 or min(4,(pot+19)//20)!=row['floor']:
            raise ValueError('different antes, rake, or hand')
        reaches = np.ones((2,169))
        for j in range(len(prefix),len(path)):
            k = path[:j]
            reaches[actors[k]-1] *= strategies[k][path[j]]
        sb,bb = reaches
        mass = sb@joint@bb
        charge = row['floor']
        net = pot-charge
        award = (net*(sb@joint_equity@bb)+.5*(net%2)*(sb@joint_tie@bb))/mass
        check = np.array([award-pot//2,net-award-pot//2-1])
        a,b = row['sides']
        if (a['seat'],b['seat'])!=(1,2) or abs(a['weight']/b['weight']-1.)>1e-10:
            raise ValueError('receipt mismatch')
        actual = np.array([a['value'],b['value']])
        result.append(dict(line=row['line'],weight=a['weight'],pot=pot,floor=charge,locked=locked,
                           scale=mass/a['weight'],actual=actual.tolist(),check=check.tolist(),
                           difference=(actual-check).tolist(),sum_error=float(actual.sum()+charge)))
    scales = [r['scale'] for r in result]
    if max(scales)/min(scales)-1.>1e-9:
        raise ValueError('different terminal reaches')
    worst = max(abs(x) for r in result if r['locked'] for x in r['difference'])
    if worst>1e-4:
        raise ValueError('failed locked-pot check')
    return dict(rows=result,scale_error=max(scales)/min(scales)-1.,locked_error=worst)


def run(a):
    t2 = a.cache/'t2-v1.bin'
    rank = a.cache/'t2-ranks-v1.bin'
    table,tilt = equity_table(t2),rank_slope(t2,rank)
    output = dict(t2=checksum(t2),rank=checksum(rank),seats=a.seats,stack=a.stack,cases=[])
    for receipt,profile in a.pair:
        record = json.loads(receipt.read_bytes())
        case = counterfactual(record,profile,a.seats,a.stack,table,tilt)
        case.update(receipt=checksum(receipt),profile=checksum(profile),config=record['config'])
        output['cases'].append(case)
        print('LEDGER',a.seats,case['scale_error'],case['locked_error'],flush=True)
    return output


if __name__=='__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('cache',type=Path)
    p.add_argument('--pair',type=Path,nargs=2,action='append',required=True)
    p.add_argument('--seats',type=int,required=True)
    p.add_argument('--stack',type=int,required=True)
    p.add_argument('--out',type=Path,required=True)
    args = p.parse_args()
    doc = run(args)
    with args.out.open('x',encoding='utf8') as f:
        json.dump(doc,f,indent=2,allow_nan=False)
        f.write('\n')
