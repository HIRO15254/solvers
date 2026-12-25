"""Reconstruct the actual, alternating training traversal, not the average opponent.
Two consecutive late sweeps with all post-regret planes on disk. Independent
physical signs are only defined where these opponents reach the decision.
"""
from switch_archive import Archive,JAM,OUT,jc,jt,np,simulate
from switch_panel import CACHE,PUBLIC,save


def strategy(a,regrets):
    result={}
    for h,(path,menu) in a.path.items():
        start=a.start[h]
        v=regrets[start:start+169*len(menu)].reshape(169,-1).clip(0.)
        z=v.sum(1,keepdims=True)
        result[h]=(path,menu,np.divide(v,z,out=np.full_like(v,1/len(menu)),where=z>0))
    return result


def run():
    cache=CACHE/'p2-trunk'; jc.VALID,jc.WON=jc.equity_table(cache/'t2-v1.bin')
    jc.EQUITY,jc.TIE_GAIN,jc.TIES=jc.rank_slope(cache/'t2-v1.bin',cache/'t2-ranks-v1.bin')
    a=Archive(); frames={t:np.memmap(JAM/f'last-{t}.bin','<f8','r',shape=(2,a.size)) for t in range(7498,7501)}
    refs=[r for r in jt.load(OUT/'switch-matched.csv') if r['iteration']=='7500']
    output=[]; summary=[]
    old=strategy(a,frames[7498][1])
    for t in (7499,7500):
        now=strategy(a,frames[t][1]); rows=[]; todo=[]; requests=[]
        for i,r in enumerate(refs):
            h=r['history']; hand=r['hand']; c=jc.CLASSES.index(hand); hero=a.actors[a.path[h][0]]
            cur={}; prefix=''
            for action in (*a.path[h][0],None):
                actor=a.actors[a.path[prefix][0]]
                cur[prefix]=(now if actor<hero else old)[prefix]
                if action:prefix+=jc.token(action)
            policy,cost,pot,tie,v,folds=jc.site(cur,a.actors,h)
            f,s=a.slots((h,hand)); prev=frames[t-1][1,f:s+1]; reg=frames[t][1,f:s+1]
            innovation=reg+reg*np.where(reg>0,t**-1.5,1/t)-prev
            measured=(innovation[1]-innovation[0])/1225.**5
            item=dict(t=t,history=h,hand=hand,panel=r['panel'],weight=float(r['fixed_7500_id_weight']),
                      old_call=policy[c,1],new_call=now[h][2][c,1],raw_innovation=measured,
                      native=None,mass=None,fresh_native=None,fresh_mass=None,ordered=None,
                      physical=None,physical_se=None,seed=None,accepted=None)
            rows.append(item)
            if not v.any() or any(not q.any() for q in folds):
                assert abs(measured)<1e-12
                continue
            mf,mc,eq,ties,*_=jc.kernel(folds); x=mf[c]@v; y=mc[c]@v
            if y<=0:
                assert abs(measured)<1e-12
                continue
            # The native refresh is ONCE at sweep start. Its other-seat factors
            # still use the old jammer; the T2 numerator uses the updated one.
            # The four plain folder likelihoods change in both denominators.
            _,_,_,_,v0,f0=jc.site(old,a.actors,h)
            valid=jc.VALID[c]
            prior=lambda fs:np.prod([valid@q for q in fs])
            if not prior(f0) or valid@v0==0:
                assert abs(measured)<1e-12
                continue
            fold0,call0,eq0,ties0,*_=jc.kernel(f0)
            scale=prior(folds)/prior(f0)
            den=scale*(valid@v)/(valid@v0)
            x0=den*(fold0[c]@v0); y0=den*(call0[c]@v0)
            ef,ec=frames[t][0,f:s+1]
            cash=lambda e,tied:e[c]*pot+tied[c]*(tie-pot/2)+ef-cost
            paid=scale*((call0[c]*v)@cash(eq0,ties0))
            np.testing.assert_allclose(paid/y0,ec,atol=6e-5,rtol=0)
            np.testing.assert_allclose(y0*ec-x0*ef,measured,atol=1e-12,rtol=1e-8)
            fresh=(mc[c]*v)@cash(eq,ties)
            mo,ordered=jc.joint(c,v,jt.informative_first(np.array(folds)),pot,tie-pot/2)
            assert mo>0 and np.isfinite(ordered)
            seed=749900000+t*100+i
            item.update(native=measured/y0,mass=paid/(scale*(call0[c]@v))-ef,
                        fresh_native=(fresh-x*ef)/y,fresh_mass=fresh/y-ef,
                        ordered=ordered-cost,seed=seed)
            todo.append(item); requests.append(dict(hero=c,ranges=np.vstack((v,folds)).tolist(),cost=cost,pot=pot,tie=tie,seed=seed))
        for row,q in zip(todo,simulate(requests,JAM/'jam_reference.exe',512000),strict=True):
            row.update(physical=q['price'],physical_se=q['se'],accepted=q['accepted'])
        for subset in ('all','resolved'):
            part=[r for r in todo if subset=='all' or abs(r['physical'])>1.96*r['physical_se']]
            col=lambda k:np.array([r[k] for r in part]); w=col('weight'); y=col('physical')
            for arm in ('native','fresh_native','mass','fresh_mass','ordered'):
                x=col(arm); right=np.sign(x)==np.sign(y)
                summary.append(dict(t=t,subset=subset,arm=arm,total=len(rows),priced=len(todo),n=len(part),
                    correct=int(right.sum()),fixed_mix_accuracy=(w@right)/w.sum(),mae=abs(x-y).mean(),weighted_mae=w@abs(x-y)/w.sum()))
                print(*summary[-1].values())
        old=now; output.extend(rows)
    assert len(output)==128
    save(OUT/'switch-live.csv',output);save(OUT/'switch-live-summary.csv',summary)


if __name__=='__main__':run()
