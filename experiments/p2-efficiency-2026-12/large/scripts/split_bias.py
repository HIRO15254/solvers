"""Decompose a change in absolute signed error without extra pricing or new hands."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from ordered_train import load,write
from screen import checksum


def penalty(x,d):
    return abs(x+d)-abs(x)


def explain(x,m,y,a,b):
    # Average the two orders of replacing the baseline x -> y and the
    # signed response a -> b. m is observed after replacing only the bank.
    def baseline(p,q):
        return mean(penalty(q,d)-penalty(p,d) for d in (a,b))
    old=penalty(x,a)
    new=penalty(y,b)
    bank=baseline(x,m)
    boards=baseline(m,y)
    response=mean(penalty(v,b)-penalty(v,a) for v in (x,y))
    if abs(new-old-bank-boards-response)>1e-12:
        raise ValueError('failed to reconstruct seat-level change')
    return dict(x=x,m=m,y=y,a=a,b=b,old=old,new=new,bank=bank,boards=boards,response=response)


def study(root,c):
    paths=[root/f'{stem}-{c}.json' for stem in ('ahead-flow','rebank','split-native-grade','split-rebank')]
    base,cross,first,second=map(load,paths)
    if (cross['control']!=first['ref'] or first['ref']!=checksum(paths[0]) or second['source']!=checksum(paths[2]) or
            base['bank']['sha256']!=first['prices']['sha256'] or base['cohort']!=second['cohort'] or
            any(second['bank']['sha256'][k]!=v for k,v in cross['hashes'].items()) or
            any(t['eval_boards']!=cross['eval_boards'] for t in (base['bank'],first['prices'],second['bank']))):
        raise ValueError('bank, boards or cohort mismatch')
    rows=[]
    for i,(orig,prior,mid,one,other,two) in enumerate(zip(base['paired']['following'],cross['samples']['old']['following'],
            cross['samples']['new']['following'],first['rows'],second['paired']['control'],second['paired']['first'],strict=True)):
        if (prior['old']['seat']!=orig['seat'] or any(v['learner']!=i//2 or v['draw']!=cross['draw']+i%2 for v in (orig,prior,mid,one)) or
                any(v['learner']!=i//2 or v['draw']!=second['bank']['eval_seed']+i%2 for v in (other,two))):
            raise ValueError('mismatched control')
        total=sum(v['weight'] for v in orig['seat'].values())
        seats={}
        for seat,w in orig['seat'].items():
            prices=[r['seat'][seat] for r in (orig,mid['old'],other,one,two)]
            if any(v[k]!=w[k] for v in prices for k in ('classes','weight')):
                raise ValueError('different fixed hands')
            x,m,y,f,g=(v['signed'] for v in prices)
            seats[seat]=dict(weight=w['weight']/total,hands=len(w['classes']),**explain(x,m,y,f-x,g-y))
        values={k:sum(v['weight']*v[k] for v in seats.values()) for k in ('old','new','bank','boards','response')}
        if max(abs(values['old']-one['bias']+orig['bias']),abs(values['new']-two['bias']+other['bias']))>1e-12:
            raise ValueError('seat contributions differ from measured aggregate')
        rows.append(dict(seed=base['training'][i//2]['seed'],before=orig['draw'],after=other['draw'],seats=seats,**values))
    if len(rows)!=4:
        raise ValueError('missing price pair')
    for a,b in zip(rows[::2],rows[1::2],strict=True):
        print('BIAS_PATH',c,a['seed'],*[round((a[k]+b[k])/2,7) for k in ('old','new','bank','boards','response')])
        for s in a['seats']:
            print('SEAT',s,*[round(mean(r['seats'][s][k] for r in (a,b)),7) for k in ('weight','x','m','y','a','b','old','new')])
    return dict(boards=cross['eval_boards'],sources={f.name:checksum(f) for f in paths},rows=rows)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',type=Path)
    args=p.parse_args()
    write(args.records/'split-bias.json',{c:study(args.records,c) for c in ('N3','N4')})
