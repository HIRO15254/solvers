"""At longer horizons compare inversions with sign-confirmed matching in linear time."""
from argparse import ArgumentParser
from itertools import combinations
from pathlib import Path
from time import perf_counter

import numpy as np

from action_inversions import COUNT
from bank_replay import replay
from ordered_report import validate
from ordered_train import inputs,load,write
from overlay_inversions import store,swap
from pure_horizon import ORDER,plan
from screen import checksum
from sync_report import rows
from transfer_scores import report


NEW=('overlay','sign')
MODES=('all','both',*NEW)


def match(p,x,y,slow=False):
    width=p.shape[1]
    q=p.copy()
    for a,b in combinations(range(width),2):
        favor_a=(x[:,a]>x[:,b])&(y[:,a]>y[:,b])
        favor_b=(x[:,b]>x[:,a])&(y[:,b]>y[:,a])
        left=p[:,b]*favor_a
        right=p[:,a]*favor_b
        u,v=COUNT@left,COUNT@right
        if not u or not v:
            continue
        scale=2*(width-1)*max(u,v)
        if slow:
            moves=np.outer(COUNT*left,COUNT*right)/scale
            shift=(moves.sum(axis=1)-moves.sum(axis=0))/COUNT
        else:
            shift=(v*left-u*right)/scale
        q[:,a]+=shift
        q[:,b]-=shift
    return q


def linear(doc,signals):
    nodes={tuple(r['path']):r for r in doc['nodes']}
    tasks=[]
    for key,v in signals.items():
        if len(v['actions'])>1 and all(nodes[key[:i]]['actor']!=v['actor'] for i in range(len(key))):
            tasks.append((nodes[key],v))
    checks=[]
    start=perf_counter()
    for node,v in tasks:
        p=np.array(node['probabilities'])
        tail=np.array(v['recent_regret'])
        early=np.array(v['all_regret'])-tail
        q=match(p,early,tail)
        node['probabilities']=q.tolist()
        checks.append((p,q,early,tail))
    elapsed=perf_counter()-start
    drift=error=moved=0.
    for p,q,x,y in checks:
        error=max(error,float(abs(q-match(p,x,y,slow=True)).max()))
        drift=max(drift,float(abs(COUNT@(p-q)).max()))
        moved+=float(COUNT@abs(p-q).sum(axis=1))/2
        if (not np.isfinite(q).all() or np.min(q/p)<.5-1e-10 or abs(q.sum(axis=1)-1).max()>1e-12 or
                any(np.min(((q-p)*w).sum(axis=1))<-1e-5 for w in (x,y))):
            raise ValueError('invalid probabilities or worse training actions')
    if error>1e-12 or drift>1e-10 or moved<=0:
        raise ValueError('incorrect linear exchange')
    return dict(seconds=elapsed,oracle=error,drift=drift,combos=moved,nodes=len(tasks))


def run(a):
    c=a.case
    src,dest,game,n,seed=plan(c)
    root=a.out/c
    root.mkdir(exist_ok=True,parents=True)
    bank=a.study/dest
    ref=a.records/f'pure-horizon-{c}.json'
    old=load(ref)
    if (old['bank']['eval_seed']!=seed or old['bank']['binary']!=checksum(a.binary) or
            old['bank']['seed']!=load(bank/'trial.json')['seed']):
        raise ValueError('different setup')
    training=[]
    fixed=[]
    files=[]
    for g,t in zip('ab',old['training'],strict=True):
        folder=a.study/src.format(g)
        cfg=load(folder/'trial.json')
        f=folder/'pf-all.json'
        log=folder/'training.jsonl.zst'
        base=a.study/f'study107/{c}/{g}-both.json'
        if (inputs(folder)!=inputs(bank) or not n==cfg['steps']==4*cfg['window'] or cfg['seed']!=t['seed'] or
                checksum(log)!=t['final'] or checksum(base)!=t['both']['after'] or checksum(f)!=t['pure']['source']):
            raise ValueError('strategy or window mismatch')
        fixed.append(f)
        meta=root/f'{g}.json'
        dests={k:root/f'{g}-{k}.json' for k in NEW}
        if a.task=='make':
            signals={tuple(v['path']):v for v in rows(log)}
            if any(sum(x.startswith('raise-to:') for x in path)>2 for path in signals):
                raise ValueError('wrong action set')
            rec=dict(seed=t['seed'],history=t['final'],steps=n)
            for k,transform in zip(NEW,(swap,linear),strict=True):
                doc=load(base)
                rec[k]=dict(transform(doc,signals),sha=store(doc,dests[k]))
            write(meta,rec)
            print('LONG_TRANSFER',c,g,[(k,rec[k]['nodes'],round(rec[k]['seconds']*1e3,4),round(rec[k]['combos'],4)) for k in NEW],flush=True)
        rec=load(meta)
        if (rec['seed']!=t['seed'] or rec['history']!=t['final'] or rec['overlay']['nodes']!=rec['sign']['nodes'] or
                any(rec[k]['sha']!=checksum(f) for k,f in dests.items())):
            raise ValueError('different candidate')
        training.append(rec)
        files.extend(dests.values())
    if a.task=='make':
        return
    if a.task=='grade':
        prices=replay(a.binary,a.cache,bank,root/'prices',files,seed=seed)
        write(root/'prices.json',prices)
    else:
        prices=load(root/'prices.json')
    if any(prices[k]!=old['bank'][k] for k in ('threads','sha256','binary','eval_boards','eval_seed')) or prices['profiles']!=[checksum(f) for f in files]:
        raise ValueError('different bank or profile order')
    z=report(root,game,prices,modes=NEW,prices_dir=root/'prices',fixed_paths=fixed)
    prices.pop('scores')
    for m in NEW:
        for r in z['paired'][m]:
            for v in (r,r['other']):
                v['seat']={str(s):w for s,w in v['seat'].items()}
    for key in ('paired','summary'):
        for m in MODES[:2]:
            z[key][m]=old[key][m]
    z.update(case=c,training=training,source=checksum(ref),bank=dict(prices,seed=old['bank']['seed']))
    validate(z,seed)
    write(a.records/f'long-exchange-{c}.json',z)
    for m in MODES:
        print('LONG_PRICE',c,m,[round(z['summary'][m][k],7) for k in ('conv','held','absolute','signed','bias','other_abs','other_bias')],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records','out'):
        p.add_argument(k,type=Path)
    p.add_argument('case',choices=ORDER)
    p.add_argument('task',choices=('make','grade','score'))
    run(p.parse_args())
