"""Publish paired 4bet minus call estimates for the fixed and still-mixed UTG hands."""
import csv
import io
import json

import numpy as np

from six_utg_factor import (ROOT, LARGE, RESULTS, ARMS, SEEDS, archived_utg, arms, decode,
                            inputs, raw, read_object, sha, write_changed)
from six_variance import describe


def evaluate(values, weights):
    # [board sample, arm, query, action], not 92 independent observations.
    w = weights/weights.sum()
    gaps = values[...,0] - values[...,1]
    stats = {}
    means = gaps.mean(axis=0)
    panel_mae = abs(gaps) @ w
    for a,name in enumerate(ARMS):
        y = means[a]
        stats[name] = dict(signed=describe(gaps[:,a]@w),mae=float(abs(y)@w),
                           positive=int((y>0).sum()),positive_weight=float((y>0)@w),
                           within_point_one=float((abs(y)<=.1)@w),
                           per_panel_mae=describe(panel_mae[:,a]),
                           lower_panels=int((panel_mae[:,a]<panel_mae[:,0]).sum()))
        if len(gaps)>1:
            loo = abs((gaps.sum(axis=0)-gaps)/(len(gaps)-1)) @ w
            stats[name]['loo_lower']=int((loo[:,a]<loo[:,0]).sum())
    aa,ca,ac,cc = values.transpose(1,0,2,3)
    effects = {'CA-AA':ca-aa,'AC-AA':ac-aa,'CC-AA':cc-aa,
               'PF':((ca-aa)+(cc-ac))/2, 'HU':((ac-aa)+(cc-ca))/2,
               'interaction':(cc-ca)-(ac-aa)}
    np.testing.assert_allclose(effects['PF']+effects['HU'],cc-aa,rtol=0,atol=1e-12)
    paired={}
    for label,x in effects.items():
        a,b = x.transpose(2,0,1)@w
        paired[label]=dict(gap=describe(a-b),raise_change=describe(a),call_change=describe(b))
    return dict(n=len(w),weight=float(weights.sum()),arms=stats,paired=paired)


def publish(rows,manifest,seeds,values,policy,own):
    weights=np.array([r['weight'] for r in rows])
    cur=policy['C']
    defined=np.isfinite(values).all(axis=(0,1,3))
    live=defined & (own['C']>0)
    mixed=live & (cur.min(axis=1)>=.1) & (cur.max(axis=1)<=.9)
    direct=np.array([not any(a.startswith('call:') for a in r['query'][0]) for r in rows])
    masks=dict(fixed=defined,reachable=live,common=mixed,left_band=live & ~mixed,
               direct=live & direct,common_direct=mixed & direct,flat=live & ~direct)
    report=dict(complete=seeds==SEEDS[1:],source=manifest,study=219,iteration=5000,unit='bb',
                difference='4bet minus call',boards_per_seed=1024,seeds=seeds,
                arms='PF then HU: A=average, C=current; three-way table fixed',
                weight='frozen 5000 average combos x own reach x other seat reach product x p_raise x p_call',
                selected=len(rows),undefined=int((~defined).sum()),own_zero=int((defined & ~live).sum()),
                current_mixed=int(mixed.sum()),total_weight=float(weights.sum()),groups={})
    for label,mask in masks.items():
        if mask.any():
            report['groups'][label]=evaluate(values[:,:,mask],weights[mask])
    if report['complete']:
        prior=read_object(RESULTS/'six-pair-boards.json')['additional_utg']['samples']['4bet-call']
        gap=values[:,0,:,0]-values[:,0,:,1]
        np.testing.assert_allclose(gap@(weights/weights.sum()),prior['means'],atol=1e-12,rtol=0)
        report['AA_full']=dict(n=len(weights),mae=float(abs(gap.mean(0))@weights/weights.sum()),
                               signed=describe(gap@(weights/weights.sum())))
    stream=io.StringIO()
    writer=csv.writer(stream)
    writer.writerow(['history','hand','raise_to','weight','status','current_own_reach',
                     'avg_4bet','avg_call','current_4bet','current_call']+
                    [f'{arm}_{what}' for arm in ARMS for what in ['raise_ev','call_ev','gap','gap_t95_low','gap_t95_high']]+
                    [f'{arm}_{s}' for arm in ARMS for s in seeds])
    by_hand=[]
    for i,row in enumerate(rows):
        status='mixed' if mixed[i] else 'left_band' if live[i] else 'own_zero' if defined[i] else 'undefined'
        base=['/'.join(row['query'][0]),row['hand'],row['raise_to'],weights[i],status,own['C'][i],*policy['A'][i],*cur[i]]
        hands=[]
        samples=[]
        for j in range(4):
            x=values[:,j,i]
            if not np.isfinite(x).all():
                hands.extend([None]*5)
                samples.extend([None]*len(x))
                continue
            d=x[:,0]-x[:,1]
            hands.extend([*x.mean(0),d.mean(),*describe(d).get('t95',[None,None])])
            samples.extend(d)
        writer.writerow(base+hands+samples)
        by_hand.append(dict(history=base[0],hand=row['hand'],status=status,weight=weights[i],
                            current_own_reach=own['C'][i],average=policy['A'][i].tolist(),current=cur[i].tolist(),
                            mean_gap=dict(zip(ARMS,hands[2::5],strict=True))))
    report['hands']=by_hand
    filename='six-utg-factor.json'
    payload=(json.dumps(report,indent=1,allow_nan=False)+'\n').encode()
    write_changed(LARGE/'public/six-utg-factor.csv',stream.getvalue().encode('utf-8-sig'))
    write_changed(LARGE/'public'/filename,payload)
    if report['complete']:
        write_changed(RESULTS/filename,payload)
    print('independent samples',len(seeds),'unpriced',report['undefined'],'zero own reach',report['own_zero'])
    for key,g in report['groups'].items():
        print(key,g['n'],'mean/MAE',[(a,round(v['signed']['mean'],4),round(v['mae'],4)) for a,v in g['arms'].items()])


def main():
    rows,_,identity=inputs()
    manifest=read_object(ROOT/'capture.json')
    assert all(manifest[k]==v for k,v in identity.items())
    ref=archived_utg(rows,manifest['checkpoint'])
    seeds=[s for s in SEEDS if raw(s).is_file()]
    assert seeds==SEEDS[:len(seeds)] and len(seeds)>=2
    policy={}
    own={}
    data=[]
    manifest['panels']={}
    for j,seed in enumerate(seeds):
        manifest['panels'][str(seed)]=sha(raw(seed))
        panel={'AA':ref[j]}
        for line,arm in zip(raw(seed).read_bytes().splitlines(),arms(seed),strict=True):
            ev,p,r=decode(line,seed,arm)
            if arm=='AA':
                err=float(abs(ev-ref[j]).max())
                assert err<1e-9
                manifest[f'parity_{seed}']=err
            first=arm[0]
            np.testing.assert_array_equal(policy.setdefault(first,p),p)
            np.testing.assert_array_equal(own.setdefault(first,r),r)
            panel[arm]=ev
        if seed:
            data.append([panel[arm] for arm in ARMS])
    np.testing.assert_allclose(policy['A'],[[r['p_raise'],r['p_call']] for r in rows],atol=1/65535,rtol=0)
    values=np.array(data)
    finite=np.isfinite(values).all(axis=-1)
    assert finite[:,[0,2]].all() and (finite[:,[1,3]]==finite[0,1,:]).all()
    publish(rows,manifest,seeds[1:],values,policy,own)


if __name__=='__main__':
    main()
