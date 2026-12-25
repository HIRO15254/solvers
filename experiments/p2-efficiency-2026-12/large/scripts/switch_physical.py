"""Price the fixed 64 hands, not the whole tree. Fresh physical deals, common RNG.
Frozen opponents and fixed hero prefix are the primary comparison. Self-play
regret is a secondary diagnostic: it also moves when opponents change.
"""
from pathlib import Path
import sys
from switch_archive import Archive, jc, jt, np, simulate, PUBLIC, JAM


def price(folder,t,archive,refs,samples):
    if t==7500:
        nodes,_=archive.profile(t,True)
    else:
        raw=np.fromfile(folder/f'avg-{t}.f64','<f8')
        codes=np.fromfile(folder/f'range-{t}.bin','<u2').reshape(2,-1)[1]
        assert len(raw)==archive.size and np.isfinite(raw).all() and np.all(raw>=0)
        np.testing.assert_allclose(raw,codes/65535,rtol=0,atol=1/65535)
        nodes={}
        for key,(path,menu) in archive.path.items():
            off=archive.start[key]; x=raw[off:off+169*len(menu)].reshape(169,-1)
            np.testing.assert_allclose(x.sum(1),1,rtol=0,atol=1e-10)
            nodes[key]=path,menu,x
    rows=[]; requests=[]
    for i,r in enumerate(refs):
        h=r['history']; c=jc.CLASSES.index(r['hand'])
        p,cost,pot,tie,v,folds=jc.site(nodes,archive.actors,h)
        requests.append(dict(seed=23611500+i,hero=c,ranges=np.vstack((v,folds)).tolist(),cost=cost,pot=pot,tie=tie))
        rows.append(dict(history=h,hand=r['hand'],panel=r['panel'],call=p[c,1]))
    for row,res in zip(rows,simulate(requests,JAM/'jam_reference.exe',samples),strict=True):row.update(res)
    return rows


def save(p,rows):
    tmp=p.with_suffix('.partial');jc.output(tmp,rows);tmp.replace(p)


def main(root,samples=512000):
    archive=Archive()
    refs=[r for r in jt.load(PUBLIC/'switch-archive-matched.csv') if int(r['iteration'])==7500]
    assert len(refs)==64
    summary=[]
    for a,t in [('base',7500)]+[(a,t) for t in (7625,7750,8000) for a in 'ABC']:
        d=root/a; path=d/f'physical-{t}.csv'
        if a!='base' and not (d/f'eval-{t}.json').is_file():continue
        d.mkdir(exist_ok=True)
        if not path.exists():save(path,price(d,t,archive,refs,samples))
        r=jt.load(path); assert all(int(x['samples'])==samples for x in r)
        assert [(x['history'],x['hand']) for x in r]==[(x['history'],x['hand']) for x in refs]
        p,ev,se,mass=np.array([[float(x[k]) for k in ('call','price','se','mass')] for x in r]).T
        if t==7500:
            p0,ev0,se0=p,ev,se
            np.testing.assert_allclose(p0,[float(x['average_call']) for x in refs],atol=1e-12)
            reach=mass*np.array([float(x['hero_prefix_combo_prior']) for x in refs])
        gain=reach*(p-p0); scale=1000
        summary.append(dict(arm=a,t=t,hands=len(r),fixed_reach=reach.sum(),
            gain_vs_frozen_bb_per_1k=scale*gain@ev0,gain_mc_se=scale*np.linalg.norm(gain*se0),
            fixed_reach_self_gap_bb_per_1k=scale*reach@(np.maximum(ev,0)-p*ev),
            fixed_reach_self_mae_bb=np.average(abs(ev),weights=reach),
            resolved=int((abs(ev)>1.96*se).sum()),samples=samples))
    for row in summary:
        if row['arm']=='base':continue
        a=next((b for b in summary if b['t']==row['t'] and b['arm']=='A'),None)
        if a:
            def policy(q):return np.array([float(x['call']) for x in jt.load(root/q['arm']/f"physical-{q['t']}.csv")])
            gain=scale*reach*(policy(row)-policy(a))
            row.update(gain_vs_A_frozen_bb_per_1k=gain@ev0,vs_A_mc_se=np.linalg.norm(gain*se0))
    summary[0].update(gain_vs_A_frozen_bb_per_1k=None,vs_A_mc_se=None)
    save(root/'physical.csv',summary)
    print('PHYSICAL',summary[-1],flush=True)


if __name__=='__main__':main(Path(sys.argv[1]))
