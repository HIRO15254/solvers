"""Out-of-training metrics for different cash structures. Units checked by the SB fold cost."""
import json
import math
from statistics import mean

from compare import COMBOS
from sync_report import opener, rows, weighted


def cohort(path,opening):
    result={}
    for r in json.loads(path.read_bytes())['nodes']:
        if not opener(r):
            continue
        if r['actions']!=['fold',opening] or r['actor'] in result:
            raise ValueError('unexpected RFI actions')
        weights={i:COMBOS[i]*f*p for i,(f,p) in enumerate(r['probabilities']) if .1<=p<=.9}
        if not weights:
            raise ValueError('no fixed mixed hands')
        result[r['actor']]=(r['path'],weights)
    return result


def measure(prices,fixed):
    if prices.keys()!=fixed.keys():
        raise ValueError('incomplete RFI prices')
    by_seat={}
    for s,(path,w) in fixed.items():
        row=prices[s]
        if row['path']!=path or any(row['reach'][i]<=0 or row['ev'][i] is None for i in w):
            raise ValueError('missing or undefined EV')
        gap=[row['ev'][i][1]-row['ev'][i][0] for i in w]
        by_seat[s]=dict(classes=list(w),weight=sum(w.values()),absolute=weighted(map(abs,gap),w.values()),
                        signed=weighted(gap,w.values()))
    mass=[v['weight'] for v in by_seat.values()]
    return dict(absolute=weighted([v['absolute'] for v in by_seat.values()],mass),
                signed=weighted([v['signed'] for v in by_seat.values()],mass),
                bias=weighted([abs(v['signed']) for v in by_seat.values()],mass),seat=by_seat)


def report(root,game,t,*,modes=('all','mass','joint'),prices_dir=None,fixed_paths=None):
    opening=f'raise-to:{game.opening}'
    if fixed_paths is None:
        fixed_paths=[root/g/'pf-all.json' for g in 'ab']
    if len(fixed_paths)!=2:
        raise ValueError('expected two fixed profiles')
    fixed=[cohort(path,opening) for path in fixed_paths]
    scores={(s['name'],s['seed']):s['eval'] for s in t['scores']}
    paired={}
    summary={}
    for i,mode in enumerate(modes):
        panel=[]
        for learner in (0,1):
            name=f'control{learner*len(modes)+i}-all'
            for draw in (t['eval_seed'],t['eval_seed']+1):
                ev=scores[name,draw]
                prices={}
                checked=False
                for r in rows((prices_dir or root/'bank')/f'{name}-{draw}.jsonl.zst'):
                    if r['path']==['fold']*(game.seats-3)+[opening] and r['actor']==1:
                        if r['actions'][0]!='fold' or not all(a and math.isclose(a[0],-1/game.bb,abs_tol=1e-8) for a in r['ev']):
                            raise ValueError('unexpected SB fold cost in bb')
                        checked=True
                    if opener(r):
                        if r['actions']!=['fold',opening]:
                            raise ValueError('changed menu')
                        prices[r['actor']]=r
                if not checked:
                    raise ValueError('no SB response')
                gains={v['seat']:v['gain'] for v in ev['seats']}
                if len(gains)!=game.seats or abs(sum(gains.values())-ev['nash_conv'])>1e-9:
                    raise ValueError('inconsistent gain')
                panel.append(dict(learner=learner,draw=draw,conv=ev['nash_conv']/game.seats,
                                  held=ev['held_nash_conv']/game.seats,gains=gains,worst=max(gains.values()),
                                  other=measure(prices,fixed[1-learner]),**measure(prices,fixed[learner])))
        paired[mode]=panel
        summary[mode]={k:mean(row[k] for row in panel) for k in ('conv','held','absolute','signed','bias','worst')}
        summary[mode].update(other_abs=mean(row['other']['absolute'] for row in panel),
                             other_bias=mean(row['other']['bias'] for row in panel))
    return dict(paired=paired,summary=summary)
