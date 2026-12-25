"""Measure the RFI price movement on each hand, not the difference of two absolute means."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from compare import CLASSES
from menu_transfer import SEEDS,MODES,paths,checksum,load,write
from sync_report import rfi_rows,weighted
from transfer_scores import cohort,measure


def hand_summary(hands):
    def avg(fn):
        return weighted([fn(*r['price']) for r in hands],[r['weight'] for r in hands])
    return dict(count=len(hands),menu=avg(lambda a,b,c,d:abs(c-a)),single=avg(lambda a,b,c,d:abs(b-a)),
                multiple=avg(lambda a,b,c,d:abs(d-c)),flip=avg(lambda a,b,c,d:a*c<0),
                interaction=avg(lambda a,b,c,d:abs((d-c)-(b-a))),
                agreement=avg(lambda a,b,c,d:(abs(b)-abs(a))*(abs(d)-abs(c))>0),
                direction=avg(lambda a,b,c,d:c-a))


def audit(a,c):
    _,game,src=paths(a.study,c)
    fixed=cohort(src/'pf-all.json',f'raise-to:{game.opening}')
    refs=[a.records/name for name in (f'split-rebank-{c}.json',f'menu-transfer-{c}.json')]
    single,multi=map(load,refs)
    if single['cohort']!=checksum(src/'pf-all.json') or checksum(refs[0])!=multi['reference'] or single['bank']['profiles']!=multi['profiles']:
        raise ValueError('different controls')
    folders=[a.study/'study164'/c/'prices',a.study/'study178'/c/'bank']
    samples=[]
    for i in range(2):
        for j in range(2):
            draw=multi['draw']+j
            values=[]
            hashes=[]
            for folder,ref in zip(folders,(single,multi),strict=True):
                for m,mode in enumerate(MODES):
                    target=ref['paired'][mode][i*2+j]
                    file=folder/f'control{2*i+m}-all-{draw}.jsonl.zst'
                    prices=rfi_rows(file)
                    summary=measure(prices,fixed)
                    if (target['draw']!=draw or target['learner']!=i or
                            any(summary[k]!=target[k] for k in ('absolute','bias','signed')) or
                            any(prices[s]['actions']!=['fold',f'raise-to:{game.opening}'] for s in fixed)):
                        raise ValueError('saved hand prices did not reproduce')
                    values.append(prices)
                    hashes.append(checksum(file))
            hands=[]
            for s,(_,w) in fixed.items():
                for h,weight in w.items():
                    price=[v[s]['ev'][h][1]-v[s]['ev'][h][0] for v in values]
                    hands.append(dict(seat=s,hand=CLASSES[h],weight=weight,price=price))
            samples.append(dict(learner=i,draw=draw,hashes=hashes,hands=hands,overall=hand_summary(hands),
                                seats={str(s):hand_summary([r for r in hands if r['seat']==s]) for s in fixed}))
    result=dict(case=c,sources=list(map(checksum,refs)),samples=samples)
    path=a.records/f'menu-hands-{c}.json'
    if a.check:
        if load(path)!=result:
            raise ValueError('changed hand data')
    else:
        write(path,result)
    for key in ('overall',*samples[0]['seats']):
        rows=[x['overall'] if key=='overall' else x['seats'][key] for x in samples]
        print(c,key,{k:round(mean(r[k] for r in rows),7) for k in rows[0]})


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('study',type=Path)
    p.add_argument('records',type=Path)
    p.add_argument('cases',nargs='+',choices=SEEDS)
    p.add_argument('--check',action='store_true')
    a=p.parse_args()
    for c in a.cases:
        audit(a,c)
