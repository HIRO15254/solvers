"""Minimize PF deviations over the segment from each closing mix to its best reply.

A shover's continuation is a sum/max circuit over hand classes. Drop a branch
only when it provably cannot beat another branch anywhere on the unit box.
The fixed PF menu and every original action remain in the exported profile.
"""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
from time import perf_counter

import numpy as np
from scipy.optimize import linprog
from scipy.sparse import coo_matrix, hstack, vstack

from first_response import stream
from jam_panel import inspect, proposals, write_trial
from panel import grade, gap
from screen import checksum

SCALE=1e6


def combine(parts):
    b=0.
    terms=[]
    for offset,coeff in parts:
        b+=offset
        terms.extend(coeff)
    return b,terms


class Problem:
    def __init__(self,n):
        self.bounds=[(0.,1.)]*n
        self.ix=[]
        self.jx=[]
        self.values=[]
        self.rhs=[]

    def constraint(self,expr):
        b,terms=expr
        for col,v in terms:
            self.ix.append(len(self.rhs))
            self.jx.append(col)
            self.values.append(v)
        self.rhs.append(-b)

    def maximum(self,parts,lo,hi):
        # For a tie at the boundary the constant lower envelope suffices.
        if lo==hi:
            return lo,[]
        if len(parts)==1:
            return parts[0]
        j=len(self.bounds)
        self.bounds.append((lo,hi))
        for b,t in parts:
            self.constraint((b,[*t,(j,-1.)]))
        return 0.,[(j,1.)]

    def matrix(self):
        return coo_matrix((self.values,(self.ix,self.jx)),shape=(len(self.rhs),len(self.bounds))).tocsr()


def program(graph,p,sites,seat):
    # Compile one vector of bounds per node. No probabilities are screened.
    memo=[]
    for i,r in enumerate(graph):
        if 'site'in r:
            j=r['site']
            if sites[j]['other']!=seat:
                raise ValueError('wrong shover')
            x=np.array(r['coefficient'])*SCALE
            if x.shape!=(169,) or not np.isfinite(x).all():
                raise ValueError('incomplete response')
            left,right=p.bounds[j]
            a,b=x*left,x*right
            memo.append((np.minimum(a,b),np.maximum(a,b),[(0.,[(j,v)])for v in x]))
            continue
        children=r['children']
        if not children or any(j<0 or j>=i or memo[j] is None for j in children):
            raise ValueError('invalid circuit')
        values=[memo[j] for j in children]
        for j in children:
            memo[j]=None
        low,high,terms=zip(*values,strict=True)
        if 'slack'not in r:
            memo.append((np.sum(low,axis=0),np.sum(high,axis=0),[combine(chunk)for chunk in zip(*terms,strict=True)]))
            continue
        slack=np.array(r['slack'])*SCALE
        if slack.shape!=(len(children),169):
            raise ValueError('incompatible action rows')
        fixed=np.array(r.get('fixed',[-np.inf]*169))*SCALE
        lo=np.maximum(fixed,(low+slack).max(0))
        upper=high+slack
        hi=np.maximum(fixed,upper.max(0))
        rows=[]
        for c in range(169):
            live=[]
            if hi[c]>lo[c]:
                for j,child in enumerate(terms):
                    if upper[j,c]>=lo[c]:
                        b,t=child[c]
                        live.append((b+slack[j,c],t))
                if fixed[c]>=lo[c]:
                    live.append((fixed[c],[]))
                if not live:
                    raise ValueError('empty upper envelope')
            rows.append(p.maximum(live,lo[c],hi[c]))
        memo.append((lo,hi,rows))
    if any(x is not None for x in memo[:-1]):
        raise ValueError('disconnected tree')
    return combine(memo[-1][2]) if graph else (0.,[])


def score(graphs,x,shift):
    total=-(shift@x)
    for seat,graph in enumerate(graphs):
        values=[]
        for r in graph:
            if 'site'in r:
                v=x[r['site']]*np.asarray(r['coefficient'])
            else:
                children=[values[i]for i in r['children']]
                if 'slack'in r:
                    v=np.max(np.add(children,r['slack']),axis=0)
                    if 'fixed'in r:
                        v=np.maximum(v,r['fixed'])
                else:
                    v=np.sum(children,axis=0)
            values.append(v)
        if values:
            total[seat]+=values[-1].sum()
    return total


def expand(data,graphs,hands):
    # A path with independent moves for each hand contributes the sum of
    # 169 columns instead of a single column to the shover's action value.
    sites=[]
    groups=[]
    for i,r in enumerate(data['sites']):
        if i not in hands:
            groups.append(len(sites))
            sites.append(r)
            continue
        h=hands[i]
        groups.append(slice(len(sites),len(sites)+169))
        for k in ('gain','opponent','calls'):
            np.testing.assert_allclose(sum(h[k]),r[k],atol=1e-10,rtol=0.)
        for gain,loss in zip(h['gain'],h['opponent'],strict=True):
            sites.append(dict(actor=r['actor'],other=r['other'],gain=gain,opponent=loss))
    expanded=[]
    for graph in graphs:
        out=[]
        remap=[]
        for row in graph:
            if 'site'not in row:
                out.append(dict(row,children=[remap[j]for j in row['children']]))
            else:
                i=row['site']
                g=groups[i]
                if i not in hands:
                    out.append(dict(row,site=g))
                else:
                    mat=np.asarray(hands[i]['matrix'])
                    if mat.shape!=(169,169) or not np.isfinite(mat).all():
                        raise ValueError('invalid hand interaction')
                    np.testing.assert_allclose(mat.sum(1),row['coefficient'],rtol=0.,atol=1e-10)
                    children=[]
                    for d,col in enumerate(mat.T):
                        children.append(len(out))
                        out.append(dict(site=g.start+d,coefficient=col))
                    out.append(dict(children=children))
            remap.append(len(out)-1)
        expanded.append(out)
    return sites,expanded,groups


def movement(base,rows,groups,hands,n):
    # One unit of the new coordinate moves one unit of call probability,
    # positive toward the best reply. The old endpoint must be different.
    index={tuple(rows[i]['path']):i for i in hands}
    distances=np.ones(n)
    for row in stream(base):
        i=index.pop(tuple(row['path']),None)
        if i is None:
            continue
        old=np.asarray(row['probabilities'])[:,1]
        target=np.asarray(rows[i]['target'])
        d=abs(target-old)
        if not np.isin(target,[0.,1.]).all() or not np.all((d>0.)&(d<=1.)):
            raise ValueError('unidentified derivative for free movement')
        distances[groups[i]]=d
    if index:
        raise ValueError('missing response paths')
    return distances


def peak_limits(lp,pay,cost,base,objective,mat,reference,roundoff):
    # Constrain every seat to the coarser policy's score. Its moves are
    # feasible because independent columns can repeat the same path weight.
    # Then minimize the worst seat, breaking ties with total deviation.
    b=np.asarray(cost.rhs)
    ceiling=b+(reference-base)*SCALE
    A=vstack([mat,pay,pay],format='csr')
    col=np.r_[np.zeros(mat.shape[0]+len(base)),-np.ones(len(base))]
    A=hstack([A,col[:,None]],format='csr')
    B=np.r_[lp.rhs,ceiling,b-base*SCALE]
    fit=linprog(np.r_[np.zeros_like(objective),1.],A_ub=A,b_ub=B,
                bounds=[*lp.bounds,(0.,None)],method='highs')
    if not fit.success:
        raise ValueError(fit.message)
    return np.minimum(ceiling,b+fit.x[-1]-base*SCALE+roundoff)


def solve(data,graphs,hands=None,free_base=None,frontier=None,protect=0):
    start=perf_counter()
    sites=data['sites']
    groups=None
    if hands:
        sites,graphs,groups=expand(data,graphs,hands)
    n=len(sites)
    m=len(graphs)
    if sorted(r['site']for g in graphs for r in g if 'site'in r)!=list(range(n)):
        raise ValueError('missing or duplicated site')
    gains=np.zeros((m,n))
    for j,r in enumerate(sites):
        gains[r['actor'],j]=r['gain']
        gains[r['other'],j]=r['opponent']
    base=np.array(data['scores'][0])
    for w,s in zip(data['steps'],data['scores'],strict=True):
        np.testing.assert_allclose(base+score(graphs,np.full(n,w),gains),s,rtol=0.,atol=1e-10)
    lp=Problem(n)
    if protect:
        # Replay the feasible reference with every protected move set to zero.
        keep=np.array([r['path'][:protect]!=['fold']*protect for r in data['sites']])
        if keep.all() or not keep.any():
            raise ValueError('need both parts of the tree')
        ref=np.zeros(n)
        for active,g,w in zip(keep,groups,frontier,strict=True):
            if active:
                ref[g]=w
            else:
                lp.bounds[g]=[(0.,0.)]*169 if isinstance(g,slice) else (0.,0.)
        if not np.isfinite(ref).all() or ref.min()<0. or ref.max()>1.:
            raise ValueError('invalid reference')
        frontier=base+score(graphs,ref,gains)
        if np.max(frontier-base)>1e-9:
            raise ValueError('masked reference hurts a seat')
        # The known witness can lie exactly on all seat constraints. Allow
        # 1e-7 in scaled LP units for summation order in the sparse program.
        frontier+=1e-7/SCALE
    if free_base:
        distance=movement(free_base,data['sites'],groups,hands,n)
        gains/=distance
        for g in graphs:
            for r in g:
                if 'site'in r:
                    r['coefficient']=np.asarray(r['coefficient'])/distance[r['site']]
        lp.bounds=list(zip(distance-1.,distance,strict=True))
        np.testing.assert_allclose(base+score(graphs,distance,gains),data['scores'][-1],rtol=0.,atol=1e-10)
    rows=[]
    for s,g in enumerate(graphs):
        b,terms=program(g,lp,sites,s)
        terms.extend((j,-v*SCALE)for j,v in enumerate(gains[s])if v!=0.)
        rows.append((b,terms))
    cost=Problem(0)
    cost.bounds=lp.bounds
    for r in rows:
        cost.constraint(r)
    mat=lp.matrix()
    pay=cost.matrix()
    objective=np.asarray(pay.sum(axis=0)).ravel()
    results={}
    split=proposals(data)['split']
    for name in (('pareto','peak')if frontier is not None else ('mean','safe')):
        safe=name!='mean'
        A=vstack([mat,pay],format='csr')if safe else mat
        B=lp.rhs+cost.rhs if safe else lp.rhs
        if name=='pareto':
            B=np.r_[lp.rhs,np.asarray(cost.rhs)+(frontier-base)*SCALE]
        if name=='peak':
            B=np.r_[lp.rhs,peak_limits(lp,pay,cost,base,objective,mat,frontier,1e-7 if protect else 0.)]
        fit=linprog(objective,A_ub=A,b_ub=B,bounds=lp.bounds,method='highs')
        if not fit.success:
            raise ValueError(fit.message)
        weights=fit.x[:n].clip(distance-1.,distance)if free_base else fit.x[:n].clip(0.,1.)
        if protect and any(np.any(weights[g])for ok,g in zip(keep,groups,strict=True)if not ok):
            raise ValueError('protected policy moved')
        change=score(graphs,weights,gains)
        bound=(pay@fit.x-np.asarray(cost.rhs))/SCALE
        np.testing.assert_allclose(change,bound,rtol=0.,atol=1e-9)
        if safe and change.max()>1e-9:
            raise ValueError('seat got worse')
        if change.sum()>1e-9 or (not safe and (base+change).sum()>sum(split['bound'])+1e-9):
            raise ValueError('did not recover feasible benchmark')
        if frontier is not None and np.max(base+change-frontier)>1e-9:
            raise ValueError('lost against the coarser plan')
        if name=='peak'and max(base+change)>max(results['pareto']['scores'])+1e-9:
            raise ValueError('peak objective failed')
        if free_base:
            weights=weights/distance
        by_node=[weights[g].tolist()for g in groups]if groups else weights.tolist()
        results[name]=dict(weights=by_node,scores=(base+change).tolist(),
                           gap=float(np.max(abs(change-bound))),iterations=fit.nit)
        print('JAM_PATH',name,n,A.shape,A.nnz,base.mean(),(base+change).mean(),change,flush=True)
    return dict(plans=results,columns=mat.shape[1],rows=mat.shape[0],nnz=mat.nnz,seconds=perf_counter()-start)


def run(a):
    proof=a.folder/'report.json'
    graph=a.folder/'graphs.json'
    data=json.loads(proof.read_bytes())
    hands={}
    if a.hands:
        with a.hands.open('rb')as f:
            for line in f:
                r=json.loads(line)
                i=r['site']
                if i in hands or not 0<=i<len(data['sites']) or not 0<=r['error']<1e-10:
                    raise ValueError('invalid hand derivative')
                hands[i]=r
        if not hands:
            raise ValueError('empty hand expansion')
    if a.free and not hands:
        raise ValueError('free movement needs hand columns')
    frontier=None
    if a.protect and (not a.frontier or not 0<a.protect<=len(data['checks'])-2):
        raise ValueError('need a reference and a leading fold prefix')
    if a.frontier:
        coarse=json.loads(a.frontier.read_bytes())
        if not hands or a.free or a.only_safe or coarse['base']!=checksum(a.base) or coarse['report']!=checksum(proof) or coarse['graphs']!=checksum(graph):
            raise ValueError('incompatible reference')
        if a.protect:
            if ('hands'in coarse and coarse['hands']!=checksum(a.hands)) or coarse.get('free'):
                raise ValueError('need a matching path or hand solution')
            frontier=coarse['plans']['safe']['weights']
        else:
            if 'hands'in coarse:
                raise ValueError('need the corresponding unexpanded path solution')
            frontier=np.asarray(coarse['plans']['safe']['scores'])
    result=solve(data,json.loads(graph.read_bytes()),hands,a.base if a.free else None,frontier,a.protect)
    if a.protect:
        result['protect']=a.protect
    if a.frontier:
        result['frontier']=checksum(a.frontier)
    if a.free:
        result['free']=True
    result.update(base=checksum(a.base),report=checksum(proof),graphs=checksum(graph))
    if hands:
        result.update(hands=checksum(a.hands),expanded=list(hands))
    sites={tuple(r['path']):dict(r,slot=i)for i,r in enumerate(data['sites'])}
    paths=[a.base]
    expected=[data['scores'][0]]
    for name,plan in result['plans'].items():
        if not any(plan['weights']) or (a.only_safe and name!='safe'):
            continue
        if a.protect:
            prefix=('outer' if 'hands'in coarse else 'bounded')+f'{a.protect}-'
        else:
            prefix='free-' if a.free else 'hands-' if hands else ''
        path=a.folder/(prefix+name+'.json')
        if a.export:
            write_trial(a.base,path,sites,plan['weights'],group='slot')
        plan['strategy']=inspect(a.base,path,sites,plan['weights'],group='slot')
        paths.append(path)
        expected.append(plan['scores'])
    if a.binary:
        if not a.checkpoint or not a.reference:
            raise ValueError('missing replay input')
        os.environ.update(PANEL_VERIFY_FIRST='1',RAYON_NUM_THREADS='2')
        if not a.seed and a.reference==a.base:
            ref,*values=grade(a.binary,a.checkpoint,paths)
            err=gap(ref,values[0])
        else:
            ref,control,*values=grade(a.binary,a.checkpoint,[a.reference,*paths],['--seed',str(a.seed),'--eval-boards','32'])
            err=gap(ref,control)
        if err>1e-10:
            raise ValueError('inconsistent checkpoint')
        scores=np.array([[s['gain']for s in sorted(v['seats'],key=lambda r:r['seat'])]for v in values])
        delta=scores-np.asarray(expected)
        if not a.seed:
            np.testing.assert_allclose(delta,0.,rtol=0.,atol=1e-6)
            np.testing.assert_allclose(delta-delta[0],0.,rtol=0.,atol=1e-7)
        result.update(binary=checksum(a.binary),checkpoint=checksum(a.checkpoint),reference=checksum(a.reference),
                      seed=a.seed,replay=err,observed=scores.tolist(),delta=delta.tolist())
        print('JAM_PATH_REPLAY',scores.mean(1),np.max(abs(delta-delta[0])),flush=True)
    with a.out.open('x',encoding='utf8')as f:
        json.dump(result,f,indent=2,allow_nan=False)
        f.write('\n')
    print('JAM_PATH_DONE',a.out,flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for field in ('base','folder','out'):
        p.add_argument(field,type=Path)
    for field in ('binary','checkpoint','reference'):
        p.add_argument('--'+field,type=Path)
    p.add_argument('--seed',type=int,default=0)
    p.add_argument('--export',action='store_true')
    p.add_argument('--only-safe',action='store_true')
    p.add_argument('--hands',type=Path)
    p.add_argument('--free',action='store_true')
    p.add_argument('--frontier',type=Path)
    p.add_argument('--protect',type=int,default=0)
    run(p.parse_args())
