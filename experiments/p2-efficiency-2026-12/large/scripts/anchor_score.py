"""Separate evaluator instability from PF changes using four fits on identical deals."""
import argparse
import json
from pathlib import Path
from statistics import mean

import numpy as np

from balance_deep import PLANS
from bank_replay import replay
from ordered_train import load,write
from screen import checksum
from sync_report import rows,opener
from transfer_scores import cohort,measure


ESTIMATORS=('unit','anchor','current','lab')


def grade(binary,cache,study,out,code):
    src,bank,game,_,seed=PLANS[code]
    root=out/code
    prior=study/'study96'
    if code=='G':
        prior=prior/'verified'
    old=prior/code
    files=[study/src.format(g)/'pf-all.json' for g in 'ab']
    fixed=[cohort(p,f'raise-to:{game.opening}') for p in files]
    original=load(old/'prices.json')
    outputs=[]
    learners='a' if code=='G' else 'ab'
    for i,g in enumerate(learners):
        outputs.extend([files[i],old/f'{g}-adjusted.json'])
    prices=replay(binary,cache,study/bank,root,outputs,seed=seed)
    write(root/'prices.json',prices)
    if (prices['profiles']!=original['profiles'][:len(outputs)] or
            any(prices[k]!=original[k] for k in ('eval_seed','eval_boards','sha256','threads'))):
        raise ValueError('different PF or continuation')
    fits=[]
    for line in (root/'stderr.log').read_text(encoding='utf-8').splitlines():
        if 'ANCHOR ' in line:
            fits.append(json.loads(line.split('ANCHOR ',1)[1]))
    results=[]
    cursor=0
    for j,(entry,ref) in enumerate(zip(prices['scores'],original['scores'][:len(outputs)*2],strict=True)):
        for x in (entry,ref):
            x['eval'].pop('evaluation_seconds')
        name=f"{entry['name']}-{entry['seed']}.jsonl.zst"
        if entry!=ref or checksum(root/name)!=checksum(old/'prices'/name):
            raise ValueError('different original fit or action file')
        row=dict(learner=j//4,draw=entry['seed'],profile='all' if j%4<2 else 'adjusted',estimates={})
        reference={r['actor']:r for r in rows(root/name) if opener(r)}
        subset=fits[cursor:cursor+game.seats*len(ESTIMATORS)]
        cursor+=len(subset)
        for method in ESTIMATORS:
            scores=[x for x in subset if x['fit']==method]
            if [x['seat'] for x in scores]!=list(range(game.seats)):
                raise ValueError('wrong price order')
            selected={}
            for x,y in zip(scores,entry['eval']['seats'],strict=True):
                if method=='lab' and any(x[k]!=y[z] for k,z in [('gain','gain'),('value','value'),('held','held_gain')]):
                    raise ValueError('incorrect reference prices')
                if x['open']:
                    r,=x.pop('open')
                    ev=np.asarray(r['ev']).reshape(169,2)
                    original_row=reference[x['seat']]
                    if original_row['path']!=r['path'] or not np.isfinite(ev).all():
                        raise ValueError('wrong opening price')
                    selected[x['seat']]=dict(path=r['path'],ev=ev.tolist(),reach=original_row['reach'])
            # The identical input support and active fixed hands are established
            # in the original price file. Only the regression changes.
            sample=measure(selected,fixed[j//4])
            other=measure(selected,fixed[1-j//4])
            row['estimates'][method]=dict(conv=mean(t['gain'] for t in scores),held=mean(t['held'] for t in scores),
                outside=sum(t['outside'] for t in scores),worst=max(abs(t['worst']['ev']) for t in scores),
                excluded=sum(t['excluded'] for t in scores),seats=scores,absolute=sample['absolute'],signed=sample['signed'],
                bias=sample['bias'],other_abs=other['absolute'],other_bias=other['bias'])
        results.append(row)
    if cursor!=len(fits):
        raise ValueError('unmatched estimates')
    prices.pop('scores')
    meta=load(old/'result.json')
    for r in results:
        base,=[v for v in meta['paired'][r['profile']] if v['draw']==r['draw'] and v['learner']==r['learner']]
        if any(abs(base[k]-r['estimates']['lab'][k])>1e-10 for k in ('conv','held','absolute','bias','signed')):
            raise ValueError('unmatched reported values')
    write(root/'result.json',dict(code=code,source=checksum(old/'result.json'),bank=prices,results=results))
    for method in ESTIMATORS:
        print('ANCHOR_GRADE',code,method,[(k,round(mean(r['estimates'][method][k] for r in results),7))for k in ('conv','held','outside','absolute','bias')],flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('binary','cache','study','out'):
        p.add_argument(key,type=Path)
    p.add_argument('code',choices=PLANS)
    grade(**vars(p.parse_args()))
