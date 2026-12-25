"""Single-node regret replay, NOT a solve: freeze all counterfactual action values
(up to a common translation), prior own reach and downstream policies on the
observed 7,500-step trajectory. Evaluate an isolated probability transfer only.
"""
import csv
import numpy as np
from beta_panel import ARMS, PUBLIC, ROOT, WORK, save
from residual_gauge import COMBOS, CLASS, HANDS, SEEDS, T95, read_csv
from window_weights import Tree

DATES=(250,500,1000,2500,5000,6000,7000,7500)
SEATS=('UTG','HJ','CO','BTN')
PAIRS=('66','77','88')


def rm(r):
    pos=np.maximum(r,0.)
    z=pos.sum(-1,keepdims=True)
    return np.divide(pos,z,out=np.full_like(pos,1/r.shape[-1]),where=z>0)


def history():
    # Recover undiscounted increments instead of differencing conditional EVs:
    # folded-card weights can differ between terminal actions.
    folder=ROOT.parent/'rfi-attribution'
    saved=[]
    for span in ('1-4998','4999-7500'):
        with np.load(folder/f'focus-rfi-{span}.npz') as chunk:
            saved.append(chunk['regret'])
    rfi=np.concatenate(saved,axis=0).reshape(7500,4*169,2)
    del saved
    btn=np.empty((7500,3,3)); baseline=np.empty_like(btn)
    with (PUBLIC/'path-hands.csv').open() as f:
        n=0
        for r in csv.DictReader(f):
            if r['actor']!='UTG':continue
            i=int(r['iteration'])-1; j=PAIRS.index(r['hand'])
            assert n==i*3+j
            for k,action in enumerate(('fold','call','raise4')):
                btn[i,j,k]=float(r['regret_'+action+'_raw'])
                baseline[i,j,k]=float(r['average_'+action])
            n+=1
    assert n==22500
    return rfi,btn,baseline


def replay(record,own):
    # Vectorize all choices of beta but propagate time in chronological order.
    betas=np.array(list(ARMS.values()))[:,None,None]
    out={}; sums=np.zeros((len(betas),*record.shape[1:])); regret=np.zeros_like(sums)
    prev=np.zeros_like(record[0]); err=0.
    for t,after in enumerate(record,1):
        pos=t**1.5/(t**1.5+1)
        orig=after/np.where(after>0,pos,t/(t+1))-prev
        prev=after
        # Recenter at each hypothetical strategy, not the historical one.
        p=rm(regret)
        step=orig-(p*orig).sum(-1,keepdims=True)
        regret+=step
        neg=t**betas
        regret*=np.where(regret>0,pos,neg/(neg+1))
        sums+=t*t*(own[t-1,:,None] if own is not None else 1.)*p
        err=max(err,float(abs(rm(regret[0])-rm(after)).max()))
        if t in DATES:out[t]=rm(sums)
    assert err<1e-7,err
    print('Native current strategy: max error',err)
    return out


def full_menu(probs,deals):
    # A Call/Fold swap ignores probability transferred to a 4bet. The saved
    # eight model panels cover all three actions; no physical 4bet adjustment
    # is available for these hands. Never mix the two judges in a gain.
    tree=Tree(PUBLIC)
    slots=np.stack([tree.row('r3ffr12ff',CLASS[h]) for h in PAIRS])
    assert tree.nodes['r3ffr12ff'][3]==('fold','call','raise to 36')
    tape=np.memmap(ROOT.parent/'idall/panels.bin',mode='r',
                   dtype=[('slot','<u4'),('ev','<f4'),('p','<f8')]).reshape(9,-1)
    block=tape[:,np.searchsorted(tape[0]['slot'],slots)]
    assert np.all(block['slot']==slots)
    np.testing.assert_allclose(block[0]['p'],probs[0],atol=1e-11,rtol=0)
    ev=block[1:]['ev'].astype(float)
    ev-=ev[:,:,:1]
    np.testing.assert_allclose(ev[:,:,1].mean(0),[float(deals[h]['archived_bb']) for h in PAIRS],atol=1e-10,rtol=0)
    rows=[]
    for beta,policy in zip(ARMS.values(),probs):
        contribution=ev*(policy-probs[0])
        gain=contribution.sum(-1)
        for i,h in enumerate((*PAIRS,'all')):
            x=gain[:,i] if h!='all' else gain.mean(1)
            half=T95*x.std(ddof=1)/len(x)**.5
            vs_fold=ev[:,i].mean(0) if h!='all' else ev.mean((0,1))
            parts=contribution[:,i].mean(0) if h!='all' else contribution.mean((0,1))
            rows.append(dict(beta=beta,hand=h,model_call_fold=vs_fold[1],model_raise_fold=vs_fold[2],
                             call_component=parts[1],raise_component=parts[2],gain_bb=x.mean(),
                             low=x.mean()-half,high=x.mean()+half))
    save(WORK/'beta-replay-full.csv',rows)
    for r in rows:
        if r['hand'] in ('88','all'):print(r)
 
 
def run():
    WORK.mkdir(exist_ok=True,parents=True)
    rfi,btn,baseline=history()
    own=np.empty((7500,3));own[0]=.5
    own[1:]=rm(rfi[:-1,[CLASS[h] for h in PAIRS]])[:,:,1]
    observed=replay(btn,own)
    deals={r['hand']:r for r in read_csv(PUBLIC/'deal-cases.csv') if r['history']=='r3ffr12ff'
           and r['a']=='call' and r['b']=='fold'}
    hands=[]
    for t,probs in observed.items():
        np.testing.assert_allclose(probs[0],baseline[t-1],rtol=0,atol=1e-9)
        for beta,policy in zip(ARMS.values(),probs):
            for h,base,(f,c,r) in zip(PAIRS,probs[0],policy):
                swap=(1-base[2])*c/(c+f)
                gap=float(deals[h]['adjusted_bb'])
                hands.append(dict(t=t,beta=beta,hand=h,fold=f,call=c,raise36=r,native_call=base[1],
                                  swap_call=swap,call_fold_7500=gap,swap_gain_at_frozen_7500=(swap-base[1])*gap))
    save(WORK/'beta-replay-btn.csv',hands)
    full_menu(observed[7500],deals)
    effects=[]; ranges=[]
    pairs=read_csv(PUBLIC/'id-5000-7500-paired.csv')
    assert len(pairs)==676
    ordered=sorted(pairs,key=lambda r:(SEATS.index(r['seat']),CLASS[r['hand']]))
    fixed=np.array([float(r['weight5000']) if r['ID5000']=='1' else 0. for r in ordered])
    assert np.count_nonzero(fixed)==36
    old={(r['seat'],r['hand']):r for r in read_csv(PUBLIC/'id-5000-replay.csv')}
    for t,probs in replay(rfi,None).items():
        if t in (5000,7500):
            # Archived percentages are rounded to five decimal places.
            np.testing.assert_array_equal(np.round(probs[0,:,1]*100,5),[float(r[f'open_{t}_pct']) for r in ordered])
            if t==7500:
                raw=np.fromfile(ROOT.parent/'jam/profile-sums.f64',dtype='<f8',count=676*2).reshape(-1,2)
                np.testing.assert_allclose(probs[0],rm(raw),atol=1e-11,rtol=0)
            values=np.array([[float(old[r['seat'],r['hand']][f'seed_{s}_bb'] if t==5000
                                    else r[f'7500_seed_{s}_bb']) for s in SEEDS] for r in ordered])
        for beta,policy in zip(ARMS.values(),probs):
            for j,(a,b) in enumerate(zip(probs[0,:,1],policy[:,1])):
                ranges.append(dict(t=t,beta=beta,seat=SEATS[j//169],hand=HANDS[j%169],native_open=a,open=b))
            if t not in (5000,7500):continue
            delta=policy[:,1]-probs[0,:,1]
            for cohort,w in [('all',np.tile(COMBOS,4)),('fixed5000',fixed)]:
                w=w/w.sum()
                gain=(w*delta)@values
                half=T95*gain.std(ddof=1)/len(gain)**.5
                effects.append(dict(t=t,beta=beta,cohort=cohort,open_shift_pp=100*w@delta,abs_shift_pp=100*w@abs(delta),
                                    swap_gain_bb=gain.mean(),low=gain.mean()-half,high=gain.mean()+half))
    save(WORK/'beta-replay-rfi.csv',effects)
    save(WORK/'beta-replay-ranges.csv',ranges)
    for r in effects:
        if r['beta']!=1:print(r)
    for r in hands:
        if r['t']==7500:print(r['beta'],r['hand'],round(r['call'],5),round(r['raise36'],5))


if __name__=='__main__':run()
