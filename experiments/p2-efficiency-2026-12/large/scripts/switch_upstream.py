"""Propagate the two-seat closing-jam overlay up to all 36 fixed RFI mixes.
Frozen f64 7500 average only. These are model-to-model differences, not true
prices, and do not contain later strategic responses. PF tree untouched.
"""
import os
os.environ['OPENBLAS_NUM_THREADS']='1'
import numpy as np
import jam_consistency as jc
from jam_transfer import walk,informative_first,load
from residual_gauge import SEATS,CLASS,MASS_UNIT
from switch_panel import CACHE,PUBLIC,WORK,save
from window_weights import Tree


def run():
    cache=CACHE/'p2-trunk'
    jc.VALID,jc.WON=jc.equity_table(cache/'t2-v1.bin')
    jc.EQUITY,jc.TIE_GAIN,jc.TIES=jc.rank_slope(cache/'t2-v1.bin',cache/'t2-ranks-v1.bin')
    jam=WORK.parent/'jam'; out=WORK/'local'
    tree=Tree(PUBLIC); mass=np.fromfile(jam/'avg.mass','<f8')/MASS_UNIT
    nodes,actors,_=jc.load(PUBLIC,jam/'profile-sums.f64')
    sites=load(out/'switch-priority.csv')
    rfi=[r for r in load(PUBLIC/'id-all-7500-pairs.csv') if r['spot']=='RFI']
    assert len(rfi)==36 and len(sites)==567
    ids=np.arange(169); rows=[]; deltas=np.zeros((len(rfi),2,2)); roles=np.zeros((len(rfi),2))
    for index,r in enumerate(sites,1):
        key=r['history']; h=nodes[key][0]
        policy,cost,pot,tie,v,folds=jc.site(nodes,actors,key)
        fold,call,eq,tied,*_=jc.kernel(folds)
        lower=tree.nodes[key][-1]
        archived=mass[lower:lower+338].reshape(169,2)
        np.testing.assert_allclose(np.column_stack((fold@v,call@v)),archived,atol=1e-16,rtol=1e-8)
        caller=actors[h]; paid=[0,1,1,0,0,0]; ante=[0,0,1,0,0,0]; ranges=np.ones((6,169)); prefix=''
        for i,act in enumerate(h):
            seat=actors[h[:i]]; _,labels,p=nodes[prefix]; prefix+=jc.token(act)
            ranges[seat]*=p[:,labels.index(act)]
            if act.startswith('call:'):paid[seat]+=int(act.split(':')[1])
            if act.startswith('raise-to:'):
                paid[seat]=int(act.split(':')[1]); aggressor=seat
        np.testing.assert_allclose(v,ranges[aggressor])
        stake=paid[caller]+cost
        assert stake==min(150-ante[caller],150-ante[aggressor])
        opener=actors[h[:next(i for i,a in enumerate(h) if a.startswith('raise-to:'))]]
        if opener in (caller,aggressor):
            role=int(opener==aggressor)
            stake+=ante[opener]
            if role:
                won=sum(paid)+1-paid[opener]-ante[opener]
                qf,qc=(ranges[caller]*policy.T)
                tie=pot-tie
            else:
                won=cost-stake
                qf=qc=v
            sorted_f=informative_first(np.array(folds))
            for j,x in enumerate(rfi):
                if x['actor']!=SEATS[opener]:continue
                c=CLASS[x['hand']]
                # Only the opener's actions AFTER Open enter these CFVs.
                post=ranges[opener,c]/float(x['p_a'])
                if post==0.:continue
                assert 0<=post<=1+1e-12
                pf,pc=(1.,1.) if role else policy[c]
                mf=fold[c]@qf; mm=call[c]@qf; mc=call[c]@qc
                gain=eq[c]*pot+tied[c]*(tie-pot/2)-stake
                base=(call[c]*qc)@gain
                with np.errstate(invalid='ignore',divide='ignore'):
                    prob,wt=walk(c,ids,sorted_f)
                ordered=prob*jc.VALID[c]/1225
                assert np.isfinite(wt[ordered>0]).all()
                reward=np.where(ordered>0,wt@[pot,tie]-stake,0.)
                df=ordered@qf-mf; dc=ordered@qc-mc
                change=pf*df*won+pc*((ordered*qc)@reward-base)
                deltas[j,0]+=post*pf*(mm-mf)*np.array([won,1.])
                deltas[j,1]+=post*np.array([change,pf*df+pc*dc])
                roles[j,role]+=post*change
        if index not in (32,48,567):continue
        for j,x in enumerate(rfi):
            c=CLASS[x['hand']]; f,a=tree.row(x['history'],c); m=mass[a]; gap=float(x['mean_delta_bb'])
            assert m>0 and x['a']=='raise to 3' and x['b']=='fold'
            np.testing.assert_allclose(deltas[j,1,0],roles[j].sum(),atol=1e-12)
            for arm,(dv,dm) in zip(('mass','ordered'),deltas[j],strict=True):
                rows.append(dict(sites=index,arm=arm,seat=x['actor'],hand=x['hand'],weight=float(x['weight']),
                    open=float(x['p_a']),before=gap,raw_shift_per_old_mass=dv/m,mass_shift=dm/m,
                    after=(gap*m+dv)/(m+dm),display_shift=(dv-gap*dm)/(m+dm),
                    ordered_caller_dv_per_mass=roles[j,0]/m,ordered_jammer_dv_per_mass=roles[j,1]/m))
    save(out/'switch-upstream.csv',rows)
    for n in (32,48,567):
        for arm in ('mass','ordered'):
            s=[r for r in rows if r['sites']==n and r['arm']==arm]
            x=lambda k: np.array([r[k] for r in s]); w=x('weight'); w/=w.sum()
            print(n,arm,'signed before/after, mean|shift|, max|shift|, |raw shift|, flips:',w@x('before'),w@x('after'),w@abs(x('display_shift')),max(abs(x('display_shift'))),w@abs(x('raw_shift_per_old_mass')),sum(x('before')*x('after')<0))


if __name__=='__main__': run()
