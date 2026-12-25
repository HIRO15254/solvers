"""Matched decomposition on each RFI hand. Only use actual replay for non-linear metrics."""
from argparse import ArgumentParser
import json
import math
import struct
from pathlib import Path
from statistics import mean

from compare import CLASSES
from menu_transfer import SEEDS,FIELDS,MODES,paths,load,checksum,write,report
from sync_report import weighted,rfi_rows
from transfer_scores import cohort,measure


def summarize(hands):
    def metric(fn):
        return weighted([fn(*p['values']) for p in hands],[p['weight'] for p in hands])
    return dict(count=len(hands),total=metric(lambda a,x,b:abs(b-a)),table=metric(lambda a,x,b:abs(x-a)),
                hu=metric(lambda a,x,b:abs(b-x)),table_signed=metric(lambda a,x,b:x-a),hu_signed=metric(lambda a,x,b:b-x),
                total_flip=metric(lambda a,x,b:a*b<0),table_flip=metric(lambda a,x,b:a*b<0 and x*b>0),
                hu_flip=metric(lambda a,x,b:a*b<0 and a*x>0),offset=metric(lambda a,x,b:(x-a)*(b-x)<0))


def fixed_prices(file,fixed,game):
    prices=rfi_rows(file)
    if any(r['actions']!=['fold',f'raise-to:{game.opening}'] for r in prices.values()):
        raise ValueError('changed PF menu')
    m=measure(prices,fixed)
    return {(s,CLASSES[h]):prices[s]['ev'][h][1]-prices[s]['ev'][h][0] for s,(_,w) in fixed.items() for h in w},m


def rounding(gap,seat,game):
    # The fold price is constant (zero, or the posted half blind).
    # eval.rs stores each open price after one f64 -> f32 conversion.
    value=gap-(1/game.bb if seat==1 else 0.)
    if struct.unpack('f',struct.pack('f',value))[0]!=value:
        raise ValueError('expected a binary32 open value')
    return math.ldexp(1.,max(-150,math.frexp(value)[1]-25)) if value else 2.**-150


def residual(checks,kind,error,bound):
    checks[kind]=max(checks[kind],abs(error))
    if abs(error)>bound:
        raise ValueError(('outside combined four-price rounding interval',kind,error,bound))
    checks['max_fraction']=max(checks['max_fraction'],abs(error)/bound)


def analyze(a,c):
    _,game,selector=paths(a.study,c)
    root=a.study/'study179'/c
    old,new=[a.records/f'{kind}-{c}.json' for kind in ('split-rebank','menu-transfer')]
    prior,current=map(load,(old,new))
    ref=a.records/f'menu-hands-{c}.json'
    source=load(ref)
    if source['sources']!=[checksum(old),checksum(new)] or checksum(selector/'pf-all.json')!=current['cohort']:
        raise ValueError('unmatched pricing reference')
    hand_path=selector/'pf-all.json'
    fixed=cohort(hand_path,f'raise-to:{game.opening}')
    forward,reverse=[load(root/k/'prices.json') for k in ('table','hu')]
    for arm,grades,hu,table,count in [('table',forward,prior['bank']['sha256'],current['bank'],4),
                                      ('hu',reverse,current['bank'],prior['bank']['sha256'],1)]:
        if (grades['sha256']!={**hu,'frozen-tables.bin':table['frozen-tables.bin']} or grades['profiles']!=current['profiles'][:count] or
                any(grades[k]!=prior['bank'][k] for k in ('binary','eval_seed','eval_boards','threads')) or
                [(r['name'],r['seed']) for r in grades['scores']]!=[(f'control{i}-all',current['draw']+j) for i in range(count) for j in range(2)]):
            raise ValueError(('wrong crossover',arm))
    panel=report(root,game,forward,modes=MODES,prices_dir=root/'table/prices',fixed_paths=[hand_path]*2)['paired']
    for group in panel.values():
        for row in group:
            row.pop('other')
    seen={}
    checks=dict(sb=0.,draw=0.,reverse=0.,matched=0,max_fraction=0.)
    samples=[]
    reversed_scores=[]
    for j,point in enumerate(source['samples']):
        i,draw=point['learner'],point['draw']
        if j!=i*2+draw-current['draw']:
            raise ValueError('input order mismatch')
        back=None
        if i==0:
            rev=root/'hu/prices'/f'control0-all-{draw}.jsonl.zst'
            back,stats=fixed_prices(rev,fixed,game)
            ev=reverse['scores'][j]['eval']
            reversed_scores.append(dict(draw=draw,price_hash=checksum(rev),conv=ev['nash_conv']/game.seats,
                                        held=ev['held_nash_conv']/game.seats,**stats))
        for m,mode in enumerate(MODES):
            file=root/'table/prices'/f'control{2*i+m}-all-{draw}.jsonl.zst'
            mix,stats=fixed_prices(file,fixed,game)
            if any(stats[k]!=panel[mode][j][k] for k in ('absolute','signed','bias')):
                raise ValueError('wrong price index')
            hands=[]
            for item in point['hands']:
                s,h=item['seat'],item['hand']
                start,end=item['price'][m::2]
                middle=mix.pop((s,h))
                change=middle-start
                key=(s,h,i,m)
                if game.seats==3 and s==1:
                    checks['sb']=max(checks['sb'],abs(change))
                bound=rounding(start,s,game)+rounding(middle,s,game)
                if key in seen:
                    previous,old_bound=seen.pop(key)
                    residual(checks,'draw',change-previous,bound+old_bound)
                else:
                    seen[key]=change,bound
                reverse_value=None
                if back is not None and not m:
                    reverse_value=back.pop((s,h))
                    checks['matched']+=1
                    residual(checks,'reverse',change-(end-reverse_value),
                             bound+rounding(end,s,game)+rounding(reverse_value,s,game))
                hands.append(dict(seat=s,hand=h,weight=item['weight'],values=[start,middle,end],reverse=reverse_value))
            if mix or (back is not None and not m and back):
                raise ValueError('missing fixed hand')
            samples.append(dict(mode=mode,draw=draw,learner=i,price_hash=checksum(file),hands=hands,overall=summarize(hands),
                                seats={str(s):summarize([z for z in hands if z['seat']==s]) for s in fixed}))
    if seen or checks['matched']!=2*sum(len(w) for _,w in fixed.values()) or checks['sb']!=0.:
        raise ValueError(('non-additive open EV or invalid negative control',checks))
    print('IDENTITY',c,checks)
    result=dict(case=c,source=checksum(ref),panel=panel,reverse=reversed_scores,checks=checks,samples=samples,
                evaluations={k:checksum(root/k/'prices.json') for k in ('table','hu')},seconds=[r['wall'] for r in (forward,reverse)])
    out=a.records/f'menu-components-{c}.json'
    if a.check:
        if load(out)!=json.loads(json.dumps(result,allow_nan=False)):
            raise ValueError('changed component receipt')
    else:
        write(out,result)
    for mode in MODES:
        for s in ['overall',*samples[0]['seats']]:
            rows=[r['overall'] if s=='overall' else r['seats'][s] for r in samples if r['mode']==mode]
            print(mode,s,{k:round(mean(r[k] for r in rows),6) for k in rows[0]})
        print('QUALITY',c,mode,[[round(mean(r[f] for r in scores[mode]),7) for f in FIELDS] for scores in (prior['paired'],panel,current['paired'])])


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('study',type=Path)
    p.add_argument('records',type=Path)
    p.add_argument('cases',nargs='+',choices=SEEDS)
    p.add_argument('--check',action='store_true')
    a=p.parse_args()
    for c in a.cases:
        analyze(a,c)
