"""Compare all-in folded-card kernels, using exact third-hand effects as a basis.

Use OPENBLAS_NUM_THREADS=1. Tables are built only for requested live pairs.
The small games condition on specified ranges; they do not rewrite a PF tree.
"""
import argparse
import csv
import json
from math import comb
from pathlib import Path
import subprocess
from time import perf_counter

import numpy as np

import jam_consistency as jc
from closing_mass import draw, LIVE
from compare import CLASSES

SUPPORT = 'AA KK QQ JJ TT 99 AKs AQs AJs A5s AKo AQo KQs'.split()
IDS = np.array([CLASSES.index(x) for x in SUPPORT])
B48, B46 = comb(48, 5), comb(46, 5)


def load(path):
    with path.open(encoding='utf-8-sig') as stream:
        return list(csv.DictReader(stream))


def select(nodes, actors, pairs, public):
    rows = load(public/'jam-consistency-physical.csv')
    seen = {r['history'] for r in rows}
    for r in sorted(pairs,key=lambda r:-float(r['weight'])):
        if r['history'] not in seen:
            rows.append(dict(r,cohort='new'))
            seen.add(r['history'])
            if len(rows)==30:
                break
    queries = {(min(c,d),max(c,d)) for c in IDS for d in IDS}
    panel = []
    for r in rows:
        key = r['history']
        _, cost, pot, tie, v, folds = jc.site(nodes, actors, key)
        c = CLASSES.index(r['hand'])
        w = jc.VALID[c]*v
        order = np.argsort(-w)
        ds = order[np.cumsum(w[order])-w[order] < (1-1e-6)*w.sum()]
        queries.update((min(c,d),max(c,d)) for d in ds)
        panel.append((r,c,ds,cost,pot,tie,v,np.array(folds)))
    return panel,sorted(queries)


def build(exe, queries, folder):
    start = perf_counter()
    raw = subprocess.check_output([str(exe)],input=''.join(f'{a} {b}\n' for a,b in queries).encode())
    secs = perf_counter()-start
    rows = {}
    orbits = 0
    for expected, line in zip(queries,raw.splitlines(),strict=True):
        c,d,count,data = json.loads(line)
        assert expected==(c,d)
        orbits += count
        table = np.array(data,dtype=float).T
        k,w,t,win,tie,sw,st = table
        assert k.sum()==1128*jc.VALID[c,d] and np.all(win+tie<=B46*k)
        assert sw.sum()==w.sum()*10/48 and st.sum()==t.sum()*10/48
        np.testing.assert_allclose([win.sum()/B46,tie.sum()/B46],
             [w.sum()/B48,t.sum()/B48],rtol=1e-13,atol=1e-12)
        np.testing.assert_allclose([(win+.5*tie).sum(),tie.sum()],
            np.array([jc.WON[c,d],jc.TIES[c,d]])*1128*B46,atol=1e-4,rtol=1e-14)
        # For each third class: joint mass, no-board-removal W/T, linear
        # single-card response W/T and exact two-card response W/T.
        singles = table[1:3]+(10*table[1:3]-48*table[5:7])*(47/(46*43))
        x = np.vstack((k,table[1:3]/B48,singles/B48,table[3:5]/B46))/(1128*jc.VALID[c,d])
        rows[c,d] = x
        if c!=d:
            y = x.copy()
            y[1::2] = x[0]-x[1::2]-x[2::2]
            rows[d,c] = y
        else:
            np.testing.assert_allclose(2*x[1::2]+x[2::2],np.broadcast_to(x[0],(3,169)),atol=1e-14)
    (folder/'third.jsonl').write_bytes(raw)
    print('pairs, suit orbits, offline seconds:',len(queries),orbits,secs,flush=True)
    return rows,dict(pairs=len(queries),suit_orbits=orbits,offline_seconds=secs,bytes=len(raw))


def transfer(matrix, folds, base):
    # Conditional likelihood product and additive changes to showdown W/T.
    # Exact for one informative folded seat. With more seats these are
    # first-order effects; their interactions are not in the table.
    responses = (matrix.reshape(-1,169) @ folds.T).reshape(len(matrix),7,-1)
    prob = responses[:,0]
    assert prob.min()>0
    value = (responses[:,1:]/prob[:,None,:]).sum(2) - (len(folds)-1)*np.tile(base,(1,3))
    return prob.prod(1),value


def oriented(rows, c, ds):
    return np.stack([rows[c,d] for d in ds])


def plain(c,ds):
    return np.column_stack((jc.WON[c,ds]-.5*jc.TIES[c,ds],jc.TIES[c,ds]))/jc.VALID[c,ds,None]


def rank_matrix(c,ds):
    # Exact distribution of a third class after four known cards. Subtract
    # the incident pairs on each blocker, then add back each double hit.
    # Only the four cross-hand pairs vary across relative suit alignments.
    h = np.flatnonzero(LIVE[c]==0)
    a,b = jc.A,jc.B
    mask = (LIVE[c,a]*LIVE[c,b])>0
    counts = jc.N * (1-((jc.HELD[ds]+jc.HELD[c]) @ jc.HELD.T)/4)
    counts[:,c] += 1
    counts[np.arange(len(ds)),ds] += 1
    for card in h:
        for index in (a,b):
            ids = jc.KIND[mask].astype(int)*169+jc.CLASS[card,index[mask]]
            cross = np.bincount(ids,minlength=169**2).reshape(169,169)
            counts += cross[ds]/jc.VALID[c,ds,None]
    p = counts/1128
    # Board response conditional on the two active classes and ONE folded
    # class. Marginalize uniform folders instead of drawing them first.
    avail = (4-jc.HELD[c]-jc.HELD[ds])[:,::-1]
    factor = np.divide(-48*47/(46*43),avail,out=np.zeros_like(avail),where=avail>0)
    def slope(gain):
        return ((gain[c,ds]*factor) @ jc.HELD[:,::-1].T)/jc.VALID[c,ds,None]
    tie = slope(jc.TIE_GAIN)
    return np.stack((p,p*(slope(jc.EQUITY)-.5*tie),p*tie),axis=1)


def rank_apply(matrix, folds, base):
    hits = (matrix.reshape(-1,169) @ folds.T).reshape(len(matrix),3,-1)
    prob = hits[:,0]
    assert prob.min()>0
    return prob.prod(1),base+(hits[:,1:]/prob[:,None,:]).sum(2)


def informative_first(folds):
    # Effective combo count; independent of the scale of a line.
    return folds[np.argsort((folds@jc.N)**2/((folds*folds)@jc.N),kind='stable')]


def walk(c,ds,folds):
    # Same conditional per-suit deck walk as jam_consistency.joint, grouped
    # by opponent class instead of contracting a single opponent range.
    mask = (LIVE[c,jc.A]*LIVE[c,jc.B]>0)&np.isin(jc.KIND,ds)
    d = jc.KIND[mask]
    deck = np.tile(LIVE[c],(len(d),1))
    i = np.arange(len(d))
    deck[i,jc.A[mask]] = deck[i,jc.B[mask]] = 0
    start = deck.reshape(-1,13,4).sum(2)
    p = np.ones(len(d))
    for f in folds:
        p *= draw(deck,f)
    left = deck.reshape(-1,13,4).sum(2)
    slope = np.divide(left,start,out=np.zeros_like(start),where=start>0)
    slope = ((slope*48/(48-2*len(folds))-1)*47/43)[:,::-1]
    won = jc.WON[c,d]+np.einsum('ij,ij->i',jc.EQUITY[c,d],slope)
    ties = jc.TIES[c,d]+np.einsum('ij,ij->i',jc.TIE_GAIN[c,d],slope)
    def group(x): return np.bincount(d,weights=x,minlength=169)[ds]
    prob = group(p)
    return prob/jc.VALID[c,ds],np.column_stack((group(p*(won-.5*ties)/jc.VALID[c,d]),
                                             group(p*ties/jc.VALID[c,d])))/prob[:,None]


def estimate(rows, case):
    r,c,ds,cost,pot,tie,v,folds = case
    base = plain(c,ds)
    table = oriented(rows,c,ds)
    prob,wt = transfer(table,folds,base)
    fast = rank_matrix(c,ds)
    np.testing.assert_allclose(fast[:,0],table[:,0],atol=1e-15,rtol=0)
    pr,rankwt = rank_apply(fast,folds,base)
    np.testing.assert_allclose(pr,prob,atol=1e-15)
    old,oldwt = walk(c,ds,folds)
    ordered,orderedwt = walk(c,ds,informative_first(folds))
    # Retain every other class using the previous estimator. Its maximum
    # possible effect is reported separately, without renormalizing it away.
    tail = v.copy()
    tail[ds] = 0
    rest = np.flatnonzero(tail)
    if len(rest):
        leftover,paid = jc.joint(c,tail,folds,pot,tie-pot/2)
    else:
        leftover,paid = 0.,0.
    def finish(mass,values):
        p = mass * v[ds]*jc.VALID[c,ds]/1225
        den = p.sum()+leftover
        return den,(p@(values@[pot,tie])+paid*leftover)/den-cost
    m,prior = finish(old,oldwt)
    if 'joint' in r:
        np.testing.assert_allclose([m,prior],[float(r['joint_mass']),float(r['joint'])],atol=1e-10,rtol=1e-12)
    new_mass,new = finish(prob,wt[:,4:])
    assert wt.min()>-1e-10 and (wt[:,4]+wt[:,5]).max()<1+1e-10
    # A second model uses the existing fractional walk for the joint reach
    # and the cached W/T for the board. This isolates reach interactions.
    return dict(history=r['history'],seat=r.get('seat',r.get('actor')),hand=r['hand'],cohort=r['cohort'],
                weight=r['weight'],joint=prior,mass_only=finish(prob,base)[1],suit=finish(prob,wt[:,:2])[1],
                singles=finish(prob,wt[:,2:4])[1],pairs=new,hybrid=finish(old,wt[:,4:])[1],
                ordered=finish(ordered,orderedwt)[1],rank=finish(pr,rankwt)[1],
                joint_mass=m,pairs_mass=new_mass,tail_fraction=leftover/new_mass,
                tail_max_bb=pot*leftover/new_mass,exact_classes=len(ds))


def physical(panel, exe, samples):
    args = []
    for i,(r,c,ds,cost,pot,tie,v,folds) in enumerate(panel):
        if r['cohort']=='new':
            args.append(dict(hero=c,ranges=np.vstack((v,folds)).tolist(),pot=pot,tie=tie,
                             samples=samples,seed=931121+i))
    data = ''.join(json.dumps(a)+'\n' for a in args)
    batches = subprocess.check_output([str(exe)],input=data.encode()).splitlines()
    for a,line,case in zip(args,batches,[x for x in panel if x[0]['cohort']=='new'],strict=True):
        r,_,_,cost,*_ = case
        scale, blocks = json.loads(line)
        accepted,paid = np.array(blocks).T
        assert accepted.min()>0
        value = paid.sum()/accepted.sum()
        se = ((paid-accepted*value)/accepted.mean()).std(ddof=1)/np.sqrt(len(accepted))
        r.update(seed=a['seed'],samples=samples,accepted=accepted.sum(),physical_mass=scale*accepted.sum()/samples,
                 physical=value-cost,se=se)


def grade(prices):
    out = []
    for split in ['pilot','holdout','new','AKo','non-AKo']:
        rs = [r for r in prices if r['cohort']==split or (split=='AKo' and r['hand']=='AKo')
              or (split=='non-AKo' and r['hand']!='AKo')]
        def x(name):return np.array([float(r[name]) for r in rs])
        for model in ['joint','mass_only','suit','singles','pairs','hybrid','ordered','rank']:
            gap = x(model)-x('physical')
            diff = x(model)-x('joint')
            out.append(dict(cohort=split,model=model,n=len(rs),mae=np.mean(abs(gap)),
                            weighted_mae=np.average(abs(gap),weights=x('weight')),bias=gap.mean(),
                            max_abs=max(abs(gap)),mse_change=(diff*(2*gap-diff)).mean(),
                            mse_change_se=np.linalg.norm(2*diff*x('se'))/len(rs),
                            wins=int((abs(gap)<abs(gap-diff)).sum())))
    return out


def full_grid(nodes, actors, pairs, out):
    # Benchmark all 169 x 169 entries and check every ID-band closing row.
    # Do not clip probability violations: they disqualify direct adoption.
    ids = np.arange(169)
    start = perf_counter()
    model = np.empty((169,169,3,169))
    base = np.empty((169,169,2))
    for c in ids:
        model[c] = rank_matrix(c,ids)
        base[c] = plain(c,ids)
    setup = perf_counter()-start
    np.testing.assert_allclose(model[:,:,0].sum(2),1,rtol=0,atol=1e-12)
    np.testing.assert_allclose(model[:,:,0],model[:,:,0].transpose(1,0,2),rtol=0,atol=1e-12)
    grouped = {}
    for r in pairs:
        grouped.setdefault(r['history'],[]).append(r)
    flat = model.reshape(-1,3,169)
    runtimes, checks = [],[]
    for i,(key,rs) in enumerate(grouped.items()):
        _,cost,pot,tie,v,lines = jc.site(nodes,actors,key)
        folds = np.array(lines)
        if i<5:
            start = perf_counter()
            p,wt = rank_apply(flat,folds,base.reshape(-1,2))
            runtimes.append(perf_counter()-start)
            np.testing.assert_allclose(p.reshape(169,169),p.reshape(169,169).T,atol=1e-13)
            paid = (wt[:,0]+.5*wt[:,1]).reshape(169,169)
            np.testing.assert_allclose(paid+paid.T,1,rtol=0,atol=1e-10)
        for r in rs:
            c = CLASSES.index(r['hand'])
            p,wt = rank_apply(model[c],folds,base[c])
            weights = p*v*jc.VALID[c]
            invalid = (wt.min(1)<-1e-12)|(wt.sum(1)>1+1e-12)
            checks.append(dict(history=key,hand=r['hand'],seat=r['actor'],invalid_classes=invalid.sum(),
                               invalid_weight=weights[invalid].sum()/weights.sum(),
                               price=weights@(wt@[pot,tie])/weights.sum()-cost))
    jc.output(out/'third-hand-grid.csv',checks)
    return dict(grid_mib=model.nbytes/2**20,grid_setup_ms=setup*1000,grid_update_ms=np.median(runtimes)*1000)


def run(a):
    jc.VALID,jc.WON = jc.equity_table(a.cache/'t2-v1.bin')
    jc.EQUITY,jc.TIE_GAIN,jc.TIES = jc.rank_slope(a.cache/'t2-v1.bin',a.cache/'t2-ranks-v1.bin')
    nodes,actors,pairs = jc.load(a.public,a.sums)
    panel,queries = select(nodes,actors,pairs,a.public)
    a.out.mkdir(parents=True,exist_ok=True)
    rows,build_info = build(a.builder,queries,a.out)
    prices = [estimate(rows,case) for case in panel]
    physical(panel,a.reference,a.samples)
    for row,case in zip(prices,panel,strict=True):
        row.update({k:case[0][k] for k in ['physical','se','seed','samples','accepted','physical_mass']})
    jc.output(a.out/'third-hand-prices.csv',prices)
    jc.output(a.out/'third-hand-scores.csv',grade(prices))
    build_info.update(full_grid(nodes,actors,pairs,a.out))
    return nodes,actors,rows,build_info


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ['public','sums','cache','reference','builder','out']:
        parser.add_argument(arg,type=Path)
    parser.add_argument('--samples',type=int,default=4_000_000)
    return parser.parse_args()
