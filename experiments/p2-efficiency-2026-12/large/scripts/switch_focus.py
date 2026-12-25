"""Paired physical checks after joint training. Six largest opposite-seed
closing mix weights per game and seed, or all if fewer. No EV screening.
One per-case common draw reweights the fork and all branches, with exact T2
as control for the identical board/deal without any fold information.
"""
import json
import subprocess
import sys
from math import comb
import numpy as np
import rank_live_grade as live
from switch_grade import OUT,read_game
from switch_panel import CACHE,FORK,WORK,GAMES,SEEDS,ARMS,DATES,save
from call_transport import outcome_counts,equity_table
from closing_mass import LIVE,draw
from checked_blinds import CLASS
from played import terminal
from residual_gauge import compact

BIN=WORK/'build/release/examples/switch_deals.exe'
SAMPLES=262144
KEYS=[('warm',FORK),*((a,t) for t in DATES for a in ARMS)]


def spot(game,nodes,paths,node_id):
    seats,stack=(4,60) if game=='4x60' else (6,150)
    node=nodes[node_id]; actor=node.seat; path=node.path
    assert len(node.actions)==2 and node.actions[0]=='fold' and node.actions[1].startswith('call:')
    actors={x.path:x.seat for x in nodes.values()}
    weights=np.ones((seats,169)); folded=[]
    for i,a in enumerate(path):
        p=nodes[paths[path[:i]]]
        weights[p.seat]*=p.strategy[p.actions.index(a)::len(p.actions)]
        if a=='fold':folded.append(p.seat)
    opp,=set(range(seats))-{actor,*folded}
    assert len(folded)==seats-2
    pot,n,_,locked=terminal(path+(node.actions[1],),actors,[0,1,1]+[0]*(seats-3),[0,0,1]+[0]*(seats-3),stack)
    assert n==2 and locked
    net=pot-min(4,(pot+19)//20)
    tie=net//2+(net%2 if (actor-1)%seats < (opp-1)%seats else 0)
    return weights[[opp,*folded]],net,tie,int(node.actions[1].split(':')[1])


def mass_ratio(c,ranges,valid):
    # Both terminal numerators use the same hero fold-history likelihood.
    # The villain distribution differs when the hero is no longer active.
    deck=LIVE.copy(); chance=np.ones(170)
    for f in ranges[1:]:chance*=draw(deck,f)
    common=chance[:-1]/chance[-1]
    a,b=np.triu_indices(52,1)
    prob=deck[c,a]*deck[c,b]
    villain=ranges[0]
    fold=(prob@villain[CLASS[a,b]])/prob.sum()
    call=(valid[c]@(villain*common))/1225
    return fold/call


def evaluate(hero,ranges,net,tie,cost,seed,counts,valid):
    # Sort once across arms: integrate the least diffuse seat exactly.
    n=np.asarray(live.COMBOS); folds=ranges[:,1:]; villain=ranges[:,0]
    ecc=(folds@n)**2/((folds*folds)@n)
    order=np.argsort(-ecc.mean(0),kind='stable')+1
    msg=dict(hero=hero,weights=ranges[:,[0,*order]].tolist(),pot=net,tie=tie,seed=seed,samples=SAMPLES)
    raw=subprocess.check_output([BIN],input=json.dumps(msg,allow_nan=False)+'\n',text=True,
             creationflags=getattr(subprocess,'BELOW_NORMAL_PRIORITY_CLASS',0))
    z,blocks=json.loads(raw)
    assert abs(z-valid[hero]@villain.max(0))<1e-8
    m,cash,free,free_cash=np.asarray(blocks).transpose(2,0,1)/(SAMPLES/32)
    base=counts[hero]@np.array([net,tie,0])/(n[hero]*comb(48,5))
    mass=villain@valid[hero]/z
    paid=villain@base/z
    assert np.all(m>0) and np.all(m<=free+1e-8)
    # No dependence on simulated outcomes in the control coefficient.
    cv=(folds@n/1326).prod(1)
    num=cash-cv*(free_cash-paid); den=m-cv*(free-mass)
    assert np.all(den>0)
    price=num.mean(0)/den.mean(0)-cost
    plain=cash.mean(0)/m.mean(0)-cost
    se=lambda x:x.std(0,ddof=1)/np.sqrt(32)
    influence=lambda a,b:(a-b*(a.mean(0)/b.mean(0)))/b.mean(0)
    d=influence(num,den)
    assert np.all(abs(price-plain)<6*se(d-influence(cash,m))+1e-8)
    assert np.all(abs(free.mean(0)-mass)<6*se(free)+1e-8)
    assert np.all(abs(free_cash.mean(0)-paid)<6*se(free_cash)+1e-8)
    uniform=(folds==1).all((1,2))
    np.testing.assert_allclose(price[uniform],(paid/mass-cost)[uniform],rtol=0,atol=1e-9)
    return price,d,plain


def run(games):
    table=CACHE/'p2-trunk/t2-v1.bin'
    valid,_=equity_table(table); counts=outcome_counts(table,2)
    all_cases=[]; totals=[]
    for game in games:
        runs,paths,_=read_game(game)
        for seed,_ in SEEDS:
            other,=[s for s,_ in SEEDS if s!=seed]
            frozen=runs[other,'warm',FORK][0][0][1]
            rows=[(w,z,c) for z,_,_,a,b,g,cs,_,ws in live.frozen_cohort(frozen,paths)
                if g=='call_vs_fold_facing_jam' for c,w in zip(cs,ws,strict=True) if w>0]
            subset=sorted(rows,reverse=True)[:6]; weight=sum(x[0] for x in subset)
            coverage=weight/sum(x[0] for x in rows)
            results=[]
            for i,(w,z,c) in enumerate(subset):
                rand=987654321+10000*GAMES.index(game)+seed*10+i
                profiles=[runs[seed,a,t][0] for a,t in KEYS]
                ranges=[]; calls=[]; predictions=[]; raw=[]
                for judges in profiles:
                    nodes=judges[0][1]; node=nodes[z]
                    reach,pot,tie,cost=spot(game,nodes,paths,z)
                    calls.append(node.strategy[2*c+1]); ranges.append(reach)
                    predictions.append([nodes[z].ev[2*c+1]-nodes[z].ev[2*c] for cp,nodes in judges])
                    raw.append(predictions[-1][0]+(1-mass_ratio(c,reach,valid))*node.ev[2*c])
                price,d,plain=evaluate(c,np.array(ranges),pot,tie,cost,rand,counts,valid)
                calls=np.array(calls); loss=np.maximum(price,0)-price*calls
                results.append((w/weight,price,loss,calls,d))
                predicted=np.asarray(predictions)
                for j,(a,t) in enumerate(KEYS):
                    all_cases.append(dict(game=game,seed=seed,cohort_seed=other,t=t,arm=a,history=compact(node.path),
                        hand=live.HANDS[c],weight=w/weight,coverage=coverage,deals_seed=rand,attempts=SAMPLES,
                        call=calls[j],physical=price[j],se=d[:,j].std(ddof=1)/np.sqrt(32),raw=plain[j],
                        native_training=raw[j],native_display=predicted[j,0],ordered=predicted[j,1],response_loss=loss[j]))
            for j,(a,t) in enumerate(KEYS):
                base=0 if t==FORK else KEYS.index(('native',t))
                agg=lambda f:sum(w*f(p,l,c,d) for w,p,l,c,d in results)
                delta=agg(lambda p,l,c,d:l[j]-l[base])
                diff=agg(lambda p,l,c,d:abs(p[j])-abs(p[base]))
                here=[r for r in all_cases if (r['game'],r['seed'],r['arm'],r['t'])==(game,seed,a,t)]
                assert len(here)==len(results)
                def mean_abs(x,y):return sum(r['weight']*abs(r[x]-r[y]) for r in here)
                totals.append(dict(game=game,seed=seed,t=t,arm=a,n=len(results),eligible=len(rows),coverage=coverage,
                    abs_price=agg(lambda p,l,c,d:abs(p[j])),abs_delta=diff,signed=agg(lambda p,l,c,d:p[j]),
                    mass_effect=mean_abs('native_training','native_display'),
                    ordered_effect=mean_abs('native_training','ordered'),
                    native_mae=mean_abs('native_training','physical'),ordered_mae=mean_abs('ordered','physical'),
                    loss=agg(lambda p,l,c,d:l[j]),loss_delta=delta,
                    policy_only_gain=agg(lambda p,l,c,d:(c[j]-c[base])*p[base]),
                    price_shift=agg(lambda p,l,c,d:p[j]-p[base]),
                    paired_price_shift_se=agg(lambda p,l,c,d:d[:,j]-d[:,base]).std(ddof=1)/np.sqrt(32)))
            print(game,seed,len(subset),round(coverage,4),'abs / local loss versus native',[(r['arm'],round(r['abs_delta'],5),round(r['loss_delta'],5)) for r in totals[-4:]],flush=True)
    save(OUT/'switch-closing.csv',all_cases);save(OUT/'switch-closing-summary.csv',totals)


if __name__=='__main__':
    OUT.mkdir(exist_ok=True)
    run(sys.argv[1:] or GAMES)
