"""Score the same independently fixed RFI cohorts on T, T+1 and two BB corrections."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from closing_transfer import CASES, DRAWS, banks, checksum, load, write
from rebank import select
from transfer_loss import price_rows
from transfer_scores import measure


METRICS=('conv','held','bb','absolute','bias','signed')
COMPARE=(('mix','base'),('mix','extra'),('joint','full'),('joint','extra'))


def score(raw,folder,index,draw,cohorts,game):
    name=f'control{index}-all'
    ev,=[s['eval'] for s in raw['scores'] if s['name']==name and s['seed']==draw]
    gains=[s['gain'] for s in ev['seats']]
    if [s['seat'] for s in ev['seats']]!=list(range(game.seats)) or abs(sum(gains)-ev['nash_conv'])>1e-10:
        raise ValueError('unmatched seats or total')
    file=folder/f'{name}-{draw}.jsonl.zst'
    quotes=price_rows(file)
    if any(q['actions']!=['fold',f'raise-to:{game.opening}'] for q in quotes.values()):
        raise ValueError('wrong opening menu')
    item=dict(conv=ev['nash_conv']/game.seats,held=ev['held_nash_conv']/game.seats,
              bb=gains[2],worst=max(gains),gains=gains,file=checksum(file))
    for key,group in cohorts.items():
        m=measure({s:quotes[s] for s in group},group)
        m.pop('seat')
        m['plus']=sum(quotes[s]['ev'][h][1]>quotes[s]['ev'][h][0] for s,(_,w) in group.items() for h in w)
        item[key]=m
    return item


def validate(item,expected,j,draw,keys):
    if (expected['learner']!=j or expected['draw']!=draw or
            any(expected[k]!=item[k] for k in ('conv','held','worst'))):
        raise ValueError('unmatched archived control')
    for key in keys:
        t=expected[key] if key in expected else expected
        if any(abs(item[key][k]-t[k])>1e-12 for k in ('absolute','signed','bias')):
            raise ValueError('mismatched hand weights or action prices')


def collect(a,c):
    root=a.study/'study204'/c
    game,choices=banks(a.study,c)
    meta=load(root/'timing.json')
    cohorts={k:select(folder,game) for k,folder in choices.items()}
    control=load(a.records/f'ahead-flow-{c}.json')
    if c!='F':
        historical=load(a.records/f'rebank-{c}.json')['samples']
    inputs=[]
    for key,bank in choices.items():
        base_dir=a.study/f'study146/{c}/prices' if key=='old' else bank
        base=load(base_dir.parent/'replay.json' if key=='old' else bank/'trial.json')
        if c=='F':
            full_dir=a.study/f'study150/{c}/eval'
            previous=load(a.records/f'full-grade-{c}.json')['samples']
        else:
            full_dir=a.study/f'study149/{c}/{key}'
            previous=load(a.records/f'pending-amount-{c}-{key}.json')['samples']['full']
        full=load(full_dir.with_suffix('.json'))
        replay=load(root/f'{key}.json')
        seed=load(bank/'trial.json')['seed']
        if (any(replay[k]!=full[k] for k in ('binary','sha256','eval_seed','eval_boards','threads')) or
                replay['eval_seed']!=DRAWS[c] or len({seed,DRAWS[c],DRAWS[c]+1,*(t['seed'] for t in meta)})!=5):
            raise ValueError('wrong bank or overlapping evaluation')
        for j,t in enumerate(meta):
            refs=control['bank']['profiles']
            if (refs[4*j]!=t['base'] or refs[4*j+2]!=t['extra'] or full['profiles'].count(t['full'])!=1 or
                    any(replay['profiles'][j*2+i]!=t[k]['profile'] for i,k in enumerate(('mix','joint')))):
                raise ValueError('changed control ordering')
            for rep in range(2):
                draw=DRAWS[c]+rep
                idx=2*j+rep
                modes={}
                for k,old,offset in [('base','all',0),('extra','following',2)]:
                    modes[k]=score(base,base_dir,4*j+offset,draw,cohorts,game)
                    expected=control['paired'][old][idx] if c=='F' else historical[key][old][idx]
                    validate(modes[k],expected,j,draw,cohorts)
                modes['full']=score(full,full_dir,full['profiles'].index(t['full']),draw,cohorts,game)
                validate(modes['full'],previous[idx],j,draw,cohorts)
                for i,k in enumerate(('mix','joint')):
                    modes[k]=score(replay,root/key,2*j+i,draw,cohorts,game)
                inputs.append(dict(bank=seed,source=key,learner=t['seed'],draw=draw,modes=modes))
    return dict(game=control['game'],code=c,boards=control['bank']['eval_boards'],training=meta,results=inputs,
                cohorts={k:[dict(seat=s,classes=list(w),weights=list(w.values())) for s,(_,w) in v.items()] for k,v in cohorts.items()})


def summary(data):
    for method,ref in COMPARE:
        for src in ('old','new'):
            groups=[]
            for case in data:
                for t in case['training']:
                    pairs=[r['modes'] for r in case['results'] if r['learner']==t['seed'] and r['source']==src]
                    if not pairs:
                        continue
                    def value(x,k):
                        return x[k] if k in x else x['old'][k]
                    diff=[mean(value(r[method],k)-value(r[ref],k) for r in pairs) for k in METRICS]
                    groups.append(diff)
                    if method=='mix' and ref=='base':
                        print(case['code'],src,t['seed'],*(f'{d:+.7f}' for d in diff))
            print(method,ref,src,len(groups),[sum(v<0 for v in col) for col in zip(*groups,strict=True)])


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('study',type=Path)
    p.add_argument('records',type=Path)
    p.add_argument('--check',action='store_true')
    a=p.parse_args()
    data=[collect(a,c) for c in CASES]
    file=a.records/'closing-transfer.json'
    if a.check:
        if load(file)!=data:
            raise ValueError('unmatched aggregate')
    else:
        write(file,data)
    summary(data)
