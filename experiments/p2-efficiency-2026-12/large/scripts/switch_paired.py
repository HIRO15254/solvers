"""Independent fixed-panel comparison of actual final decisions.

For each opponent strategy freeze all prefix decisions, including the caller's.
Only swap the last call/fold strategy. Estimates are *not* exploitability.
The same physical deals price both policies. Independent batches are generated
per opponent, history and replication. SE includes mass and payoff uncertainty.
"""
from pathlib import Path
import json
import subprocess
import sys
from itertools import combinations
from switch_archive import Archive, JAM, PUBLIC, jc, jt, np, own_reach
from switch_physical import save


def exchanges(root, opponent, t, refs, layout, n, seed):
    if opponent=='base':
        nodes,_=layout.profile(7500,True)
    else:
        raw=np.fromfile(root/opponent/f'avg-{t}.f64','<f8')
        assert raw.size==layout.size
        nodes={}
        for h,(path,menu) in layout.path.items():
            i=layout.start[h];nodes[h]=path,menu,raw[i:i+len(menu)*169].reshape(169,-1)
    requests=[];scale=[];costs=[]
    for i,(h,hand) in enumerate(refs):
        c=jc.CLASSES.index(hand)
        _,cost,pot,tie,v,folds=jc.site(nodes,layout.actors,h)
        scale.append(1000*jc.N[c]/1326*own_reach(nodes,layout.actors,h,c));costs.append(cost)
        requests.append(dict(hero=c,pot=pot,tie=tie,ranges=np.vstack((v,folds)).tolist(),seed=seed+i,samples=n))
    raw=subprocess.check_output([str(JAM/'jam_reference.exe')],input=''.join(json.dumps(r)+'\n' for r in requests),text=True)
    out=[]
    for line,cost,prior in zip(raw.splitlines(),costs,scale,strict=True):
        k,blocks=json.loads(line);den,num=np.array(blocks).T
        assert len(den)==32 and den.sum()>0
        out.append((num-cost*den)*k*prior/(n/32))
    return np.array(out)


def main(root):
    layout=Archive();refs=[(r['history'],r['hand']) for r in jt.load(PUBLIC/'switch-archive-matched.csv') if int(r['iteration'])==7500]
    assert len(refs)==64
    selected={r['history'] for r in jt.load(PUBLIC/'switch-priority.csv') if int(r['rank'])<=48}
    top=np.array([h in selected for h,_ in refs]);rows=[];n=1024000
    for t in (7625,7750,8000):
        policy={}
        for a in 'ABC':
            path=root/a/f'physical-{t}.csv'
            if not path.exists():continue
            r=jt.load(path);assert [(x['history'],x['hand']) for x in r]==refs
            policy[a]=np.array([float(x['call']) for x in r])
        if len(policy)<2:continue
        for o in ('base',*policy):
            if o!='base' and t!=8000:continue
            # A common frozen-7500 draw makes the three horizons comparable.
            seed=71123400+1000*('base','A','B','C').index(o)
            cache=root/o/f'paired-{7500 if o=="base" else t}-{seed}-{n}.npy'
            if not cache.exists():
                blocks=exchanges(root,o,t,refs,layout,n,seed)
                tmp=cache.with_suffix('.tmp')
                with tmp.open('wb') as f:np.save(f,blocks)
                tmp.replace(cache)
            blocks=np.load(cache,allow_pickle=False)
            for a,b in combinations(policy,2):
                for label,mask in [('all',np.ones(len(refs),bool)),('selected',top),('other',~top)]:
                    delta=(policy[b]-policy[a])[mask]
                    values=delta@blocks[mask];mean=values.mean();se=values.std(ddof=1)/np.sqrt(values.size)
                    rows.append(dict(t=t,opponents=o,change=b+'-'+a,panel=label,hands=int(mask.sum()),
                        gain_bb_per_1k=mean,mc_se=se,lo=mean-2.04*se,hi=mean+2.04*se,
                        call_shift_abs_pp=100*np.abs(delta).mean(),samples=n,seed=seed))
            save(root/'paired.csv',rows)
            print('PAIRED',t,o,[(r['change'],round(float(r['gain_bb_per_1k']),6),round(float(r['mc_se']),6)) for r in rows if r['panel']=='all' and r['opponents']==o and r['t']==t],flush=True)


if __name__=='__main__':main(Path(sys.argv[1]))
