"""Paired post-fork comparison. Time alignment interpolates scores, never policies.
Payoff intervals are conditional on trained runs, not across a population of seeds.
"""
import json
import sys
import numpy as np
import rank_live_grade as live
from switch_panel import RUN, WORK, GAMES, SEEDS, DATES, FORK, ARMS, digest, save

OUT=WORK/'report'
JUDGES=('native','ordered')
GROUPS={'all':'all','rfi':'rfi','call_vs_fold_facing_jam':'close'}


def physical(path,arm):
    data={}; walks=[]
    for line in path.read_text().splitlines():
        items=line.split()
        if items[0]=='PHYSICAL':
            t=int(items[1]); assert t not in data
            sample=np.full((4,128),np.nan); counts=np.zeros(128,int); checks=[]
            data[t]=(sample,counts,checks)
        elif items[0]=='BOARD':
            b,j=map(int,items[1:3]); assert np.isnan(sample[j,b]); sample[j,b]=float(items[3])
            if j==0: counts[b]=int(items[4])
            assert counts[b]==int(items[4])>0
        elif items[0]=='MEAN': checks.append(list(map(float,items[1:])))
        elif items[0]=='WALKS': walks.append(tuple(map(int,items[1:])))
    if arm in ('ordered','ordered4'):
        (steps,built,hits,stale),=walks
        assert steps==DATES[-1]-FORK and built>0 and hits>0 and (stale>0)==(arm=='ordered4')
    else: assert not walks
    for s,n,c in data.values():
        assert np.isfinite(s).all()
        np.testing.assert_allclose(np.array(c).T,[s.mean(1),s.std(1,ddof=1)/np.sqrt(s.shape[1])],atol=1e-10)
    return data


def read_game(game):
    ids={}; paths={}; runs={}; inputs={}
    for seed,ev in SEEDS:
        base=digest(RUN/f'{game}-{seed}.state')
        for arm in ('warm',*ARMS):
            root=RUN/f'{game}-{seed}-{arm}'; meta=json.loads(root.with_suffix('.json').read_bytes())
            assert meta['state']==base and meta['run']['arm']==arm
            data=root.with_suffix('.jsonl'); log=root.with_suffix('.log')
            assert digest(data)==meta['data'] and digest(log)==meta['log']
            panels=physical(log,arm); dates=(FORK,) if arm=='warm' else DATES
            assert tuple(panels)==dates
            with data.open('rb') as f:
                for t in dates:
                    x,n,_=panels[t]
                    if arm=='warm': accepted=n
                    np.testing.assert_array_equal(n,accepted)
                    judges=[]
                    for j in JUDGES:
                        offset=f.tell(); raw=json.loads(f.readline())
                        assert (raw['t'],raw['judge'],raw['game'],raw['seed'],raw['eval_seed'])==(t,j,game,seed,ev)
                        cp=live.Checkpoint(t,0. if arm=='warm' else raw['seconds'],raw['nash'],raw['held'],offset,t)
                        judges.append((cp,live.load_nodes(f,cp,ids,paths)))
                    runs[seed,arm,t]=(judges,x)
                    inputs[seed,arm,t]=dict(game=game,seed=seed,arm=arm,t=t,seconds=raw['seconds'],state=base,
                        eval_seed=ev,physical_seed=ev+1200001,deals_seed=ev+1200002,accepted=n.sum(),binary=meta['run']['binary'])
                assert not f.read(1)
    assert len({i['binary'] for i in inputs.values()})==1
    return runs,paths,list(inputs.values())


def metrics(judges,x,cohort):
    result={'physical':x.mean(0),'physical_native':x[:2].mean(0),'physical_ordered':x[2:].mean(0)}
    for name,(cp,nodes) in zip(JUDGES,judges,strict=True):
        result[name+'_nash']=cp.nash; result[name+'_held']=cp.held
        for r in live.compare_id(cohort,nodes,nodes):
            if r['group'] not in GROUPS or r['weighting']!='reach':continue
            assert r['mixed_count']==r['paired_count']>0 and r['paired_weight_coverage']==1
            for metric in ('abs','signed','positive'):
                result[name+'_'+GROUPS[r['group']]+'_'+metric]=r['native_'+metric]
    return result


def cases(game):
    runs,paths,info=read_game(game)
    for seed,_ in SEEDS:
        other,=[s for s,_ in SEEDS if seed!=s]
        cohort=list(live.frozen_cohort(runs[other,'warm',FORK][0][0][1],paths))
        curves={}; samples={}
        for (s,arm,t),(judges,x) in runs.items():
            if s==seed:
                samples[arm,t]=metrics(judges,x,cohort)
                curves[arm,t]=judges[0][0].seconds
        cap=min(curves[a,DATES[-1]] for a in ARMS)
        for arm in ARMS:
            for t in (FORK,*DATES):
                k=('warm' if t==FORK else arm,t)
                yield seed,arm,str(t),curves[k],t,samples[k],info
            keys=[('warm',FORK),*((arm,t) for t in DATES)]
            hi=next(i for i,k in enumerate(keys) if curves[k]>=cap)
            a,b=keys[hi-1:hi+1]; f=(cap-curves[a])/(curves[b]-curves[a]); assert 0<f<=1
            values={m:(1-f)*v+f*samples[b][m] for m,v in samples[a].items()}
            yield seed,arm,'time',cap,a[1]+f*(b[1]-a[1]),values,info


def summarize(games):
    data={}; details=[]; ledger=[]
    for game in games:
        for seed,arm,match,seconds,t,metrics,info in cases(game):
            data[game,seed,arm,match]=dict(metrics,seconds=seconds,effective_t=t)
            details.append(dict(game=game,seed=seed,arm=arm,match=match,seconds=seconds,effective_t=t,
                                **{k:np.mean(v) for k,v in metrics.items()}))
        ledger.extend(info)
    save(OUT/'switch-ledger.csv',ledger); save(OUT/'switch-scores.csv',details)
    for group in ('ALL',*games):
        subset=games if group=='ALL' else [group]
        for match in (str(FORK),*map(str,DATES),'time'):
            for arm in ARMS:
                if match==str(FORK) and arm!='native': continue
                row=dict(game=group,match=match,arm=arm,n=2*len(subset))
                for m in next(iter(data.values())):
                    def arr(a):return np.asarray([[data[g,s,a,match][m] for g in subset] for s,_ in SEEDS])
                    x=arr(arm); y=arr('native'); diff=x-y
                    row[m]=x.mean(); row[m+'_delta']=diff.mean()
                    if m.startswith('physical'):
                        # Same seed banks across games: cluster by bank and board, NOT game.
                        banks=diff.mean(1)
                        se=np.linalg.norm(banks.std(1,ddof=1))/np.sqrt(banks.shape[1])/len(banks)
                        row[m+'_se']=se; row[m+'_low']=diff.mean()-1.98*se; row[m+'_high']=diff.mean()+1.98*se
                        diff=diff.mean(2)
                    row[m+'_lower']=int((diff<0).sum())
                if group=='ALL':
                    print(match,arm,*(round(row[k],7) for k in ('seconds','effective_t','native_nash','ordered_nash','ordered_all_abs','ordered_close_abs','ordered_rfi_signed','physical_delta','physical_low','physical_high','physical_lower')))
                yield row


if __name__=='__main__':
    OUT.mkdir(exist_ok=True)
    save(OUT/'switch-summary.csv',list(summarize(sys.argv[1:] or GAMES)))
