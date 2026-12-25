"""Research-only two-fold collision correction on the fixed six-232/7500 profile.

Run with Python; all BLAS thread limits are set below before NumPy is imported.
The two folds with smallest effective combo count are selected before pricing.
Conditioned on each physical live pair, their joint mass and dead cards are
exact. Subsequent folds use the conditional mean residual deck, in that same
informative-first order; this neglects higher moments of the remaining deck.
The weak lines are diffuse on the primary real panel (report all four ECCs).
Constant weak lines instead integrate exactly, including their card moments.
All board prices use the existing first-order rank response, not exact boards.
"""
import argparse
from math import comb
import os
from pathlib import Path
from time import perf_counter

for var in ('OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'OMP_NUM_THREADS',
            'BLIS_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS'):
    os.environ[var] = '1'

import numpy as np

import rank_multi as rm
from closing_mass import draw, matrix

jc, jt = rm.jc, rm.jt
A, B, K, BITS, INC = rm.A, rm.B, rm.K, rm.BITS, rm.INCIDENCE
ASC_RANKS = np.eye(13)[12-A//4] + np.eye(13)[12-B//4]
IDS = np.arange(169)
DIVISOR = comb(48, 2)*comb(46, 2)
MODELS = ('native', 'rank', 'ordered', 'collision_rank_board', 'collision')


def divide(a, b):
    return np.divide(a, b, out=np.zeros_like(a), where=b > 0)


def disjoint_marginal(x, y, yn, ya, yb, bits, available):
    # A y-combo hitting both endpoints of x is necessarily x itself.
    remain = yn[:, None] - ya - yb + y
    # Cancellation can leave tiny ghost mass on empty support, or erase a
    # genuinely tiny disjoint tail. Re-sum only those ambiguous products over
    # disjoint combos, with nonnegative arithmetic and no absolute floor.
    rows, cols = np.where((x > 0) & (remain <= 64*np.finfo(float).eps*yn[:, None]))
    for row, col in zip(rows, cols, strict=True):
        other = available[row] & ((bits[col] & bits) == 0)
        remain[row, col] = y[row, other].sum()
    return x*remain


def sparse_pair(deck, folds):
    active = (folds > 0).any(axis=0)[K]
    a, b, bits, inc = A[active], B[active], BITS[active], INC[active]
    available = (deck[:, a]*deck[:, b]) > 0
    x, y = available*folds[0, K[active]], available*folds[1, K[active]]
    xc, yc = x@inc, y@inc
    dx = disjoint_marginal(x, y, y.sum(1), yc[:, a], yc[:, b], bits, available)
    dy = disjoint_marginal(y, x, x.sum(1), xc[:, a], xc[:, b], bits, available)
    return dx.sum(1), (dx+dy)@inc


def strong_pair(deck, folds):
    x, y = map(matrix, folds)
    xc, yc = (deck@x)*deck, (deck@y)*deck
    xt, yt = xc.sum(1)/2, yc.sum(1)/2
    same = (deck@(x*y))*deck
    independent = xt*yt
    total = independent - np.einsum('ij,ij->i', xc, yc) + same.sum(1)/2
    # For a fixed card i, sum x_ij*(Y-y_i-y_j+y_ij) over j.
    # Then add the symmetric y marginal, since disjoint deals never occupy
    # the same card twice. All of this contracts only 52-card matrices.
    upper = xc*yt[:, None] + yc*xt[:, None]
    occupied = upper - 2*xc*yc - (yc@x + xc@y)*deck + 2*same
    # The near-zero cases are ill-conditioned for aggregated subtraction.
    # Resolve on the original nonnegative per-combo support instead.
    unstable = ((total <= 1e-4*independent) & (independent > 0)) | np.any(
        (upper > 0) & (occupied <= 128*np.finfo(float).eps*upper), axis=1)
    if unstable.any():
        total[unstable], occupied[unstable] = sparse_pair(deck[unstable], folds)
    # A near-certain dead card must not leave ghost support for a later
    # fold. Compute its residual mass directly by excluding it as a blocker.
    left = total[:, None]*deck - occupied
    i, card = np.where((deck > 0) & (total[:, None] > 0) & (left <= 128*np.finfo(float).eps*total[:, None]))
    if len(i):
        without = deck[i]
        without[np.arange(len(i)),card] = 0.
        left[i,card] = sparse_pair(without, folds)[0]
    remaining = np.divide(left, total[:, None], out=deck.copy(), where=total[:, None]>0)
    return total/DIVISOR, remaining


def brute_pair(deck, folds):
    # Independent Cartesian-product control: materialize only disjoint tuples
    # and accumulate rank counts from their four explicit cards.
    available = (deck[A]*deck[B]) > 0
    x, y = [np.flatnonzero(available & (line[K] > 0)) for line in folds]
    i, j = np.nonzero((BITS[x, None] & BITS[y]) == 0)
    x, y = x[i], y[j]
    w = folds[0, K[x]] * folds[1, K[y]]
    mass = w.sum()
    counts = w @ (ASC_RANKS[x] + ASC_RANKS[y])
    return mass/DIVISOR, divide(counts, mass)


def pair_control(key, index, deck, folds, got, occupied):
    expected, counts = brute_pair(deck, folds)
    found = occupied.reshape(13,4).sum(1)[::-1]
    np.testing.assert_allclose(got, expected, rtol=1e-11, atol=0)
    np.testing.assert_allclose(found, counts, rtol=0, atol=2e-10)
    return dict(case=key['case'],cohort=key['cohort'],hand=key['hand'],villain=rm.CLS[K[index]],
                villain_card_1=int(A[index]),villain_card_2=int(B[index]),
                pair_mass=got,brute_pair_mass=expected,mass_abs_error=abs(got-expected),
                max_dead_rank_error=np.max(abs(found-counts)),
                **{f'dead_{r}':x for r,x in zip(rm.RANKS,found,strict=True)},
                **{f'brute_dead_{r}':x for r,x in zip(rm.RANKS,counts,strict=True)})


def tiny_tail_control():
    c = rm.CLS.index('AKo')
    ix = np.flatnonzero(rm.HERO_AVAILABLE(c) & (K==rm.CLS.index('87s')))[0]
    deck = jc.LIVE[c].copy()
    deck[[A[ix],B[ix]]] = 0.
    folds = np.array([rm.line({'AA':1.}), rm.line({'AA':.7,'55':1e-25})])
    mass, left = strong_pair(deck[None],folds)
    assert 0 < mass[0] < 1e-25
    return pair_control(dict(case='tiny_disjoint_tail',cohort='control',hand='AKo'),
                        ix,deck,folds,mass[0],deck-left[0])


def sparse_masses(c, ix, v, folds):
    # Exact four-fold synthetic support, at physical combo rather than class
    # resolution. Constant lines can be marginalized before enumerating.
    masks, weights = np.array([0], np.uint64), np.ones(1)
    div = rm.BASE
    n = 48
    for f in folds:
        if np.all(f == f[0]):
            weights *= f[0]
            continue
        allowed = rm.HERO_AVAILABLE(c) & (f[K] > 0)
        bits, p = BITS[allowed], f[K[allowed]]
        free = (masks[:, None] & bits) == 0
        masks, weights = (masks[:, None] | bits)[free], (weights[:, None]*p)[free]
        div *= comb(n, 2)
        n -= 2
    return v[K[ix]] * np.array([weights[(masks & b) == 0].sum() for b in BITS[ix]])/div


def board(c, d, start, remaining):
    slope = (divide(remaining, start)*48/40-1)[:, ::-1]*47/43
    tie = jc.TIES[c,d] + np.einsum('ij,ij->i', jc.TIE_GAIN[c,d], slope)
    equity = jc.WON[c,d] + np.einsum('ij,ij->i', jc.EQUITY[c,d], slope)
    return np.column_stack((equity-.5*tie,tie))/jc.VALID[c,d,None]


def walk(c, d, start, deck, folds, p, exact_uniform=False):
    for i, line in enumerate(folds):
        if exact_uniform and np.all(line == line[0]):
            left = 44-2*i
            p *= line[0]
            deck *= (left-2)/left
        else:
            p *= draw(deck, line)
    remaining = deck.reshape(-1,13,4).sum(2)
    return p, board(c, d, start, remaining), (start-remaining).sum(1)


def diagnostics(w, wt, exact=None):
    invalid = (wt.min(1) < -1e-12) | (wt.sum(1) > 1+1e-12)
    positive = w > 0
    z = w.sum()
    out = dict(mass=z, active_units=int(positive.sum()), invalid_payoff_units=int((positive & invalid).sum()),
               invalid_payoff_mass_share=w[invalid].sum()/z if z else np.nan,
               false_support_units='', false_support_mass_share='', missed_support_units='',
               missed_support_exact_mass_share='')
    if exact is not None:
        false = exact == 0
        out.update(false_support_units=int((positive & false).sum()),
                   false_support_mass_share=w[false].sum()/z if z else np.nan,
                   missed_support_units=int((~positive & ~false).sum()),
                   missed_support_exact_mass_share=exact[~positive].sum()/exact.sum() if not false.all() else np.nan)
    return out


def outcome(label, w, wt, pot, tie, cost, seconds, exact, dead=None):
    out = diagnostics(w, wt, exact)
    if out['mass'] > 0:
        price = (w@wt)@[pot,tie]/out['mass']-cost
        gap = '' if dead is None else float(np.max(abs(dead[w > 0]-8)))
    else:
        price, gap = np.nan, ''
    return dict(model=label, price_bb=price, evaluate_ms=seconds*1000, max_dead_total_error=gap, **out)


def evaluate(work, ref, secondary, check):
    key, _, (_, cost, pot, tie, v, f, order), ecc, _, _ = work
    c = rm.CLS.index(key['hand'])
    ix = np.flatnonzero(rm.HERO_AVAILABLE(c) & (v[K] > 0))
    d = K[ix]
    rough = v[d]/rm.BASE
    deck = np.broadcast_to(jc.LIVE[c], (len(ix),52)).copy()
    deck[np.arange(len(ix)), A[ix]] = deck[np.arange(len(ix)), B[ix]] = 0
    folds = f[order]
    b0 = perf_counter()
    base = jt.plain(c, IDS)
    rankmat = jt.rank_matrix(c, IDS)
    setup_ms = 1000*(perf_counter()-b0)
    exact = exact_class = None
    if key['cohort'].startswith('synthetic'):
        exact = sparse_masses(c, ix, v, folds)
        exact_class = np.bincount(d, exact, minlength=169)
        np.testing.assert_allclose(exact_class, rm.exact_sparse(c, v, f), rtol=5e-13, atol=0)
        np.testing.assert_allclose(exact.sum(), float(ref['exact_synthetic_mass']), rtol=5e-13, atol=0)

    t0 = perf_counter()
    _, mass, equity, ties, *_ = jc.kernel(f)
    nw, nwt = mass[c]*v, np.column_stack((equity[c]-.5*ties[c], ties[c]))
    nt = perf_counter()-t0
    t0 = perf_counter()
    hit = (rankmat.reshape(-1,169)@f.T).reshape(169,3,4)
    p = hit[:,0]
    rw, rwt = v*jc.VALID[c]/rm.BASE*p.prod(1), base+divide(hit[:,1:], p[:,None,:]).sum(2)
    rt = perf_counter()-t0
    start = deck.reshape(-1,13,4).sum(2)
    t0 = perf_counter()
    op, owt, od = walk(c, d, start, deck.copy(), folds, np.ones(len(d)))
    ow = rough*op
    ot = perf_counter()-t0
    t0 = perf_counter()
    pair_mass, left = strong_pair(deck, folds[:2])
    pt = perf_counter()-t0
    dead = deck-left
    assert np.min(dead)>-2e-10 and np.min(left)>-2e-10
    np.testing.assert_allclose(dead.sum(1), 4*(pair_mass>0), atol=2e-10, rtol=0)
    t0 = perf_counter()
    cp, cwt, cd = walk(c, d, start, left, folds[2:], pair_mass.copy(), exact_uniform=True)
    cw = rough*cp
    ct = pt+perf_counter()-t0
    assert np.isfinite(cw).all() and (cw >= 0).all()
    if exact is not None and np.all(folds[2:] == folds[2:,:1]):
        np.testing.assert_allclose(cw, exact, rtol=1e-11, atol=0)
        np.testing.assert_allclose(cd[cw > 0], 8, rtol=0, atol=2e-10)

    outcomes = [outcome('native', nw, nwt, pot, tie, cost, nt, exact_class),
                outcome('rank', rw, rwt, pot, tie, cost, rt, exact_class),
                outcome('ordered', ow, owt, pot, tie, cost, ot, exact, od),
                outcome('collision_rank_board', cw, rwt[d], pot, tie, cost, ct+rt, exact),
                outcome('collision', cw, cwt, pot, tie, cost, ct, exact, cd)]
    results = {r['model']:r for r in outcomes}
    prior = key['cohort'] != 'held_out'
    mass2 = rough@pair_mass*np.prod(folds[2:]@jc.N/1326)
    if prior:
        for model, label, ml in [('rank','rank','rank_mass'), ('ordered','joint_sorted','joint_sorted_mass')]:
            got = results[model]
            np.testing.assert_allclose(got['price_bb'], float(ref[label]), rtol=0, atol=1e-10)
            np.testing.assert_allclose(got['mass'], float(ref[ml]), rtol=5e-12, atol=0)
        np.testing.assert_allclose(mass2, float(ref['two_exact_mass']), rtol=5e-12, atol=0)
        if key['cohort']=='real':
            np.testing.assert_allclose([results['native']['price_bb'], nw.sum()],
                                       [float(ref['display']), float(ref['native_call_mass'])], rtol=5e-12)
    else:
        # Previously reported Rank/Ordered used a joint tail; bound that
        # implementation difference rather than equating the contractions.
        tail_bound = float(ref['tail_max_bb'])
        for model in ('ordered','rank'):
            assert abs(results[model]['price_bb']-float(ref[model])) < 2*tail_bound+1e-9

    p_phys, se = float(ref['physical']), float(ref['physical_se'] if prior else ref['se'])
    m_phys = float(ref['physical_mass'])
    alt_price, alt_se, alt_mass, alt_mass_se = secondary
    for row in outcomes:
        mass = row['mass']
        error = row['price_bb']-p_phys
        row.update(key, aggregation_unit='villain_class' if row['model'] in ('native','rank') else 'villain_combo',
                   cost=cost, pot=pot, tie=tie, **{f'ecc_{i+1}':ecc[k] for i,k in enumerate(order)},
                   physical_price_bb=p_phys, physical_price_se=se, physical_mass=m_phys,
                   physical_mass_se=ref.get('physical_mass_se',''), physical_accepted=ref['accepted'],
                   secondary_price_bb=alt_price, secondary_price_se=alt_se, secondary_mass=alt_mass,
                   secondary_mass_se=alt_mass_se, exact_mass='' if exact is None else exact.sum(),
                   price_error_bb=error, abs_price_error_bb=abs(error),
                   secondary_price_error_bb=row['price_bb']-alt_price,
                   mass_error=mass-m_phys, mass_relative_error=mass/m_phys-1 if m_phys>0 else np.nan,
                   exact_mass_error='' if exact is None else mass-exact.sum(),
                   exact_mass_relative_error='' if exact is None or not exact.sum() else mass/exact.sum()-1,
                   synthetic_false_class_count='' if exact is None else int(np.sum((exact_class == 0)&(
                       (nw if row['model']=='native' else rw if row['model']=='rank' else
                        np.bincount(d, ow if row['model']=='ordered' else cw, minlength=169))>0))),
                   model_mass_when_physical_zero=mass if m_phys == 0 else '',
                   rank_setup_ms=setup_ms if row['model'] in ('rank','collision_rank_board') else '',
                   strong_pair_ms=pt*1000 if row['model'].startswith('collision') else '',
                   strong_pair_uniform_weak_mass=mass2)

    checks = []
    if check:
        for i in np.unique(np.linspace(0,len(ix)-1,min(5,len(ix)),dtype=int)):
            checks.append(pair_control(key,ix[i],deck[i],folds[:2],pair_mass[i],dead[i]))
    return outcomes, checks


def summarize(rows):
    variants = [('real', lambda r:r['cohort']=='real'), ('held_out', lambda r:r['cohort']=='held_out'),
                ('synthetic',lambda r:r['cohort'].startswith('synthetic'))]
    out = []
    for cohort, include in variants:
        for label in MODELS:
            selected = [r for r in rows if r['model']==label and include(r)]
            for weight in (['equal','ID_hand_weight'] if cohort!='synthetic' else ['equal']):
                for price_ref in ('physical','secondary'):
                    if price_ref == 'secondary':
                        panel = [r for r in selected if np.isfinite(r['secondary_price_bb'])]
                    else:
                        panel = selected
                    if not panel:
                        continue
                    ok = [r for r in panel if np.isfinite(r[price_ref+'_price_bb']) and np.isfinite(r['price_bb'])]
                    def col(name):
                        return np.array([r[name] for r in ok],float)
                    w = col('weight') if weight!='equal' else np.ones(len(ok))
                    w /= w.sum()
                    error = col('price_bb')-col(price_ref+'_price_bb')
                    mref = col('exact_mass' if cohort=='synthetic' else 'physical_mass')
                    mre = col('mass')/mref-1
                    out.append(dict(cohort=cohort, model=label, weighting=weight, price_reference=price_ref,
                                    mass_reference='exact' if cohort=='synthetic' else 'physical', rows=len(panel),
                                    supported=len(ok), signed_bb=w@error, mae_bb=w@abs(error),
                                    max_abs_bb=np.max(abs(error)), signed_price_mc_se_bb=np.linalg.norm(w*col(price_ref+'_price_se')),
                                    mass_relative_bias=w@mre, mass_relative_mae=w@abs(mre), max_mass_relative_error=np.max(abs(mre)),
                                    invalid_payoff_rows=sum(r['invalid_payoff_units']>0 for r in panel),
                                    false_support_rows=sum(r['false_support_units'] not in ('',0) for r in panel),
                                    missed_support_rows=sum(r['missed_support_units'] not in ('',0) for r in panel),
                                    false_positive_total_mass_rows=sum(r['physical_mass']==0 and r['mass']>0 for r in panel),
                                    evaluate_median_ms=np.median([r['evaluate_ms'] for r in panel])))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--cache', type=Path, default=Path(os.environ['LOCALAPPDATA'])/'solvers/p2-trunk')
    args = ap.parse_args()
    t0 = perf_counter()
    table = args.cache/'t2-v1.bin'
    jc.VALID, jc.WON = jc.equity_table(table)
    jc.EQUITY, jc.TIE_GAIN, jc.TIES = jc.rank_slope(table,args.cache/'t2-ranks-v1.bin')
    nodes, actors, pairs = jc.load(rm.PUBLIC, rm.HERE.parent/'jam/profile-sums.f64')
    index = {(r['history'],r['hand']):r for r in pairs}
    real, _ = rm.real_cases(nodes, actors, pairs)
    work = real+rm.synthetic_cases()
    published = {(r['case'],r['hand']):r for r in jt.load(rm.PUBLIC/'rank-multi-prices.csv')}
    assert {(x[0]['case'],x[0]['hand']) for x in work} == published.keys()
    independent = {r['case']:r for r in jt.load(rm.PUBLIC/'rank-multi-crosscheck.csv')}
    tasks = []
    for i, x in enumerate(work):
        key = x[0]
        ref, ind = published[key['case'],key['hand']], independent[key['case']]
        alt = tuple(float(ind[k]) for k in ('jam_reference','jam_reference_se','jam_reference_mass','jam_reference_mass_se'))
        tasks.append((x,ref,alt,i in (0,5,10,15) or key['cohort']!='real'))
    heldout = jt.load(rm.PUBLIC/'third-hand-prices.csv')
    cv = {(r['history'],r['hand']):r for r in jt.load(rm.PUBLIC/'third-hand-independent.csv')}
    for i, r in enumerate(heldout):
        hist, hand = r['history'], r['hand']
        site = jc.site(nodes, actors, hist)
        f = np.array(site[-1])
        ecc, dep = rm.strength(f)
        order = np.argsort(ecc,kind='stable')
        key = dict(case=hist,cohort='held_out',seat=r['seat'],hand=hand,selection='published_third_hand_'+r['cohort'],
                   ecc_rank='',weight=float(r['weight']),node_reach_approx=float(index[hist,hand]['node_reach_approx']))
        ind = cv.get((hist,hand),{})
        alt = (float(ind.get('physical_cv','nan')),float(ind.get('physical_cv_se','nan')),np.nan,np.nan)
        tasks.append(((key,None,(*site[:-1],f,order),ecc,dep,None),r,alt,i in (0,10,20)))
    pre = perf_counter()-t0
    rows, checks = [], []
    for task in tasks:
        r, b = evaluate(*task)
        rows.extend(r)
        checks.extend(b)
    checks.append(tiny_tail_control())
    out = rm.HERE.parent/'ordered-live/collision'
    out.mkdir(parents=True, exist_ok=True)
    jc.output(out/'prices.csv', rows)
    jc.output(out/'summary.csv', summarize(rows))
    jc.output(out/'brute-controls.csv', checks)
    jc.output(out/'timing.csv', [dict(profile_iterations=7500,blas_threads=1,primary_real=len(real),
              synthetic=len(work)-len(real),held_out=len(heldout),brute_checks=len(checks),
              inputs_seconds=pre,total_seconds=perf_counter()-t0)])


if __name__ == '__main__':
    main()
