"""Measure the two stages of exported six-seat play on the exact historical evaluation deals."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

import numpy as np

from anchor_score import ESTIMATORS
from ordered_train import load,write
from screen import checksum
from transfer_loss import price_rows
from transfer_scores import cohort,measure


KEYS=('conv','held','absolute','signed','bias','other_abs','other_bias','outside','worst')


def parse(path,prices,reference,fixed,learner,modes):
    data=load(prices)
    if (any(data[k]!=reference[k] for k in ('binary','eval_seed','eval_boards','sha256','threads')) or
            len(data['scores'])!=len(modes)*2 or data['profiles']!=list(modes.values())):
        raise ValueError('different policies or scoring conditions')
    block=6*len(ESTIMATORS)
    fits=[json.loads(line.split('ANCHOR ',1)[1]) for line in (path/'stderr.log').read_text(encoding='utf-8').splitlines() if 'ANCHOR ' in line]
    if len(fits)!=len(data['scores'])*block:
        raise ValueError('fit count mismatch')
    panels={k:[] for k in modes}
    for j,score in enumerate(data['scores']):
        mode=list(modes)[j//2]
        draw=data['eval_seed']+j%2
        label=f'control{j//2}-all'
        if score['name']!=label or score['seed']!=draw:
            raise ValueError('wrong replay order')
        raw=price_rows(path/f'{label}-{draw}.jsonl.zst')
        part=fits[j*block:(j+1)*block]
        panel={}
        for method in ESTIMATORS:
            rows=[r for r in part if r['fit']==method]
            if [r['seat'] for r in rows]!=list(range(6)):
                raise ValueError('missing seat')
            quotes={}
            for r,original in zip(rows,score['eval']['seats'],strict=True):
                if method=='lab' and (r['gain'],r['held'],r['value'])!=(original['gain'],original['held_gain'],original['value']):
                    raise ValueError('reference objective differs')
                if r['open']:
                    opening,=r['open']
                    x=raw[r['seat']]
                    ev=np.asarray(opening['ev']).reshape(169,2)
                    if not np.isfinite(ev).all() or opening['path']!=x['path'] or x['actions']!=['fold','raise-to:3']:
                        raise ValueError('unmatched opening')
                    quotes[r['seat']]=dict(path=x['path'],reach=x['reach'],ev=ev.tolist())
            a,b=measure(quotes,fixed[learner]),measure(quotes,fixed[1-learner])
            panel[method]=dict(conv=mean(r['gain'] for r in rows),held=mean(r['held'] for r in rows),
                               outside=sum(r['outside'] for r in rows),worst=max(abs(r['worst']['ev']) for r in rows),
                               other_abs=b['absolute'],other_bias=b['bias'],gains=[r['gain'] for r in rows],
                               held_gains=[r['held'] for r in rows],**a)
        panels[mode].append(panel)
    return panels


def summarize(data,method,mode):
    rows=[x[method] for trials in data for x in trials[mode]]
    avg={k:mean(row[k] for row in rows) for k in KEYS}
    avg['outside']=sum(row['outside'] for row in rows)
    avg['worst']=max(row['worst'] for row in rows)
    avg['gains']=[mean(row['gains'][i] for row in rows) for i in range(6)]
    avg['held_gains']=[mean(row['held_gains'][i] for row in rows) for i in range(6)]
    return avg


def collect(study,root,records):
    anchor=records/'anchor-G.json'
    prior=records/'pure-transfer-G.json'
    old=load(anchor)
    paired=load(prior)
    reference=paired['bank']
    base=study/'study69/G'
    paths=[base/g/'pf-all.json' for g in 'ab']
    fixed=[cohort(p,'raise-to:3') for p in paths]
    checked=study/'study96/verified/G'
    sources=[anchor,prior,records/'balance-deep-G.json']
    if (paired['recycled']!=checksum(anchor) or checksum(checked/'result.json')!=checksum(sources[-1]) or
            [load(base/g/'trial.json')['seed'] for g in ('a','b','bank')]!=[1603,1613,1623]):
        raise ValueError('different reference evidence')
    training=[load(root/g/'training.json') for g in 'ab']
    data=[]
    first=study/'study99/G'
    second=study/'study106/G'
    a=parse(first,first/'prices.json',reference,fixed,0,dict(zip(('all','adjusted'),old['bank']['profiles'],strict=True)))
    a.update(parse(second/'prices',second/'prices.json',reference,fixed,0,{'pure':training[0]['pure']['after']}))
    for i,g in enumerate('ab'):
        t=training[i]
        if (t['seed']!=1603+10*i or t['base']!=checksum(paths[i]) or t['both']!=checksum(root/g/'both.json') or
                t['pure']['after']!=checksum(root/g/'pure.json') or t['adjust']['largest_shift']>1e-10 or
                t['steps']!=32 or t['adjust']['changed']!=t['adjust']['total']):
            raise ValueError('changed strategy')
        modes={'both':t['both']} if i==0 else {'all':t['base'],'both':t['both']}
        x=parse(root/g/'prices',root/g/'prices.json',reference,fixed,i,modes)
        panel={**a,**x} if g=='a' else x
        for j in range(2):
            origin=checked/f'prices/control{2*i}-all-{69000+j}.jsonl.zst'
            current=(first if i==0 else root/g/'prices')/f'control0-all-{69000+j}.jsonl.zst'
            if checksum(current)!=checksum(origin):
                raise ValueError('different reference EVs')
            for method in ESTIMATORS:
                if i==0:
                    for mode in ('all','adjusted','pure'):
                        ref=paired['draws'][j]['paired'][method]['pure'] if mode=='pure' else old['results'][j+2*(mode=='adjusted')]['estimates'][method]
                        if any(ref[k]!=panel[mode][j][method][k] for k in KEYS):
                            raise ValueError('different historical fit')
                for samples in panel.values():
                    if panel['all'][j][method]['seat'].keys()!=samples[j][method]['seat'].keys() or any(
                            b[k]!=samples[j][method]['seat'][s][k] for s,b in panel['all'][j][method]['seat'].items() for k in ('weight','classes')):
                        raise ValueError('changed fixed cohort')
        data.append(panel)
    summary={m:{k:summarize(data,m,k) for k in ('all','both')} for m in ESTIMATORS}
    for method,agg in summary.items():
        print(method,[[round(r[k],7) for k in KEYS] for r in agg.values()],flush=True)
    return dict(sources={p.name:checksum(p) for p in sources},bank={k:reference[k] for k in ('binary','sha256','eval_seed','eval_boards','threads','seed')},
                training=training,data=data,summary=summary)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for field in ('study','root','records'):
        p.add_argument(field,type=Path)
    a=p.parse_args()
    write(a.records/'six-effect.json',collect(a.study,a.root,a.records))
