"""Fold-likelihood ablation at frozen six-232/7500 all-in closing sites.

Run from repository root: python -B experiments/p2-efficiency-2026-12/large/scripts/residual_folds.py
Selection uses no repriced EVs: two known AKo histories, the three highest
original-weight remaining histories, and two with the smallest second ECC
among remaining histories with original row weight >= 1e-6. Within the last
cohort, use the highest-weight eligible hand. ECC is Kish effective combos
before card removal; retain the n lowest ECC lines, replacing the rest by 1
without dropping seats or changing any other frozen likelihood or payment.
`dose` is the number retained; `informative_folds` excludes already-constant
lines (one known AKo site has a structurally uninformative fourth fold).
Ordered keeps native fold order; ordered_ecc uses the previous informative-first
walk. Collision integrates the strongest two exactly, then walks remaining
lines in native relative order. It still uses a first-order board response.
Dose 0 has an analytical physical price from the exact HU table and doses
0–2 have analytical reach by marginalizing all constant folds. Suit-audit
provides a matched-board CV for other physical prices; jam_reference is an
independent raw-price and reach check at every dose. Uncertainty is sampler
uncertainty (32 i.i.d. blocks), not uncertainty over histories or checkpoints.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
from time import perf_counter

for var in ('OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'OMP_NUM_THREADS',
            'BLIS_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS', 'RAYON_NUM_THREADS'):
    os.environ[var] = '1'

import numpy as np

import ordered_collision as oc
import rank_multi as rm
from closing_mass import draw

jc, jt = rm.jc, rm.jt
STUDY = rm.HERE.parent
OUT = STUDY / 'residual-live/folds'
DISCOVERY = (('r3r12fffr36fr150', 'AKo'), ('r3r12ffr36ffr150', 'AKo'))
MIN_STRONG_WEIGHT = 1e-6
CI = 2.04  # two-sided 95%, Student t with 31 block degrees of freedom


def select(nodes, actors, pairs):
    def priority(r):
        return -float(r['weight']), r['history'], r['hand']

    top_by_site = {}
    by_key = {}
    for r in sorted(pairs, key=priority):
        top_by_site.setdefault(r['history'], r)
        by_key[r['history'], r['hand']] = r
    seen = {key for key, _ in DISCOVERY}
    selected = [('known_AKo', by_key[key]) for key in DISCOVERY]
    weighted = [r for key, r in top_by_site.items() if key not in seen][:3]
    selected.extend(('highest_weight', r) for r in weighted)
    seen.update(r['history'] for r in weighted)
    ranked = []
    for key, r in top_by_site.items():
        if key not in seen and float(r['weight']) >= MIN_STRONG_WEIGHT:
            ecc, _ = rm.strength(np.asarray(jc.site(nodes, actors, key)[-1]))
            ranked.append((np.sort(ecc)[1], priority(r), r))
    selected.extend(('low_second_ECC', r) for _, _, r in sorted(ranked)[:2])
    assert len(selected) == 7
    return selected


def case_data(cohort, row, nodes, actors):
    history, hand = row['history'], row['hand']
    path = nodes[history][0]
    hero = actors[path]
    folder_seats = [actors[path[:j]] for j, a in enumerate(path) if a == 'fold']
    jammer, = set(range(6)) - {hero, *folder_seats}
    _, cost, pot, tie, villain, folds = jc.site(nodes, actors, history)
    folds = np.asarray(folds)
    ecc, depletion = rm.strength(folds)
    order = np.argsort(ecc, kind='stable')
    c = rm.CLS.index(hand)
    ix = np.flatnonzero(rm.HERO_AVAILABLE(c) & (villain[rm.K] > 0))
    d = rm.K[ix]
    deck = np.broadcast_to(jc.LIVE[c], (len(ix), 52)).copy()
    deck[np.arange(len(ix)), rm.A[ix]] = deck[np.arange(len(ix)), rm.B[ix]] = 0
    start = deck.reshape(-1, 13, 4).sum(2)
    rough = villain[d] / rm.BASE
    base_pay = jt.plain(c, oc.IDS) @ [pot, tie]
    # Charge only the actual sunk contribution, including the BB ante. In a
    # BB-jammer line the closing caller need not commit the full stack.
    paid = int(hero in (1, 2))
    for j, a in enumerate(path):
        if actors[path[:j]] == hero:
            move, *amount = a.split(':')
            if move == 'raise-to':
                paid = int(amount[0])
            elif move == 'call':
                paid += int(amount[0])
    fold_ev = -(paid + int(hero == 2))
    np.testing.assert_allclose(fold_ev, float(row['mean_ev_b']), atol=1e-12, rtol=0)
    assert row['actor'] == rm.SEATS[hero]
    meta = dict(history=history, hand=hand, cohort=cohort, hero=rm.SEATS[hero],
                jammer=rm.SEATS[jammer], checkpoint=7500, seats=6, stack_bb=150,
                original_weight=float(row['weight']), original_node_reach_approx=float(row['node_reach_approx']),
                net_pot_bb=pot, tie_bb=tie, call_cost_bb=cost, fold_utility_bb=fold_ev,
                jammer_effective_combos=rm.strength(villain[None])[0][0],
                original_informative_folds=int(np.count_nonzero(np.ptp(folds, axis=1))),
                **{f'fold_{i+1}_seat': rm.SEATS[s] for i, s in enumerate(folder_seats)},
                **{f'fold_{i+1}_ecc': v for i, v in enumerate(ecc)},
                **{f'fold_{i+1}_depletion_l2': v for i, v in enumerate(depletion)},
                **{f'ecc_rank_{i+1}_fold': int(j+1) for i, j in enumerate(order)})
    return meta, c, villain, folds, order, d, deck, start, rough, base_pay


def model_row(model, weights, prices, classes, exact_class, ev=None):
    mass = weights.sum()
    cw = np.bincount(classes, weights, minlength=169)
    errors = (np.nan, np.nan) if exact_class is None else (
        cw[exact_class == 0].sum() / mass, exact_class[cw == 0].sum() / exact_class.sum())
    return dict(model=model, price_bb=(weights @ prices / mass if ev is None else ev), native_or_model_mass=mass,
                positive_units=int((weights > 0).sum()), positive_villain_classes=int((cw > 0).sum()),
                false_support_mass_share=errors[0], missed_support_mass_share=errors[1])


def evaluate(case, original, dose):
    meta, c, villain, folds, order, d, deck, start, rough, base_pay = case
    pot, tie, cost = (meta[k] for k in ('net_pot_bb', 'tie_bb', 'call_cost_bb'))
    active = np.sort(order[:dose])
    replaced = np.ones_like(folds)
    replaced[active] = folds[active]
    m_fold, m_call, equity, ties, *_ = jc.kernel(replaced)
    native_w = m_call[c] * villain
    native_price = equity[c]*pot + ties[c]*(tie-pot/2) - cost
    native_fold_mass = m_fold[c] @ villain
    ratio = native_fold_mass / native_w.sum()
    display = native_w @ native_price / native_w.sum()
    gap = display + (1-ratio)*meta['fold_utility_bb']
    if dose == 4:
        np.testing.assert_allclose([ratio, display, gap], [float(original[k]) for k in
            ('m_b_over_m_a', 'reported_delta_bb', 'objective_gap_per_mass_a')], rtol=0, atol=6e-5)

    # Constants can be dealt after the informative ones in the exact joint law.
    # Use this for the low-dose reach control and the exact-two Collision step.
    lines = folds[active]
    if dose <= 1:
        left = deck.copy()
        pair_p = np.ones(len(d)) if dose == 0 else draw(left, lines[0])
        # walk's exact-uniform convention assumes two folds have been consumed;
        # handle the zero/one-fold prefix with exact uniform thinning directly.
        cp = pair_p
        cwt = oc.board(c, d, start, (left*(40/(48-2*dose))).reshape(-1, 13, 4).sum(2))
    else:
        pair = order[:2]
        pair_p, left = oc.strong_pair(deck, folds[pair])
        if dose == 2:
            for i in (0, int(np.argmax(rough)), len(d)-1):
                brute, dead_ranks = oc.brute_pair(deck[i], folds[pair])
                np.testing.assert_allclose(pair_p[i], brute, rtol=1e-11, atol=0)
                found = (deck[i]-left[i]).reshape(13, 4).sum(1)[::-1]
                np.testing.assert_allclose(found, dead_ranks, rtol=0, atol=2e-10)
        tail_ids = np.flatnonzero(~np.isin(np.arange(4), pair))
        cp, cwt, dead = oc.walk(c, d, start, left, replaced[tail_ids], pair_p.copy(), exact_uniform=True)
        np.testing.assert_allclose(dead[cp > 0], 8., atol=2e-10, rtol=0)
    exact_class = np.bincount(d, rough*pair_p, minlength=169) if dose <= 2 else None
    op, owt, _ = oc.walk(c, d, start, deck.copy(), replaced, np.ones(len(d)))
    ep, ewt, _ = oc.walk(c, d, start, deck.copy(), replaced[order], np.ones(len(d)))
    values = [pot, tie]
    models = [model_row('training_gap', native_w, native_price, oc.IDS, exact_class, gap),
              model_row('native_display', native_w, native_price, oc.IDS, exact_class, display),
              model_row('ordered', rough*op, owt@values-cost, d, exact_class),
              model_row('ordered_ecc', rough*ep, ewt@values-cost, d, exact_class),
              model_row('collision', rough*cp, cwt@values-cost, d, exact_class)]
    exact_mass = exact_class.sum() if exact_class is not None else np.nan
    exact_price = exact_class@base_pay/exact_mass-cost if dose == 0 else np.nan
    if dose == 0:
        np.testing.assert_allclose([m['price_bb'] for m in models], exact_price, rtol=0, atol=2e-10)
        np.testing.assert_allclose([m['native_or_model_mass'] for m in models], exact_mass, rtol=2e-12)
    if dose <= 2:
        np.testing.assert_allclose(models[-1]['native_or_model_mass'], exact_mass, rtol=2e-12)
        assert models[-1]['false_support_mass_share'] == models[-1]['missed_support_mass_share'] == 0

    linear = (jc.EQUITY[c]*pot + jc.TIE_GAIN[c]*(tie-pot/2))/jc.VALID[c, :, None]
    req = dict(hero=c, ranges=np.vstack((villain, replaced)).tolist(), pot=pot, tie=tie)
    info = dict(history=meta['history'], hand=meta['hand'], cohort=meta['cohort'], dose=dose,
                informative_folds=int(np.count_nonzero(np.ptp(replaced, axis=1))),
                active_fold_indices=' '.join(str(j+1) for j in active),
                active_fold_eccs=' '.join(f'{meta[f"fold_{j+1}_ecc"]:.6f}' for j in active),
                native_fold_mass=native_fold_mass, native_fold_over_call=ratio, training_minus_display_bb=gap-display,
                exact_mass=exact_mass, exact_price_bb=exact_price,
                exact_positive_villain_classes=(int((exact_class > 0).sum()) if exact_class is not None else ''))
    return info, models, req, dict(base=base_pay.tolist(), linear=linear.tolist()), cost, exact_class


def requests(exe, rows):
    raw = subprocess.check_output([str(exe)], input=''.join(json.dumps(x)+'\n' for x in rows), text=True)
    return [json.loads(x) for x in raw.splitlines()]


def contrast_z(a, b, se_a, se_b):
    se = np.hypot(se_a, se_b)
    return (a-b)/se if se else (0. if a == b else np.nan)


def physical(info, cv, jam, ncv, njam, cost, exact_class):
    scale, blocks = cv
    b = np.asarray(blocks)
    assert b.shape == (32, 169, 21)
    np.testing.assert_array_equal(b[:, :, 8:].sum(2), 8*b[:, :, 7])
    p, _, _, af, _, _, exact, n = b[:, :, :8].sum(axis=1).T
    jam_scale, jam_blocks = jam
    jn, jp = np.asarray(jam_blocks, dtype=float).T
    assert len(jn) == 32 and n.sum() > 0 and jn.sum() > 0
    simple, simple_se = rm.estimate(p-cost*n, n)
    cv_price, cv_se = rm.estimate(exact+p-af-cost*n, n)
    jam_price, jam_se = rm.estimate(jp-cost*jn, jn)
    cv_mass, cv_mass_se = rm.estimate(scale*n, np.full(32, ncv/32))
    jam_mass, jam_mass_se = rm.estimate(jam_scale*jn, np.full(32, njam/32))
    if exact_class is not None:
        assert not np.any(b[:, exact_class == 0, 7])
    has_exact_price = np.isfinite(info['exact_price_bb'])
    has_exact_mass = np.isfinite(info['exact_mass'])
    data = dict(**info, suit_samples=ncv, suit_accepted=int(n.sum()), suit_acceptance=n.sum()/ncv,
                suit_observed_villain_classes=int((b[:, :, 7].sum(0) > 0).sum()),
                jam_samples=njam, jam_accepted=int(jn.sum()), jam_acceptance=jn.sum()/njam,
                suit_raw_price_bb=simple, suit_raw_price_se=simple_se,
                suit_cv_price_bb=cv_price, suit_cv_price_se=cv_se, jam_price_bb=jam_price, jam_price_se=jam_se,
                suit_mass=cv_mass, suit_mass_se=cv_mass_se, jam_mass=jam_mass, jam_mass_se=jam_mass_se,
                independent_price_z=contrast_z(cv_price, jam_price, cv_se, jam_se),
                independent_mass_z=contrast_z(cv_mass, jam_mass, cv_mass_se, jam_mass_se),
                suit_exact_mass_z=contrast_z(cv_mass, info['exact_mass'], cv_mass_se, 0.) if has_exact_mass else np.nan,
                jam_exact_mass_z=contrast_z(jam_mass, info['exact_mass'], jam_mass_se, 0.) if has_exact_mass else np.nan,
                suit_exact_price_z=contrast_z(cv_price, info['exact_price_bb'], cv_se, 0.) if has_exact_price else np.nan,
                jam_exact_price_z=contrast_z(jam_price, info['exact_price_bb'], jam_se, 0.) if has_exact_price else np.nan,
                physical_price_bb=info['exact_price_bb'] if has_exact_price else cv_price,
                physical_price_se=0. if has_exact_price else cv_se,
                physical_mass=info['exact_mass'] if has_exact_mass else cv_mass,
                physical_mass_se=0. if has_exact_mass else cv_mass_se)
    blocks = [dict(history=info['history'], hand=info['hand'], dose=info['dose'], block=i,
                   suit_accept=int(n[i]), suit_payout_bb=p[i], suit_cv_payout_bb=exact[i]+p[i]-af[i],
                   suit_proposal_scale=scale, jam_accept=int(jn[i]), jam_payout_bb=jp[i], jam_proposal_scale=jam_scale)
              for i in range(32)]
    return data, blocks


def summarize(rows):
    groups = {}
    for r in rows:
        for group in ('all', r['cohort']):
            groups.setdefault((group, r['dose'], r['model']), []).append(r)
    out = []
    for (group, dose, model), rs in sorted(groups.items()):
        er = np.array([r['error_bb'] for r in rs])
        se = np.array([r['physical_price_se'] for r in rs])
        halfwidth = CI*np.linalg.norm(se)/len(rs)
        out.append(dict(cohort=group, dose=dose, model=model, cases=len(rs),
                        mean_informative_folds=np.mean([r['informative_folds'] for r in rs]),
                        bias_bb=er.mean(), bias_ci_low_bb=er.mean()-halfwidth, bias_ci_high_bb=er.mean()+halfwidth,
                        mae_bb=np.abs(er).mean(), max_abs_error_bb=np.max(np.abs(er)),
                        biases_below_zero=int((er+CI*se < -1e-10).sum()),
                        biases_above_zero=int((er-CI*se > 1e-10).sum()),
                        mean_mass_relative_error=np.mean([r['mass_relative_error'] for r in rs])))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--samples', type=int, default=1_024_000, help='suit-audit proposals per case/dose')
    ap.add_argument('--jam-samples', type=int, default=512_000, help='independent jam-reference proposals per case/dose')
    ap.add_argument('--cache', type=Path, default=Path(os.environ['LOCALAPPDATA'])/'solvers/p2-trunk')
    args = ap.parse_args()
    if any(n < 32 or n % 32 for n in (args.samples, args.jam_samples)):
        ap.error('sample counts must be positive multiples of 32')
    t0 = perf_counter()
    table = args.cache/'t2-v1.bin'
    jc.VALID, jc.WON = jc.equity_table(table)
    jc.EQUITY, jc.TIE_GAIN, jc.TIES = jc.rank_slope(table, args.cache/'t2-ranks-v1.bin')
    nodes, actors, pairs = jc.load(rm.PUBLIC, STUDY/'jam/profile-sums.f64')
    panel, tasks, cvs, jams = [], [], [], []
    for cohort, original in select(nodes, actors, pairs):
        case = case_data(cohort, original, nodes, actors)
        panel.append(case[0])
        for dose in range(5):
            i = len(tasks)
            info, models, req, extra, cost, exact_class = evaluate(case, original, dose)
            info.update(suit_seed=20261224+104729*i, jam_seed=96261224+104729*i)
            cvs.append(dict(req, **extra, samples=args.samples, seed=info['suit_seed']))
            jams.append(dict(req, samples=args.jam_samples, seed=info['jam_seed']))
            tasks.append((info, models, cost, exact_class))
    cv_results = requests(STUDY/'suit-audit/suit_audit.exe', cvs)
    jam_results = requests(STUDY/'jam/jam_reference.exe', jams)
    prices, refs, blocks = [], [], []
    last = {}
    for (info, models, cost, exact_class), cv, jam in zip(tasks, cv_results, jam_results, strict=True):
        ref, block = physical(info, cv, jam, args.samples, args.jam_samples, cost, exact_class)
        refs.append(ref)
        blocks.extend(block)
        p = ref['physical_price_bb']
        se = ref['physical_price_se']
        mass = ref['physical_mass']
        for r in models:
            entry = dict(history=info['history'], hand=info['hand'], cohort=info['cohort'],
                         dose=info['dose'], informative_folds=info['informative_folds'], **r)
            error = r['price_bb']-p
            key = info['history'], r['model']
            prior = last.get(key)
            entry.update(physical_price_bb=p, physical_price_se=se, physical_mass=mass,
                         error_bb=error, abs_error_bb=abs(error),
                         error_ci_low_bb=error-CI*se, error_ci_high_bb=error+CI*se,
                         mass_relative_error=r['native_or_model_mass']/mass-1,
                         mass_relative_error_se=r['native_or_model_mass']/mass * ref['physical_mass_se']/mass,
                         physical_change_from_previous_bb=np.nan if prior is None else p-prior['physical_price_bb'],
                         error_change_from_previous_bb=np.nan if prior is None else error-prior['error_bb'],
                         change_from_previous_se=np.nan if prior is None else np.hypot(se, prior['physical_price_se']))
            prices.append(entry)
            last[key] = entry
    OUT.mkdir(parents=True, exist_ok=True)
    for name, content in (('selection', panel), ('physical', refs), ('blocks', blocks),
                          ('prices', prices), ('summary', summarize(prices))):
        jc.output(OUT/f'dose-{name}.csv', content)
    print(f'{len(panel)} histories, {len(refs)} physical cells, {perf_counter()-t0:.2f} s: {OUT}')


if __name__ == '__main__':
    main()
