"""231: fork 219 at 5000 with 223's seat streams; compare with the actual 230 trace."""
import argparse
import csv
import io
import json
import os
from pathlib import Path
import subprocess
import time

import numpy as np

from six_feedback import (LARGE, RAW as SHARED, RESULTS, STATE, STOP, check_turn, inputs,
                          read_object, sha, witness, write_changed)
from six_feedback_report import ACTIONS, BTN, gap, hand_summary, load, summarize, verify

ROOT = LARGE/'study231'
RAW = ROOT/'trace.jsonl'
PART = RAW.with_suffix('.partial')
NAME = 'six-seat-feedback'


def collect(exe, request, identity):
    ROOT.mkdir(parents=True, exist_ok=True)
    assert not RAW.exists() and not PART.exists(), 'preserve existing capture'
    cache=Path(os.environ['LOCALAPPDATA'])/'solvers'
    for line in (LARGE/'study219/payload.sha256').read_text().splitlines():
        digest,name=line.split()
        if name.startswith('cache/'):
            assert sha(cache/name.removeprefix('cache/'))==digest
    assert sha(STATE)==identity['checkpoint']
    manifest=dict(identity,binary=sha(exe),seeds=[0,22201,22202,22203,22204,22205],holdout=23001)
    write_changed(ROOT/'capture.json',json.dumps(manifest,indent=1).encode())
    print('verified checkpoint, cache, cohort and shared trace',flush=True)
    start=time.monotonic()
    ref=witness()
    t=5000
    done=False
    with subprocess.Popen([exe,STATE,cache],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                          creationflags=getattr(subprocess,'BELOW_NORMAL_PRIORITY_CLASS',0)) as proc:
        try:
            proc.stdin.write(request)
            proc.stdin.close()
            with PART.open('xb') as target:
                for j,line in enumerate(proc.stdout):
                    r=json.loads(line)
                    if j==0:
                        assert (r['turn'],r['p'])==(5001,0) and check_turn(ref,r)==0
                    elif 'iteration' in r:
                        t+=1
                        assert t==r['iteration'] and len(r['rows'])==92 and not done
                    else:
                        assert r=={'complete':True} and t==STOP and not done
                        done=True
                    target.write(line)
                    target.flush()
                    if 'iteration' in r and (t==5001 or (t-5000)%8==0):
                        print('recorded',t,'elapsed',round(time.monotonic()-start,1),flush=True)
                        if t<STOP:
                            yield PART
            assert proc.wait()==0 and done
        finally:
            if proc.poll() is None:
                proc.terminate()
    PART.replace(RAW)
    yield RAW


def decode(path,shared,discounts,prior):
    with path.open('rb') as src:
        first=json.loads(next(src))
        assert (first['turn'],first['p'])==(5001,0)
        audit=dict(btn_error=check_turn(witness(),first))
        records=[json.loads(line) for line in src if line.endswith(b'\n')]
    if path==RAW:
        assert records.pop()=={'complete':True} and len(records)==STOP-5000
    n=len(records)
    assert [r['iteration'] for r in records]==list(range(5001,5001+n))
    np.testing.assert_array_equal(discounts[:n],[r['discount'] for r in records])
    keys=('p','r','s','next_p','next_r','next_s','node','cf','mass','shadow','own','bridge')
    x={k:np.array([[v[k] for v in r['rows']] for r in records]) for k in keys}
    for k in ('p','r','s','own'):
        np.testing.assert_array_equal(x[k][0],shared[k][0])
    audit['shadow_replay_error']=max(v['replay_error'] for v in records[0]['rows'])
    assert audit['shadow_replay_error']<1e-8 and audit['btn_error']==0
    verify(x,discounts[:n],audit,prior)
    x['bridge_ev']=x['bridge']/x['mass']
    return x,audit


def paired(a,b,mask,weights):
    w=weights*mask
    w/=w.sum()
    def stats(y):
        v=y@w
        return dict(mean=float(v.mean()),blocks8=[float(v[j:j+8].mean()) for j in range(0,len(v),8)])
    train=gap(b['ev'])-gap(a['ev'])
    hold=gap(b['holdout'])-gap(a['holdout'])
    panel=gap(b['ev'])-gap(b['bridge_ev'])
    path=gap(b['bridge_ev'])-gap(a['ev'])
    np.testing.assert_allclose(train,panel+path,atol=1e-13,rtol=0)
    # Same t, same two panel seeds. This component includes the different regression histories.
    def arm(x):
        g=gap(x['ev'])
        h=gap(x['holdout'])
        return dict(summarize(x,mask,weights),
                    mismatch_mae=float(abs((g-h).mean(0))@w),
                    holdout_mae_last_half=float(abs(h[len(h)//2:].mean(0))@w))
    return dict(shared=arm(a),separate=arm(b),
                train_change=stats(train),holdout_change=stats(hold),mismatch_change=stats(train-hold),
                bridge=stats(gap(b['bridge_ev'])),utg_panel_change=stats(panel),
                same_panel_path_change=stats(path),same_panel_mismatch_change=stats(path-hold),
                holdout_improved=int(((abs(gap(b['holdout']).mean(0))<abs(gap(a['holdout']).mean(0)))&mask).sum()))


def publish(path,shared,discounts,prior,identity):
    source=read_object(ROOT/'capture.json')
    assert all(source[k]==v for k,v in identity.items())
    b,audit=decode(path,shared,discounts,prior)
    n=len(b['ev'])
    a={k:v[:n] for k,v in shared.items()}
    weights=np.array([h['weight'] for h in prior])
    direct=np.array(['call:' not in h['history'] for h in prior])
    early=np.array([h['history'].startswith('raise-to:3/fold/fold/') for h in prior])
    masks=dict(all=np.ones(len(prior),dtype=bool),mixed=np.array([h['status']=='mixed' for h in prior]),
               btn=np.array([h['history']==BTN for h in prior]),direct_btn_sb_bb=direct & early,direct_hj_co=direct & ~early)
    assert [int(m.sum()) for m in masks.values()]==[92,81,4,25,11]
    groups={k:paired(a,b,mask,weights) for k,mask in masks.items()}
    if path==RAW:
        source['raw']=sha(path)
        ref=read_object(RESULTS/'six-feedback.json')['groups']
        for k,g in groups.items():
            for metric in ('train','shadow','difference','call_difference','raise_difference'):
                np.testing.assert_allclose(g['shared'][metric]['mean'],ref[k][metric]['mean'],atol=1e-12,rtol=0)
    hands=[]
    for i,h in enumerate(prior):
        hands.append(dict(history=h['history'],hand=h['hand'],weight=h['weight'],
                          shared=hand_summary(a,i,h),separate=hand_summary(b,i,h),
                          bridge_gap=float(gap(b['bridge_ev'][:,i]).mean())))
    report=dict(complete=path==RAW,first=5001,last=5000+n,source=source,audit=audit,groups=groups,hands=hands,
                unit='bb',contrast='4bet minus Call; changes separate minus shared; frozen 5000 weights',
                bridge='separate UTG before update, repriced with shared training seed 0; not used in updates',
                shadow='same seed 23001 in both runs; 32 new HU boards per sweep; not used in updates')
    stream=io.StringIO()
    out=csv.writer(stream)
    keys=('ev','holdout','cf','mass','instant','r','next_r','delta','p','next_p','avg','next_avg')
    out.writerow(['iteration','history','hand','weight','arm','own','node_cf','gap','shadow_gap','bridge_gap',
                  'bridge_4bet','bridge_call','discount_positive','discount_nonpositive','avg_weight']+
                 [f'{k}_{act}' for act in ACTIONS for k in keys])
    for label,x in [('shared',a),('separate',b)]:
        bridge=x.get('bridge_ev',x['ev'])
        train,hold,replay=map(gap,(x['ev'],x['holdout'],bridge))
        for t in range(n):
            for i,h in enumerate(prior):
                out.writerow([5001+t,h['history'],h['hand'],weights[i],label,x['own'][t,i],x['node'][t,i],
                              train[t,i],hold[t,i],replay[t,i],bridge[t,i,2],bridge[t,i,1],*discounts[t]]+
                             [x[k][t,i,j] for j in range(3) for k in keys])
    payload=(json.dumps(report,indent=1,allow_nan=False)+'\n').encode()
    write_changed(LARGE/'public'/f'{NAME}.csv',stream.getvalue().encode('utf-8-sig'))
    write_changed(LARGE/'public'/f'{NAME}.json',payload)
    if path==RAW:
        write_changed(RESULTS/f'{NAME}.json',payload)
    g=groups['all']
    print('published',5000+n,[(label,*(round(g[label][k]['mean'],5) for k in ('train','shadow','difference')),
                               round(g[label]['shadow_mae'],5)) for label in ('shared','separate')],flush=True)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--exe',type=Path,help='capture once; omit to regrade')
    args=parser.parse_args()
    rows,request,identity=inputs()
    prior_file=RESULTS/'six-utg-factor.json'
    prior=read_object(prior_file)['hands']
    for h,r in zip(prior,rows,strict=True):
        assert (h['history'],h['hand'],h['weight'])==('/'.join(r['query'][0]),r['hand'],r['weight'])
    ref=read_object(RESULTS/'six-feedback.json')['source']
    identity.update(baseline=sha(prior_file),stop=STOP)
    assert all(ref[k]==v for k,v in identity.items()) and ref['raw']==sha(SHARED)
    identity['shared_raw']=ref['raw']
    shared,discounts,audit=load(SHARED)
    verify(shared,discounts,audit,prior)
    for path in collect(args.exe,request,identity) if args.exe else [RAW]:
        publish(path,shared,discounts,prior,identity)


if __name__=='__main__':
    main()
