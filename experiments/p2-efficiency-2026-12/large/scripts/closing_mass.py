"""Full-range Cash: reproduce the two distinct native BB closing weights.

All players in `folds` have left in order. Only the opener and a single
caller remain ahead of BB. No approximation of the other players' HU EVs.
"""
import numpy as np

from checked_blinds import CLASS, COMBOS


def decks():
    a,b = np.triu_indices(52,1)
    kinds,ix = np.unique(CLASS[a,b],return_index=True)
    np.testing.assert_array_equal(kinds,np.arange(169))
    hands = np.ones((170,52))
    hands[kinds,a[ix]] = 0.
    hands[kinds,b[ix]] = 0.
    return hands


LIVE = decks()


def matrix(freq):
    x = np.asarray(freq,dtype=float)
    if x.shape!=(169,) or not np.isfinite(x).all() or x.min()<0:
        raise ValueError('expected nonnegative full-range class vector')
    m = x[CLASS]
    np.fill_diagonal(m,0.)
    return m


def draw(deck,line,advance=True):
    # Both numerator and denominator count *ordered* cards of this hand.
    total = deck.sum(1)**2-np.einsum('ij,ij->i',deck,deck)
    hits = (deck@matrix(line))*deck
    mass = hits.sum(1)
    if advance:
        valid = mass>0.
        deck[valid] = np.maximum(0.,deck[valid]-2*hits[valid]/mass[valid,None])
    return mass/total


def paired(first,second):
    # Exact count of compatible pairs given a representative hero combo:
    # subtract pairs meeting on each card, add identical pairs back once.
    d = LIVE[:-1]
    a,b = matrix(first),matrix(second)
    one,two = (d@a)*d,(d@b)*d
    same = ((d@(a*b))*d).sum(1)/2
    mass = one.sum(1)*two.sum(1)/4-np.einsum('ij,ij->i',one,two)+same
    if mass.min() < -1e-8:
        raise ValueError('negative disjoint reach')
    return np.maximum(0.,mass)/(1225*1128)


def masses(folds,opener,caller):
    deck = LIVE.copy()
    prob = np.ones(170)
    for line in folds:
        prob *= draw(deck,line)
    if prob[-1]<=0.:
        raise ValueError('unreachable prefix')
    fit = prob[:-1]/prob[-1]
    base = prob[:-1]*COMBOS/1326
    call = base*paired(fit*opener,fit*caller)
    fold = base*draw(deck,opener)[:-1]*draw(deck,caller,False)[:-1]
    return call,fold
