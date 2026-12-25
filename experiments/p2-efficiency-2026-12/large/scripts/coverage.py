"""Checkdown coverage and average change in active class values on a PF snapshot.

Full starting ranges. Line mass is a display proxy: ignore card removal and
bunching. Directional differences are conditional on values existing in both
files, weighted by the same incoming PF profile, not EV or exploitability.
"""
import argparse
from contextlib import ExitStack
import json
import math
from pathlib import Path

from compare import COMBOS, TOTAL_COMBOS, index, rows_at
from screen import checksum


def rows(stream):
    for line in stream:
        yield json.loads(line)


def deal_bounds(weights):
    """Physical-deal reach bounds for this profile and every unilateral deviation.

    Reveal holdings in any order. With i seats already fixed the next hand
    is uniform on C(52-2i,2) combos. The best possible surviving set cannot
    beat the top that many probabilities in the full deck. Solve once for
    all sets of remaining seats: fixing the first hand allows arbitrary play
    by that seat, even for the most favorable combo.
    """
    seats=len(weights)
    costs=[]
    for w in weights:
        ordered=sorted(((x/n,n)for x,n in zip(w,COMBOS,strict=True)))
        mass=math.fsum(w)
        row=[mass/TOTAL_COMBOS]
        # Sum from the top, not by subtraction: tiny reaches matter here.
        value=0.0
        left=0
        for i in reversed(range(1,seats)):
            n=math.comb(52-2*i,2)
            while left<n:
                p,count=ordered.pop()
                left+=count
                value+=p*count
            row.append((value-(left-n)*p)/n)
        costs.append([row[0],*reversed(row[1:])])
    best=[1.0]
    for mask in range(1,1<<seats):
        step=seats-mask.bit_count()
        best.append(min(best[mask^(1<<i)]*row[step]for i,row in enumerate(costs)if mask&(1<<i)))
    return best


def summarize(profile, current, previous=None, priors=None, remaining=None, budget=None):
    alternatives={}
    names=set()
    if priors:
        with priors.open('rb')as f:
            for r in rows(f):
                names.add(r['source'])
                by_name=alternatives.setdefault(r['node'],{})
                if r['source'] in by_name:
                    raise ValueError('duplicate prior')
                by_name[r['source']]=r
        if 'uniform' not in names or len(names)<2:
            raise ValueError('need reference and at least one prior')
    sample=compared=0.0
    distances={name:0.0 for name in sorted(names)}
    by_leaf=[]
    total=missing=absent=both=diff=0.0
    count=unavailable=0
    fallback=[]
    changed=[]
    with ExitStack() as stack:
        nodes,stream=stack.enter_context(index(profile))
        seats=max(entry[0] for entry in nodes.values())+1
        joint_bound=0.0
        bounds=[0.0]*seats
        data=rows(stack.enter_context(current.open('rb')))
        pairs=((item,None)for item in data) if previous is None else zip(data,rows(stack.enter_context(previous.open('rb'))),strict=True)
        for item,prior in pairs:
            if prior is not None and any(prior[k]!=item[k] for k in ['node','path','pot','active']):
                raise ValueError('tree mismatch between tables')
            path=tuple(item['path'])
            if path in nodes:
                raise ValueError('expected a terminal path')
            count+=1
            weights=[list(COMBOS)for _ in range(seats)]
            for j,label in enumerate(path):
                actor,actions,offset=nodes[path[:j]]
                width=len(actions)
                a=actions.index(label)
                row=rows_at(stream,offset,width)
                for c in range(169):
                    weights[actor][c]*=row[c*width+a]
            mass=[math.fsum(w)for w in weights]
            reach=math.prod(x/TOTAL_COMBOS for x in mass)
            total+=reach
            table=item['table']
            candidates=alternatives.pop(item['node'],{})
            if remaining is not None and not candidates:
                remaining.append((item['node'],reach))
            if candidates:
                if candidates.keys()!=names or any(r[k]!=item[k]for r in candidates.values()for k in ['path','pot','active']):
                    raise ValueError('missing or misaligned alternative')
                sample+=reach
                if any(r['table'] is None for r in candidates.values()):
                    candidates={}
            if table is None or budget is not None:
                subsets=deal_bounds(weights)
                upper=subsets[-1]
                deviations=[subsets[-1-(1<<i)]for i in range(seats)]
                if budget is not None:
                    budget.add(item,prior,reach,upper,deviations,weights,subsets)
            if table is None:
                missing+=reach
                joint_bound+=upper
                for i,x in enumerate(deviations):
                    bounds[i]+=x
                fallback.append(dict(path=path,reach=reach,pot=item['pot'],node=item['node']))
                continue
            drift=overlap=0.0
            usable=0.0
            gaps={key:0.0 for key in candidates}
            for j,seat in enumerate(item['active']):
                for c,v in enumerate(table['active'][j]):
                    w=reach*weights[seat][c]/(3*mass[seat]) if mass[seat] else 0.0
                    if v is None:
                        unavailable+=1
                        absent+=w
                        continue
                    if w and candidates:
                        alternative={k:r['table']['active'][j][c] for k,r in candidates.items()}
                        if all(x is not None for x in alternative.values()):
                            for k,x in alternative.items():
                                gaps[k]+=w*abs(v-x)
                            usable+=w
                    if prior is not None and prior['table'] is not None:
                        u=prior['table']['active'][j][c]
                        if u is not None:
                            d=abs(v-u)
                            overlap+=w
                            drift+=w*d
            if usable:
                compared+=usable
                for k,d in gaps.items():
                    distances[k]+=d
                by_leaf.append(dict(node=item['node'],mass=usable,gaps={k:v/usable for k,v in gaps.items()}))
            if overlap:
                diff+=drift
                both+=overlap
                changed.append(dict(path=path,node=item['node'],reach=reach,drift=drift,mean=drift/overlap))
    if not count or not 0<total<=1.000001:
        raise ValueError('invalid three-player line coverage')
    result=dict(current=checksum(current),profile=checksum(profile),count=count,reach=total,
                missing=len(fallback),fallback_reach=missing,missing_class_count=unavailable,
                fallback_deal_upper=min(1.0,joint_bound),deviation_deal_upper=[min(1.0,x)for x in bounds],
                missing_class_reach=absent,conditional_checkdown=(missing+absent)/total,
                fallbacks=sorted(fallback,key=lambda r:-r['reach']))
    if previous is not None:
        if not both:
            raise ValueError('no shared class values')
        result.update(previous=checksum(previous),common_reach=both,mean_absolute_change=diff/both,
                      largest=sorted(changed,key=lambda r:-r['drift'])[:10])
    if priors:
        if alternatives or not compared:
            raise ValueError('unmatched priors or no common values')
        result['priors']=dict(sha256=checksum(priors),selected_reach=sample,shared_reach=compared,
                              mean_abs={k:v/compared for k,v in distances.items()},by_leaf=by_leaf)
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('profile',type=Path)
    p.add_argument('current',type=Path)
    p.add_argument('--previous',type=Path)
    p.add_argument('--priors',type=Path,help='uniform and first-pass initial estimates from prior_tables')
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--remaining',type=Path,help='additional sample, in descending reach order excluding previous priors')
    p.add_argument('--count',type=int,default=24)
    a=p.parse_args()
    pool=[] if a.remaining else None
    result=summarize(a.profile,a.current,a.previous,a.priors,pool)
    if pool is not None:
        if not 0<a.count<=len(pool):
            raise ValueError('invalid sample size')
        chosen=sorted(pool,key=lambda r:(-r[1],r[0]))[:a.count]
        a.remaining.write_text(json.dumps(chosen)+'\n',encoding='utf-8')
        print('ADDITIONAL',len(chosen),sum(row[1]for row in chosen)/result['reach'])
    a.out.write_text(json.dumps(result,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print('COVERAGE', {k:v for k,v in result.items()if isinstance(v,(int,float))})
    if a.priors:
        print('PRIOR_GAPS',result['priors']['mean_abs'],len(result['priors']['by_leaf']))


if __name__=='__main__':
    main()
