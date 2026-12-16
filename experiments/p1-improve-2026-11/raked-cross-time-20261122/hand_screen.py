"""One fixed opponent BR lower plane over private-hand-dependent realization mixtures."""
import argparse
import os
from pathlib import Path
from time import perf_counter

from mixtures import HERE, Native, authenticate, previous, read, require, stop


def best_policy(m, p, baseline):
    np=m.np; witness=dict(baseline)
    def walk(i,reach):
        if i in m.bb:
            mat=m.bb[i][p];return (mat if p==0 else mat.T)@reach
        n=m.nodes[i];probs=baseline[i]
        values=np.stack([walk(c,reach if n['actor']==p else reach*a) for c,a in zip(n['children'],probs,strict=True)])
        if n['actor']!=p:return values.sum(axis=0)
        choices=values.argmax(axis=0);pure=np.zeros(values.shape);pure[choices,np.arange(choices.size)]=1;witness[i]=pure
        return values.max(axis=0)
    walk(0,m.weights[1-p]);return witness


def by_hand(m, hero, own, opp, utility):
    # Chance/root weight of the hero is applied last. No own-reach-weighted BR maxima here.
    def walk(i,reach):
        if i in m.bb:
            mat=m.bb[i][utility] if utility is not None else m.bb[i][0]+m.bb[i][1]
            return (mat if hero==0 else mat.T)@reach
        n=m.nodes[i]
        if n['actor']==hero:return sum(pr*walk(c,reach) for pr,c in zip(own[i],n['children'],strict=True))
        return sum(walk(c,reach*pr) for pr,c in zip(opp[i],n['children'],strict=True))
    return m.weights[hero]*walk(0,m.weights[1-hero])/m.normalizer


def rows(columns):
    return [{'node':i,'probabilities':a.ravel().tolist()} for i,a in sorted(columns.items())]


def screen(case, capture, folder):
    import numpy as np
    at=perf_counter(); frozen,old,bridge=authenticate();src=frozen['cases'][case]['game']
    prior=read(HERE/'results-windows.json')[case];cfg=old/case/'stock.toml';game=read(old/case/'stock-export.json');native=Native(bridge,folder)
    require(previous.digest(game)==src['export_sha256'] and previous.sha(cfg)==src['config_sha256'],'changed game')
    cap=read(capture/case/'acquire.stdout.json');require(cap['compatibility_hash']==src['compatibility_hash'],'wrong checkpoint game')
    for s,rec in zip(cap['targets'],prior['stages'],strict=True):
        require(previous.digest(s['policy'])==rec['policy_sha256'] and s['iterations']==rec['iterations'],'different acquired trajectory')
    m=previous.Original(game,src['configured_rake'],np);early,late=[m.columns(x['policy']) for x in cap['targets']];base=m.score(rows(late));value=sum(base['gain_bb']);panel=[]
    for hero in (0,1):
        stop(); t=perf_counter();other=1-hero;r=best_policy(m,other,late)
        touch=m.score(rows(r))['ev_bb'][other];require(abs(touch-base['br_bb'][other])<=1e-10,'witness not a full best response')
        def difference(hero_policy):return by_hand(m,hero,hero_policy,r,other)-by_hand(m,hero,hero_policy,late,None)
        delta=difference(early)-difference(late);choose=delta<0
        proposed={i:(np.where(choose,early[i],p) if m.nodes[i]['actor']==hero else p) for i,p in late.items()}
        proposed_witness={i:(p if m.nodes[i]['actor']==hero else r[i]) for i,p in proposed.items()}
        lower=value+float(delta[choose].sum());policy=rows(proposed);full=m.score(policy)
        achieved=m.score(rows(proposed_witness))['ev_bb'][other]
        require(abs(lower-(base['br_bb'][hero]+achieved-sum(full['ev_bb'])))<=1e-10 and abs(full['br_bb'][hero]-base['br_bb'][hero])<=1e-10 and lower<=sum(full['gain_bb'])+1e-10,'invalid lower plane')
        path=folder/f'{case}-{hero}.json';previous.emit(path,{'compatibility_hash':src['compatibility_hash'],'policy':policy});replay=native.run(f'{case}-{hero}','score',cfg,path)
        require(replay['iterations']==0 and replay['compatibility_hash']==src['compatibility_hash'],'wrong native replay');m.crosscheck(m.score(replay.pop('policy')),replay['metrics']);m.crosscheck(full,replay['metrics'])
        panel.append({'hero':hero,'selected_early_hands':[h for h,k in zip(game['combos'][hero],choose,strict=True) if k], 'delta_sum_gains_bb_by_hand':delta.tolist(),'lower_sum_bb':lower,'target_sum_bb':value/2,'global_lower_sum_bb':max(0.,lower),'rules_out_half':lower>value/2+1e-9,'candidate_meets_half':sum(full['gain_bb'])<=value/2,'actual':full,'witness_ev_bb':achieved,'native':replay,'candidate_sha256':previous.sha(path),'seconds_through_replay':perf_counter()-t})
    return {'latest':base,'seats':panel,'wall_from_auth_s':perf_counter()-at,'python_peak_bytes_separate_from_native':native.python_peak()}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('capture',type=Path);p.add_argument('scratch',type=Path);p.add_argument('output',type=Path);a=p.parse_args()
    for k in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS','RAYON_NUM_THREADS'):os.environ[k]='1'
    stop();previous.set_limits(4);a.scratch.mkdir(parents=True,exist_ok=False);results={case:screen(case,a.capture,a.scratch) for case in ('near-cap','strong')};previous.emit(a.output,results)
    for c,r in results.items():print(c,[(s['lower_sum_bb'],s['actual']['half_nashconv_pct_pot'],s['rules_out_half'],s['candidate_meets_half']) for s in r['seats']])
