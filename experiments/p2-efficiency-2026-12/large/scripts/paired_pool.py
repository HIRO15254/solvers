"""Compare two exported strategies within a single long run's time budget. No hidden shared coin."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean
from time import perf_counter

import numpy as np

from bank_replay import replay
from ensemble import mix
from long_bank import CASES,checksum,load,select,setup,strategies,write
from long_cross import FIELDS,measure,opener,rows
from policy_curve import prepare


KINDS=('linear','log')
DEPTHS=(81,241)


def logarithmic(left,right,dest):
    pf=load(left)
    p,u,_=prepare(pf)
    q,w,_=prepare(load(right))
    for node in pf['nodes']:
        k=tuple(node['path'])
        a=u[k][:,None]
        b=w[k][:,None]
        z=np.exp((a*np.log(p[k])+b*np.log(q[k]))/(a+b))
        node['probabilities']=(z/z.sum(axis=1,keepdims=True)).tolist()
    write(dest,pf)


def create(a,c,root):
    bank=a.study/'study152'/c/'bank'
    independent=load(bank/'trial.json')
    info=[]
    for n,depth in zip((150,151),DEPTHS,strict=True):
        folders=[a.study/f'study{n}'/c/g for g in 'ab']
        trials=[load(f/'trial.json') for f in folders]
        paths=[f/'pf-all.json' for f in folders]
        if (len({independent['seed'],*(t['seed'] for t in trials)})!=3 or any(t['steps']!=depth for t in trials) or
                any(trials[0][k]!=trials[1][k] for k in ('arm','threads','seats','first','boards','binary','eval_boards'))):
            raise ValueError('incompatible training trajectories')
        start=perf_counter()
        linear=root/f'{depth}-linear.json'
        if mix(*paths,linear):
            raise ValueError('empty realization')
        split=perf_counter()
        geo=root/f'{depth}-log.json'
        logarithmic(*paths,geo)
        end=perf_counter()
        p,u,_=prepare(load(paths[0]))
        q,w,_=prepare(load(paths[1]))
        x,m,_=prepare(load(linear))
        z=prepare(load(geo))[0]
        residual=odds=0.
        for k in p:
            target=u[k][:,None]*p[k]+w[k][:,None]*q[k]
            residual=max(residual,float(np.max(abs(2*m[k][:,None]*x[k]-target))))
            def ratio(v):
                return np.log(v[k]/v[k][:,:1])
            expected=(u[k][:,None]*ratio(p)+w[k][:,None]*ratio(q))/(u[k]+w[k])[:,None]
            odds=max(odds,float(abs(expected-ratio(z)).max()))
        if max(residual,odds)>1e-10:
            raise ValueError('invalid realization average or log odds')
        result=dict(steps=depth,seeds=[t['seed'] for t in trials],binary=trials[0]['binary'],inputs=[checksum(p) for p in paths],
                    threads=trials[0]['threads'],wall=[t['wall'] for t in trials],prefix=[t['prefix_seconds'] for t in trials],
                    train=[t['time']['seconds'] for t in trials],linear=checksum(linear),log=checksum(geo),
                    costs=dict(linear=split-start,log=end-split),realization_error=residual,odds_error=odds)
        info.append(result)
        print('POOL_TIME',c,depth,result['wall'],result['train'],result['prefix'],result['costs'],residual,odds,flush=True)
    early,late=info
    if any(early[k]!=late[k] for k in ('seeds','binary','threads')):
        raise ValueError('different learners')
    write(a.records/f'paired-pool-{c}.json',info)


def evaluate(a,c,root):
    game,_,_=setup(a.study,c)
    bank=a.study/'study152'/c/'bank'
    fp=a.records/f'long-bank-{c}.json'
    ref=load(fp)
    check=a.records/f'long-cross-{c}.json'
    controls=load(check)
    src=a.records/f'paired-pool-{c}.json'
    training=load(src)
    draw=ref['draw']
    profiles=strategies(a.study,c)
    files=[]
    for t in training:
        depth=t['steps']
        for i,g in enumerate('ab'):
            idx=list(profiles).index((depth-1,g,'following'))
            if ref['profiles'][idx]!=t['inputs'][i]:
                raise ValueError('not the original learners')
        for k in KINDS:
            p=root/f'{depth}-{k}.json'
            if checksum(p)!=t[k]:
                raise ValueError('wrong mixture')
            files.append(p)
    key=241-1,'a','following'
    anchor=list(profiles).index(key)
    files.append(profiles[key])
    if (ref['trial']!=checksum(bank/'trial.json') or controls['bank']!=checksum(fp) or checksum(files[-1])!=ref['profiles'][anchor]):
        raise ValueError('changed prices')
    if a.stage=='grade':
        write(root/'replay.json',replay(a.binary,a.cache,bank,root/'prices',files,seed=draw))
    prices=load(root/'replay.json')
    if (prices['binary']!=checksum(a.binary) or prices['eval_seed']!=draw or prices['eval_boards']!=ref['boards'] or
            prices['profiles']!=[checksum(p) for p in files] or any(prices['sha256'][k]!=v for k,v in ref['hashes'].items())):
        raise ValueError('changed evaluation')
    scores={(r['name'],r['seed']):r['eval'] for r in prices.pop('scores')}
    baseline=controls['matrix']['240']['240']
    for j in (0,1):
        prior=baseline['240']['following'][j]
        ev=scores['control4-all',draw+j]
        if (checksum(bank/f'control{anchor}-all-{draw+j}.jsonl.zst')!=checksum(root/'prices'/f'control4-all-{draw+j}.jsonl.zst') or
                prior['conv']!=ev['nash_conv']/game.seats or prior['held']!=ev['held_nash_conv']/game.seats):
            raise ValueError('replay mismatch')
    fixed=select(bank,game)
    paired={}
    for i,file in enumerate(files[:-1]):
        sample=[]
        for j in (draw,draw+1):
            name=f'control{i}-all'
            ev=scores[name,j]
            if len(ev['seats'])!=game.seats or abs(sum(s['gain'] for s in ev['seats'])-ev['nash_conv'])>1e-9:
                raise ValueError('incomplete seat gains')
            rfi={r['actor']:r for r in rows(root/'prices'/f'{name}-{j}.jsonl.zst') if r['actor'] in fixed and opener(r)}
            metric=measure(rfi,fixed)
            for s,m in metric['seat'].items():
                if any(m[k]!=baseline['240']['following'][0]['seat'][str(s)][k] for k in ('classes','weight')):
                    raise ValueError('wrong cohort')
            sample.append(dict(draw=j,conv=ev['nash_conv']/game.seats,held=ev['held_nash_conv']/game.seats,**metric))
        paired[file.stem]=sample
        print('POOL_GRADE',c,file.stem,[round(mean(r[f] for r in sample),7) for f in FIELDS],flush=True)
    write(a.records/f'paired-score-{c}.json',dict(case=c,ref=checksum(check),input=checksum(src),prices=prices,paired=paired))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('make','grade','saved'))
    p.add_argument('cases',nargs='+',choices=CASES)
    a=p.parse_args()
    for c in a.cases:
        root=a.study/'study156'/c
        if a.stage=='make':
            root.mkdir(parents=True)
            create(a,c,root)
        else:
            evaluate(a,c,root)
