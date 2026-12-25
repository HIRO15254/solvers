"""Compare BB adjustments on common frozen continuations. No fitting at evaluation time."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

import numpy as np

from closing_signal import MODES, PARTS, NEW, PLANS, WEIGHT, checksum, load, rows, write
from rfi_fit import HIGH, HIGH_RUNS, cohort, read_pair
from transfer_loss import price_rows
from transfer_scores import measure


def evaluate(a,c,i,fixed,base,folder,digest,d):
    union={s:(path,w | fixed[1][s][1]) for s,(path,w) in fixed[0].items()}
    pair=read_pair(a,folder,d,c,base,digest,union)
    raw=load(a.study/folder/'prices.json')
    index=raw['profiles'].index(digest)
    scores=[]
    for j,t in enumerate(pair):
        quote=t['result']['current']
        original=raw['scores'][2*index+j]['eval']['seats']
        gains=[s['gain'] for s in original]
        if (abs(quote['conv']-mean(gains))>1e-12 or abs(quote['held']-mean(s['held_gain'] for s in original))>1e-12):
            raise ValueError('old and current fits differ, cannot reuse individual gains')
        path=a.study/folder/f"control{index}-all-{t['draw']}.jsonl.zst"
        prices=price_rows(path)
        for s,row in prices.items():
            ev=np.asarray(row['ev'],dtype=np.float32).astype(float)
            gap=ev[:,1]-ev[:,0]
            if not np.array_equal(gap,quote['ev'][s]):
                raise ValueError('different current and stored action prices')
            row['ev']=ev.tolist()
        groups=[]
        for g in (i,1-i):
            group=measure(prices,fixed[g])
            vals=[quote['ev'][s][h] for s,(_,weights) in fixed[g].items() for h in weights]
            groups.append(dict(absolute=group['absolute'],signed=group['signed'],bias=group['bias'],
                               plus=sum(x>0 for x in vals),count=len(vals)))
        scores.append(dict(draw=t['draw'],file=t['file'],conv=quote['conv'],held=quote['held'],bb=gains[2],
                           gains=gains,own=groups[0],other=groups[1]))
    return scores


def diagnostic(a):
    report=[]
    for i,home in enumerate(HIGH_RUNS):
        folder=a.study/'study202'/home
        trial=load(folder/'prices.json')
        base=load(a.records/'balance-deep-U.json')['training'][i]
        if trial['profiles']!=[base['before']] or trial['eval_boards']!=1024 or trial['eval_seed']!=HIGH:
            raise ValueError('wrong high-count reference')
        pair=[{tuple(q['path']):q for q in rows(folder/f'control0-all-{seed}.jsonl.zst')} for seed in (HIGH,HIGH+1)]
        training={tuple(q['path']):q for q in rows(a.study/PLANS['U'][0].format('ab'[i])/'training.jsonl.zst')}
        for path in (('raise-to:3',),('raise-to:3','fold'),('raise-to:3','call:2'),('fold','raise-to:3')):
            x,y=[p[path] for p in pair]
            if any(x[k]!=y[k] or x[k]!=training[path][k] for k in ('actor','actions','path')) or x['reach']!=y['reach'] or x['probabilities']!=y['probabilities']:
                raise ValueError('different decision')
            w=WEIGHT*np.array(x['reach'])
            w/=w.sum()
            prob=np.array(x['probabilities'])
            values=np.mean([x['ev'],y['ev']],axis=0)
            lost=(w[:,None]*prob*(values.max(axis=1,keepdims=True)-values)).sum(axis=0)
            advantage=values[:,1]-values[:,0]
            signal={}
            for k in ('dcfr','recent_regret','all_regret'):
                z=np.array(training[path][k])
                signal[k]=float(w@(advantage*np.where(z[:,1]>z[:,0],prob[:,0],np.where(z[:,1]<z[:,0],-prob[:,1],0))))
            report.append(dict(seed=base['seed'],path=path,actor=x['actor'],menu=x['actions'],frequency=(w@prob).tolist(),
                               lost=lost.tolist(),signal=signal))
    return report


def collect(a):
    cases=[]
    previous=load(a.records/'rfi-fit.json')
    for c,(d,*_) in NEW.items():
        home=f'study203/{c}'
        sources=[(home,MODES),(home+'/parts',PARTS)]
        base=load(a.records/f'balance-deep-{c}.json')
        src,_,game,*_=PLANS[c]
        fixed=[cohort(a.study/src.format(g)/'pf-all.json',f'raise-to:{game.opening}') for g in 'ab']
        for i,g in enumerate('ab'):
            seed=base['training'][i]['seed']
            old,=[r for r in previous if r['code']==c and r['seed']==seed and r['draws'][0]==d]
            scores={'base':evaluate(a,c,i,fixed,base,f'study202/{d}',base['training'][i]['before'],d)}
            if [t['file'] for t in scores['base']]!=old['files']:
                raise ValueError('different price files')
            for group in ('own','other'):
                for key in ('absolute','signed','conv','held'):
                    v=mean(r[key] if key in r else r[group][key] for r in scores['base'])
                    if abs(v-old[group]['scores']['current'][key])>1e-10:
                        raise ValueError('different old fit or cohort')
            changes={}
            for folder,modes in sources:
                info=load(a.study/folder/'training.json')
                for j,k in enumerate(modes):
                    t=info[2*i+j]
                    if (t['seed']!=seed or t['mode']!=k or t['source']!=base['training'][i]['before'] or
                            t['profile']!=checksum(a.study/folder/f'{g}-{k}.json')):
                        raise ValueError('wrong profile')
                    scores[k]=evaluate(a,c,i,fixed,base,folder+'/prices',t['profile'],d)
                    changes[k]=t
            cases.append(dict(code=c,seed=seed,bank=old['bank'],boards=old['boards'],scores=scores,changes=changes))
            for k in PARTS:
                diff=[mean(row[f]-ref[f] for row,ref in zip(scores[k],scores['base'],strict=True)) for f in ('conv','held','bb')]
                diff.extend(mean(row[z][f]-ref[z][f] for row,ref in zip(scores[k],scores['base'],strict=True)) for z in ('own','other') for f in ('absolute','bias','signed'))
                print(c,seed,k,*(f'{x:+.6f}' for x in diff))
    return dict(cases=cases,diagnostic=diagnostic(a),source=checksum(a.records/'rfi-fit.json'))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('study',type=Path)
    p.add_argument('records',type=Path)
    p.add_argument('--check',action='store_true')
    a=p.parse_args()
    d=collect(a)
    dest=a.records/'closing-signal.json'
    if a.check:
        import json
        if load(dest)!=json.loads(json.dumps(d,allow_nan=False)):
            raise ValueError('different independent results')
    else:
        write(dest,d)
