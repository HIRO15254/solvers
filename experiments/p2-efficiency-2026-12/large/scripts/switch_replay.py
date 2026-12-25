"""Counterfactual local DCFR continuation on archived, independently priced Large calls.
All other actions (including the whole path to the node) held at t=7500 average.
Preserve regret, prior sums and t. With fixed folds Ordered4 == Ordered.
This is NOT the evolving multiplayer game. Holdout histories are disjoint;
conditional sampling errors do not include selection or training uncertainty.
"""
import numpy as np
from jam_transfer import load
from switch_panel import WORK,PUBLIC,save

T=7500
STEPS=(25,125,250,500,1000)
ARMS=('native','mass','ordered')
OUT=WORK/'local'


def prepare():
    # switch_archive validates the f64 average, both terminal masses, archived
    # action EVs, realized last update and independent physical price banks.
    pairs={(r['history'],r['hand']):r for r in load(PUBLIC/'jam-7500-pairs.csv') if r['pair']=='call - fold'}
    data=[]; initial=[]; increments=[]
    groups={'third-hand-prices':'initial','rank-multi-prices':'stress','ordered-holdout':'holdout'}
    for r in load(WORK/'archive/switch-matched.csv'):
        if int(r['iteration'])!=T: continue
        hist,hand=r['history'],r['hand']
        prior=pairs[hist,hand]
        native=float(r['native_update_per_call_mass_bb']); mass=float(r['native_display_bb'])
        ordered=float(r['ordered_bb']); mc=float(r['native_call_mass']); mo=float(r['ordered_mass'])
        assert r['profile_precision']=='f64 sums' and min(mc,mo)>0
        reg=np.array([float(prior['reg_a']),float(prior['reg_b'])])/1225.**5
        np.testing.assert_allclose(reg[0]-reg[1],float(r['actual_regret_gap_root_bb']),atol=1e-13)
        data.append(dict(history=hist,seat=r['seat'],hand=hand,group=groups[r['primary_source']],
                         ordered=ordered,ref=float(r['primary_price']),se=float(r['primary_se']),
                         check=float(r['secondary_price']),check_se=float(r['secondary_se']),
                         native=native,mass=mass,avg=float(r['average_call']),live=float(prior['current_a']),
                         physical_reach=float(r['physical_reach']),mix_weight=float(r['fixed_7500_id_weight'])))
        initial.append(reg); increments.append([mc*native,mc*mass,mo*ordered])
    assert len(data)==len({r['history'] for r in data})==64
    return data,np.array(initial),np.array(increments)


def rm(a,b):
    pos=a.clip(0); z=pos+b.clip(0)
    return np.divide(pos,z,out=np.full_like(pos,.5),where=z>0)


def replay(data,initial,d):
    # Frozen positive own reach cancels between the old and new realization sums.
    a,b=initial.T[:,:,None].copy()
    p0=np.array([r['avg'] for r in data])[:,None]
    np.testing.assert_allclose(rm(a,b)[:,0],[r['live'] for r in data],atol=1e-12,rtol=1e-12)
    den=T*(T+1)*(2*T+1)/6
    sums=p0*den
    for dt in range(1,max(STEPS)+1):
        t=T+dt; p=rm(a,b)
        sums=sums+t*t*p; den+=t*t
        a=a+(1-p)*d; b=b-p*d
        pos=t**1.5/(1+t**1.5); neg=t/(t+1)
        a*=np.where(a>0,pos,neg); b*=np.where(b>0,pos,neg)
        if dt in STEPS:
            avg=sums/den; live=rm(a,b)
            assert np.all((avg>=0)&(avg<=1))
            for i,r in enumerate(data):
                for j,arm in enumerate(ARMS):
                    change=avg[i,j]-avg[i,0]
                    yield dict(**r,arm=arm,extra=dt,current_call=live[i,j],average_call=avg[i,j],
                               delta_call=change,gain_vs_native=change*r['ref'],
                               gain_vs_fork=(avg[i,j]-r['avg'])*r['ref'])


def report(rows):
    for step in STEPS:
        for group in ('all','initial','stress','holdout'):
            for arm in ARMS:
                part=[r for r in rows if r['extra']==step and r['arm']==arm and (group=='all' or r['group']==group)]
                for scale in ('physical_reach','mix_weight'):
                    for truth in (('ref','se'),('check','check_se')):
                        x=lambda k: np.array([r[k] for r in part])
                        w=x(scale); reach=w.sum(); w=w/reach
                        value=x(truth[0]); move=x('delta_call'); gain=value*move
                        loss=value.clip(0)-value*x('average_call')
                        delta=w@gain; se=np.linalg.norm(w*move*x(truth[1]))
                        yield dict(group=group,n=len(part),extra=step,arm=arm,weights=scale,physical=truth[0],
                                   total_weight=reach,conditional_loss=w@loss,conditional_gain_vs_native=delta,
                                   mc_se=se,low=delta-1.96*se,high=delta+1.96*se,
                                   gain_vs_fork=w@(value*(x('average_call')-x('avg'))),
                                   mean_abs_shift=w@abs(move),better=int((gain>0).sum()),worse=int((gain<0).sum()),
                                   loo_min=min((delta-w*gain)/(1-w)),loo_max=max((delta-w*gain)/(1-w)))


if __name__=='__main__':
    OUT.mkdir(exist_ok=True)
    data=list(replay(*prepare())); summary=list(report(data))
    save(OUT/'switch-local.csv',data); save(OUT/'switch-local-summary.csv',summary)
    for r in summary:
        if r['extra'] in (250,1000) and r['weights']=='physical_reach' and r['group'] in ('all','holdout'):
            print(r['extra'],r['group'],r['arm'],r['physical'],*(round(r[k],7) for k in ('total_weight','conditional_loss','conditional_gain_vs_native','mc_se','gain_vs_fork','loo_min','loo_max')))
