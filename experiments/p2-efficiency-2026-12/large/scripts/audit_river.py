"""Isolate card aggregation on an exact river, not a replacement for the full postflop game."""
from argparse import ArgumentParser
from pathlib import Path
import numpy as np
from scipy.optimize import linprog
from scipy.sparse import csc_matrix, eye, hstack
from audit_duel_core import GRID, LABELS, COMBOS, COMBO_CLASS, COMBO_MASK, evaluate, card
from audit_prices import CLASSES, load, checksum, write


def deals(pf,board):
    cards=[card(12-GRID.index(v[0]),'cdhs'.index(v[1])) for v in board.split()]
    if len(set(cards))!=5 or CLASSES!=LABELS:
        raise ValueError('invalid board or grid')
    live=(COMBO_MASK & np.uint64(sum(1<<c for c in cards)))==0
    def reach(path,action):
        node,=[n for n in pf['nodes']if n['path']==path]
        return np.array(node['probabilities'])[COMBO_CLASS,node['actions'].index(action)]*live
    opener=reach([],'raise-to:3')
    fold=reach(['raise-to:3'],'fold')
    call=reach(['raise-to:3','fold'],'call:2')
    a,b=np.flatnonzero(opener),np.flatnonzero(call)
    # Sum the probability of an SB fold over all pairs avoiding the five board and four hole cards.
    matrix=np.zeros((52,52))
    matrix[tuple(COMBOS.T)]=fold
    matrix+=matrix.T.copy()
    per_card=matrix.sum(1)
    blocked=per_card[COMBOS].sum(1)-fold
    mass=fold.sum()-blocked[a,None]-blocked[b]
    for i in (0,1):
        for j in (0,1):
            mass+=matrix[COMBOS[a,i,None],COMBOS[b,j]]
    legal=(COMBO_MASK[a,None]&COMBO_MASK[b])==0
    mass[~legal]=0
    for i in np.linspace(0,len(a)-1,5,dtype=int):
        j=np.flatnonzero(legal[i])[0]
        expected=fold[(COMBO_MASK & (COMBO_MASK[a[i]]|COMBO_MASK[b[j]]))==0].sum()
        if abs(expected-mass[i,j])>1e-9:
            raise ValueError('different exact SB fold weight')
    mass*=opener[a,None]*call[b]
    if mass.min()<0 or not mass.sum()>0:
        raise ValueError('invalid conditional deal')
    mass/=mass.sum()
    ranks=evaluate([*cards,*COMBOS.T])
    sign=np.sign(ranks[a,None]-ranks[b])
    # BTN 3, SB 1, BB 3 + dead BBA 1: 8 gross. Single river bet of 4 after BB checks.
    # Both 8 and 16 pay 1. The odd chip on a tie goes to BB. All values from river entry.
    check=np.where(sign>0,7.,np.where(sign<0,0.,3.))
    called=check+4*sign
    base=float((mass*check).sum())
    return mass,sign,base,(mass*(7-check)).sum(1),mass*(called-7)


def solve(game,buckets):
    mass,sign,base,delta,interaction=game
    def groups(axis):
        if not buckets:
            return np.arange(mass.shape[1-axis])
        strength=.5+.5*(mass*sign*(1 if axis==1 else -1)).sum(axis)/mass.sum(axis)
        bins=np.clip(np.floor(strength*buckets+1e-12),0,buckets-1)
        return np.unique(bins,return_inverse=True)[1]
    left,right=groups(1),groups(0)
    if buckets:
        n,m=int(left.max())+1,int(right.max())+1
        a=np.bincount(left,weights=delta)
        b=np.bincount((m*left[:,None]+right).ravel(),weights=interaction.ravel(),minlength=n*m).reshape(n,m)
    else:
        a,b=delta,interaction
        n,m=b.shape
    # BTN maximizes a·x + sum_j min(0,(B^T x)_j). The row duals are BB's call policy.
    scale=1000.
    mat=hstack([-csc_matrix(b.T*scale),eye(m)],format='csc')
    lp=linprog(np.r_[-a*scale,-np.ones(m)],A_ub=mat,b_ub=np.zeros(m),bounds=[(0,1)]*n+[(None,0)]*m,method='highs-ds')
    if not lp.success:
        raise ValueError(lp.message)
    x=lp.x[:n];y=-lp.ineqlin.marginals
    def gaps(a,b,x,y):
        act=a+b@y;reply=x@b
        return float((act.clip(min=0)-x*act).sum()),float((reply*y-reply.clip(max=0)).sum())
    if sum(gaps(a,b,x,y))>1e-7 or min(y)<-1e-7 or max(y)>1+1e-7:
        raise ValueError('abstract best responses disagree with the LP')
    x=x[left];y=y[right]
    v=float(base+x@(delta+interaction@y))
    btn,bb=gaps(delta,interaction,x,y)
    if abs(v-(base-lp.fun/scale))>1e-7:
        raise ValueError('wrong lift from buckets to hands')
    return dict(buckets=buckets,rows=[n,m],value=v,btn=btn,bb=bb,conv=btn+bb)


def run(a):
    path=a.study/'study201/bank/pf-all.json'
    pf=load(path)
    result=dict(profile=checksum(path),river=[])
    for board in ('Ac 7h 2s 9d 3c','Kh Qh 8h 7s 2d','Tc Td 6s 6h 3d'):
        game=deals(pf,board)
        rows=[solve(game,b)for b in (2,4,16,0)]
        exact=rows[-1]
        for r in rows:
            if not r['value']-r['bb']-1e-7<=exact['value']<=r['value']+r['btn']+1e-7:
                raise ValueError('full game value outside best-response interval')
        print(board,[(x['rows'],round(x['conv'],7))for x in rows],flush=True)
        result['river'].append(dict(board=board,rows=rows))
    dest=a.records/'audit-river.json'
    if a.action=='check':
        old=load(dest)
        if old['profile']!=result['profile'] or len(old['river'])!=len(result['river']):
            raise ValueError('different source')
        for u,v in zip(old['river'],result['river'],strict=True):
            if u['board']!=v['board']:
                raise ValueError('different board')
            for x,y in zip(u['rows'],v['rows'],strict=True):
                if x['rows']!=y['rows'] or any(abs(x[k]-y[k])>1e-7 for k in ('buckets','value','btn','bb','conv')):
                    raise ValueError('different LP solution')
    else:
        write(dest,result)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('study',type=Path)
    p.add_argument('records',type=Path)
    p.add_argument('action',choices=('grade','check'))
    run(p.parse_args())
