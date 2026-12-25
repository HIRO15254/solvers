"""230: audit every PF update and publish the matched training and shadow traces."""
import csv
import io
import json

import numpy as np

from six_feedback import (LARGE, RAW, RESULTS, ROOT, STOP, check_turn, inputs, read_object,
                          sha, witness, write_changed)

BTN = 'raise-to:3/fold/fold/raise-to:12/fold/fold'
ACTIONS = ('fold', 'call', '4bet')


def normal(x):
    total=x.sum(-1,keepdims=True)
    return np.divide(x,total,where=total>0,out=np.full_like(x,1/3))


def load(src):
    ref=witness()
    records=[]
    parity={}
    done=False
    for line in src.read_bytes().splitlines(keepends=True):
        if not line.endswith(b'\n') and src!=RAW:
            break
        r=json.loads(line)
        if 'turn' in r:
            key=r['turn'],r['p']
            assert key not in parity
            parity[key]=check_turn(ref,r)
        elif 'iteration' in r:
            assert r['iteration']==5001+len(records) and len(r['rows'])==92
            records.append(r)
        else:
            assert r=={'complete':True} and len(records)==STOP-5000
            done=True
    if src==RAW:
        assert done and set(ref)==set(parity)
    assert records
    keys=('p','r','s','next_p','next_r','next_s','node','cf','mass','shadow','own')
    arrays={k:np.array([[v[k] for v in r['rows']] for r in records]) for k in keys}
    discounts=np.array([r['discount'] for r in records])
    audit=dict(historical_turns=len(parity),historical_error=max(parity.values()),
               shadow_replay_error=max(v['replay_error'] for v in records[0]['rows']))
    return arrays,discounts,audit


def verify(x,discounts,audit,prior):
    assert all(np.isfinite(v).all() for v in x.values())
    assert np.all(x['mass']>0)
    for key in ('p','r','s'):
        np.testing.assert_array_equal(x[key][1:],x['next_'+key][:-1])
    def check(k,a,b):
        audit[k]=float(abs(a-b).max())
        np.testing.assert_allclose(a,b,rtol=1e-13,atol=1e-14)
    check('node_error',(x['cf']*x['p']).sum(-1),x['node'])
    x['instant']=x['cf']-x['node'][...,None]
    total=x['r']+x['instant']
    pos,neg,avg=discounts.T[:,:,None,None]
    check('regret_error',total*np.where(total>0,pos,neg),x['next_r'])
    check('sum_error',x['s']+avg*x['own'][...,None]*x['p'],x['next_s'])
    for prefix in ('','next_'):
        check(prefix+'policy_error',normal(np.maximum(x[prefix+'r'],0)),x[prefix+'p'])
        x[prefix+'avg']=normal(x[prefix+'s'])
    for name,k in [('current','p'),('average','avg')]:
        check(name+'_5000_error',x[k][0][:,[2,1]],np.array([h[name] for h in prior]))
    x['delta']=x['next_r']-x['r']
    x['ev']=x['cf']/x['mass']
    x['holdout']=x['shadow']/x['mass']
    audit['zero_own']=int((x['own']==0).sum())
    audit['mass_ratio_max_abs_error']=float(abs(x['mass'][:,:,2]/x['mass'][:,:,1]-1).max())
    audit['sign_disagreements']=int(((gap(x['ev'])*gap(x['cf']))<0).sum())


def gap(x):
    return x[...,2]-x[...,1]


def movements(x):
    return x['next_p'][:,:,2]-x['p'][:,:,2]


def summarize(x,mask,weights):
    w=weights*mask
    w/=w.sum()
    train=gap(x['ev'])@w
    hold=gap(x['holdout'])@w
    move=movements(x)
    avg=x['next_avg'][-1,:,2]-x['avg'][0,:,2]
    def series(a):
        return dict(mean=float(a.mean()),negative=int((a<0).sum()),
                    blocks=[float(z.mean()) for z in np.array_split(a,min(8,len(a)))])
    action_diff=(x['ev']-x['holdout']).transpose(2,0,1)@w
    np.testing.assert_allclose(action_diff[2]-action_diff[1],train-hold,rtol=0,atol=1e-12)
    return dict(n=int(mask.sum()),weight=float(weights[mask].sum()),train=series(train),shadow=series(hold),
                train_mae=float(abs(gap(x['ev']).mean(0))@w),shadow_mae=float(abs(gap(x['holdout']).mean(0))@w),
                difference=series(train-hold),raise_difference=series(action_diff[2]),call_difference=series(action_diff[1]),
                current_net=float(move.sum(0)@w),avg_net=float(avg@w),
                current_abs=float(abs(move.sum(0))@w),avg_abs=float(abs(avg)@w),
                current_travel=float(abs(move).sum(0)@w),
                train_negative=int(((gap(x['ev']).mean(0)<0)&mask).sum()),
                shadow_negative=int(((gap(x['holdout']).mean(0)<0)&mask).sum()),
                down=int(((move.sum(0)<0)&mask).sum()),
                same_direction=int(((move.sum(0)*gap(x['ev']).mean(0)>0)&mask).sum()))


def hand_summary(x,i,h):
    m=movements(x)[:,i]
    path=np.r_[x['p'][0,i,2],x['next_p'][:,i,2]]
    last=x['next_s'][-1,i].sum()
    result=dict(history=h['history'],hand=h['hand'],weight=h['weight'],start_cc=h['mean_gap']['CC'],
                current=path[[0,-1]].tolist(),low=float(path.min()),high=float(path.max()),
                avg=[x['avg'][0,i,2],x['next_avg'][-1,i,2]],new_weight=float(1-x['s'][0,i].sum()/last),
                down=int((m<0).sum()),up=int((m>0).sum()),travel=float(abs(m).sum()),
                cf_gap_sum=float(gap(x['cf'])[:,i].sum()))
    for k in ['ev','holdout']:
        d=gap(x[k])[:,i]
        result[k]=dict(raise_ev=float(x[k][:,i,2].mean()),call_ev=float(x[k][:,i,1].mean()),
                       gap=float(d.mean()),negative=int((d<0).sum()),
                       blocks=[float(z.mean()) for z in np.array_split(d,min(8,len(d)))])
    for a in (2,1):
        result[ACTIONS[a]]=dict(start=x['r'][0,i,a],end=x['next_r'][-1,i,a],
                                instant=float(x['instant'][:,i,a].sum()),net=float(x['delta'][:,i,a].sum()))
    return result


def publish(x,prior,discounts,manifest,audit,complete):
    n=len(discounts)
    weights=np.array([h['weight'] for h in prior])
    masks=dict(all=np.ones(92,dtype=bool),mixed=np.array([h['status']=='mixed' for h in prior]),
               btn=np.array([h['history']==BTN for h in prior]))
    # Direct 3bets only: PF seats 0,1,2 already updated, 4,5 not yet updated.
    # Compare subgroups descriptively; their hands, sizes and positions differ.
    direct=np.array([not any(a.startswith('call:') for a in r['history'].split('/')) for r in prior])
    early=np.array([r['history'].split('/')[1:3]==['fold','fold'] for r in prior])
    masks.update(direct_btn_sb_bb=direct & early,direct_hj_co=direct & ~early)
    report=dict(complete=complete,source=manifest,first=5001,last=5000+n,unit='bb',
                contrast='4bet minus call; frozen 5000 weights; blocks chronological',
                shadow='same player turn; seed 23001; only 32 HU boards replaced, same historical control and 3+ values',
                audit=audit,groups={k:summarize(x,m,weights) for k,m in masks.items()},
                hands=[hand_summary(x,i,h) for i,h in enumerate(prior)])
    stream=io.StringIO()
    out=csv.writer(stream)
    keys=['ev','holdout','cf','mass','instant','r','next_r','delta','p','next_p','avg','next_avg']
    out.writerow(['iteration','history','hand','weight','own','node_cf','discount_positive','discount_nonpositive',
                  'avg_weight','gap','shadow_gap','cf_gap']+[f'{k}_{a}' for a in ACTIONS for k in keys])
    g,b,c=map(gap,(x['ev'],x['holdout'],x['cf']))
    for t in range(n):
        for i,h in enumerate(prior):
            out.writerow([5001+t,h['history'],h['hand'],h['weight'],x['own'][t,i],x['node'][t,i],*discounts[t],
                          g[t,i],b[t,i],c[t,i]]+[x[k][t,i,a] for a in range(3) for k in keys])
    payload=(json.dumps(report,indent=1,allow_nan=False)+'\n').encode()
    write_changed(LARGE/'public/six-feedback.csv',stream.getvalue().encode('utf-8-sig'))
    write_changed(LARGE/'public/six-feedback.json',payload)
    if complete:
        write_changed(RESULTS/'six-feedback.json',payload)
    print('through',5000+n,audit)
    print('all',report['groups']['all'])
    for h in report['hands']:
        if h['history']==BTN:
            print(h['hand'],h['ev']['gap'],h['holdout']['gap'],h['current'],h['avg'],h['down'],h['4bet'],h['call'])


def main():
    rows,_,identity=inputs()
    manifest=read_object(ROOT/'capture.json')
    assert all(manifest[k]==v for k,v in identity.items())
    old=RESULTS/'six-utg-factor.json'
    prior=read_object(old)['hands']
    for r,h in zip(rows,prior,strict=True):
        assert ('/'.join(r['query'][0]),r['hand'],r['weight'])==(h['history'],h['hand'],h['weight'])
    src=RAW if RAW.exists() else RAW.with_suffix('.partial')
    x,discounts,audit=load(src)
    verify(x,discounts,audit,prior)
    manifest.update(baseline=sha(old))
    if src==RAW:
        manifest.update(raw=sha(src))
    publish(x,prior,discounts,manifest,audit,src==RAW)


if __name__=='__main__':
    main()
