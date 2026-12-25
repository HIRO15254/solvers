"""Replay 3-seat class sampling budgets. Pilot blocks are not scored or reused.

Treat the pilot as a previous refresh. Compare estimates with equal total
accepted deals, including each class regardless of its play frequency.
"""
import argparse
import hashlib
import json
from math import sqrt
from pathlib import Path
from statistics import mean, variance

from compare import COMBOS


def allocation(weights, batches):
    # Keep at least half the standard sample budget per class. Assign
    # remaining units by exact marginal variance reduction w/(n(n+1)).
    import heapq
    budget=[batches//2]*len(weights)
    def slot(i):
        n=budget[i]
        return (-weights[i]/(n*(n+1)),i)
    heap=[slot(i) for i in range(len(weights))]
    heapq.heapify(heap)
    for _ in range(len(weights)*batches-sum(budget)):
        _,i=heap[0]
        budget[i]+=1
        if budget[i]==8:
            heapq.heappop(heap)
        else:
            heapq.heapreplace(heap,slot(i))
    if sum(budget)!=len(weights)*batches or max(budget)>8:
        raise ValueError('infeasible batch allocation')
    return budget


def replay(data):
    from itertools import chain
    count=4
    rows=data['means']
    if len(rows)!=507 or any(len(col)!=16 for row in rows for col in row):
        raise ValueError('unexpected repeated draw layout')
    results=[]
    # Use only independent draws from the original sampling method. Two
    # disjoint halves as pilot/test, then swap. Eight available test batches.
    for flip in [0,1]:
        pilot=[v[0][flip*8:flip*8+8]for v in rows]
        test=[v[0][(1-flip)*8:(1-flip)*8+8]for v in rows]
        estimates=[variance(v)for v in pilot]
        actual=[variance(v)for v in test]
        counts=list(COMBOS)*3
        # Reweight the per-class variance, never the sampled payoff itself.
        for method,weights in [('equal',[1]*507),('combos',counts),('pilot',estimates),
                                ('mixed',[w*v for w,v in zip(counts,estimates,strict=True)])]:
            parts=[]
            for start in range(0,len(weights),169):
                parts.append(allocation(weights[start:start+169],count))
            slots=list(chain.from_iterable(parts))
            if max(slots)>len(test[0]):
                raise ValueError('insufficient independent batches')
            def relative(target):
                return sum(w*v/n for w,v,n in zip(target,actual,slots,strict=True))*count/sum(w*v for w,v in zip(target,actual,strict=True))
            ratios=sorted(count/n for n in slots)
            # Observed means use the allocated number of independent test
            # batches, with the same random numbers for each common prefix.
            means=[mean(samples[:n]) for samples,n in zip(test,slots,strict=True)]
            flat=[mean(samples[:count])for samples in test]
            results.append(dict(split=flip,method=method,per_combo=relative(counts),
                                per_class=relative([1]*507),p95_class_ratio=ratios[481],
                                reduced=sum(n<count for n in slots),minimum=min(slots),maximum=max(slots),
                                rms_change=sqrt(mean((x-y)**2 for x,y in zip(means,flat,strict=True)))))
    return dict(case=data['case'],batches=count,batch_size=32,results=results)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('log',type=Path)
    p.add_argument('out',type=Path)
    args=p.parse_args()
    data=args.log.read_text(encoding='utf-8')
    records=[replay(json.loads(line.split('STRATA ',1)[1]))for line in data.splitlines()if 'STRATA ' in line]
    if [r['case']for r in records]!=['broad','tight'] or 'test result: ok. 1 passed' not in data:
        raise ValueError('missing repeated conditional estimates')
    result=dict(cases=records,change=hashlib.sha256(Path(__file__).with_name('strata.patch').read_bytes()).hexdigest())
    args.out.write_text(json.dumps(result,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    for case in records:
        for r in case['results']:
            print(case['case'],r['split'],r['method'],r['per_combo'],r['per_class'],r['reduced'],r['minimum'],r['maximum'])


if __name__=='__main__':
    main()
