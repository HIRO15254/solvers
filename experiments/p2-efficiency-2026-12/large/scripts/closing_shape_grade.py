"""Compare the effect of preserving exposure with the effect of simply moving less."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from closing_shape import ARMS,banks,checksum,inputs,load,write
from closing_support import ARMS as PREVIOUS, FIELDS, quotes, verify
from closing_transfer_grade import score
from rebank import select
from transfer_loss import price_rows


KEYS=('conv','held','bb','absolute','bias','signed','loss')


def compact(item,price,groups):
    row={k:item[k] for k in ('conv','held','bb','gains','file')}
    for tag,group in groups.items():
        num=den=0.
        for s,(_,w) in group.items():
            for i,weight in w.items():
                f,r=price[s]['ev'][i]
                num+=weight*(max(r-f,0.)-price[s]['probabilities'][i][1]*(r-f))
                den+=weight
        row[tag]=dict(loss=num/den,**{k:item[tag][k] for k in FIELDS[:3]})
    return row


def collect(a,case,support):
    c=case['code']
    game,choices=banks(a.study,c)
    folder=a.study/f'study206/{c}'
    meta=load(folder/'timing.json')
    raw=load(folder/'replay.json')
    control=load(a.study/f'study204/{c}/old.json')
    if (any(raw[k]!=control[k] for k in ('binary','eval_seed','eval_boards','sha256','threads')) or
            raw['profiles']!=[checksum(folder/f'{g}-{tag}.json') for g in 'ab' for tag in ARMS]):
        raise ValueError('changed prices or strategies')
    fixed=select(choices['old'],game)
    for j,(g,t,m) in enumerate(zip('ab',case['training'],meta,strict=True)):
        history,_=inputs(a.study,c,g)
        if t['seed']!=m['seed'] or checksum(history/'pf-all.json')!=t['base']:
            raise ValueError('wrong T profile')
        groups={'old':fixed,'own':select(history,game)}
        previous,=[s for s in support if s['seed']==t['seed'] and s['src']=='old']
        draws=[]
        for row in case['results']:
            if row['source']!='old' or row['learner']!=t['seed']:
                continue
            draw=row['draw']
            panel={}
            ref=quotes(a.study,c,'old',j,row)
            for k in PREVIOUS:
                archived=row['modes'][k]
                panel[k]={f:archived[f] for f in ('conv','held','bb','gains','file')}
                for group in groups:
                    index=PREVIOUS.index(k)+3*previous['draws'].index(draw)
                    values=previous['reports'][group]['parts']
                    panel[k][group]={f:sum(s['rows'][index][f] for s in values) for f in FIELDS}
                    if group=='old':
                        for f in FIELDS[:3]:
                            verify(panel[k][group][f],archived['old'][f])
            for i,k in enumerate(ARMS):
                idx=j*len(ARMS)+i
                item=score(raw,folder/'prices',idx,draw,groups,game)
                price=price_rows(folder/'prices'/f'control{idx}-all-{draw}.jsonl.zst')
                if any(v['probabilities']!=ref[1][s]['probabilities'] for s,v in price.items()):
                    raise ValueError('changed opening hand')
                panel[k]=compact(item,price,groups)
            draws.append(dict(draw=draw,arms=panel))
        if len(draws)!=2:
            raise ValueError('missing draw')
        yield dict(code=c,seed=t['seed'],stats=m['stats'],boards=raw['eval_boards'],draws=draws)


def delta(r,arm,base,group):
    def field(row,k):
        return row[k] if k in row else row[group][k]
    return [mean(field(v['arms'][arm],k)-field(v['arms'][base],k) for v in r['draws']) for k in KEYS]


def describe(data):
    for base in ('scaled','joint','full','extra'):
        for group in ('old','own'):
            vals=[delta(s,'shape',base,group) for s in data]
            cols=list(zip(*vals,strict=True))
            print(base,group,[sum(y<0 for y in v) for v in cols],[round(mean(v),7) for v in cols])
            if group=='own' and base=='scaled':
                for t,v in zip(data,vals,strict=True):
                    print(t['seed'],[round(x,7) for x in v])


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('study',type=Path)
    p.add_argument('records',type=Path)
    p.add_argument('--check',action='store_true')
    a=p.parse_args()
    source=a.records/'closing-transfer.json'
    prior=load(a.records/'closing-support.json')
    if prior['source']!=checksum(source):
        raise ValueError('mismatched previous data')
    data=[r for c in load(source) for r in collect(a,c,prior['rows'])]
    file=a.records/'closing-shape.json'
    if a.check:
        if load(file)!=data:
            raise ValueError('mismatched report')
    else:
        write(file,data)
    describe(data)
