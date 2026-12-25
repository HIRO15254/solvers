"""Where can falling absolute RFI gaps hide greater directional bias? Reuse 204 quotes."""
from argparse import ArgumentParser
from math import fsum, isclose
from pathlib import Path
from statistics import mean

from closing_transfer import banks, checksum, inputs, load, write
from compare import CLASSES, COMBOS
from sync_report import opener
from transfer_loss import price_rows


ARMS=('extra','full','joint')
NAMES=('BTN','SB','BB','CO')
FIELDS=('absolute','bias','signed','loss')


def verify(a,b):
    if not isclose(a,b,rel_tol=0,abs_tol=1e-11):
        raise ValueError((a,b))


def quotes(study,c,src,j,row):
    base=study/f'study146/{c}/prices' if src=='old' else study/f'study147/{c}/bank'
    full=study/('study150/F/eval' if c=='F' else f'study149/{c}/{src}')
    slots=[(base,j*4+2),(full,j if c=='F' else j*2),(study/f'study204/{c}/{src}',j*2+1)]
    lines=[]
    for (source,i),arm in zip(slots,ARMS,strict=True):
        path=source/f'control{i}-all-{row["draw"]}.jsonl.zst'
        if checksum(path)!=row['modes'][arm]['file']:
            raise ValueError('changed grade')
        lines.append(price_rows(path))
    return lines


def seat_panel(s,source,sets,panel):
    fixed=source[s]
    q=[draw[i][s] for draw in panel for i in range(3)]
    if any(t['actions']!=fixed['actions'] or t['path']!=fixed['path'] for t in q):
        raise ValueError('changed menu')
    hands=[]
    for h,(f,p) in enumerate(fixed['probabilities']):
        weights={k:b[s][h] for k,b in sets.items() if h in b.get(s,{})}
        if .1<=p<=.9:
            weights['own']=COMBOS[h]*f*p
        if not weights:
            continue
        probs=[line['probabilities'][h][1] for line in q]
        if probs[:3]!=probs[3:] or probs[1]!=probs[2] or any(line['reach'][h]<=0 for line in q):
            raise ValueError('draw-dependent strategy, altered RFI or missing quote')
        gaps=[line['ev'][h][1]-line['ev'][h][0] for line in q]
        hands.append(dict(hand=CLASSES[h],p=[p,*probs[:3]],g=gaps,w=weights))
    return dict(seat=NAMES[s],hands=hands)


def metrics(seats,cohort):
    def weight(h):
        return h['w'].get(cohort,0.)
    total=fsum(weight(h) for s in seats for h in s['hands'])
    by_seat=[]
    for s in seats:
        hands=[h for h in s['hands'] if weight(h)]
        if not hands:
            continue
        def aggregate(fn):
            return fsum(weight(h)*fn(h) for h in hands)/total
        rows=[]
        for i in range(6):
            pos=aggregate(lambda h:max(h['g'][i],0.))
            neg=aggregate(lambda h:max(-h['g'][i],0.))
            signed=pos-neg
            loss=aggregate(lambda h:max(h['g'][i],0.)-h['p'][i%3+1]*h['g'][i])
            verify(aggregate(lambda h:h['g'][i]),signed)
            verify(aggregate(lambda h:abs(h['g'][i])),pos+neg)
            rows.append(dict(absolute=pos+neg,bias=abs(signed),signed=signed,loss=loss,positive=pos,negative=neg))
        by_seat.append(dict(seat=s['seat'],mass=aggregate(lambda h:1.),n=len(hands),rows=rows,
                            actual=aggregate(lambda h:float('own' in h['w']))))
    verify(fsum(t['mass'] for t in by_seat),1.)
    return by_seat


def compute(study,case):
    c=case['code']
    sets={k:{s['seat']:dict(zip(s['classes'],s['weights'],strict=True)) for s in v} for k,v in case['cohorts'].items()}
    _,choices=banks(study,c)
    for j,t in enumerate(case['training']):
        base=inputs(study,c,'ab'[j])[1]['base']
        if checksum(base)!=t['base']:
            raise ValueError('changed T')
        source={v['actor']:v for v in load(base)['nodes'] if opener(v)}
        for src in choices:
            records=[r for r in case['results'] if r['source']==src and r['learner']==t['seed']]
            if len(records)!=2 or records[0]['draw']+1!=records[1]['draw']:
                raise ValueError('missing pair')
            panel=[quotes(study,c,src,j,r) for r in records]
            seats=[seat_panel(s,source,sets,panel) for s in source]
            reports={}
            for group in (*sets,'own'):
                parts=metrics(seats,group)
                merged=[{k:fsum(t['rows'][i][k] for t in parts) for k in FIELDS} for i in range(6)]
                if group!='own':
                    for i,entry in enumerate(merged):
                        expected=records[i//3]['modes'][ARMS[i%3]][group]
                        for f in FIELDS[:3]:
                            verify(entry[f],expected[f])
                avg={k:[mean([merged[i][k],merged[i+3][k]]) for i in range(3)] for k in FIELDS}
                reports[group]=dict(avg=avg,parts=parts)
            yield dict(code=c,seed=t['seed'],src=src,seats=seats,draws=[r['draw'] for r in records],reports=reports)


def describe(rows):
    for src in ('old','new'):
        for group in ('old','new','own'):
            samples=[t['reports'][group] for t in rows if t['src']==src and group in t['reports']]
            for i in (0,1):
                diffs=[[x['avg'][k][2]-x['avg'][k][i] for x in samples] for k in FIELDS]
                print(src,group,ARMS[i],len(samples),[sum(v<0 for v in ds) for ds in diffs],[round(mean(ds),7) for ds in diffs])
    for r in rows:
        if r['src']=='old':
            k=r['reports']['own']['avg']
            print(r['seed'],[round(v[2]-v[0],7) for v in k.values()])


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('study',type=Path)
    p.add_argument('records',type=Path)
    p.add_argument('--check',action='store_true')
    a=p.parse_args()
    ref=a.records/'closing-transfer.json'
    data=[r for case in load(ref) for r in compute(a.study,case)]
    result=dict(source=checksum(ref),rows=data)
    out=a.records/'closing-support.json'
    if a.check:
        if load(out)!=result:
            raise ValueError('inconsistent breakdown')
    else:
        write(out,result)
    describe(data)
