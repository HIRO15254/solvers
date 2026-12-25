"""Read-only Jam subgame controls with a fixed, already folded third range.

One nonuniform folded seat, three uniformly folded seats, equal stacks at
150, 4 chips of rake on showdowns. The benchmark awards split pots evenly.
Neither the conditional ranges nor the action menu are a Large re-solve.
"""
from time import perf_counter

import numpy as np

import jam_consistency as jc
from jam_transfer import (IDS, SUPPORT, informative_first, oriented, plain,
                          rank_apply, rank_matrix, transfer, walk)


def priors(nodes, actors, key):
    hist = nodes[key][0]
    reaches = np.ones((6,169))
    prefix = ''
    for i, action in enumerate(hist):
        actor = actors[hist[:i]]
        if action.startswith('raise-to:150:'):
            p = actor
        else:
            _, labels, pr = nodes[prefix]
            reaches[actor] *= pr[:,labels.index(action)]
        prefix += jc.token(action)
    q = actors[hist]
    folders = jc.site(nodes,actors,key)[-1]
    assert sum(np.ptp(f)>0 for f in folders)==1
    return reaches[p,IDS],reaches[q,IDS],np.array(folders)


def strategy(reg):
    r = np.maximum(0,reg)
    den = r.sum(0)
    return np.divide(r,den,out=np.full_like(reg,1/len(reg)),where=den>0)


def solve(m, equity, x, y, dead, flat, steps, fold_mass):
    # Hero action order Fold,[Call and check down],Jam; responder Fold,Call.
    net = 300+dead-4
    hero = np.zeros((2+flat,len(IDS)))
    opp = np.zeros((2,len(IDS)))
    sh, so = np.zeros_like(hero), np.zeros_like(opp)
    push = strategy(hero)
    reply = strategy(opp)
    # The native comparison retains its two distinct masses. The input
    # prior includes the number of blocker-compatible private cards.
    f1,f2 = fold_mass
    base = (x+y+dead)*f1.sum(1)
    value = np.zeros_like(hero)
    if flat:
        value[1] = (m*(equity*(2*y+dead-4)-y)+x*f1).sum(1)
    vs_call = m*(equity*net-150)-(y+dead)*f1
    call = (m*((1-equity)*net-150)+y*f2).T
    for t in range(1,steps+1):
        pos, neg = t**1.5/(1+t**1.5),t/(1+t)
        sh += t*t*push
        so += t*t*reply
        value[-1] = base+vs_call@reply[1]
        hero += value-(value*push).sum(0)
        hero *= np.where(hero>0,pos,neg)
        push = strategy(hero)
        gap = call@push[-1]
        opp[0] -= reply[1]*gap
        opp[1] += reply[0]*gap
        opp *= np.where(opp>0,pos,neg)
        reply = strategy(opp)
        if t in (250,steps):
            weight = t*(t+1)*(2*t+1)/6
            yield t,sh/weight,so/weight


def certify(m, equity, x,y,dead, push, reply):
    # Rebuild every terminal payoff independently of the DCFR advantages.
    awarded = 300+dead-4
    fold = -x*m.sum(1)
    jam = (m * ((y+dead)*reply[0] + (equity*awarded-150)*reply[1])).sum(1)
    actions = [fold,jam]
    if len(push)==3:
        actions.insert(1,(m*(equity*(2*y+dead-4)-y)).sum(1))
    action = np.stack(actions)
    after_jam = m*push[-1,:,None]
    response = np.stack([-y*after_jam.sum(0),(after_jam*((1-equity)*awarded-150)).sum(0)])
    def gap(pay,strat,reach):
        values = np.divide(pay,reach,where=reach>0,out=np.zeros_like(pay))
        loss = pay.max(0).sum() - (pay*strat).sum()
        assert loss>=-1e-12
        return loss,values[-1]-values[0]
    g1,_ = gap(action,push,m.sum(1))
    g2,delta = gap(response,reply,after_jam.sum(0))
    return g1,g2,delta,after_jam.sum(0)


def walking(folds):
    mass,wt = zip(*(walk(c,IDS,folds) for c in IDS))
    return np.array(mass).ravel(),np.vstack(wt)


def timings(func):
    func()
    values = []
    for _ in range(7):
        start = perf_counter()
        for _ in range(4):
            func()
        values.append(1e6*(perf_counter()-start)/4)
    return float(np.median(values))


def validate(nodes, actors, rows, build_info, out):
    n = len(IDS)
    table = np.concatenate([oriented(rows,c,IDS) for c in IDS])
    base = np.vstack([plain(c,IDS) for c in IDS])
    def prepare():
        return np.concatenate([rank_matrix(c,IDS) for c in IDS])
    fast = prepare()
    np.testing.assert_allclose(fast[:,0],table[:,0],atol=1e-15,rtol=0)
    cases = [('squeeze','r3r12r27fffr150f',3,27,15,False),
             ('cold4','r3r12r27fffr54r150f',12,54,30,True)]
    stats, ranges, costs, fixed = [],[],[],[]
    for label,key,x,y,dead,flat in cases:
        p,q,folds = priors(nodes,actors,key)
        # Direct physical enumeration weights for the sole informative fold.
        # Other three seats are uniform, so integrating them out is exact.
        line, = [f for f in folds if np.ptp(f)>0]
        truth = (table[:,0]@line).reshape(n,n)
        won = ((table[:,5]+.5*table[:,6])@line).reshape(n,n)
        eq = won/truth
        prior = jc.N[IDS,None]*jc.VALID[np.ix_(IDS,IDS)]*p[:,None]*q
        exact = prior*truth
        exact /= exact.sum()
        np.testing.assert_allclose(eq+eq.T,1,rtol=0,atol=1e-13)
        t = transfer(table,folds,base)
        np.testing.assert_allclose(t[0].reshape(n,n),truth,rtol=0,atol=1e-13)
        np.testing.assert_allclose((t[1][:,4]+.5*t[1][:,5]).reshape(n,n),eq,atol=1e-13,rtol=0)
        ordered = informative_first(folds)
        rank = rank_apply(fast,folds,base)
        rev = rank_apply(fast,folds[::-1],base)
        for a,b in zip(rank,rev):
            np.testing.assert_allclose(a,b,rtol=0,atol=1e-13)
        f,a,e,_,_,_ = jc.kernel(folds)
        valid = jc.VALID[np.ix_(IDS,IDS)]/1225
        fold_factor = f[np.ix_(IDS,IDS)]/valid
        call_factor = a[np.ix_(IDS,IDS)]/valid
        np.testing.assert_allclose(call_factor,call_factor.T,atol=1e-14)
        native_eq = e[np.ix_(IDS,IDS)].ravel()
        variants = {'native':(call_factor.ravel(),np.column_stack((native_eq,np.zeros_like(native_eq)))),
                    'joint':walking(folds),'ordered':walking(ordered),'rank':rank,
                    'pairs':(t[0],t[1][:,4:])}
        before = walking(folds[::-1])
        for mode,(mass,wt) in variants.items():
            m = mass.reshape(n,n)*prior
            norm = m.sum()
            m /= norm
            fm = (prior*fold_factor/norm,prior*fold_factor.T/norm) if mode=='native' else (m,m)
            equity = (wt[:,0]+.5*wt[:,1]).reshape(n,n)
            assert equity.min()>=0 and equity.max()<=1
            for step,push,reply in solve(m,equity,x,y,dead,flat,1000,fm):
                g1,g2,delta,reach = certify(exact,eq,x,y,dead,push,reply)
                mix = (reply[1]>=.1)&(reply[1]<=.9)
                weight = reach*reply[0]*reply[1]*mix
                # Freeze the cohort and weights at the native 1,000-step
                # endpoint rather than selecting improved rows in each arm.
                if step==1000:
                    if mode=='native':
                        frozen = weight.copy()
                    assert frozen.sum()>0
                    fixed.append(dict(game=label,model=mode,hands=' '.join(np.array(SUPPORT)[frozen>0]),
                        signed=np.average(delta,weights=frozen),mae=np.average(abs(delta),weights=frozen),
                        positive=np.average(delta>0,weights=frozen)))
                stats.append(dict(game=label,history=key,model=mode,iterations=step,
                    first_gain=g1,response_gain=g2,nashconv=g1+g2,
                    jam=exact.sum(1)@push[-1],call=reach@reply[1]/reach.sum(),mixed=int(mix.sum()),
                    mixed_delta=np.average(delta,weights=weight) if weight.sum()>0 else '',
                    mixed_mae=np.average(abs(delta),weights=weight) if weight.sum()>0 else ''))
                for i,hand in enumerate(SUPPORT):
                    ranges.append(dict(game=label,model=mode,iterations=step,hand=hand,
                        fold=push[0,i],flat=push[1,i] if flat else 0.,jam=push[-1,i],
                        vs_jam_call=reply[1,i],conditional_call_ev_delta=delta[i],reach=reach[i]))
        # Fixed input and identical matrix dimensions. Separate one-time
        # table work from the dynamic contractions and actual solve cost.
        costs.append(dict(game=label,rows=n,cols=n,rank_bytes=fast.nbytes,table_bytes=table.nbytes,
            setup_rank_us=timings(prepare),joint_us=timings(lambda:walking(folds)),
            rank_us=timings(lambda:rank_apply(fast,folds,base)),
            pairs_us=timings(lambda:transfer(table,folds,base)),
            joint_order_max_equity=float(abs(before[1]@np.array([1.,.5])-variants['joint'][1]@np.array([1.,.5])).max()),
            **build_info))
    jc.output(out/'third-hand-solves.csv',stats)
    jc.output(out/'third-hand-ranges.csv',ranges)
    jc.output(out/'third-hand-costs.csv',costs)
    jc.output(out/'third-hand-fixed.csv',fixed)


if __name__=='__main__':
    from jam_transfer import arguments, run
    cfg = arguments()
    validate(*run(cfg),cfg.out)
