"""Separate evaluation variance from squared gaps. The sample unit is a seed, not a hand."""
from collections import defaultdict
from itertools import product
from pathlib import Path
import numpy as np
from deal_grade import PUBLIC, Estimate, key, unique, read_rows
from residual_gauge import SEEDS, read_csv, write_csv

W = Path('runs/large/study232/convergence')


def measure(x, w):
    # Cross-products between *different* panel seeds estimate the square of
    # the expected reported gap, without including within-hand MC variance.
    w = w/w.sum()
    n = x.shape[1]
    mu = x.mean(axis=1)
    noise = w @ x.var(axis=1,ddof=1)
    signal = w @ (mu**2) - noise/n
    cross = (x.T*w)@x
    assert abs((cross.sum()-cross.trace())/(n*(n-1))-signal)<1e-9
    signed = Estimate.sample(w@x)
    lo,hi = signed.bounds()
    return dict(signed=signed.center,ci_low=lo,ci_high=hi,positive_weight=w@(mu>0),
                pooled_mae=w@abs(mu),single_mae=w@abs(x).mean(axis=1),
                single_mse=w@(x*x).mean(axis=1),noise_mse=noise,signal_mse=signal,
                signal_rms=np.sqrt(signal) if signal>=0 else '')


def frozen_test(out,members):
    """Keep the same six targets AND judge for all dates. Post-selected diagnostic only."""
    changes=defaultdict(dict)
    for r in read_csv(W/'averages/window-cases.csv'):
        if r['cohort']!='focus_six': continue
        t=int(r['cutoff'])
        if r['judgment']!=f'formal_{min(t+500,7500)}': continue
        changes[t,r['rule']][key(r)]=float(r['swap_a'])-float(r['native_a'])
    assert len(changes)==32
    table=[]
    for (t,rule),rows in changes.items():
        d=np.array([rows[key(r)] for r,_,_ in members])
        model=Estimate.sample(d@np.stack([x for _,x,_ in members])/len(d))
        correction=Estimate.sample(d@np.stack([x for _,_,x in members])/len(d))
        adjusted=model.combine(correction)
        lo,hi=adjusted.bounds()
        table.append(dict(cutoff=t,rule=rule,call_shift_pp=100*d.mean(),native8_gain_bb=model.center,
                          physical_adjusted_gain_bb=adjusted.center,low=lo,high=hi))
        if rule=='last500_t2':print(table[-1])
    write_csv(out/'noise-btn-windows.csv',table)


def run():
    out=W/'independent'
    out.mkdir(parents=True,exist_ok=True)
    board = unique(read_rows(PUBLIC/'id-all-7500-pairs.csv',('weight',)))
    assert len(board)==8880
    groups=defaultdict(list)
    for r in board.values(): groups[r['spot'],r['pair']].append(r)
    results=[]
    for (spot,pair),rows in groups.items():
        x=np.array([[float(r[f'seed_{s}']) for s in SEEDS] for r in rows])
        w=np.array([float(r['weight']) for r in rows])
        m=measure(x,w)
        assert abs(m['single_mse']-m['signal_mse']-m['noise_mse'])<1e-9
        results.append(dict(spot=spot,pair=pair,n=len(rows),**m))
    write_csv(out/'noise-id.csv',results)
    ref={(r['seat'],r['hand']):r for r in read_csv(PUBLIC/'id-5000-replay.csv')}
    paired=read_csv(PUBLIC/'id-5000-7500-paired.csv')
    samples=[]
    for group in ('fixed5000','common','dynamic'):
        for seat in ('ALL','UTG','HJ','CO','BTN'):
            old=None
            for t in (5000,7500):
                start=t if group=='dynamic' else 5000
                batch=[r for r in paired if seat in ('ALL',r['seat']) and r['ID'+str(start)]=='1'
                       and (group!='common' or r['ID7500']=='1')]
                w=np.array([float(r['weight'+str(start)]) for r in batch]); w/=w.sum()
                X=np.array([[float(ref[r['seat'],r['hand']][f'seed_{s}_bb'] if t==5000 else r[f'7500_seed_{s}_bb'])
                             for s in SEEDS] for r in batch])
                np.testing.assert_allclose(X.mean(axis=1),[float(r[f'heldout{t}_bb']) for r in batch],atol=1.1e-7)
                signed=w@X
                if old is None: old=signed
                change=Estimate.sample(signed-old)
                low,high=change.bounds()
                samples.append(dict(cohort=group,seat=seat,t=t,n=len(batch),**measure(X,w),
                                    change=change.center,change_low=low,change_high=high))
    write_csv(out/'noise-rfi.csv',samples)
    # Do not average six standard errors: hands and seats share boards.
    blocks=defaultdict(dict)
    for d in read_csv(W.parent/'physical-live/deals.csv'):
        blocks[key(d)][int(d['block'])]=float(d['physical_gap'])-float(d['model_gap'])
    actual=unique(read_rows(PUBLIC/'deal-cases.csv',('adjusted_bb',)))
    members=[]
    for h,hand in product(('r3ffr12ff','fr3fr12ff'),('66','77','88')):
        k=h,hand,'call','fold'
        r=actual[k]
        model=np.array([float(board[k][f'seed_{s}']) for s in SEEDS])
        correction=np.array([blocks[k][i] for i in range(16)])
        assert abs(model.mean()+correction.mean()-float(r['adjusted_bb']))<1e-9
        members.append((r,model,correction))
    summary=[]
    for seat,hand in product(('ALL','UTG','HJ'),('all','66','77','88')):
        selected=[m for m in members if seat in ('ALL',m[0]['actor']) and hand in ('all',m[0]['hand'])]
        native=Estimate.sample(np.mean([x for _,x,_ in selected],axis=0))
        shift=Estimate.sample(np.mean([y for _,_,y in selected],axis=0))
        combined=native.combine(shift)
        lo,hi=combined.bounds()
        summary.append(dict(seat=seat,hand=hand,n=len(selected),mean_call=np.mean([float(r['p_a']) for r,_,_ in selected]),
            native=native.center,physical_minus_native=shift.center,adjusted=combined.center,low=lo,high=hi))
    write_csv(out/'noise-btn.csv',summary)
    frozen_test(out,members)
    print(summary[0])


if __name__=='__main__': run()
