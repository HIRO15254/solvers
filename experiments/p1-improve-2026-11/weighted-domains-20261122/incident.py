"""Audit incident-hand BR repair on frozen original-utility exports (no solve)."""
import argparse
import os
from pathlib import Path
from time import perf_counter

from measure import HERE, Native, previous, read, require, stop
from rectangle import Box
from replacement import cards


def target(box, folder, label, rec):
    np = box.np
    export = folder/f'export-{label}.stdout.json'
    policy = folder/f'{label}-policy.json'
    require(previous.sha(export)==rec['stock_export']['raw_stdout_sha256'] and previous.sha(policy)==rec['delivered_policy_sha256'], 'wrong native export or policy')
    game = read(export)['game']
    m = previous.Original(game,box.rake,np)
    ix=[]
    for p in (0,1):
        names=list(map(cards,box.game['combos'][p]));names[rec['indices'][p]]=cards(rec['new'][p])
        target_names=list(map(cards,game['combos'][p]))
        ix.append([target_names.index(h) for h in names])
        require(np.array_equal(m.weights[p][ix[p]],box.model.weights[p]),'range weights changed')
    saved=read(policy)['policy']; table={r['node']:r['probabilities'] for r in saved}
    strip=lambda nodes:[{k:v for k,v in n.items() if k!='raw_chips'} for n in nodes]
    require(strip(m.nodes)==strip(box.model.nodes) and m.scale==box.model.scale and m.pot==box.model.pot and np.array_equal(m.offset,box.model.offset), 'tree or units changed')
    for n,probs in box.probs.items():
        # Exact comparison to the canonical policy used for both aligned traversals.
        cols=np.asarray(table[n]).reshape(probs.shape)[:,ix[m.nodes[n]['actor']]]
        require(np.array_equal(probs,cols),'strategy permutation mismatch')
    compat=np.array([[cards(a).isdisjoint(cards(b)) for b in game['combos'][1]] for a in game['combos'][0]])[np.ix_(*ix)]
    raw={t:a[:,ix[0],:][:,:,ix[1]] for t,a in m.raw.items()}
    return raw,compat,m.score(saved),rec['stock_score']['metrics']


def per_hand(box,bb,p,indices):
    np=box.np; indices=np.asarray(indices,dtype=int)
    def walk(n,reach):
        if n in bb:
            a=bb[n][p] if p==0 else bb[n][p].T
            u=a[indices]@reach
            return u,u
        node=box.model.nodes[n]; action=box.probs[n]; mine=node['actor']==p
        ev,br=zip(*(walk(c,reach if mine else reach*q) for c,q in zip(node['children'],action,strict=True)),strict=True)
        if mine:return (action[:,indices]*ev).sum(axis=0),np.max(br,axis=0)
        return np.sum(ev,axis=0),np.sum(br,axis=0)
    return np.array(walk(0,box.model.weights[1-p]))


def aggregate(box,cache,mass):
    a=[cache[p]@box.model.weights[p]/mass+box.model.offset[p] for p in (0,1)]
    return {'ev_bb':[v[0] for v in a],'br_bb':[v[1] for v in a],'gain_bb':[v[1]-v[0] for v in a]}


def err(a,b):return max(abs(x-y) for k in ('ev_bb','br_bb','gain_bb') for x,y in zip(a[k],b[k],strict=True))


def main(folder,output,record):
    stop();at=perf_counter();previous.set_limits(4);box=Box();np=box.np
    records=read(record)
    require(records['source_policy_digest']==box.digest and records['bridge_sha256']==previous.sha(box.bridge), 'wrong capture source')
    source_native=read(HERE/'results-windows.json')['trials'][-1]['stock_score']['metrics']
    panels={'source':(box.model.raw,box.allowed.astype(bool),box.model.score(box.policy),source_native)}
    panels.update({k:target(box,folder,k,v) for k,v in records['cases'].items()})
    built=perf_counter();trials=[]
    for x,y in [('source','positive'),('source','negative'),('negative','source')]:
        stop();start=perf_counter()
        raw0,mask0,_,_=panels[x];raw1,mask1,full,native=panels[y]
        b0={n:u/box.model.scale for n,u in raw0.items()};b1={n:u/box.model.scale for n,u in raw1.items()}
        cache=[per_hand(box,b0,p,range(d)) for p,d in enumerate(box.model.dims)]
        cached=perf_counter();changed=mask0!=mask1
        for n in raw0:changed|=(raw0[n]!=raw1[n]).any(axis=0)
        ix=[np.flatnonzero(changed.any(axis=1-p)) for p in (0,1)]
        mass=float(box.model.weights[0]@mask1@box.model.weights[1]);require(mass>0,'empty support')
        old=aggregate(box,cache,mass);detected=perf_counter()
        for p,rows in enumerate(ix):
            if len(rows):cache[p][:,rows]=per_hand(box,b1,p,rows)
        answer=aggregate(box,cache,mass);end=perf_counter()
        straight=[per_hand(box,b1,p,range(d)) for p,d in enumerate(box.model.dims)]
        full_again=aggregate(box,straight,mass);end_full=perf_counter()
        require(err(answer,full)<=1e-9 and err(answer,full_again)<=1e-9 and err(answer,native)<=5e-6,'full-game evaluation mismatch')
        require((err(old,full)>1e-9)==bool(changed.any()),'renormalization control failed')
        trials.append({'source':x,'target':y,'target_mass':mass,'changed_deals':int(changed.sum()),'affected_indices':[r.tolist() for r in ix], 'full_f64':full,'native':native,'incident':answer,'unchanged_numerators':old,'incident_max_error_bb':err(answer,full),'naive_max_error_bb':err(old,full),'cache_and_matrices_s':cached-start,'detect_and_naive_control_s':detected-cached,'repair_and_aggregate_s':end-detected,'full_comparator_only_s':end_full-end})
    previous.emit(output,{'trials':trials,'authenticated_input_construction_s':built-at,'through_all_checked_answers_s':perf_counter()-at,'python_peak_bytes':Native(None,folder).python_peak(),'input_hash':previous.sha(record),'driver_lf_sha256':previous.source_hash(Path(__file__)),'protocol_lf_sha256':previous.source_hash(HERE/'incident-protocol.md')})
    for t in trials:print(t['target'],t['affected_indices'],t['incident_max_error_bb'],t['naive_max_error_bb'])


if __name__=='__main__':
    for var in ('RAYON_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS'):os.environ[var]='1'
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('replacement_scratch',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--record',type=Path,default=HERE/'replacement-windows.json',help='measurement record matching this replacement capture')
    a=p.parse_args();main(a.replacement_scratch,a.output,a.record)
