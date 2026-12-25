"""Four-seat confirmation with independent training, continuation, hand selectors, and pricing draws."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from bank_replay import replay
from ordered_train import inputs,load,write
from pure_horizon import plan
from screen import checksum
from transfer_scores import report


SEED=159001
MODES=('all','root')
FIELDS=('conv','held','absolute','bias','signed')


def score(a):
    study=a.study
    records=a.records
    root=study/'study159'
    src,bank,game,steps,old_draw=plan('A')
    banks=[study/bank,study/'study35/4-long']
    targets=[study/src.format(g) for g in 'ab']
    selectors=[study/f'study65/{g}4-ref' for g in 'ab']
    trials=[load(f/'trial.json') for f in (*targets,*banks,*selectors)]
    seeds=[s['seed'] for s in trials]
    if (seeds!=[153,181,211,154,859,863] or [s['steps'] for s in trials]!=[steps,steps,48,144,128,128] or
            [r['eval_boards'] for r in trials[2:4]]!=[48,32] or
            len({*seeds,old_draw,old_draw+1,SEED,SEED+1})!=10 or
            any(inputs(f)!=inputs(banks[0]) for f in (*targets,*selectors,banks[1]))):
        raise ValueError('independent game or seed selection changed')
    source=records/'split-transfer-A.json'
    base=records/'balance-deep-A.json'
    old=load(source)
    ref=load(base)
    files=[f for i,g in enumerate('ab') for f in (targets[i]/'pf-all.json',study/f'study158/A/{g}-root.json')]
    fixed=[s/'pf-all.json' for s in selectors]
    for f in (*targets,*selectors):
        if checksum(f/'pf-all.json')!=checksum(f/'128.json'):
            raise ValueError('wrong step')
    if ([checksum(f) for f in files[::2]]!=ref['bank']['profiles'][::2] or
            [checksum(f) for f in files[1::2]]!=old['bank']['profiles'][::2] or
            any(old['bank'][k]!=ref['bank'][k] for k in ('binary','eval_boards','eval_seed','sha256')) or
            checksum(a.binary)!=old['bank']['binary']):
        raise ValueError('not the original experiment')
    if a.stage=='grade':
        root.mkdir(parents=True)
        write(root/'prices.json',replay(a.binary,a.cache,banks[1],root/'prices',files,seed=SEED))
    new=load(root/'prices.json')
    if (new['profiles']!=[checksum(f) for f in files] or new['eval_seed']!=SEED or new['eval_boards']!=32 or
            new['binary']!=checksum(a.binary) or any(checksum(banks[1]/k)!=v for k,v in new['sha256'].items())):
        raise ValueError('wrong independent evaluation')
    prior={}
    for folder,r,modes in [('study96',ref,('all','adjusted')),('study158',old,('root','suffix'))]:
        path=study/folder/'A'
        prices=load(path/'prices.json')
        if any(prices[k]!=r['bank'][k] for k in ('profiles','sha256','binary','eval_seed','eval_boards')):
            raise ValueError('not the same original prices')
        prior[modes[0]]=report(path,game,prices,modes=modes,prices_dir=path/'prices',fixed_paths=fixed)['paired'][modes[0]]
        for row,control in zip(prior[modes[0]],old['paired'][modes[0]],strict=True):
            if any(row[k]!=control[k] for k in ('conv','held','learner','draw')):
                raise ValueError('old score mismatch')
    both={'48':prior,'144':report(root,game,new,modes=MODES,prices_dir=root/'prices',fixed_paths=fixed)['paired']}
    new.pop('scores')
    for depth,panel in both.items():
        for i in (0,1):
            for j in (0,1):
                out=[]
                for field in FIELDS:
                    def value(r):
                        return (r if i==j or field in ('conv','held') else r['other'])[field]
                    out.append(mean(value(y)-value(x) for x,y in zip(panel['all'],panel['root'],strict=True) if x['learner']==i))
                print('EXTERNAL_HANDS',depth,seeds[i],seeds[j+4],*[round(x,7) for x in out],flush=True)
        for group in panel.values():
            for r in group:
                for key,v in enumerate((r,r['other'])):
                    selector=r['learner']^key
                    for actor,s in v['seat'].items():
                        ref_seat=prior['all'][2*selector]['seat'][actor]
                        if any(s[k]!=ref_seat[k] for k in ('weight','classes')):
                            raise ValueError('wrong fixed cohort')
    write(records/'split-holdout-A.json',dict(reference=checksum(source),baseline=checksum(base),seeds=seeds,
          fixed=[checksum(f) for f in fixed],trial=checksum(banks[1]/'trial.json'),bank=new,panels=both))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('grade','saved'))
    score(p.parse_args())
