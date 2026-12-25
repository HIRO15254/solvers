"""Compare matched PF policies without using their own HU or their own hand selection to rank them."""
from argparse import ArgumentParser
import json
from math import fsum, isclose
from pathlib import Path

from audit_training import ARMS, SEEDS, HORIZONS, EVAL, checksum, inputs, load, write
from bank_replay import replay
from id_windows import CLASSES, COMBOS, gap, rfi, stats


FRESH = 82230
CUTS = (10, 25, 40)
SCENARIOS = ('recent-recent', 'all-recent', 'recent-all', 'all-all')


def root(path):
    n = next(v for v in load(path)['nodes'] if not v['path'])
    if n['actor'] != 0 or n['actions'] != ['fold','raise-to:3'] or len(n['probabilities']) != 169:
        raise ValueError('not the BTN opening decision')
    return [p for _,p in n['probabilities']]


def freeze(p, keys):
    return [(j, COMBOS[j]*p[j]*(1-p[j])) for j in keys]


def subset(p, level):
    return [j for j,x in enumerate(p) if level/100<=x<=1-level/100]


def get_row(file):
    data = rfi(file)
    if set(data) != {0} or data[0]['path'] or data[0]['actions'] != ['fold','raise-to:3']:
        raise ValueError('unexpected nonblind RFI')
    return data[0]


def metrics(prices, p, fixed):
    if not fixed:
        return None
    hands = [dict(w=w,v=prices[j],x=p[j]) for j,w in fixed]
    out = stats(hands,lambda h:h['v'])
    loss = fsum(h['w']*(max(0.,h['v'])-h['x']*h['v']) for h in hands) / fsum(h['w'] for h in hands)
    return dict(**out, n=len(fixed), mixed=sum(.1<=h['x']<=.9 for h in hands), loss=loss,
                pos=sum(h['v']>0 for h in hands))


def price(path, vector, record, cohorts):
    ev = record['eval']
    row = get_row(path)
    if (max(abs(x[1]-y) for x,y in zip(row['probabilities'],vector,strict=True))>1e-12
            or min(row['reach'])<=0 or len(ev['seats'])!=3 or not isclose(fsum(s['gain'] for s in ev['seats']),ev['nash_conv'],abs_tol=1e-9)):
        raise ValueError('wrong profile or totals')
    values = [gap(v) for v in row['ev']]
    if len(values)!=169:
        raise ValueError('incomplete prices')
    result = {k:metrics(values,vector,group) for k,group in cohorts.items()}
    all_loss = fsum(w*(max(0.,v)-p*v) for w,p,v in zip(COMBOS,vector,values,strict=True))/1326
    return dict(hash=checksum(path),draw=record['seed'],conv=ev['nash_conv']/3,held=ev['held_nash_conv']/3,
                gains=[s['gain'] for s in ev['seats']],worst=max(s['gain'] for s in ev['seats']),
                allLoss=all_loss,cohorts=result,ev=values)


def training(home, t, groups):
    path=home/'training.jsonl.zst'
    row=get_row(path)
    v=[gap(x) for x in row['all_ev']]
    w=[gap(x) for x in row['recent_ev']]
    p=root(home/'pf-all.json')
    q=root(home/'pf-recent.json')
    out=dict(hash=checksum(path),full=v,recent=w,window=t['window'],tail=q,
             fullStats={k:metrics(v,p,g) for k,g in groups.items()},tailStats={k:metrics(w,q,g) for k,g in groups.items()})
    for code in SCENARIOS:
        records = [r for r in t['scores'] if r['name']==code]
        if [r['seed'] for r in records]!=[EVAL,EVAL+1]:
            raise ValueError('different native draws')
        out[code]=[price(home/f"{code}-{r['seed']}.jsonl.zst",q if code.startswith('recent') else p,r,groups) for r in records]
    return out


def tasks(a):
    arms=load(a.records/'audit-training-arms.json')
    if a.lane=='arms':
        idx={(r['seed'],r['mode']):r for r in arms}
        return [(idx[seed,k],variant) for seed in SEEDS for k in ARMS for variant in ('all','clock')]
    curve=load(a.records/'audit-training-curve.json')
    idx={(r['seed'],r['steps']):r for r in arms+curve if r['mode']=='standard'}
    return [(idx[seed,t],'all') for seed in SEEDS for t in HORIZONS if t!=64]


def run(a):
    home=a.study/'study201'
    bank=home/'bank'
    fixed=root(bank/'pf-all.json')
    groups={str(j):freeze(fixed,subset(fixed,j)) for j in CUTS}
    info,=load(a.records/'audit-training-bank.json')
    if (info['seed'] in SEEDS or checksum(bank/'trial.json')!=info['trial'] or not groups['10']
            or any(checksum(bank/k)!=v for k,v in info['endpoint'].items())):
        raise ValueError('changed selector or continuation')
    batch=tasks(a)
    refs=[home/r['name']/f'pf-{variant}.json' for r,variant in batch]
    folders={}
    for (record,variant),p in zip(batch,refs,strict=True):
        name=record['name']
        if name not in folders:
            if (checksum(p.parent/'trial.json')!=record['trial'] or inputs(p.parent)!=inputs(bank)
                    or any(checksum(p.parent/k)!=v for k,v in record['endpoint'].items())):
                raise ValueError(('unmatched solution',name))
            folders[name]=load(p.parent/'trial.json')
        if variant=='clock' and record['clock']['strategy']!=checksum(p):
            raise ValueError('wrong time-limited policy')
    out=home/f'prices-{a.lane}'
    if a.action=='grade':
        data=replay(a.reader,a.cache,bank,out,refs,seed=FRESH)
        write(out/'receipt.json',data)
    data=load(out/'receipt.json')
    if (data['binary']!=checksum(a.reader) or data['profiles']!=[checksum(f) for f in refs] or data['eval_seed']!=FRESH
            or any(checksum(bank/k)!=v for k,v in data['sha256'].items()) or data['eval_boards']!=16
            or len(data['scores'])!=2*len(refs)):
        raise ValueError('replay provenance changed')
    result=[]
    for i,((r,variant),ref) in enumerate(zip(batch,refs,strict=True)):
        vector=root(ref)
        records=data['scores'][2*i:2*i+2]
        if [(s['name'],s['seed']) for s in records]!=[(f'control{i}-all',FRESH+j) for j in range(2)]:
            raise ValueError('wrong replay order')
        prices=[price(out/f"{s['name']}-{s['seed']}.jsonl.zst",vector,s,groups) for s in records]
        native=training(ref.parent,folders[r['name']],groups) if variant=='all' else None
        row=dict(name=r['name'],mode=r['mode'],seed=r['seed'],variant=variant,
                 step=r['steps'] if variant=='all' else r['clock']['step'],p=vector,
                 seconds=r['seconds'] if variant=='all' else r['clock']['seconds'],peak=r['peak'],
                 source=r['trial'],prefix=r['prefix'],native=native,independent=prices)
        result.append(row)
        print(row['name'],variant,row['step'],[tuple(round(x,5) for x in (s['conv'],s['held'],s['cohorts']['10']['absolute'],s['cohorts']['10']['signed'])) for s in prices],flush=True)
    data.pop('scores')
    payload=dict(bank=data,cohorts=groups,classes=CLASSES,records=result)
    file=a.records/f'audit-prices-{a.lane}.json'
    if a.action=='check':
        if load(file)!=json.loads(json.dumps(payload,allow_nan=False)):
            raise ValueError('different score receipt')
    else:
        write(file,payload)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('reader','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('lane',choices=('arms','curve'))
    p.add_argument('action',choices=('grade','collect','check'))
    run(p.parse_args())
