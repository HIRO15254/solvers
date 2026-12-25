"""Study232: frozen PF and saved HU policies. No solver iterations or tree edits.
Run deal_build.sh then python .../deal_panel.py and python .../deal_grade.py runs/large/study232/physical-live.
"""
import argparse
from collections import defaultdict
import json
import os
from pathlib import Path
import subprocess

for var in ('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS'): os.environ[var]='1'
import numpy as np
from deal_grade import PUBLIC, Estimate, archived, number, save
from jam_consistency import load
from residual_gauge import SEATS, CLASS, COMBOS, MASS_UNIT, label

W = Path('runs/large/study232/physical-live')
CHECKPOINT = Path('E:/Solvers/large-6max/study232/part7500-run/checkpoint.mwckpt')


def prepare():
    gauge,panels,seeds,comparable = archived(PUBLIC)
    nodes,actors,_ = load(PUBLIC,W.parent/'jam/profile-sums.f64')
    paths = {path:(menu,prob) for path,menu,prob in nodes.values()}
    jobs = defaultdict(set)
    cases = []
    for (spot,pair),items in sorted(comparable.items()):
        rfi = spot=='RFI'
        selected = [(key,w) for key,w in items if rfi or key[0].count('f')==4]
        selected.sort(key=lambda x:(-x[1],x[0]))
        for key,w in selected[:len(items) if rfi else 8]:
            row=gauge[key]
            hist,hand,a,b=key
            root,menu,policy=nodes['' if hist=='root' else hist]
            c=CLASS[hand]
            p=actors[root]
            assert SEATS[p]==row['actor']
            pa,pb=[policy[c,list(map(label,menu)).index(x)] for x in [a,b]]
            np.testing.assert_allclose([pa,pb],[float(row['p_a']),float(row['p_b'])],rtol=1e-13)
            prefix=root+('raise-to:3',)+('fold',)*(4-len(root)) if rfi else root
            folders={actors[prefix[:j]] for j,x in enumerate(prefix) if x=='fold'}
            q,=set(range(6))-folders-{p}
            if rfi: assert actors[prefix]==q==2
            def leaves(path,prob=1.):
                if path not in paths:
                    jobs[path,p,q].add(c)
                    yield ((path,p,q),prob)
                else:
                    acts,freq=paths[path]
                    assert actors[path] in (p,q)
                    for i,action in enumerate(acts):
                        next_prob=prob*freq[c,i] if actors[path]==p else prob
                        yield from leaves(path+(action,),next_prob)
            if rfi:
                routes=[list(leaves(prefix))]
            else:
                routes=[list(leaves(root+(menu[list(map(label,menu)).index(x)],))) for x in (a,b)]
            own=1.
            for j,x in enumerate(root):
                if actors[root[:j]]==p:
                    acts,freq=paths[root[:j]]
                    own*=freq[c,acts.index(x)]
            cases.append((row,c,own,routes,[float(panels[key][s]) for s in seeds]))
    return jobs,cases


def ratio(v,w):
    # Influence values of the ratio of pooled sums. Their mean is the ratio,
    # and paired differences preserve covariance with the estimated reach.
    estimate=v.mean()/w.mean()
    return estimate+(v-estimate*w)/w.mean()


def calibrate_fresh(entry, data):
    """Replace noisy paired native play by exact live-hand sums on those boards.

    The product uses tilted T2 inside the fitted control. The physical
    estimate must instead center that same control at *plain* T2.
    """
    tilt,plain=entry['tilted'],entry['plain']
    fresh=np.asarray(entry['fresh'])
    assert len(fresh)==len(data)
    sample=fresh[:,:4]/fresh[:,4,None]
    x,xx,y,xy=sample.mean(0)
    beta=control_beta(x,xx,y,xy,tilt)
    # Influence of fitting the slope is shared by the two scores.
    influence=np.zeros(len(data))
    if xx-x*x>1e-12*max(xx,tilt*tilt):
        u,v,t,z=sample.T
        influence=(z-y*u-x*t+x*y-beta*(v-2*x*u+x*x))/(xx-x*x)
    fixed=tilt+sample[:,2]
    adjust=beta*(sample[:,0]-plain)+influence*(x-plain)
    data[:,1]+=fixed-data[:,2]-adjust
    data[:,2]=fixed-adjust+(beta+influence)*(tilt-plain)
    return beta*(tilt-plain)


def control_beta(x,xx,y,xy,tilt):
    var=xx-x*x
    return (xy-x*y)/var if var>1e-12*max(xx,tilt*tilt) else 0.


def calibrate(entry, data):
    old=np.asarray(entry['old'])
    assert np.all(old[:,4]==512)
    tilt=entry['tilted']
    replay=np.mean([tilt+y-control_beta(x,xx,y,xy,tilt)*(x-tilt)
                    for x,xx,y,xy in old[:,:4]/old[:,4,None]])
    return replay,calibrate_fresh(entry,data)


def report(dest,jobs,cases,blocks):
    list_keys=list(jobs)
    with (dest/'controls.jsonl').open() as f:
        controls={(r['id'],r['c']):r for r in map(json.loads,f)}
    rows={}
    diagnostics=[]
    with (dest/'terminals.jsonl').open() as f:
        for line in f:
            r=json.loads(line)
            k=list_keys[r['id']]
            c=r['c']
            assert k[2]==r['q'] and (k,c) not in rows
            data=np.asarray(r['panels'])
            assert data.shape==(blocks,4) and np.isfinite(data).all()
            if r['kind']=='flop':
                replay,correction=calibrate(controls.pop((r['id'],c)),data)
            else:
                replay,correction=data[0,2],0.
            rows[k,c]=(r['mass'],r['pi'],data[:,:3],replay,correction)
            if r['kind']!='fixed' and data[:,0].mean()>0:
                err=Estimate.sample(data[:,3]-data[:,0]); m=data[:,0].mean()
                diagnostics.append(dict(terminal=r['id'],hero=k[1],cls=c,kind=r['kind'],physical_mass=m,
                    board_mass=data[:,3].mean(),relative_error=err.center/m,relative_se=err.sem2**.5/m))
    assert not controls and len(rows)==sum(len(v) for v in jobs.values())
    deals=[]; projected=[]; rfigroups=defaultdict(list); checks=[]; validation=[]
    for row,c,own,routes,prior in cases:
        key={k:row[k] for k in ('history','hand','a','b')}
        raw=[]; native=[]; masses=[]; ref=[]; slopes=[]
        partial=row['spot']=='RFI'
        for side,route in zip(('a','b'),routes):
            original=number(row,'mass_'+side)/MASS_UNIT
            pn=number(row,'p_'+side)
            n=0.; slab=np.zeros((blocks,3)); saved=0.; offset=0.
            for job,weight in route:
                m,pi,v,archived_value,correction=rows[job,c]
                saved+=weight*archived_value
                offset+=weight*correction
                assert abs(pi-own*pn*weight)<1e-12,(key,pi,own,pn,weight)
                n+=m*weight
                slab+=v*weight
            w,v,x=slab.T
            if partial:
                assert 0<n<original
                old=number(row,'pooled_display')
                change=ratio(v-x-old*(w-n),original+w-n)
                detail=dict(**key,actor=row['actor'],weight=row['weight'],open_frequency=pn,
                            archived_bb=old,native_bb_defense_mass_fraction=n/original,
                            physical_branch_probability=w.mean(),branch_shift_bb=change.mean(),
                            partial_reprice_bb=old+change.mean())
                for group in ('ALL',row['actor']):
                    rfigroups[group].append((float(row['weight']),np.asarray(prior),change,n/original))
                lo,hi=Estimate.sample(change).bounds()
                projected.append(dict(**detail,shift_ci_low=lo,shift_ci_high=hi))
            else:
                assert abs(n-original)<=1e-9*original,(key,side,n,original)
                checks.append(dict(**key,side=side,native_mass=n,archived_mass=original,physical_mass=w.mean(),
                                   relative_native_error=n/original-1,terminals=len(route)))
                masses.append(w)
                native.append(x/n)
                ref.append(saved/n)
                slopes.append(offset/n)
                raw.append(ratio(v,w))
        if partial: continue
        np.testing.assert_allclose(*masses,rtol=1e-10,atol=1e-18)
        restored=ref[0]-ref[1]
        validation.append(dict(**key,seed=232501,archived=prior[0],replayed=restored,
                               abs_difference=abs(restored-prior[0]),regression_vs_fixed=slopes[0]-slopes[1]))
        for i,(w,phys,base) in enumerate(zip(masses[0],raw[0]-raw[1],native[0]-native[1],strict=True)):
            deals.append(dict(**key,block=i,reach=COMBOS[c]/1326*own*w,physical_gap=phys,model_gap=base))
    rfi=[]
    for group,records in rfigroups.items():
        weights,prior,changes,frac=map(np.asarray,zip(*records))
        before=Estimate.sample(np.average(prior,axis=0,weights=weights))
        move=Estimate.sample(np.average(changes,axis=0,weights=weights))
        after=before.combine(move)
        rfi.append(dict(position=group,hands=len(records),mass_fraction=np.average(frac,weights=weights),archived_bb=before.center,
                        shift_bb=move.center,shift_ci_low=move.bounds()[0],shift_ci_high=move.bounds()[1],
                        partial_bb=after.center,partial_ci_low=after.bounds()[0],partial_ci_high=after.bounds()[1]))
    out=dest/'report';out.mkdir(exist_ok=True)
    save(out/'deal-validation.csv',validation)
    print('max archived replay gap:',max(r['abs_difference'] for r in validation))
    np.testing.assert_allclose([r['archived'] for r in validation],[r['replayed'] for r in validation],atol=2e-5,rtol=0)
    save(dest/'deals.csv',deals)
    for label,content in [('rfi-bb',projected),('rfi-bb-summary',rfi),('ledger',checks),('mass-test',diagnostics)]:
        save(out/f'deal-{label}.csv',content)
    print('mass and own reach verified:',len(checks),'complete actions;',len(projected),'partial RFI;',len(diagnostics),'showdown class checks')
    print(rfi[0])


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--grade-only',action='store_true')
    ap.add_argument('--controls-only',action='store_true')
    ap.add_argument('--blocks',type=int,default=16)
    ap.add_argument('--boards',type=int,default=32)
    ap.add_argument('--draws',type=int,default=192)
    args=ap.parse_args()
    jobs,cases=prepare()
    payload=[[path,p,q,sorted(jobs[path,p,q])] for path,p,q in jobs]
    print(len(cases),'pairs;',len(jobs),'requests;',sum(map(len,jobs.values())),'classes;',args,flush=True)
    if args.grade_only or args.controls_only:
        assert json.loads((W/'requests.json').read_bytes())==json.loads(json.dumps(payload))
    else:
        (W/'requests.json').write_text(json.dumps(payload),encoding='utf-8')
    if not args.grade_only:
        seeds=[str(18291001+7321*i) for i in range(args.blocks)]
        cmd=[W/'build/release/examples/rfi_matched.exe',CHECKPOINT,W.parent/'rfi-matched/cache',str(args.boards),*seeds]
        env=dict(os.environ,DEAL_DRAWS=str(args.draws))
        env.pop('DEAL_CONTROLS',None)
        for name in (['controls'] if args.controls_only else ['terminals','controls']):
            if name=='controls': env['DEAL_CONTROLS']='1'
            with (W/f'{name}.jsonl').open('wb') as stream:
                subprocess.run(cmd,input=json.dumps(payload).encode(),stdout=stream,check=True,
                               env=env,creationflags=getattr(subprocess,'BELOW_NORMAL_PRIORITY_CLASS',0))
    report(W,jobs,cases,args.blocks)
