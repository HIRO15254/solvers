"""Tighten classwise cash bounds by maximizing over consistent unilateral responses.

Shadow only. For each hero class, q=0/1 indicates whether the deviating pure
strategy takes every hero action on a path. |q-p| = p + q*(1-2*p). Never
combine two different hero actions at one history. Other seats' branches
still add, with their conditional reach upper bounds included at the leaves.
"""
from argparse import ArgumentParser
import json
from pathlib import Path

import numpy as np

from compare import COMBOS, TOTAL_COMBOS, index
from coverage import summarize
from refresh_budget import Risk

COMBOS_ARRAY=np.asarray(COMBOS)
RANK_A,RANK_B=np.divmod(np.arange(169),13)


def first_opponent(own):
    # Given the hero's two cards, subtract their two incidence sums.
    # Each combo containing both cards was subtracted twice. Class policies
    # are suit-symmetric, so every card of a rank has equal incident mass.
    mass=np.asarray(own,dtype=float)
    grid=mass.reshape(-1,13,13)
    incidence=(grid.sum(axis=1)+grid.sum(axis=2))*.25
    total=mass.sum(axis=1,keepdims=True)
    available=total-incidence[:,RANK_A]-incidence[:,RANK_B]+mass/COMBOS_ARRAY
    # Keep a one-sided roundoff allowance even with nearly zero support.
    return np.minimum(1.,np.maximum(0.,available+total*1e-12)/1225.)


def conditional_bound(s,opponents,subsets,limit):
    # Use the tightest valid reveal order separately for each hero class.
    remaining=len(subsets)-1-(1<<s)
    result=np.full(169,limit,dtype=float)
    for k,row in enumerate(opponents):
        if k!=s:
            np.minimum(result,row*subsets[remaining-(1<<k)],out=result)
    return result


class Responses(Risk):
    def __init__(self,chips,stack,actors,priced=False,blockers=False):
        super().__init__(chips,stack)
        self.priced=priced
        self.blockers=blockers
        self.actors=actors
        self.edges={}
        self.terms={}

    def add(self,item,prior,reach,upper,deviations,own,subsets):
        super().add(item,prior,reach,upper,deviations,own,subsets)
        node=item['node']
        path=tuple(item['path'])
        n=len(deviations)
        span=min(self.chips,item['pot']+3*self.stack)
        # Each sequence points to the immediately preceding hero choice,
        # not necessarily the immediately preceding action in public history.
        last=[None]*n
        for j,a in enumerate(path):
            decision=path[:j]
            seat=self.actors[decision]
            action=(decision,a)
            self.edges[decision]=last[seat]
            last[seat]=action
        self.terms[node]=[]
        first=first_opponent(own) if self.blockers else None
        for j,s in enumerate(item['active']):
            bound=deviations[s] if first is None else conditional_bound(s,first,subsets,deviations[s])
            mass=np.asarray(own[s]);unit=bound/(TOTAL_COMBOS*n)
            # Dropping negative increments preserves an upper bound and
            # makes all prefix costs monotone, even for forced actions.
            base=unit*mass
            if self.priced:
                terms=self.cash_terms(item,prior,j,base,unit*COMBOS_ARRAY,span)
            else:
                extra=unit*np.maximum(COMBOS_ARRAY-2*mass,0.)
                price=[span]
                if prior is not None:
                    if item['table'] is None or prior['table'] is None:
                        price.append(span)
                    else:
                        a,b=(r['table']['active'][j] for r in (item,prior))
                        price.append(np.array([span if x is None or y is None else abs(x-y)
                                               for x,y in zip(a,b,strict=True)]))
                terms=[(float((base*d).sum()),extra*d) for d in price]
            self.terms[node].append((last[s],terms))

    def cash_terms(self,item,prior,j,base,mass,span):
        # Use both directions separately. For each class V_new - V_old
        # lies in [-loss,gain]; costs if hero chooses q=0 and q=1 are
        # respectively p*loss and (1-p)*gain. Reverse for the other sign.
        def prices(row):
            if row['table'] is None:
                return span,span
            table=row['table']
            folded=table['folded']
            if sorted(s for s,_ in folded)!=sorted(set(range(self.chips//self.stack))-set(row['active'])):
                raise ValueError('incomplete folded seats')
            if any(abs(v-round(v))>1e-6 or not 0<=-round(v)<=self.stack for _,v in folded):
                raise ValueError('require absolute cash payoffs in integer chip units')
            high=2*self.stack-sum(round(v)for _,v in folded)
            low=-self.stack
            v=np.asarray(table['active'][j],dtype=float)
            if np.any(v>high+1e-6) or np.any(v<low-1e-6) or high-low>span:
                raise ValueError('cash payoff outside stack limits')
            missing=np.isnan(v)
            return (np.where(missing,high-low,np.maximum(v-low,0.)),
                    np.where(missing,high-low,np.maximum(high-v,0.)))
        def pair(loss,gain):
            def direction(down,up):
                fixed=base*down
                return float(fixed.sum()),np.maximum((mass-base)*up-fixed,0.)
            return direction(loss,gain),direction(gain,loss)
        terms=[pair(*prices(item))]
        if prior is not None:
            loss,gain=prices(prior)
            if item['table'] is not None and prior['table'] is not None:
                before,after=(np.asarray(r['table']['active'][j],dtype=float)for r in (prior,item))
                d=after-before
                terms.append(pair(np.where(np.isnan(d),loss,np.maximum(-d,0.)),
                                  np.where(np.isnan(d),gain,np.maximum(d,0.))))
            else:
                terms.append(pair(loss,gain))
            terms.append(pair(loss,gain))
        return terms

    def cost(self,nodes,mode=0,direction=0):
        total=0.
        # At most one vector per selected hero action; no dense strategy copy.
        values={}
        def accumulate(action,v):
            nonlocal total
            if action is None:
                total+=float(v.sum())
            else:
                d,a=action
                choices=values.setdefault(d,{})
                if a in choices:
                    choices[a]+=v
                else:
                    choices[a]=v.copy()
        for node in nodes:
            for action,prices in self.terms[node]:
                term=prices[mode]
                base,extra=term[direction] if self.priced else term
                total+=base
                accumulate(action,extra)
        for d in self.postorder:
            choices=values.pop(d,None)
            if choices is None:
                continue
            rows=iter(choices.values());best=next(rows)
            for row in rows:
                np.maximum(best,row,out=best)
            accumulate(self.edges[d],best)
        if values:
            raise ValueError('incomplete backward pass')
        return total

    def grade(self,nodes,replay=False):
        result=super().grade(nodes)
        for key in ('risk','observed'):
            if key in result:
                mode=1 if key=='observed' else 2 if self.priced and replay else 0
                bound=self.cost(nodes,mode)
                if self.priced:
                    bound=max(bound,self.cost(nodes,mode,1))
                result['exclusive_'+key]=min(result[key],bound)
        return result

    def single_price(self,node):
        # One leaf has no competing actions at an ancestor. Score that
        # leaf without traversing other histories or inspecting future EVs.
        totals=[0.,0.]
        for _,terms in self.terms[node]:
            for sign,(fixed,extra) in enumerate(terms[0]):
                totals[sign]+=fixed+float(extra.sum())
        return min(self.rows[node]['risk'],max(totals))

    def choose_prefix(self,ordered,tolerance):
        lo,hi=0,len(ordered)+1
        while lo+1<hi:
            mid=(hi+lo)//2
            nodes=ordered[:mid]
            if super().grade(nodes)['risk']<=tolerance or (
                self.cost(nodes)<=tolerance and (not self.priced or self.cost(nodes,0,1)<=tolerance)
            ):
                lo=mid
            else:
                hi=mid
        return ordered[:lo]


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument('profile',type=Path)
    p.add_argument('tables',type=Path)
    p.add_argument('reference',type=Path,help='refresh_budget.py --equal-stack for these exact inputs')
    p.add_argument('--previous',type=Path)
    p.add_argument('--selection',type=Path,help='previous exclusive.py plan to replay')
    p.add_argument('--priced',action='store_true',help='condition bounds on the known old payoffs of absolute cash tables')
    p.add_argument('--blockers',action='store_true',help='price the first opposing hand conditional on each physical hero class')
    p.add_argument('--ranked',action='store_true',help='also try an ordering by the known single-leaf payout bound')
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    if a.ranked and not a.priced:
        p.error('--ranked requires absolute cash pricing via --priced')
    old=json.loads(a.reference.read_bytes())
    with index(a.profile) as (nodes,_):
        actors={p:entry[0] for p,entry in nodes.items()}
    risk=Responses(old['chips'],old['equal_stack'],actors,a.priced,a.blockers)
    info=summarize(a.profile,a.tables,a.previous,budget=risk)
    risk.postorder=sorted(risk.edges,key=len,reverse=True)
    keys=['profile','current','previous','count']
    if any(info.get(k)!=old.get(k)for k in keys) or old.get('guard') or old['risk']!={str(n):r['risk']for n,r in risk.rows.items()}:
        raise ValueError('need the matching unguarded equal-stack plan')
    report={k:old.get(k)for k in [*keys,'chips','equal_stack']}
    report['priced']=a.priced
    if a.blockers:
        report['blockers']=True
    ordered=sorted(risk.rows,key=lambda n:(risk.rows[n]['risk'],n))
    if a.ranked:
        report['ranked']=True
        alternate=sorted(ordered,key=risk.single_price)
    report['plans']=[]
    for plan in old['plans']:
        start=plan['chosen']['protected'];limit=plan['limit']
        if start!=ordered[:len(start)]:
            raise ValueError('inconsistent selection order')
        chosen=risk.choose_prefix(ordered,limit)
        if a.ranked:
            candidate=risk.choose_prefix(alternate,limit)
            if len(candidate)>len(chosen):
                chosen=candidate
        summary=dict(limit=limit,original=risk.grade(start),revised=risk.grade(chosen))
        print('RESPONSES',summary,flush=True)
        report['plans'].append(dict(summary,chosen=chosen))
    if a.selection:
        prior=json.loads(a.selection.read_bytes())
        if (not a.previous or prior['current']!=report['previous'] or prior.get('blockers',False)!=a.blockers or
                prior.get('ranked',False)!=a.ranked or
                any(prior[k]!=report[k]for k in ['chips','count','equal_stack','priced'])):
            raise ValueError('incompatible replay table')
        report['replay']=[]
        for row in prior['plans']:
            stats=risk.grade(row['chosen'],replay=True)
            print('REPLAY',row['limit'],stats,flush=True)
            report['replay'].append(dict(limit=row['limit'],stats=stats))
    with a.out.open('x',encoding='utf-8')as f:
        json.dump(report,f,allow_nan=False,indent=2);f.write('\n')


if __name__=='__main__':
    main()
