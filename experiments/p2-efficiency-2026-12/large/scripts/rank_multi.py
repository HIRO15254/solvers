"""Preselect strongest two-fold closing rows; audit weighted physical deals and boards.
From repository root: OPENBLAS_NUM_THREADS=1 python experiments/p2-efficiency-2026-12/large/scripts/rank_multi.py --samples 2560000 --jobs 2 --publish

Prices are call minus fold in bb; masses condition on the hero, omitting the
hero's own strategy likelihood. The native training gap is in the original
utility gauge, not a physical price. `two_*` masses replace the weaker two
folds with constant likelihoods: they isolate the strongest pair's collisions
and are not full four-fold physical masses. Bootstrap is not used: 32 i.i.d.
proposal blocks give delta-method SEs. `physical` uses a matched exact class
payoff control variate; `physical_raw` and the independent reference do not.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from math import comb, prod
import os
from pathlib import Path
import shutil
import subprocess

import numpy as np

ROOT = Path(__file__).resolve().parents[4]
HERE = ROOT / 'runs/large/study232/rank-physical'
PUBLIC = ROOT / 'runs/large/public/six-232'
import jam_consistency as jc
import jam_transfer as jt

BASE = 1225
GIVEN_TWO = 1128
RANKS = '23456789TJQKA'
SEATS = ['BTN','SB','BB','UTG','HJ','CO']
A, B, K = jc.A, jc.B, jc.KIND
CARD_BITS = np.left_shift(np.uint64(1), np.arange(52,dtype=np.uint64))
BITS = CARD_BITS[A] | CARD_BITS[B]
INCIDENCE = np.eye(52)[A] + np.eye(52)[B]
CLS = jc.CLASSES
HERO_AVAILABLE = lambda c: (jc.LIVE[c,A]*jc.LIVE[c,B])>0
# Python helpers number rank blocks A to 2; the engine numbers 2 to A.
_ENGINE_A = 4*(12-A//4)+A%4
_ENGINE_B = 4*(12-B//4)+B%4
_ENGINE_HI = np.maximum(_ENGINE_A,_ENGINE_B)
_ENGINE_LO = np.minimum(_ENGINE_A,_ENGINE_B)
_ENGINE_COMBO = _ENGINE_HI*(_ENGINE_HI-1)//2+_ENGINE_LO


def strength(f):
    total = f @ jc.N
    ecc = total**2/((f*f)@jc.N)
    dep = (f*jc.N)@jc.HELD/total[:,None]-2/13
    return ecc, np.linalg.norm(dep,axis=1)


def real_cases(nodes, actors, pairs):
    excluded = {r['history'] for r in jt.load(PUBLIC/'third-hand-prices.csv')}
    assert len(pairs)==610 and len(excluded)==30
    groups = {}
    for r in pairs:
        if r['history'] not in excluded:
            groups.setdefault(r['history'],[]).append(r)
    ranked = []
    for key, rs in groups.items():
        policy, cost, pot, tie, v, f = jc.site(nodes,actors,key)
        assert all(r['actor']==SEATS[actors[nodes[key][0]]] for r in rs)
        f=np.array(f)
        ecc, dep = strength(f)
        ids=np.argsort(ecc,kind='stable')
        ranked.append((ecc[ids[1]],key,rs,(policy,cost,pot,tie,v,f,ids),ecc,dep))
    ranked.sort(key=lambda z:z[:2])
    chosen = {}
    def take(i, reason, ako=False):
        _, key, rs, payload, ecc, dep = ranked[i]
        pool = [r for r in rs if r['hand']=='AKo'] if ako else rs
        r = max(pool,key=lambda r:(float(r['weight']), r['hand']=='AKo',r['hand']))
        chosen[key] = (r,payload,reason,i+1,ecc,dep)
    for i in range(14):
        take(i,'top14_second_fold_ecc')
    for pos in SEATS:
        if not any(z[0]['actor']==pos for z in chosen.values()):
            take(next(i for i,z in enumerate(ranked) if z[2][0]['actor']==pos),'best_missing_seat')
    for i,z in enumerate(ranked):
        if sum(x[0]['hand']=='AKo' for x in chosen.values())>=2:
            break
        if z[1] not in chosen and any(r['hand']=='AKo' for r in z[2]):
            take(i,'best_additional_AKo',True)
    assert {z[0]['actor'] for z in chosen.values()}==set(SEATS)
    assert sum(z[0]['hand']=='AKo' for z in chosen.values())>=2
    assert all(np.sort(z[-2])[1] < 130 for z in chosen.values())
    old_grid = {(r['history'],r['hand']):r for r in jt.load(PUBLIC/'third-hand-grid.csv')}
    assert len(old_grid)==610
    works, screen = [],[]
    for i,(_,key,rs,payload,ecc,dep) in enumerate(ranked):
        chosen_row=chosen.get(key)
        ids=payload[-1]
        path=nodes[key][0]
        folders=[actors[path[:j]] for j,a in enumerate(path) if a=='fold']
        screen.append(dict(history=key,seat=rs[0]['actor'],ecc_rank=i+1,eligible_rows=len(rs),
            has_AKo=int(any(r['hand']=='AKo' for r in rs)),selected_hand=chosen_row[0]['hand'] if chosen_row else '',
            selection=chosen_row[2] if chosen_row else '',strongest_fold_position=SEATS[folders[ids[0]]],
            second_fold_position=SEATS[folders[ids[1]]],
            **{f'ecc_{j+1}':ecc[k] for j,k in enumerate(ids)},
            **{f'rank_depletion_l2_{j+1}':dep[k] for j,k in enumerate(ids)}))
        if chosen_row:
            r,payload,reason,ordinal,_,_=chosen_row
            works.append((dict(case=key,cohort='real',seat=r['actor'],hand=r['hand'],selection=reason,
                ecc_rank=ordinal,weight=float(r['weight']),node_reach_approx=float(r['node_reach_approx'])),
                r,payload,ecc,dep,old_grid[key,r['hand']]))
    return works,screen


def line(spec):
    a=np.zeros(169)
    for k,v in spec.items():
        a[CLS.index(k)]=v
    return a


def synthetic_cases():
    a = {'AA':1,'AKs':.8,'AQs':.4}
    b = {'AA':.8,'AKs':1,'AJs':.3}
    c = {'KK':1,'AKs':.6,'KQs':.45,'KJs':.2}
    d = {'AA':.65,'KK':1,'ATs':.4,'KTs':.8}
    cases = [
        ('two_overlapping', [a,b]),
        ('two_disjoint_ranks',[a,{'55':1,'54s':.7,'44':.3}]),
        ('three_overlap',[a,b,c]),
        ('four_overlap',[a,b,c,d]),
        ('four_disjoint_ranks',[{'AA':1,'A5s':.75}, {'KK':1,'K4s':.7}, {'QQ':1,'Q3s':.6}, {'JJ':1,'J2s':.5}]),
        ('two_impossible_AA',[{'AA':1},{'AA':.7}]),
    ]
    vs={'AA':.6,'KK':.75,'QQ':1,'JJ':1,'TT':.8,'99':.5,'AKs':.9,'AKo':1,'AQs':.9,'AQo':.4,
        'KQs':.5,'QJs':.45,'87s':.35}
    out=[]
    for key, specs in cases:
        f=np.array([line(s) for s in specs]+[np.ones(169)]*(4-len(specs)))
        ecc,dep=strength(f)
        out.append((dict(case=key,cohort=f'synthetic_{len(specs)}',seat='',hand='AKo',selection='fixed_predeclared',
                     ecc_rank='',weight='',node_reach_approx=''),None,
                     (None,120,300,150,line(vs),f,np.argsort(ecc,kind='stable')),ecc,dep,None))
    return out


def exact_sparse(c,v,f):
    """Exactly integrate sparse class tuples; uniform folded lines integrate to one."""
    eligible=HERO_AVAILABLE(c)
    masks,weights=np.array([0],dtype=np.uint64),np.array([1.])
    div=BASE
    for i,w in enumerate(f):
        if np.all(w==1):
            continue
        ix=eligible&(w[K]>0)
        bits,p = BITS[ix],w[K[ix]]
        assert len(masks)*len(bits) <= 1_000_000
        free=(masks[:,None]&bits)==0
        masks=(masks[:,None]|bits)[free]
        weights=(weights[:,None]*p)[free]
        div*=comb(48-2*i,2)
    totals=np.zeros(169)
    for d,mask in zip(K[eligible],BITS[eligible],strict=True):
        if v[d]>0:
            totals[d]+=v[d]*weights[(masks&mask)==0].sum()/div
    return totals


def dual_interaction(c,v,f,p_one):
    """Exact two most-informed folds, other folds uniformized at mean likelihood.
    Intersections count once per shared card; identical combos counted twice.
    """
    hv=HERO_AVAILABLE(c)
    choices=BITS[hv]
    vk=K[hv]
    live=(v[vk]>0)
    choices_v,k=choices[live],vk[live]
    compat=(choices_v[:,None]&choices)==0
    x,y=f[:2,K[hv]]
    sx,sy=compat*x,compat*y
    wx,wy=sx.sum(1),sy.sum(1)
    same=(compat@(x*y))
    both=wx*wy-np.einsum('ij,ij->i',sx@INCIDENCE[hv],sy@INCIDENCE[hv])+same
    assert min(both)>=-1e-8
    both=np.maximum(0,both)
    scale=prod(f[2:]@jc.N/1326)
    z=v[k]/BASE*scale
    added=v*jc.VALID[c]/BASE*p_one[:,0]*p_one[:,1]*scale
    fresh=np.bincount(k,z*both/(GIVEN_TWO*comb(46,2)),minlength=169)
    check=np.bincount(k,z*wx*wy/(GIVEN_TWO**2),minlength=169)
    return added,fresh,check


def estimate(num,den):
    n=den.sum()
    if n==0:
        return float('nan'),float('nan')
    value=num.sum()/n
    se=np.std(num-value*den,ddof=1)/(den.mean()*np.sqrt(len(den)))
    return value,se


def means(w,x):
    return w@x/w.sum() if w.sum()>0 else float('nan')


def prepare(work):
    key,r,(policy,cost,pot,tie,v,f,order),ecc,dep,grid=work
    c=CLS.index(key['hand'])
    ids=np.arange(169)
    wt=np.array([pot,tie])
    odd=tie-pot/2
    base=jt.plain(c,ids)
    price=base@wt
    lin=(jc.EQUITY[c]*pot+jc.TIE_GAIN[c]*odd)/jc.VALID[c,:,None]
    m=jt.rank_matrix(c,ids)
    hit=(m.reshape(-1,169)@f.T).reshape(169,3,4)
    prob=hit[:,0]
    model_mass=v*jc.VALID[c]/BASE
    positive=model_mass>0
    support=(prob>0).all(axis=1)
    weights=model_mass*prob.prod(axis=1)
    div=lambda a,b: np.divide(a,b,out=np.zeros_like(a),where=b>0)
    add=div(hit[:,1:],prob[:,None,:]).sum(axis=2)
    rankwt=base+add
    rank_price=rankwt@wt-cost
    if support.all():
        pm,rt=jt.rank_apply(m,f,base)
        np.testing.assert_allclose(pm,prob.prod(axis=1),rtol=1e-13)
        np.testing.assert_allclose(rt,rankwt,rtol=1e-13)
    if grid:
        assert support.all()
        np.testing.assert_allclose(means(weights,rank_price),float(grid['price']),atol=2e-12)
    invalid=(rankwt.min(axis=1)<-1e-12)|(rankwt.sum(axis=1)>1+1e-12)
    # Rank's independent one-fold predicted dead-card moments, ascending card rank.
    mom=sum(
        div(m[:,0,:]@(fold[:,None]*jc.HELD[:,::-1]),prob[:,j,None]) for j,fold in enumerate(f))
    free=(4-jc.HELD[c]-jc.HELD)[:,::-1]
    norm=47/43
    per=div(-48/40*norm*lin,free)
    constant=(48/40-1)*norm*lin*(free>0)
    add_mom=(mom*per+constant).sum(axis=1)
    np.testing.assert_allclose(add[support]@wt,add_mom[support]*(40/46),atol=1e-11)
    # `joint` uses fractional draws. Use the unchanged published implementation
    # on support; log cost-free known call mass separately from conditional price.
    def joint(ff):
        with np.errstate(invalid='ignore',divide='ignore'):
            mass,paid=jc.joint(c,v,ff,pot,odd)
        assert np.isfinite(mass) and (mass==0 or np.isfinite(paid))
        return mass, paid-cost
    jm,jp=joint(f)
    sorted_mass,sorted_price=joint(f[order])
    two_ind,two_phys,two_suit_ind=dual_interaction(c,v,f[order],prob[:,order])
    ex=exact_sparse(c,v,f) if not r else None
    ect=np.sort(ecc)
    row=dict(key,cost=cost,pot=pot,tie=tie,**{f'ecc_{i+1}':q for i,q in enumerate(ect)},
             **{f'rank_depletion_l2_{i+1}':dep[j] for i,j in enumerate(order)},
             display='',training_gap='',training_gap_shift150='',native_call_mass='',native_fold_mass='',native_fold_over_call='',
             rank=means(weights,rank_price),rank_mass=weights.sum(),rank_on_independent_moments_40=means(weights,price-cost+add_mom),
             rank_invalid_active_classes=int((invalid & (weights>0)).sum()),
             rank_invalid_mass_share=means(weights,invalid.astype(float)),rank_zero_active_classes=int((~support&positive).sum()),
             rank_zero_grid_classes=int((~support).sum()),rank_strict_domain=int(support.all()),
             rank_overdraw_classes=int(((mom-free).max(axis=1)>1e-9)[(weights>0)].sum()),
             joint=jp,joint_mass=jm,joint_sorted=sorted_price,joint_sorted_mass=sorted_mass,
             two_rank_mass=two_ind.sum(),two_suit_independent_mass=two_suit_ind.sum(),two_exact_mass=two_phys.sum(),
             two_collision_ratio=two_phys.sum()/two_suit_ind.sum() if two_suit_ind.sum() else float('nan'),
             two_suit_cov_ratio=two_suit_ind.sum()/two_ind.sum() if two_ind.sum() else float('nan'),
             two_rank_base=means(two_ind,price-cost),two_exact_base=means(two_phys,price-cost),
             exact_synthetic_mass='' if ex is None else ex.sum(),
             exact_synthetic_zero_active_classes='' if ex is None else int(((ex==0)&positive).sum()),
             exact_synthetic_false_rank_support_classes='' if ex is None else int(((ex==0)&(weights>0)).sum()),
             exact_synthetic_false_rank_mass_share='' if ex is None else means(weights,(ex==0).astype(float)))
    if r:
        fold,call,eq,tied,*_=jc.kernel(f)
        mz,az=fold[c]*v,call[c]*v
        ratio=mz.sum()/az.sum()
        display=means(az,eq[c]*pot+tied[c]*odd)-cost
        training=display+(1-ratio)*float(r['mean_ev_b'])
        np.testing.assert_allclose([ratio,policy[c,1]], [float(r['m_b_over_m_a']),float(r['avg_a'])],atol=1e-10,rtol=1e-9)
        np.testing.assert_allclose([display,training], [float(r['reported_delta_bb']),float(r['objective_gap_per_mass_a'])],atol=6e-5,rtol=0)
        row.update(display=display,training_gap=training,training_gap_shift150=training+150*(1-ratio),
                   native_call_mass=az.sum(),native_fold_mass=mz.sum(),native_fold_over_call=ratio)
    return row, v,f,c,price,lin,mom,per,rank_price,ex


def physical(task):
    i,samples,pack=task
    row,v,f,c,base,lin,mom,per,rank_price,ex=pack
    seed=817429+104729*i
    args=dict(hero=c,ranges=np.vstack((v,f)).tolist(),pot=row['pot'],tie=row['tie'],samples=samples,
              seed=seed,base=base.tolist(),linear=lin.tolist())
    exe=HERE.parent/'suit-audit/suit_audit.exe'
    raw=subprocess.check_output([str(exe)],input=json.dumps(args)+'\n',text=True)
    scale,blocks=json.loads(raw)
    blocks=np.asarray(blocks)
    assert blocks.shape==(32,169,21)
    n=blocks[:,:,7]
    dead=blocks[:,:,8:]
    counts=n.sum(axis=1)
    np.testing.assert_array_equal(dead.sum(axis=2),8*n)
    assert (n[:,v==0]==0).all()
    known=counts.sum()
    hero_combo=np.flatnonzero(K==c)
    first=hero_combo[np.argmin(_ENGINE_COMBO[hero_combo])]
    cards=(_ENGINE_HI[first],_ENGINE_LO[first])
    representative=''.join(RANKS[j//4]+'cdhs'[j%4] for j in cards)
    assert representative[0]+representative[2]==row['hand'][:2]
    if ex is not None:
        assert not np.any(n[:,ex==0])
        assert (known==0)==(ex.sum()==0)
    p,free,rank_board,avg_free,avg_rank,lin_phys,exact_base,_=blocks[:,:,:8].sum(axis=1).T
    cost=row['cost']
    pred_mom=n@mom
    phys_mom=dead.sum(axis=1)
    rank_class_mix=n@rank_price
    rank_mom_diff=np.einsum('bcr,cr->b',dead-n[:,:,None]*mom,per)
    rank_norm=lin_phys-rank_mom_diff-(rank_class_mix-(exact_base-cost*counts))
    value=exact_base+p-avg_free-cost*counts
    arms=dict(physical_raw=p-cost*counts,physical=value,base_physical=exact_base-cost*counts,
              physical_rank_wins_same_moments=exact_base+avg_rank-avg_free-cost*counts,
              physical_linear=exact_base+lin_phys-cost*counts,rank_on_physical_villain=rank_class_mix,
              board_minus_physical_linear=p-avg_free-lin_phys,
              physical_minus_rank=p-avg_free+exact_base-cost*counts-row['rank']*counts,
              villain_mix_effect=rank_class_mix-row['rank']*counts,rank_moment_interaction=rank_mom_diff,
              rank_scale_effect=rank_norm,rank_linearization=avg_rank-avg_free-lin_phys,
              suit_terms=p-avg_rank,cv_control=avg_free-exact_base)
    if known:
        np.testing.assert_allclose(arms['physical_minus_rank'],sum(arms[k] for k in (
            'villain_mix_effect','rank_moment_interaction','rank_scale_effect','rank_linearization','suit_terms')),atol=1e-7)
        np.testing.assert_allclose(phys_mom.sum(axis=1),8*counts)
        np.testing.assert_allclose(pred_mom.sum(axis=1),8*counts,atol=1e-7)
    bsize=np.full(32,samples/32)
    mass,mse=estimate(scale*counts,bsize)
    if known and ex is not None:
        assert abs(ex.sum()-mass)<5*mse, (row['case'],mass,ex.sum(),mse)
    row.update(seed=seed,samples=samples,accepted=int(known),accept_rate=known/samples,
               physical_mass=mass,physical_mass_se=mse,proposal_scale=scale,
               physical_status='ok' if known else ('exact_zero_support' if ex is not None and ex.sum()==0 else 'unresolved_no_acceptance'),
               representative_hero=representative)
    for k,x in arms.items():
        row[k],row[k+'_se']=estimate(x,counts)
    if known and samples>=100000:
        assert abs(row['cv_control'])<5*row['cv_control_se']
    dif=phys_mom-pred_mom
    moments=[]
    for j,r in enumerate(RANKS):
        pm,_=estimate(pred_mom[:,j],counts)
        em,ese=estimate(phys_mom[:,j],counts)
        dm,dse=estimate(dif[:,j],counts)
        moment_bb,moment_bb_se=estimate((per[None,:,j]*(dead[:,:,j]-n*mom[None,:,j])).sum(axis=1),counts)
        moments.append(dict(case=row['case'],cohort=row['cohort'],card_rank=r,rank_prediction_on_physical_villain=pm,
            physical_dead_cards=em,physical_dead_cards_se=ese,dead_card_difference=dm,dead_card_difference_se=dse,
            bb_contribution=moment_bb,bb_contribution_se=moment_bb_se))
    blockrows=[]
    for j,count in enumerate(counts):
        blockrows.append(dict(case=row['case'],seed=seed,block=j,n=int(count),proposals=int(bsize[j]),
            **{k:float(x[j]) for k,x in arms.items()}))
    return row,blockrows,moments,args


def independent(task):
    row, args = task
    req={k:args[k] for k in ('hero','ranges','pot','tie','samples','seed')}
    req.update(seed=args['seed']+13_931_941)
    exe=HERE.parent/'jam/jam_reference.exe'
    raw=subprocess.check_output([str(exe)],input=json.dumps(req)+'\n',text=True)
    scale,blocks=json.loads(raw)
    den,num=np.asarray(blocks,dtype=float).T
    assert len(den)==32
    mass,mse=estimate(scale*den,np.full(32,req['samples']/32))
    value,se=estimate(num-row['cost']*den,den)
    pp,pse=row['physical'],row['physical_se']
    pm,pmse=row['physical_mass'],row['physical_mass_se']
    mass_z=(mass-pm)/np.hypot(mse,pmse) if mass or pm else 0.
    z=(value-pp)/np.hypot(se,pse)
    assert abs(mass_z)<5 and ((den.sum()==0 and row['physical_status']=='exact_zero_support') or abs(z)<5)
    return dict(case=row['case'],cohort=row['cohort'],samples=req['samples'],seed=req['seed'],
                accepted=int(den.sum()),jam_reference=value,jam_reference_se=se,jam_reference_mass=mass,
                jam_reference_mass_se=mse,price_difference_z=z,mass_difference_z=mass_z)


def summary(rows):
    out=[]
    for group,rs in [('real',[x for x in rows if x['cohort']=='real']),
                   ('real_AKo',[x for x in rows if x['cohort']=='real' and x['hand']=='AKo'])]+[
                   (g,[x for x in rows if x['cohort']==g]) for g in sorted({x['cohort'] for x in rows if x['cohort']!='real'})]:
        n=len(rs)
        rs=[r for r in rs if r['physical_status']=='ok']
        for weight in (['equal','ID_hand_weight'] if group=='real' else ['equal']):
            w=np.array([r['weight'] if weight!='equal' else 1. for r in rs]); w/=w.sum()
            def col(key): return np.array([r[key] for r in rs],float)
            physical=col('physical'); se=col('physical_se')
            for model in (('display','training_gap','rank','joint','joint_sorted') if group.startswith('real') else ('rank','joint','joint_sorted')):
                delta=col(model)-physical
                d=col(model)-col('joint')
                ds=col(model)-col('joint_sorted')
                mass_col={'rank':'rank_mass','joint':'joint_mass','joint_sorted':'joint_sorted_mass',
                          'display':'native_call_mass'}.get(model)
                mrel=col(mass_col)/col('physical_mass')-1 if mass_col else None
                loo=np.array([(w@(d*(2*delta-d))-w[j]*d[j]*(2*delta[j]-d[j]))/(1-w[j])
                              for j in range(len(rs)) if w[j]<1])
                out.append(dict(cohort=group,weighting=weight,model=model,rows=n,supported=len(rs),
                    invalid_payoff_rows=sum(r['rank_invalid_active_classes']>0 for r in rs) if model=='rank' else '',
                    bias_bb=w@delta,mean_se_bb=np.linalg.norm(w*se),mae_bb=w@abs(delta),max_abs_bb=max(abs(delta)),
                    rms_bb=np.sqrt(w@(delta*delta)), mse_change_vs_joint_bb2=w@(d*(2*delta-d)),
                    mse_change_se_bb2=2*np.linalg.norm(w*d*se),wins_vs_joint=int((abs(delta)<abs(col('joint')-physical)).sum()),
                    loo_mse_change_vs_joint_min_bb2=min(loo) if len(loo) else '',
                    loo_mse_change_vs_joint_max_bb2=max(loo) if len(loo) else '',
                    mse_change_vs_sorted_joint_bb2=w@(ds*(2*delta-ds)),
                    mse_change_vs_sorted_se_bb2=2*np.linalg.norm(w*ds*se),
                    wins_vs_sorted_joint=int((abs(delta)<abs(col('joint_sorted')-physical)).sum()),
                    mass_relative_bias='' if mrel is None else w@mrel,
                    mass_relative_mae='' if mrel is None else w@abs(mrel),
                    max_mass_relative_abs='' if mrel is None else max(abs(mrel)),
                    opposite_price_sign=int(((col(model)*physical<0)&(abs(physical)>1.96*se)).sum())))
    return out


def main():
    HERE.mkdir(parents=True, exist_ok=True)
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--samples',type=int,default=2560000)
    ap.add_argument('--jobs',choices=[1,2],type=int,default=1)
    ap.add_argument('--cache',type=Path,default=Path(os.environ['LOCALAPPDATA'])/'solvers/p2-trunk')
    ap.add_argument('--publish',action='store_true')
    args=ap.parse_args()
    assert 32<=args.samples<=8_000_000 and args.samples%32==0
    table=args.cache/'t2-v1.bin'
    jc.VALID,jc.WON=jc.equity_table(table)
    jc.EQUITY,jc.TIE_GAIN,jc.TIES=jc.rank_slope(table,args.cache/'t2-ranks-v1.bin')
    nodes,actors,pairs=jc.load(PUBLIC,HERE.parent/'jam/profile-sums.f64')
    real,screen=real_cases(nodes,actors,pairs)
    work=real+synthetic_cases()
    print(f'preselected {len(real)} real + {len(work)-len(real)} synthetic cases',flush=True)
    tasks=[(i,args.samples,prepare(x)) for i,x in enumerate(work)]
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        rows=[]; blocks=[]; moments=[]; checks=[]
        for i,(r,b,m,req) in enumerate(pool.map(physical,tasks),1):
            rows.append(r); blocks.extend(b); moments.extend(m); checks.append((r,req))
            print(i,r['case'],r['hand'],r['accepted'],round(r['physical'],4),round(r['physical_se'],4),flush=True)
        reference=list(pool.map(independent,checks))
    synth=[]
    for key,_,(_,cost,pot,tie,v,f,_),*rest in work[len(real):]:
        for label,w in zip(['villain','fold1','fold2','fold3','fold4'],[v,*f],strict=True):
            if (w==1).all():
                synth.append(dict(case=key['case'],hand='*',role=label,likelihood=1))
            else:
                synth.extend(dict(case=key['case'],hand=CLS[i],role=label,likelihood=w[i]) for i in np.flatnonzero(w))
    for label,data in [('selection',screen),('prices',rows),('summary',summary(rows)),('blocks',blocks),
                       ('moments',moments),('synthetic',synth),('crosscheck',reference)]:
        name='rank-multi-'+label+'.csv'
        jc.output(HERE/name,data)
        if args.publish:
            shutil.copyfile(HERE/name,PUBLIC/name)


if __name__=='__main__':
    main()
