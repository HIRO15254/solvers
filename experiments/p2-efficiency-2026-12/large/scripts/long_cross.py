"""Cross independent bank depth and the RFI cohort depth for each matched PF and learner."""
from argparse import ArgumentParser
import math
from pathlib import Path
from statistics import mean

from ahead_flow import MODES as EARLY
from long_bank import CASES,MODES,PERIODS,checksum,load,select,setup,strategies,write
from sync_report import opener,rows
from transfer_scores import measure


FIELDS=('conv','held','absolute','bias','signed')


def contrast(x,y):
    if len(x)!=len(y) or len(x)!=4:
        raise ValueError('incomplete comparison')
    for a,b in zip(x,y,strict=True):
        if any(a[k]!=b[k] for k in ('draw','learner')):
            raise ValueError('unrelated pairing')
    return {k:[a[k]-b[k] for a,b in zip(x,y,strict=True)] for k in FIELDS}


def score(a,c):
    game,old,_=setup(a.study,c)
    new=a.study/'study152'/c/'bank'
    fp=a.records/f'long-bank-{c}.json'
    meta=load(fp)
    ref=a.records/f'long-grade-{c}.json'
    base=load(ref)
    initial=load(a.records/f'ahead-flow-{c}.json')
    short=load(a.records/f'full-grade-{c}.json')
    draw=meta['draw']
    if (meta['reference']!=checksum(ref) or checksum(new/'trial.json')!=meta['trial'] or
            base['prices']['eval_seed']!=draw or base['prices']['eval_boards']!=meta['boards'] or
            initial['cohort']!=checksum(old/'pf-all.json') or meta['hashes']['pf-all.json']!=checksum(new/'pf-all.json')):
        raise ValueError('incorrect continuation or cohort')
    fixed={80:select(old,game),240:select(new,game)}
    files=strategies(a.study,c)
    trials={(s['name'],s['seed']):s['eval'] for s in load(new/'trial.json')['scores']}
    results={k:{h:{t:{m:[] for m in MODES} for t in PERIODS} for h in PERIODS} for k in PERIODS}
    for i,((t,g,m),pf) in enumerate(files.items()):
        learner='ab'.index(g)
        if t==240:
            data,prices,idx=base['paired'][m],a.study/'study151'/c/'eval',learner*len(MODES)+MODES.index(m)
            saved=base['prices']
        elif m=='full':
            data,prices,idx=short['samples'],a.study/'study150'/c/'eval',learner
            saved=short['prices']
        else:
            data=initial['paired'][m]
            prices=a.study/'study146'/c/'prices'
            idx=learner*len(EARLY)+EARLY.index(m)
            saved=initial['bank']
        if (checksum(pf)!=meta['profiles'][i] or saved['profiles'][idx]!=meta['profiles'][i] or
                any(saved[k]!=base['prices'][k] for k in ('sha256','threads','binary','eval_seed','eval_boards'))):
            raise ValueError('incorrect PF or continuation')
        for j in range(2):
            before=data[2*learner+j]
            seed=draw+j
            if before['draw']!=seed or before['learner']!=learner:
                raise ValueError('wrong draw')
            ev=trials[f'control{i}-all',seed]
            if len(ev['seats'])!=game.seats or abs(sum(s['gain'] for s in ev['seats'])-ev['nash_conv'])>1e-9:
                raise ValueError('incorrect seat sum')
            for age,src,file_index in ((80,prices,idx),(240,new,i)):
                action={}
                checked=False
                for row in rows(src/f'control{file_index}-all-{seed}.jsonl.zst'):
                    if row['path']==[f'raise-to:{game.opening}'] and row['actor']==1:
                        checked=(row['actions'][0]=='fold' and all(p and math.isclose(p[0],-1/game.bb,abs_tol=1e-8) for p in row['ev']))
                    if opener(row):
                        if row['actions']!=['fold',f'raise-to:{game.opening}']:
                            raise ValueError('changed decision')
                        action[row['actor']]=row
                if not checked:
                    raise ValueError('wrong chip units')
                for h,cohort in fixed.items():
                    metric=measure({s:action[s] for s in cohort},cohort)
                    if age==80 and h==80 and any(before[k]!=metric[k] for k in ('absolute','signed','bias')):
                        raise ValueError('earlier results not reproduced')
                    pair=(before['conv'],before['held']) if age==80 else (ev['nash_conv']/game.seats,ev['held_nash_conv']/game.seats)
                    results[age][h][t][m].append(dict(learner=learner,draw=seed,conv=pair[0],held=pair[1],**metric))
    for age,panel in results.items():
        for h,d in panel.items():
            horizon=contrast(d[240]['all'],d[80]['all'])
            adjust=contrast(d[240]['full'],d[240]['following'])
            print('CROSS_AGE',c,age,h,[[round(mean(series[k]),7) for k in FIELDS] for series in (horizon,adjust)],flush=True)
    write(a.records/f'long-cross-{c}.json',dict(case=c,bank=checksum(fp),counts=meta['counts'],matrix=results))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('study',type=Path)
    p.add_argument('records',type=Path)
    p.add_argument('cases',nargs='+',choices=CASES)
    a=p.parse_args()
    for c in a.cases:
        score(a,c)
