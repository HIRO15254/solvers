"""Unseen closing histories from the frozen Large profile, picked without EVs."""
import ordered_collision as oc
from ordered_panel import ROOT, CACHE

np,rm,jc,jt = oc.np,oc.rm,oc.jc,oc.jt


def select(nodes, actors, pairs):
    exclude = {r['history'] for r in jt.load(rm.PUBLIC/'third-hand-prices.csv')}
    exclude.update(r['case'] for r in jt.load(rm.PUBLIC/'rank-multi-prices.csv'))
    best = {}
    for r in sorted(pairs,key=lambda x:-float(x['weight'])):
        if r['history'] not in exclude:
            best.setdefault(r['history'],r)
    pool = []
    for hist,r in best.items():
        policy,cost,pot,tie,v,folds = jc.site(nodes,actors,hist)
        f = np.array(folds)
        ecc,dep = rm.strength(f)
        order = np.argsort(ecc,kind='stable')
        group = 'frequency' if len(pool)<12 else 'two_narrow'
        key = dict(case=hist,cohort=group,seat=r['actor'],hand=r['hand'],selection=group,
                   ecc_rank='',weight=float(r['weight']),node_reach_approx=float(r['node_reach_approx']))
        pool.append((key,r,(policy,cost,pot,tie,v,f,order),ecc,dep,None))
    return pool[:12]+sorted(pool[12:],key=lambda x:sorted(x[3])[1])[:6]


def main():
    cache = CACHE/'p2-trunk'
    jc.VALID,jc.WON = jc.equity_table(cache/'t2-v1.bin')
    jc.EQUITY,jc.TIE_GAIN,jc.TIES = jc.rank_slope(cache/'t2-v1.bin',cache/'t2-ranks-v1.bin')
    work = select(*jc.load(rm.PUBLIC,ROOT.parent/'jam/profile-sums.f64'))
    assert len({x[0]['case'] for x in work})==18
    jc.output(ROOT/'ordered-holdout-selection.csv',[x[0] for x in work])
    rows = []
    for i,x in enumerate(work):
        # Disjoint seeds from the original physical stress panel. Maintain
        # two independent reference programs and do not gate by price sign.
        ref,_,_,args = rm.physical((201+i,1_280_000,rm.prepare(x)))
        check = rm.independent((ref,args))
        secondary = tuple(check[k] for k in ('jam_reference','jam_reference_se','jam_reference_mass','jam_reference_mass_se'))
        cases,_ = oc.evaluate(x,ref,secondary,False)
        prices = {r['model']:r['price_bb'] for r in cases}
        assert abs(prices['native']-ref['display'])<1e-9
        assert abs(prices['ordered']-ref['joint_sorted'])<1e-9
        prices['raw'] = ref['training_gap']
        # 'native' is the model price implied by the unchanged native
        # showdown numerator divided by its own mass (the mass-only update).
        rows.append(dict(x[0],samples_each=args['samples'],seed=ref['seed'],second_seed=check['seed'],
                    second_ecc=ref['ecc_2'],physical=ref['physical'],physical_se=ref['physical_se'],
                    independent=secondary[0],independent_se=secondary[1],**prices))
    jc.output(ROOT/'ordered-holdout.csv',rows)
    report = []
    for name in ('frequency','two_narrow','all'):
        part = [r for r in rows if name=='all' or r['cohort']==name]
        for model in ('raw','native','rank','ordered','collision'):
            for truth in ('physical','independent'):
                errors = np.array([r[model]-r[truth] for r in part])
                se = np.array([r[truth+'_se'] for r in part])
                baseline = np.array([r['native']-r[truth] for r in part])
                mse = errors**2-baseline**2
                # Paired price uncertainty cancels the common reference square.
                sd = np.linalg.norm(2*(errors-baseline)*se)/len(part)
                report.append(dict(group=name,model=model,truth=truth,n=len(part),mae=np.mean(abs(errors)),
                    signed=errors.mean(),mse_delta_vs_mass=mse.mean(),mc_se_delta=sd,
                    closer_vs_mass=int(np.sum(abs(errors)<abs(baseline))),max_abs=max(abs(errors))))
    jc.output(ROOT/'ordered-holdout-summary.csv',report)
    for r in report:
        if r['truth']=='physical': print(r['group'],r['model'],round(r['mae'],5),round(r['signed'],5),r['closer_vs_mass'])


if __name__ == '__main__': main()
