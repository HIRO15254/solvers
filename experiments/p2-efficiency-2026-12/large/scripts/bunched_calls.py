"""Cash-only HU equity approximation with folds, collapsing three outcomes to one.

Full ranges and the same preceding folds for all blind-vs-blind pots. Combine
board-rank information once per fold history, not once per terminal or seat.
The result does not capture betting on later streets.
"""
from argparse import ArgumentParser
import json
from math import comb
from pathlib import Path
from time import perf_counter

import numpy as np

from call_transport import compare, equity_table, outcome_counts, read_blinds
from checked_blinds import CLASS, COMBOS, extract
from screen import checksum


def rank_slope(ordinary, ranked):
    counts = outcome_counts(ranked,5)
    total = outcome_counts(ordinary,2)
    if not np.array_equal(counts.sum(2),5*total):
        raise ValueError('inconsistent rank table')
    # The class grid starts at aces. The cache stores rank zero for deuces.
    face = np.eye(13)[::-1]
    held = face[np.arange(169)//13]+face[np.arange(169)%13]
    free = 4.-held[:,None,:]-held[None,:,:]
    div = np.asarray(COMBOS)[:,None]*comb(48,5)
    def centered(x):
        return (x-free*(x.sum(2)[:,:,None]/48.))/div[:,:,None]
    return (centered(counts[:,:,:,0]+.5*counts[:,:,:,1]),
            centered(counts[:,:,:,1]),total[:,:,1]/div)


def fold_weights(folds):
    """Walk each prior fold given a representative hand, then with no hero."""
    a,b = np.triu_indices(52,1)
    representatives = np.unique(CLASS[a,b],return_index=True)[1]
    decks = np.ones((170,52))
    decks[np.arange(169),a[representatives]] = 0.
    decks[np.arange(169),b[representatives]] = 0.
    chance = np.ones(170)
    for p in folds:
        if p.shape!=(169,) or not ((p>=0.)&(p<=1.)).all():
            raise ValueError('invalid fold weights')
        kernel = p[CLASS]
        np.fill_diagonal(kernel,0.)
        used = decks*(decks@kernel)
        taken = .5*used.sum(1)
        total = .5*(decks.sum(1)**2-(decks*decks).sum(1))
        if min(taken)<=0.:
            raise ValueError('unreachable blind subgame')
        chance *= taken/total
        decks -= used/taken[:,None]
        np.maximum(decks,0.,out=decks)
    no_hand = decks[-1,::4][::-1]
    return chance[:-1]/chance[-1],no_hand/no_hand.mean()-1.


def adjustments(folds,table,tilt):
    fit,slope = fold_weights(folds)
    den,won = table
    denominator = den*fit
    equity_slope,tie_slope,tied = tilt
    matrix = won+equity_slope@slope
    ties = tied+tie_slope@slope
    if not ((matrix>=-1e-10)&(matrix<=den+1e-10)).all():
        raise ValueError('invalid tilted equity')
    numerator = matrix*fit
    return [('fit',denominator,won*fit,None),('board',denominator,numerator,None),
            ('chips',denominator,numerator,ties*fit)]


def run(a):
    t2,rank = a.cache/'t2-v1.bin',a.cache/'t2-ranks-v1.bin'
    table = equity_table(t2)
    tilt = rank_slope(t2,rank)
    results = []
    for run,profile in a.pair:
        folds = extract(profile,a.seats)[0][:-2]
        start = perf_counter()
        options = adjustments(folds,table,tilt)
        elapsed = perf_counter()-start
        lines,ids = read_blinds(a.reader,run,profile,a.seats,a.stack,table,alternatives=options)
        locked = [r for r in lines.values() if r['locked']]
        if not locked:
            raise ValueError('need all-ins for validation')
        errors = {key:float(max(abs(r[key]-r['gap']).max() for r in locked))
                  for key in ('cd','fit','board','chips')}
        results.append((lines,dict(ids,locked=len(locked),max_error=errors,seconds=elapsed)))
        print('CALL_TABLE',a.seats,ids['iterations'],errors,elapsed,flush=True)
    if len(results)<2 or len({ids['config'] for _,ids in results})!=1:
        raise ValueError('need matching configurations')
    trials = {}
    for key in ('cd','fit','board','chips'):
        cases = [{k:dict(v,cd=v[key]) for k,v in data.items()} for data,_ in results]
        trials[key] = [compare(old,cases[-1]) for old in cases[:-1]]
    return dict(table=checksum(t2),ranks=checksum(rank),reader=checksum(a.reader),seats=a.seats,
                stack=a.stack,sources=[s for _,s in results],trials=trials)


if __name__=='__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('reader',type=Path)
    p.add_argument('cache',type=Path)
    p.add_argument('--pair',type=Path,nargs=2,action='append',required=True)
    p.add_argument('--seats',type=int,required=True)
    p.add_argument('--stack',type=int,required=True)
    p.add_argument('--out',type=Path,required=True)
    args = p.parse_args()
    doc = run(args)
    with args.out.open('x',encoding='utf8') as f:
        json.dump(doc,f,indent=2,allow_nan=False)
        f.write('\n')
