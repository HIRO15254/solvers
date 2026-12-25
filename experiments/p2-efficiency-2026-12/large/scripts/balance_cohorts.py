"""Change only who is measured, without rerunning pricing or changing a strategy."""
import argparse
from pathlib import Path
from statistics import mean

from ordered_report import validate
from ordered_train import GAMES_TRAIN,load,write
from screen import checksum
from sync_report import rows,opener
from transfer_report import check
from transfer_scores import cohort,measure


def panel(study,records,code):
    early=records/f'balance-clock-{code}-long.json'
    late=records/f'balance-deep-{code}.json'
    start,end=load(early),load(late)
    if any(start['bank'][k]!=end['bank'][k] for k in ('binary','sha256','eval_boards','threads','seed')):
        raise ValueError('incompatible environment')
    series={'original':[], 'clock':[], 'endpoint':[]}
    steps={'original':[], 'clock':[], 'endpoint':[]}
    for i,g in enumerate('ab'):
        t=start['training'][i]
        final=end['training'][i]
        if t['seed']!=final['seed']:
            raise ValueError('different training seeds')
        first=study/f'study86/{code}/{g}-all'
        last=study/f'study82/{code}/{g}'
        for label,path,s,key in (('original',first/'pf-all.json',load(first/'trial.json')['steps'],t['fixed']),
                                 ('clock',last/'pf-clock.json',t['steps'],t['original']),
                                 ('endpoint',last/'pf-all.json',final['steps'],final['before'])):
            if checksum(path)!=key:
                raise ValueError('incorrect population source')
            series[label].append(cohort(path,f'raise-to:{GAMES_TRAIN[code].opening}'))
            steps[label].append(s)
    samples=[]
    for horizon,r in [('clock',start),('endpoint',end)]:
        validate(r,r['bank']['eval_seed'])
        control='original' if horizon=='clock' else 'endpoint'
        prices={}
        for name in ('all','adjusted'):
            for row in r['paired'][name]:
                i=row['learner']
                if horizon=='clock' and name=='all':
                    p=study/f"study82/{code}/{'dense' if code=='A' else 'base'}"
                    number=2*i+1
                elif horizon=='clock':
                    p=study/f'study95/{code}-long/prices'
                    number=i
                else:
                    p=study/f'study96/{code}/prices'
                    number=2*i+int(name=='adjusted')
                file=p/f"control{number}-all-{row['draw']}.jsonl.zst"
                prices[name,i,row['draw']]={n['actor']:n for n in rows(file) if opener(n)}
        for label,groups in series.items():
            pair={}
            summary={}
            for name in ('all','adjusted'):
                items=[]
                for row in r['paired'][name]:
                    i=row['learner']
                    vals=prices[name,i,row['draw']]
                    q=dict(learner=i,draw=row['draw'],conv=row['conv'],held=row['held'],
                           other=measure(vals,groups[1-i]),**measure(vals,groups[i]))
                    if label==control:
                        for a,b in ((q,row),(q['other'],row['other'])):
                            if any(a[k]!=b[k] for k in ('signed','bias','absolute')):
                                raise ValueError('price replay does not match reference')
                    items.append(q)
                pair[name]=items
                v={k:mean(t[k] for t in items) for k in ('conv','held','absolute','signed','bias')}
                v.update(other_abs=mean(t['other']['absolute'] for t in items),other_bias=mean(t['other']['bias'] for t in items))
                summary[name]=v
            fail=check(dict(paired=pair,summary=summary),'adjusted')
            samples.append(dict(horizon=horizon,population=label,summary=summary,fail=fail))
            print(code,horizon,label,fail,[round(summary['adjusted'][k]-summary['all'][k],6) for k in ('absolute','bias','other_abs','other_bias')])
    counts={label:[{str(s):len(w) for s,(_,w) in group.items()} for group in groups] for label,groups in series.items()}
    return dict(clock=checksum(early),endpoint=checksum(late),steps=steps,counts=counts,samples=samples)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('study',type=Path)
    parser.add_argument('records',type=Path)
    args=parser.parse_args()
    write(args.records/'balance-cohorts.json',{c:panel(args.study,args.records,c) for c in 'AB'})
