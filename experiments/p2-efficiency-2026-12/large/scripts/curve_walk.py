"""Exact all-fold probability conditional on an opening class and any preceding fold."""
from argparse import ArgumentParser
from math import comb,prod
from pathlib import Path

import numpy as np

from checked_blinds import CLASS,COMBOS
from curve_balance import CODES,MODES
from ordered_train import load,write
from screen import checksum
from sequence_run import GAMES_COMPARE
from transfer_game import GAMES
from transfer_scores import cohort


FIRST={}
for a,b in zip(*np.triu_indices(52,1)):
    FIRST.setdefault(int(CLASS[a,b]),(a,b))


def _edge(matrix):
    degree=matrix.sum(axis=0)
    return degree,degree.sum()/2


def _avoid(a,b):
    # For two weighted pairs, subtract one count for each common card, then
    # add back a single count for an identical pair. Also get the sum after
    # deleting each possible third player's pair i,j without a deal loop.
    x,s=_edge(a)
    y,t=_edge(b)
    same=a*b
    z,u=_edge(same)
    def pair(v):return v[:,None]+v[None,:]
    both=s*t-x@y+u
    ab=a@b
    common=x@y-pair(a@y+b@x)+pair(z)+ab+ab.T
    common-=(x[:,None]-a)*(y[:,None]-b)+(x[None,:]-a)*(y[None,:]-b)
    rest=(s-pair(x)+a)*(t-pair(y)+b)-common+u-pair(z)+same
    np.fill_diagonal(rest,0.)
    return both,rest


def conditioned(cards,prior,replies):
    # All stack and menu inputs in this experiment are full-range and suit symmetric.
    hand=FIRST[cards]
    deck=np.delete(np.arange(52),hand)
    classes=CLASS[np.ix_(deck,deck)]
    def matrix(p):
        a=p[classes]
        np.fill_diagonal(a,0.)
        return a
    actions=[matrix(p) for p in (*prior,*replies)]
    first=comb(50,2)
    if len(actions) not in (2,3) or len(prior)>1:
        raise ValueError('expected two or three opponents with at most one prior fold')
    pair,rest=_avoid(*actions[-2:])
    den=(actions[0].sum()/2 if prior else first)*comb(48,2)
    if len(actions)==2:
        num=pair
    else:
        num=(rest*actions[0]).sum()/2
        den*=comb(46,2)
    if den<=0:
        raise ValueError('unreachable opening')
    return num/den


def lines(file,game):
    rows={tuple(x['path']):x for x in load(file)['nodes']}
    result={}
    def fold(path):
        r=rows[path]
        return np.asarray(r['probabilities'])[:,r['actions'].index('fold')]
    for i in range(game.seats-1):
        path=('fold',)*i
        if rows[path]['actions'][0]=='check':
            break
        after=(*path,f'raise-to:{game.opening}')
        prior=[fold(path[:j]) for j in range(i)]
        replies=[fold(after+('fold',)*j) for j in range(game.seats-i-1)]
        if after+('fold',)*len(replies) in rows:
            raise ValueError('not an uncontested pot')
        marginal=prod(np.dot(COMBOS,v)/1326 for v in replies)
        result[rows[path]['actor']]=(prior,replies,marginal,{})
    return result


def mean_fold(line,weights):
    total=0.
    raw=0.
    exact=0.
    for s,(_,w) in weights.items():
        before,reply,marginal,cache=line[s]
        for h,v in w.items():
            if h not in cache:
                cache[h]=conditioned(h,before,reply)
            if not 0<=cache[h]<=1:
                raise ValueError('invalid walk mass')
            total+=v
            raw+=v*marginal
            exact+=v*cache[h]
    return dict(frequency=raw/total,physical=exact/total)


def analyze(study,previous,out,code):
    record=out/code/'result.json'
    data=load(record)
    game=GAMES_COMPARE[code] if code=='A2' else GAMES[code]
    src=study/('study89' if code=='A2' else 'study69')/code
    fixed=[]
    inputs=[]
    for g,t in zip('ab',data['training'],strict=True):
        d=src/(f'{g}-all' if code=='A2' else g)
        f=d/'pf-all.json'
        if checksum(f)!=t['fixed']:
            raise ValueError('wrong fixed population')
        fixed.append(cohort(f,f'raise-to:{game.opening}'))
        files={'all':d/('pf-clock.json' if code=='A2' else 'pf-all.json'),
               **{m:out/code/f'{g}-{m}.json' for m in MODES[1:]}}
        if checksum(files['all'])!=t['before'] or any(checksum(files[m])!=t['changes'][m]['after'] for m in MODES[1:]):
            raise ValueError('wrong inputs')
        if code!='F':
            old=previous/code/'result.json'
            files['curve']=previous/code/f'{g}-curve.json'
            if checksum(old)!=data['source'] or checksum(files['curve'])!=load(old)['training']['ab'.index(g)]['after']:
                raise ValueError('wrong previous trial')
        inputs.append(files)
    values=[]
    for i,files in enumerate(inputs):
        v={}
        for m,f in files.items():
            line=lines(f,game)
            v[m]={'same':mean_fold(line,fixed[i]),'other':mean_fold(line,fixed[1-i])}
        values.append(v)
    pot=1+1/game.bb+game.ante
    print('WALK',code,{m:round(pot*np.mean([v[m]['same']['physical']-v['all']['same']['physical'] for v in values]),6) for m in values[0]})
    return dict(source=checksum(record),pot=pot,learners=values)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('study','previous','out','result'):
        p.add_argument(k,type=Path)
    a=p.parse_args()
    write(a.result,{c:analyze(a.study,a.previous,a.out,c) for c in CODES})
