"""Recover individual PF updates from overlapping, undiscounted regret observations."""
import argparse
from pathlib import Path
from math import fsum
from id_windows import rows
from audit_training import trial, load, write, checksum, inputs


STEPS = (3, 4, 5)


def read(a):
    root = a.study/'study201'
    cases = {}
    for t in STEPS:
        name = f'dcfr-{t}'
        path = root/name
        if a.action == 'learn' and not (path/'trial.json').is_file():
            trial(a.binary,root,name,3,t,4,8,1,22037,2,'single',arm='base',threads=2,eval_seed=82401)
        r = load(path/'trial.json')
        if (r['steps'],r['window'],r['seed'],r['boards'],r['first'],r['arm'],r['binary']) != (t,2,22037,4,1,'base',checksum(a.binary)):
            raise ValueError('unmatched updates')
        if r['prefix'] != checksum(path/'prefix-1.json') or inputs(path)!=inputs(root/'bank'):
            raise ValueError('different game or classification')
        obs = {tuple(x['path']):x for x in rows(path/'training.jsonl.zst')}
        pf = {tuple(x['path']):x for x in load(path/'pf-all.json')['nodes']}
        cases[t] = obs, pf, {k:checksum(path/k) for k in ('trial.json','prefix-1.json','training.jsonl.zst','pf-all.json','frozen-tables.bin')}
    if any(len({v[2][k] for v in cases.values()})!=1 for k in ('prefix-1.json','frozen-tables.bin')):
        raise ValueError('prefix changed')
    return cases


def one_hand(cases, c, stats):
    obs = cases[3][0]
    regrets = {path:[0.]*len(row['actions']) for path,row in obs.items()}
    sums = {path:[0.]*len(row['actions']) for path,row in obs.items()}
    prior = {path:[0.]*len(row['actions']) for path,row in obs.items()}
    for t in range(1,6):
        current = {}
        for path,reg in regrets.items():
            mass = fsum(max(v,0) for v in reg)
            current[path] = [max(v,0)/mass if mass else 1/len(reg) for v in reg]
        for path,row in obs.items():
            src = cases[t if t>=3 else t+2][0][path]
            cumulative = src['all_regret'][c]
            if t<3:
                cumulative = [x-y for x,y in zip(cumulative,src['recent_regret'][c],strict=True)]
            delta = [x-y for x,y in zip(cumulative,prior[path],strict=True)]
            prior[path] = cumulative
            own = 1.
            for i,action in enumerate(path):
                ancestor=obs[path[:i]]
                if ancestor['actor']==row['actor']:
                    own *= current[path[:i]][ancestor['actions'].index(action)]
            if not own:
                stats['zeroOwn'] += 1
            weighted = fsum(p*x for p,x in zip(current[path],delta,strict=True))
            norm = max(1.,max(map(abs,delta)))
            stats['centerError'] = max(stats['centerError'],abs(weighted)/norm)
            for i,x in enumerate(delta):
                v = regrets[path][i]+x
                if v*regrets[path][i]<0:
                    stats['signChanges'] += 1
                stats['positive' if v>0 else 'nonpositive'] += 1
                power = t**(1.5 if v>0 else 1.)
                regrets[path][i] = v*power/(power+1)
                sums[path][i] += t*t*own*current[path][i]
            if t>=3:
                pf = cases[t][1][path]
                if (row['actions'],row['actor'])!=(pf['actions'],pf['actor']):
                    raise ValueError('row changed')
                total = fsum(sums[path])
                for pred,actual in zip(sums[path],pf['probabilities'][c],strict=True):
                    stats['probabilityError']=max(stats['probabilityError'],abs(pred/total-actual))
                for pred,actual in zip(regrets[path],src['dcfr'][c],strict=True):
                    stats['regretError']=max(stats['regretError'],abs(pred-actual)/max(1,abs(actual),norm))
                stats['verifiedRows'] += 1


def audit(a):
    cases=read(a)
    stats=dict(positive=0,nonpositive=0,signChanges=0,zeroOwn=0,verifiedRows=0,centerError=0.,probabilityError=0.,regretError=0.)
    for c in range(169):
        one_hand(cases,c,stats)
    print(stats)
    if min(stats.values())<0 or min(stats[k] for k in ('signChanges','zeroOwn','positive','nonpositive'))<=0:
        raise ValueError('coverage')
    if stats['verifiedRows']!=16*169*3 or max(stats[k] for k in ('centerError','probabilityError','regretError'))>1e-7:
        raise ValueError('update mismatch')
    out=dict(stats=stats,inputs=[v[2] for v in cases.values()])
    dest=a.records/'audit-discount.json'
    if a.action=='check':
        if load(dest)!=out:
            raise ValueError('receipt differs')
    else:
        write(dest,out)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('binary','study','records'):
        p.add_argument(name,type=Path)
    p.add_argument('action',choices=('learn','check'))
    audit(p.parse_args())
