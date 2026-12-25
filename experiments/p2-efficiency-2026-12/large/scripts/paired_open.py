"""Symmetric PF opening diagnostics for paired clock/end trials, no further replay required."""
from argparse import ArgumentParser
from math import fsum
from pathlib import Path
from statistics import mean

from compare import COMBOS
from ordered_train import GAMES_TRAIN,load,write
from screen import checksum
from train_leverage import MODES,SEEDS
from transfer_loss import price_rows
from transfer_scores import cohort,measure


def evaluate(draws,s,weights):
    total=fsum(weights.values())
    if not total:
        return None
    x,y=[p[s] for p in draws]
    if x['probabilities']!=y['probabilities'] or x['actions']!=y['actions']:
        raise ValueError('PF changed between draws')
    def hand(i):
        a,b=[p['ev'][i][1]-p['ev'][i][0] for p in (x,y)]
        p=x['probabilities'][i][1]
        return (abs(a)+abs(b))/2,(a+b)/2,a*b,((int(a>0)-p)*b+(int(b>0)-p)*a)/2,p
    values=[(w/total,hand(i)) for i,w in weights.items()]
    return {k:fsum(w*r[j] for w,r in values) for j,k in enumerate(('absolute','signed','cross','held','open'))}


def collect(path,root):
    z=load(path)
    c=z['case']
    first=z['bank']['eval_seed']
    fixed=[]
    out={}
    for i,g in enumerate('ab'):
        a,b=[root/c/f'{g}-{m}/pf-all.json' for m in MODES]
        if [checksum(a),checksum(b)]!=z['bank']['profiles'][4*i+1:4*i+4:2]:
            raise ValueError('wrong fixed strategies')
        fixed.append([cohort(f,f'raise-to:{GAMES_TRAIN[c].opening}') for f in (a,b)])
    for j,stage in enumerate(('clock','end')):
        records=[]
        for i,(a,b) in enumerate(fixed):
            prices=[]
            for k,m in enumerate(MODES):
                control=i*4+2*k+j
                draws=[price_rows(root/c/'prices'/f'control{control}-all-{d}.jsonl.zst') for d in (first,first+1)]
                for index,v in enumerate(draws):
                    calc=measure(v,a)
                    ref=z[stage]['paired'][m][2*i+index]
                    if ref['draw']!=first+index or any(calc[key]!=ref[key] for key in ('signed','absolute','bias')):
                        raise ValueError('different quote')
                prices.append(draws)
            seats={}
            for s,(history,w) in a.items():
                other=b[s][1]
                groups={'base':w,'candidate':other,'both':{h:min(w[h],other[h]) for h in w.keys() & other.keys()},
                        'either':{h:max(w.get(h,0),other.get(h,0)) for h in w.keys() | other.keys()},'full':dict(enumerate(COMBOS))}
                seats[s]={}
                for name,weights in groups.items():
                    pair=[evaluate(p,s,weights) for p in prices]
                    seats[s][name]=dict(count=len(weights),estimates=pair)
                    if name=='base':
                        for k,m in enumerate(MODES):
                            ref=z[stage]['paired'][m][2*i:2*i+2]
                            if abs(pair[k]['absolute']-mean(r['seat'][str(s)]['absolute'] for r in ref))>1e-12:
                                raise ValueError('different baseline hands')
            records.append(dict(seed=z['training'][i]['seed'],seats=seats))
        out[stage]=records
        for s in records[0]['seats']:
            for group in ('both','either','full'):
                parts=[r['seats'][s][group] for r in records]
                print('OPEN',c,stage,s,group,[p['count'] for p in parts],[[round(mean(p['estimates'][k][f] for p in parts),7)
                      for f in ('absolute','signed','cross','held','open')] for k in range(2)] if all(p['count'] for p in parts) else 'empty')
    return dict(source=checksum(path),**out)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('records',type=Path)
    p.add_argument('cases',nargs='+',choices=SEEDS)
    a=p.parse_args()
    for c in a.cases:
        write(a.records/f'leverage-open-{c}.json',collect(a.records/f'train-leverage-{c}.json',a.root))
