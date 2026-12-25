"""Compute-only allocation screen, never prunes strategies or changes the tree.
Select correction sites using just archived t=5000 mix/reach (no future EVs).
Compare coverage on the 7500 closing-jam cohort. Counts are not measured time.
"""
from collections import defaultdict
import numpy as np
from residual_gauge import SEATS,COMBOS,compact,read_csv
from window_weights import Tree,Q
from switch_panel import PUBLIC,WORK,save


def eligible(tree):
    for key,(h,seat,actions,labels,_) in tree.nodes.items():
        if labels!=('fold','call') or h.count('fold')!=4: continue
        if any(compact((*h,a)) in tree.nodes for a in actions): continue
        bets=[i for i,x in enumerate(h) if x.startswith('raise-to:')]
        if not bets or not h[bets[-1]].endswith(':all-in'):continue
        jammer=tree.nodes[compact(h[:bets[-1]])][1]
        folds=tuple(compact(h[:i]) for i,x in enumerate(h) if x=='fold')
        # Distinct paths tag potentially distinct arrays of fold reach. Include
        # the within-iteration seat order in case two traversals see other versions.
        yield key,{tuple((k,SEATS.index(tree.nodes[k][1])<SEATS.index(p)) for k in folds) for p in [seat,jammer]}


def main():
    tree=Tree(PUBLIC); sites=dict(eligible(tree)); snap=tree.snapshot(5000)
    weights=defaultdict(float); exposure={}
    for key in sites:
        _,seat,_,_,offset=tree.nodes[key]
        reach=np.ones((6,169))
        for actor,slot,width in tree.branches(key):
            reach[SEATS.index(actor)]*=snap[slot:slot+169*width:width]/Q
        p=snap[offset:offset+338].reshape(169,2)/Q
        i=SEATS.index(seat)
        mass=COMBOS*reach[i]*np.prod((reach@(COMBOS/1326))[np.arange(6)!=i])
        exposure[key]=mass.sum()/1326
        weights[key]=np.sum(mass*p[:,0]*p[:,1]*(p.min(1)>=.1))
    rank=sorted(sites,key=lambda k:(-weights[k],-exposure[k],k))
    universe=[r for r in read_csv(PUBLIC/'jam-7500-pairs.csv') if r['history'] in sites and r['pair']=='call - fold']
    assert len(universe)==610 and len(sites)==567
    local=[r for r in read_csv(WORK/'local/switch-local.csv') if r['extra']=='250' and r['arm']=='ordered']
    assert len(local)==64 and all(x['history'] in sites for x in local)
    agg=defaultdict(lambda:np.zeros(5))
    for r in universe:
        w=float(r['weight']); gap=float(r['objective_gap_per_mass_a']); price=float(r['reported_delta_bb'])
        agg[r['history']][:3]+=[w,w*abs(price-gap),w*(price*gap<0)]
    for r in local:
        w=float(r['physical_reach']); agg[r['history']][3:]+=[w,w*float(r['gain_vs_native'])]
    names=['mix_weight','absolute_mass_term','sign_disagreement_weight','local64_reach','local64_gain']
    rows=[]; total=np.sum(list(agg.values()),axis=0); selected=set(); acc=np.zeros(5); plans=[]
    for i,k in enumerate(rank,1):
        rows.append(dict(rank=i,history=k,mix_weight_5000=weights[k],exposure_5000=exposure[k],**dict(zip(names,agg[k]))))
        selected.update(sites[k]); acc+=agg[k]
        if i in (4,8,16,24,32,48,64,96,128,256,len(rank)):
            plans.append(dict(sites=i,share=i/len(rank),distinct_path_versions=len(selected),
                **dict(zip(names,acc)),**dict(zip([x+'_coverage' for x in names],acc/total))))
    np.testing.assert_allclose(acc,total)
    save(WORK/'local/switch-priority.csv',rows);save(WORK/'local/switch-frontier.csv',plans)
    for x in plans:print(x['sites'],x['distinct_path_versions'],*[round(float(x[k+'_coverage']),5) for k in names])


if __name__=='__main__': main()
