"""Cross-fit the BTN action choice and compare a fixed cohort to actual opening exposure."""
from argparse import ArgumentParser
from math import fsum
from pathlib import Path
from statistics import mean

from compare import CLASSES,COMBOS
from ordered_train import GAMES_TRAIN,load,write
from ordered_report import validate
from paired_open import evaluate
from screen import checksum
from shadow_reply import MODES,POLICIES,DRAWS
from transfer_scores import cohort
from transfer_loss import price_rows


def run(root,records,c):
    path=records/f'shadow-reply-{c}.json'
    r=load(path)
    ref=records/f'train-leverage-{c}.json'
    old=load(ref)
    seed=DRAWS[c]
    if r['case']!=c or r['source']!=checksum(ref) or r['bank']['eval_seed']!=seed:
        raise ValueError('different source')
    results=[]
    for j,m in enumerate(MODES):
        panel={key:{k:r[key][f'{m}_{k}'] for k in POLICIES} for key in ('paired','summary')}
        validate(panel,seed)
        for i,g in enumerate('ab'):
            t=r['training'][i][m]
            if (t['seed']!=old['training'][i]['seed'] or t['sha']['all']!=old['training'][i]['runs'][m]['endpoint']['pf-all.json'] or
                    max(t['error'],t['drift'],t['shadow_error'])>1e-8 or t['extra']<=0 or t['apply']<=0):
                raise ValueError('unmatched learner')
            base=root/c/f'{g}-all/pf-all.json'
            initial=cohort(base,f'raise-to:{GAMES_TRAIN[c].opening}')[0][1]
            data={}
            pf=None
            for k,mode in enumerate(POLICIES):
                pos=6*i+3*j+k
                if r['bank']['profiles'][pos]!=t['sha'][mode]:
                    raise ValueError('different price order')
                draws=[price_rows(root/c/'prices'/f'control{pos}-all-{d}.jsonl.zst') for d in (seed,seed+1)]
                if pf is None:
                    pf=draws[0][0]['probabilities']
                if any(d[0]['path'] or d[0]['probabilities']!=pf for d in draws):
                    raise ValueError('changed opening frequencies')
                full=evaluate(draws,0,dict(enumerate(COMBOS)))
                mix=evaluate(draws,0,initial)
                src=panel['paired'][mode][2*i:2*i+2]
                if abs(mix['absolute']-mean(d['seat']['0']['absolute'] for d in src))>1e-12:
                    raise ValueError('wrong fixed mix')
                gap=[[d[0]['ev'][h][1]-d[0]['ev'][h][0] for d in draws] for h in range(169)]
                neg=fsum(COMBOS[h]*pf[h][1]*mean(max(-v,0.) for v in gap[h]) for h in range(169))/1326
                hands=[dict(hand=CLASSES[h],w=w/fsum(initial.values()),p=pf[h][1],gap=gap[h]) for h,w in initial.items()]
                data[mode]=dict(full=full,mix=mix,negative=neg,hands=hands)
            results.append(dict(seed=t['seed'],mode=m,data=data))
            print('SHADOW_LOCAL',c,t['seed'],m,[[round(v,8) for v in (u['mix']['absolute'],u['mix']['signed'],u['full']['held'],u['negative'])] for u in data.values()])
    write(records/f'shadow-local-{c}.json',dict(source=checksum(path),learners=results))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('records',type=Path)
    p.add_argument('cases',nargs='+',choices=DRAWS)
    args=p.parse_args()
    for c in args.cases:
        run(args.root,args.records,c)
