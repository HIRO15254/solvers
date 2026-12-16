"""Check the saved dual with integer chip tables and rational probabilities; no LP or NumPy."""
import argparse
from fractions import Fraction as F
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
from time import perf_counter
import psutil

HERE=Path(__file__).resolve().parent
SCALE=10**15


def need(b,why):
    if not b: raise ValueError(why)


def read(p): return json.loads(p.read_bytes())


def digest(o): return sha256(json.dumps(o,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def bracket(q): return [q*SCALE//1,-((-q*SCALE)//1)]


def verify(case,archive,capture):
    stop=HERE.parents[2]/'runs/p1-continuation/stop'; t=perf_counter(); need(not stop.exists(),'stopped')
    dual=read(HERE/('dual-330.json' if case=='near-cap' else 'dual-1500.json')); g=read(archive/case/'stock-export.json')
    ref=read(HERE.with_name('raked-cross-time-20261122')/'results-windows.json')[case]; acq=read(capture/case/'acquire.stdout.json')
    need(digest(g)==dual['game']==ref['source_game_sha256'] and acq['compatibility_hash']==ref['acquisition']['compatibility_hash'],'game mismatch')
    nodes=g['nodes']; hands=g['combos']; dims=list(map(len,hands)); ws=[list(map(F,v)) for v in g['root_ranges']]; coords=list(product(range(dims[0]),range(dims[1])))
    def legal(i,j): return not {hands[0][i][:2],hands[0][i][2:]} & {hands[1][j][:2],hands[1][j][2:]}
    mass=sum(ws[0][i]*ws[1][j] for i,j in coords if legal(i,j)); unit=mass*g['chip_scale']; size=dims[0]*dims[1]
    actor_nodes=[[i for i,n in enumerate(nodes) if n.get('actor')==p] for p in (0,1)]
    plans={}
    for p,h,w,actions in dual['plans']:
        need(p in (0,1) and 0<=h<dims[p] and F(w)>0 and len(actions)==len(actor_nodes[p]),'bad response')
        a=dict(zip(actor_nodes[p],actions,strict=True)); need(all(0<=v<len(nodes[i]['children']) for i,v in a.items()),'illegal action'); plans.setdefault((p,h),[]).append((F(w),a))
    mixes=[[F(x) for x in v] for v in dual['best']]; need(list(map(len,mixes))==dims and all(0<=x<=1 for v in mixes for x in v),'bad selected weights')
    policies=[]
    for state,prior in zip(acq['targets'],ref['stages'],strict=True):
        need(digest(state['policy'])==prior['policy_sha256'],'donor hash mismatch'); pol={}
        for row in state['policy']:
            i=row['node']; d=dims[nodes[i]['actor']]; v=list(map(F,row['probabilities'])); k=len(nodes[i]['children']); need(len(v)==k*d and min(v)>=0,'bad column')
            pol[i]=[[v[j*d+h]/sum(v[h::d]) for h in range(d)] for j in range(k)]
        policies.append(pol)
    need(len(policies)==2,'wrong donors'); pay={}; seq={}; fixed={}; selected={}
    def visit(i,history):
        n=nodes[i]
        if 'actor' in n:
            p=n['actor']
            for a,j in enumerate(n['children']):
                path=history.copy();path[p]=path[p]+[(i,a)];visit(j,path)
            return
        raw=n['raw_chips']; need(len(raw)==2 and all(len(v)==size for v in raw),'bad payoff size')
        pay[i]=[[v[h*dims[1]:(h+1)*dims[1]] for h in range(dims[0])] for v in raw]
        seq[i]=[]; fixed[i]=[]; selected[i]=[]
        for p in (0,1):
            def reach(pol,h):
                v=F(1)
                for n,a in history[p]: v*=pol[n][a][h]
                return v
            ea,la=([reach(pol,h) for h in range(dims[p])] for pol in policies); seq[i].append((ea,la))
            def wreach(h):
                terms=plans[p,h]; return sum(w for w,actions in terms if all(actions[n]==a for n,a in history[p]))/sum(w for w,_ in terms)
            fixed[i].append([wreach(h) for h in range(dims[p])]); selected[i].append([l+(e-l)*x for e,l,x in zip(ea,la,mixes[p],strict=True)])
    visit(0,[[],[]]); intercept=F(0); ax=[F(0)]*dims[0]; by=[F(0)]*dims[1]; cross={ij:F(0) for ij in coords}
    for tnode in pay:
        need(not stop.exists(),'stopped'); ((ex,lx),(ey,ly))=seq[tnode]; wx,wy=fixed[tnode]; u,v=pay[tnode]
        for i,j in coords:
            if not legal(i,j): continue
            w=ws[0][i]*ws[1][j]/unit; a,b=u[i][j],v[i][j]; s=a+b; x,y=ex[i]-lx[i],ey[j]-ly[j]
            intercept+=w*(a*wx[i]*ly[j]+b*lx[i]*wy[j]-s*lx[i]*ly[j]); ax[i]+=w*x*(b*wy[j]-s*ly[j]); by[j]+=w*y*(a*wx[i]-s*lx[i]); cross[i,j]-=w*s*x*y
    for i,j,a,b,c in dual['facets']:
        a,b,c=map(F,(a,b,c)); need((i,j) in cross and min(a,b,c)>=0,'invalid product dual')
        # a(z-x) + b(z-y) + c(x+y-z-1) <= 0 for every actual product.
        intercept-=c; ax[i]+=c-a; by[j]+=c-b; cross[i,j]+=a+b-c
    lower=intercept+sum(min(0,q) for q in [*ax,*by,*cross.values()])
    def metric(profile,p):
        def br(i):
            if i not in pay:
                actions=[br(j) for j in nodes[i]['children']]; combine=max if nodes[i]['actor']==p else sum
                return list(map(combine,zip(*actions,strict=True)))
            mat=pay[i][p]; opp=profile[i][1-p]; d=dims[p]; return [sum((mat[h][k] if p==0 else mat[k][h])*r*w for k,(r,w) in enumerate(zip(opp,ws[1-p],strict=True))) for h in range(d)]
        ev=sum(pay[t][p][i][j]*ws[0][i]*ws[1][j]*profile[t][0][i]*profile[t][1][j] for t in pay for i,j in coords); bv=sum(a*b for a,b in zip(br(0),ws[p],strict=True)); off=F(g['ev_offset_bb'][p]); return ev/unit+off,bv/unit+off,(bv-ev)/unit
    latest={i:[v[1] for v in seat] for i,seat in seq.items()}; base=[metric(latest,p) for p in (0,1)]; chosen=[metric(selected,p) for p in (0,1)]; target=sum(v[2] for v in base)/2;upper=sum(v[2] for v in chosen)
    need(lower<=upper and all(x[2]>=0 for x in chosen),'invalid exact bounds'); float_record=read(HERE/'bilateral-windows.json')[case]; errors={}
    for name,source,limit in [('f64',float_record['selected'],1e-10),('native',float_record['stock_replay']['metrics'],5e-6)]:
        err=max(abs(float(q)-source[k][p]) for p,vals in enumerate(chosen) for q,k in zip(vals,['ev_bb','br_bb','gain_bb'],strict=True)); need(err<limit,'selected metric mismatch');errors[name]=err
    return {'decision':'excluded' if lower>target else 'not_certified','unit_of_reported_intervals_bb':'1e-15','lower_bound_interval':bracket(lower),'target_interval':bracket(target),'upper_bound_interval':bracket(upper),'exact_margin_interval':bracket(lower-target),'selected_seats_ev_br_gain':[[bracket(q) for q in v] for v in chosen],'errors_bb':errors,'positive_hand_plans':len(dual['plans']),'product_cells_with_multipliers':len(dual['facets']),'verified_seconds':perf_counter()-t,'process_peak_bytes':psutil.Process().memory_info().peak_wset}


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('archive',type=Path);p.add_argument('capture',type=Path);p.add_argument('output',type=Path);a=p.parse_args();psutil.Process().cpu_affinity([2]);r={c:verify(c,a.archive,a.capture) for c in ('near-cap','strong')}
    with a.output.open('x',encoding='utf8') as f: json.dump(r,f,indent=2,allow_nan=False);f.write('\n')
    for case,v in r.items(): print(case,v['decision'],v['exact_margin_interval'],v['verified_seconds'])
