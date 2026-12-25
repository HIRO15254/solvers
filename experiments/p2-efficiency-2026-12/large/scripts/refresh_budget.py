"""Shadow-only selection of three-player cache updates. Full ranges, cash only.

No table is actually skipped. Price exposure in chips at a single fixed PF
profile; never infer a convergence guarantee from these one-step numbers.
"""
from argparse import ArgumentParser
import json
import math
from pathlib import Path

from compare import COMBOS, TOTAL_COMBOS
from coverage import summarize


def change(current,previous,chips):
    if current is None or previous is None:
        return chips
    return max((chips if x is None or y is None else abs(x-y))
               for x,y in zip(current,previous,strict=True))


class Risk:
    def __init__(self,chips,stack=None):
        self.chips=chips
        self.stack=stack
        self.rows={}

    def add(self,item,prior,reach,upper,deviations,own,subsets):
        # A folded player's payment is fixed in cash games. Other seats'
        # best-response gain is the difference of two expected payoffs.
        node=item['node']
        if node in self.rows or len(set(item['active']))!=3:
            raise ValueError('bad three-player leaf')
        weights=[deviations[s]+upper for s in item['active']]
        n=len(deviations)
        worst=self.chips*math.fsum(weights)/n
        observed=None
        if prior is not None:
            def values(row,j):
                return row['table']['active'][j] if row['table'] is not None else None
            delta=[change(values(item,j),values(prior,j),self.chips)for j in range(3)]
            if max(delta)>self.chips:
                raise ValueError('incorrect chips or non-absolute tables')
            observed=math.fsum(x*y for x,y in zip(weights,delta,strict=True))/n
        if self.stack is not None:
            if self.stack*n!=self.chips or not 0<=item['pot']<=self.chips:
                raise ValueError('expected equal stacks and cash in chips')
            # Only three seats can contribute further. Even allowing each
            # to put in its entire start stack, payoff span cannot exceed this.
            span=min(self.chips,item['pot']+3*self.stack)
            exposed=[]
            changed=[]
            for j,seat in enumerate(item['active']):
                # Conditional on a particular hero combo, deviations[seat]
                # bounds the other seats' reach. For any new hero policy q,
                # |q-p| <= max(p,1-p), not a sum of two separate reaches.
                w=[max(x,count-x) for x,count in zip(own[seat],COMBOS,strict=True)]
                scale=deviations[seat]/(TOTAL_COMBOS*n)
                exposed.append(scale*math.fsum(w)*span)
                if prior is not None:
                    a,b=values(item,j),values(prior,j)
                    if a is None or b is None:
                        changed.append(exposed[-1])
                    else:
                        changes=[span if x is None or y is None else abs(x-y)
                                 for x,y in zip(a,b,strict=True)]
                        if max(changes)>span:
                            raise ValueError('not a cash payoff within the expected span')
                        changed.append(scale*math.fsum(x*y for x,y in zip(w,changes,strict=True)))
            worst=min(worst,math.fsum(exposed))
            if prior is not None:
                observed=min(observed,math.fsum(changed))
        self.rows[node]=dict(risk=worst,ordinary=reach*item['pot'],observed=observed)

    def grade(self,nodes):
        rows=[self.rows[n]for n in nodes]
        result=dict(n=len(rows),risk=math.fsum(r['risk']for r in rows))
        if rows and rows[0]['observed'] is not None:
            result.update(observed=math.fsum(r['observed']for r in rows))
        return result

    def choose(self,tolerance):
        ordered=sorted(self.rows,key=lambda n:(self.rows[n]['risk'],n))
        total=0.0
        count=0
        for node in ordered:
            total+=self.rows[node]['risk']
            if total>tolerance:
                break
            count+=1
        by_pot=sorted(self.rows,key=lambda n:(self.rows[n]['ordinary'],n))
        return dict(protected=ordered[:count],ordinary=by_pot[:count])


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument('profile',type=Path)
    p.add_argument('tables',type=Path)
    p.add_argument('--chips',type=int,required=True,help='total stacks in units of the absolute cash values')
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--equal-stack',type=int,help='use classwise deviation bounds with this equal starting stack in chips')
    p.add_argument('--previous',type=Path)
    p.add_argument('--selection',type=Path,help='earlier shadow plan to regrade on this profile')
    p.add_argument('--envelope',type=Path,help='guard against the largest exposure on an earlier profile too')
    p.add_argument('--limits',type=float,nargs='+',default=[0.0001,0.001,0.01])
    args=p.parse_args()
    if args.chips<=0 or not all(math.isfinite(x) and x>0 for x in args.limits):
        raise ValueError('positive budgets required')
    risk=Risk(args.chips,args.equal_stack)
    report=summarize(args.profile,args.tables,args.previous,budget=risk)
    report['chips']=args.chips
    if args.equal_stack is not None:
        report['equal_stack']=args.equal_stack
    report['plans']=[]
    def compatible(path):
        doc=json.loads(path.read_bytes())
        if (doc['chips']!=args.chips or doc.get('equal_stack')!=args.equal_stack
                or doc['current'] not in (report.get('previous'),report['current'])):
            raise ValueError('expected tables from the earlier profile')
        if set(map(int,doc['risk']))!=risk.rows.keys():
            raise ValueError('different tree')
        return doc
    report['risk']={n:r['risk'] for n,r in risk.rows.items()}
    if args.envelope:
        earlier=compatible(args.envelope)
        report['guard']=earlier['profile']
        for n,r in risk.rows.items():
            r['risk']=max(r['risk'],earlier['risk'][str(n)])
    def grade(plan):
        return {k:risk.grade(v)for k,v in plan.items()}
    for limit in args.limits:
        chosen=risk.choose(limit)
        stats=grade(chosen)
        report['plans'].append(dict(limit=limit,stats=stats,chosen=chosen))
        print('BUDGET',limit,stats,flush=True)
    if args.selection:
        if args.envelope:
            raise ValueError('grade a plan on the held-out profile alone')
        doc=compatible(args.selection)
        report['replay']=[]
        for plan in doc['plans']:
            stats=grade(plan['chosen'])
            report['replay'].append(dict(limit=plan['limit'],stats=stats))
            print('REPLAY',plan['limit'],stats,flush=True)
    args.out.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
