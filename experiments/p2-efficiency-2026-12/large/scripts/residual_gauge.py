"""Audit utility translations on the archived Large 7500 average, without a solve.

Run `python experiments/p2-efficiency-2026-12/large/scripts/residual_gauge.py`.
Action EV binaries are conditional bb; .mass binaries are raw opponent
counterfactual action masses, with hero reach excluded. The same continuation
policy is used to propagate both numerators and denominators. A payoff shift is
applied to ALL terminal outcomes (even Fold), not to EVs only when nonzero.

Mixed is the fixed published ID population; all_free adds all 169 classes at
each of the four RFI and two blind check-option nodes. Its opportunity weights
contain no mixing factor. Paired board CIs are descriptive marginal t intervals
across eight evaluations of the same frozen profile, not simultaneous intervals
or uncertainty over profiles. Missing board replication is never a robust flip.
"""
import argparse
from collections import defaultdict
import csv
import hashlib
import json
import os
from pathlib import Path

for variable in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'RAYON_NUM_THREADS'):
    os.environ[variable] = '1'

import numpy as np

ROOT = Path(__file__).resolve().parents[4] / 'runs/large'
SEATS = ('BTN', 'SB', 'BB', 'UTG', 'HJ', 'CO')
RANKS = 'AKQJT98765432'
HANDS = [a+b+'s' if i < j else b+a+'o' if i > j else a+b
         for i, a in enumerate(RANKS) for j, b in enumerate(RANKS)]
COMBOS = np.array([6 if len(h) == 2 else 4 if h.endswith('s') else 12 for h in HANDS])
CLASS = {hand: i for i, hand in enumerate(HANDS)}
SEEDS = range(232501, 232509)
T95 = 2.3646242516
SHIFT = 150.
EPS = 1e-10
# The plain root opponent mass is choose(50, 2)**5. Keep raw native and
# plain masses in detail; this scale is useful when comparing node summaries.
MASS_UNIT = 1225.**5


def read_csv(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def write_csv(path, rows):
    with path.open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def maxerr(a, b):
    return float(np.max(np.abs(np.asarray(a)-b)))


def compact(history):
    return ''.join('r'+a.split(':')[1] if a.startswith('raise-to:') else
                   'x' if a == 'check' else a[0] for a in history) or 'root'


def label(a):
    return 'raise to '+a.split(':')[1] if a.startswith('raise-to:') else a.split(':')[0]


def key(row):
    return tuple(row[k] for k in ('spot', 'pair', 'history', 'actor', 'hand', 'a', 'b'))


def flips(a, b):
    return ((a > EPS) & (b < -EPS)) | ((a < -EPS) & (b > EPS))


def interval(data):
    mean = data.mean(axis=0)
    half = T95*data.std(axis=0, ddof=1)/np.sqrt(len(SEEDS))
    return mean, mean-half, mean+half


def robust(a, b):
    _, lo_a, hi_a = a
    _, lo_b, hi_b = b
    return ((lo_a > EPS) & (hi_b < -EPS)) | ((hi_a < -EPS) & (lo_b > EPS))


def always_reverses(a, b):
    return (((a > EPS).all(0) & (b < -EPS).all(0)) |
            ((a < -EPS).all(0) & (b > EPS).all(0)))


def metrics(a, b, ma, mb, pa, pb, boards_a, boards_b):
    # V_a - V_b = M_a*(E_a-E_b) + (M_a-M_b)*E_b.
    # After translating every payoff by c, the last term becomes
    # (M_a-M_b)*(E_b+c). If b is Fold, c=-E_b puts Fold at zero;
    # this has no effect at the RFI baseline where E_b already is zero.
    rel = mb/ma
    slope = (ma-mb)/ma
    plain_slope = (pa-pb)/pa
    display = a-b
    reach_component = slope*b
    objective = display+reach_component
    delta = SHIFT*slope
    direct = ((a+SHIFT)*ma - (b+SHIFT)*mb)/ma
    np.testing.assert_allclose(direct, objective+delta, atol=3e-12, rtol=1e-13)
    np.testing.assert_allclose((a*ma-b*mb)/ma, objective, atol=3e-12, rtol=1e-13)
    pooled_a, pooled_b = interval(boards_a)[0], interval(boards_b)[0]
    display_boards = boards_a-boards_b
    objective_boards = display_boards+slope*boards_b
    board_display = interval(display_boards)
    board_objective = interval(objective_boards)
    break_even = np.divide(-objective, slope, out=np.full_like(objective, np.nan), where=abs(slope)>EPS)
    data = dict(ev_a_formal=a, ev_b_formal=b, ev_a_pooled=pooled_a, ev_b_pooled=pooled_b,
                mass_a=ma, mass_b=mb, plain_mass_a=pa, plain_mass_b=pb,
                mass_b_over_a=rel, shift_slope=slope, plain_shift_slope=plain_slope,
                formal_display=display, formal_objective=objective, formal_break_even_shift=break_even,
                formal_reach_component=reach_component, pooled_reach_component=slope*pooled_b,
                shift_plus150_added=delta, plain_plus150_added=SHIFT*plain_slope,
                equal_plus150_added=((a+SHIFT)*ma-(b+SHIFT)*ma)/ma-display)
    points = dict(display=board_display, objective=board_objective)
    data['formal_display_vs_objective_flip'] = flips(display, objective)
    data['pooled_display_vs_objective_flip'] = flips(board_display[0], board_objective[0])
    data['robust_display_vs_objective_flip'] = robust(board_display, board_objective)
    data['all8_display_vs_objective_flip'] = always_reverses(display_boards, objective_boards)
    for direction, move in [('minus150', -delta), ('plus150', delta)]:
        shifted = objective+move
        shifted_boards = objective_boards+move
        points[direction] = tuple(v+move for v in board_objective)
        data[f'formal_{direction}'] = shifted
        data[f'formal_{direction}_flip'] = flips(objective, shifted)
        data[f'pooled_{direction}_flip'] = flips(board_objective[0], points[direction][0])
        data[f'robust_{direction}_flip'] = robust(board_objective, points[direction])
        data[f'all8_{direction}_flip'] = always_reverses(objective_boards, shifted_boards)
    for name, (point, lo, hi) in points.items():
        data[f'pooled_{name}'] = point
        data[f'ci_{name}_low'] = lo
        data[f'ci_{name}_high'] = hi
    return data, (display_boards, objective_boards)


def load(public, jam, panels):
    paths = {k: public / filename for k, filename in dict(
        tree='tree.json', formal='values-7500.bin', formal_meta='eval-7500.json',
        range='range-7500.bin', id='id-all-7500-pairs.csv',
        previous='jam-7500-all-mass.csv', jam_pairs='jam-7500-pairs.csv').items()}
    paths.update({k: jam / filename for k, filename in dict(
        mass='avg.mass', plain='plain.mass', sums='profile-sums.f64',
        last_mass='7500.mass', rollup='jam.npz').items()})
    paths['panels'] = panels
    meta = json.loads(paths['formal_meta'].read_bytes())
    assert meta['t'] == 7500 and meta['formal'] and meta['boards'] == 1024
    checks = []

    def check(name, actual, expected, atol=0., rtol=0.):
        np.testing.assert_allclose(actual, expected, atol=atol, rtol=rtol, err_msg=name)
        checks.append(dict(check=name, n=np.size(actual), max_abs_error=maxerr(actual, expected),
                           abs_tolerance=atol, rel_tolerance=rtol))

    tree, slots = {}, 0
    for h, p, menu in json.loads(paths['tree'].read_bytes()):
        name = compact(h)
        assert name not in tree
        tree[name] = h, SEATS[p], slots, tuple(map(label, menu))
        slots += len(menu)*len(HANDS)
    assert slots == 966342 and len(tree) == 2576
    formal, mass, plain, policy, last_mass = (np.fromfile(paths[k], fmt) for k, fmt in
        [('formal','<f4'), ('mass','<f8'), ('plain','<f8'), ('sums','<f8'), ('last_mass','<f8')])
    assert all(x.size == slots for x in (formal, mass, plain, policy, last_mass))
    assert all(np.isfinite(x).all() and (x >= 0).all() for x in (mass, plain, policy, last_mass))
    for _, _, offset, menu in tree.values():
        s = policy[offset:offset+len(menu)*len(HANDS)].reshape(len(HANDS), -1)
        total = s.sum(1, keepdims=True)
        np.divide(s, total, out=s, where=total>0)
        s[total[:,0] == 0] = 1/len(menu)
    snapshot = np.fromfile(paths['range'], '<u2').reshape(2, slots)[1] / 65535.
    # The raw archive and range snapshot may use different fallback policies
    # outside the support; check every scored slot and the panel slots below.
    tape = np.memmap(panels, mode='r', dtype=[('slot','<u4'), ('ev','<f4'), ('p','<f8')]).reshape(9, -1)
    tape_slots = tape[0]['slot']
    assert np.all(tape_slots[1:] > tape_slots[:-1]) and tape_slots[-1] < slots
    assert np.array_equal(tape['slot'], np.broadcast_to(tape_slots, tape.shape))
    assert np.array_equal(tape[0]['ev'], formal[tape_slots], equal_nan=True)
    check('board_tape_policy_vs_sums', tape[0]['p'], policy[tape_slots], atol=2e-15)
    check('plain_root_mass_unit', plain[:2*len(HANDS):2]/MASS_UNIT, 1., atol=4e-15)

    published = read_csv(paths['id'])
    pairs = {key(r): dict(r, in_id=1) for r in published}
    assert len(pairs) == len(published) == 8880
    for name, (history, actor, offset, menu) in tree.items():
        if any(x != 'fold' for x in history) and history != ['fold']*4+['check']:
            continue
        b, a = menu
        assert b in ('fold','check') and a.startswith('raise to ')
        spot = 'RFI' if b == 'fold' else f'{actor} unopened'
        prefix_reach = 1.
        for depth, act in enumerate(history):
            _, _, start, labels = tree[compact(history[:depth])]
            probabilities = policy[start+labels.index(label(act)):start+len(labels)*len(HANDS):len(labels)]
            prefix_reach *= float(probabilities @ COMBOS)/1326
        for c, hand in enumerate(HANDS):
            record = dict(spot=spot, pair='open - '+b, history=name, actor=actor, hand=hand,
                          a=a, b=b, in_id=0, pot=3, p_a=policy[offset+2*c+1], p_b=policy[offset+2*c])
            row = pairs.setdefault(key(record), record)
            row['opportunity_weight'] = COMBOS[c]*prefix_reach
            if not row['in_id']:
                row.update(own_reach=1., node_reach_approx=prefix_reach, weight='', mixed='')
    pairs = list(pairs.values())
    assert sum('opportunity_weight' in r for r in pairs) == 6*169
    idx = []
    for r in pairs:
        _, actor, start, menu = tree[r['history']]
        assert actor == r['actor']
        base = start+CLASS[r['hand']]*len(menu)
        idx.append(tuple(base+menu.index(r[k]) for k in ('a','b')))
    ia, ib = np.asarray(idx).T
    used = np.r_[ia, ib]
    check('range_quantization_vs_sums', snapshot[used], policy[used], atol=.5/65535+1e-15)
    mix = np.array([r['in_id'] for r in pairs], dtype=bool)
    check('id_prob_a_vs_sums', [float(r['p_a']) for r in published], policy[ia[mix]], atol=2e-15)
    check('id_prob_b_vs_sums', [float(r['p_b']) for r in published], policy[ib[mix]], atol=2e-15)

    def seed_values(index):
        j = np.minimum(np.searchsorted(tape_slots, index), len(tape_slots)-1)
        good = tape_slots[j] == index
        values = np.full((len(SEEDS), len(index)), np.nan)
        values[:, good] = tape[1:]['ev'][:, j[good]]
        return values

    aa, bb = formal[ia].astype(float), formal[ib].astype(float)
    seed_a, seed_b = seed_values(ia), seed_values(ib)
    assert np.isfinite(aa[mix]).all() and np.isfinite(bb[mix]).all()
    weights = np.array([float(r['weight']) for r in published])
    approximate_reaches = {}
    for history in {r['history'] for r in published}:
        path, actor, _, _ = tree[history]
        reaches = np.ones((len(SEATS), len(HANDS)))
        for depth, act in enumerate(path):
            _, seat, start, labels = tree[compact(path[:depth])]
            act_slot = labels.index(label(act))
            reaches[SEATS.index(seat)] *= snapshot[start+act_slot:start+len(labels)*len(HANDS):len(labels)]
        actor_index = SEATS.index(actor)
        other = np.prod((reaches @ COMBOS/1326)[np.arange(len(SEATS)) != actor_index])
        approximate_reaches[history] = reaches[actor_index]*other
    exposed = np.array([COMBOS[CLASS[r['hand']]]*approximate_reaches[r['history']][CLASS[r['hand']]]
                        for r in published])
    # The archive's weighting convention regularizes tiny path probabilities;
    # the unregularized quantized replay is only an approximation. Aggregate
    # metrics below use published weights and check the prior report exactly.
    check('id_weight_quantized_replay_approx', weights,
          exposed*snapshot[ia[mix]]*snapshot[ib[mix]], atol=5e-5)
    check('formal_gap_vs_id', (aa-bb)[mix], [float(r['formal_delta']) for r in published], atol=1e-13)
    delta_seeds = (seed_a-seed_b)[:, mix]
    check('heldout_gaps_vs_id', delta_seeds, [[float(r[f'seed_{s}']) for r in published] for s in SEEDS], atol=1e-13)
    for part, col in zip(interval(delta_seeds), ['mean_delta_bb','ci_low_bb','ci_high_bb']):
        check(f'board_t_interval_vs_id_{col}', part, [float(r[col]) for r in published], atol=2e-7)
    check('board_sd_vs_id', delta_seeds.std(0, ddof=1), [float(r['sd_bb']) for r in published], atol=1e-13)

    ma, mb, pa, pb = mass[ia], mass[ib], plain[ia], plain[ib]
    assert np.all((ma > 0) & (mb > 0) & (pa > 0) & (pb > 0))
    data, board_scores = metrics(aa, bb, ma, mb, pa, pb, seed_a, seed_b)
    check('plain_action_mass_equalization', data['plain_shift_slope'], 0., atol=1e-13)
    check('equalized_shift_invariance', data['equal_plus150_added'], 0., atol=1e-13)
    for control in ('plain', 'equal'):
        move = data[f'{control}_plus150_added']
        for base in (data['formal_display'], data['pooled_display']):
            assert not flips(base, base-move).any() and not flips(base, base+move).any()
    b_is_fold = np.array([r['b'] == 'fold' for r in pairs])
    for sample in ('formal', 'pooled'):
        eb = data[f'ev_b_{sample}']
        fold = b_is_fold & np.isfinite(eb)
        check(f'local_fold_zero_vs_{sample}_display',
              (data[f'{sample}_objective']-data['shift_slope']*eb)[fold],
              data[f'{sample}_display'][fold], atol=1e-13)
    rfi = np.array([r['spot'] == 'RFI' for r in pairs])
    check('rfi_fold_formal_already_zero', bb[rfi], 0.)
    check('rfi_fold_panels_already_zero', seed_b[:, rfi & np.isfinite(seed_b).all(0)], 0.)
    check('rfi_display_equals_unshifted_objective', data['formal_objective'][rfi], (aa-bb)[rfi])

    lookup = {key(r): i for i, r in enumerate(pairs)}
    prior = read_csv(paths['jam_pairs'])
    jp = np.array([lookup[key(r)] for r in prior])
    for col, values in [('mean_ev_a', data['ev_a_pooled']), ('mean_ev_b', data['ev_b_pooled']),
                        ('m_b_over_m_a', mb/ma), ('reported_delta_bb', data['pooled_display']),
                        ('objective_gap_per_mass_a', data['pooled_objective']),
                        ('normalization_component', -data['pooled_reach_component'])]:
        check('jam_pair_vs_'+col, values[jp], [float(r[col]) for r in prior], atol=1e-12)
    # rollup.py undoes discounting and removes the old regret difference.
    # This is the actual current-policy update, not the frozen average score.
    with np.load(paths['rollup']) as rollup:
        gain = rollup['gain_final']
        assert len(gain) == len(jp)
        check('jam_rollup_final_regret_gap', gain, [float(r['gain_final']) for r in prior])
        den = last_mass[ia[jp]]
        have_gain = np.array([r['raw_gain_final_per_mass_a'] != '' for r in prior])
        assert np.array_equal(have_gain, den > 0)
        check('jam_rollup_final_regret_gap_per_last_mass', gain[have_gain]/den[have_gain],
              [float(r['raw_gain_final_per_mass_a']) for r in prior if r['raw_gain_final_per_mass_a']], atol=1e-12)
    groups = defaultdict(list)
    for i in np.flatnonzero(mix):
        r = pairs[i]
        groups[r['spot'], r['pair']].append(i)
    reference_groups = read_csv(paths['previous'])
    assert {(r['spot'], r['pair']) for r in reference_groups} == set(groups)
    for col, vals in [('reported_mean', data['pooled_display']),
                      ('objective_gap_per_ma', data['pooled_objective']),
                      ('reported_mae', abs(data['pooled_display'])),
                      ('objective_mae_per_ma', abs(data['pooled_objective'])),
                      ('sign_flip_pct', 100.*(data['pooled_display']*data['pooled_objective'] < 0))]:
        actual = []
        for r in reference_groups:
            ix = groups[r['spot'], r['pair']]
            assert len(ix) == int(r['n'])
            actual.append(np.average(vals[ix], weights=weights[ix]))
        check('all_mass_export_vs_'+col, actual, [float(r[col]) for r in reference_groups], atol=1e-11)
    return pairs, data, board_scores, checks, paths


def classify(row):
    if row['spot'] == 'RFI' or row['pair'] == 'open - check':
        return row['spot']
    if 'jam' in row['spot'] or 'jam' in row['pair']:
        return 'jam control'
    if row['pair'] == 'call - fold':
        return 'ordinary call vs fold'
    if row['pair'].endswith(' - call'):
        return 'nonjam raise vs ordinary call'
    return row['pair'].split()[0]+' nonjam vs fold'


def summarize(rows, data, board_scores, ix, weight):
    i = np.asarray(ix)
    w = np.asarray(weight)
    total = w.sum()
    board = np.isfinite(data['pooled_objective'][i])
    w_board = w[board].sum()
    def count(k, where):
        mask = data[k][i] & where
        return int(mask.sum()), 100*w[mask].sum()/w[where].sum() if where.any() else ''

    formal = np.isfinite(data['formal_objective'][i])
    out = dict(n=len(i), nodes=len({rows[j]['history'] for j in i}), weight=total,
               formal_n=int(formal.sum()), formal_weight_pct=100*w[formal].sum()/total,
               board_n=int(board.sum()), board_weight_pct=100*w_board/total)
    for k in ('mass_a','mass_b','mass_b_over_a','formal_display','formal_objective','pooled_display',
              'pooled_objective','formal_reach_component','pooled_reach_component','shift_plus150_added',
              'formal_minus150','formal_plus150','pooled_minus150','pooled_plus150'):
        values = data[k][i]
        have = np.isfinite(values)
        if k in ('mass_a','mass_b'):
            values = values/MASS_UNIT
            k += '_root_scaled'
        if have.any():
            out[k+'_mean'] = np.average(values[have], weights=w[have])
            out[k+'_mae'] = np.average(abs(values[have]), weights=w[have])
        else:
            out[k+'_mean'] = out[k+'_mae'] = ''
    out['shift_plus150_abs_max'] = abs(data['shift_plus150_added'][i]).max()
    out['plain_plus150_abs_max'] = abs(data['plain_plus150_added'][i]).max()
    out['equal_plus150_abs_max'] = abs(data['equal_plus150_added'][i]).max()
    # Reversals here are preference changes, not predicted equilibrium strategy changes.
    for stage in ('display_vs_objective', 'minus150', 'plus150'):
        for test in ('formal', 'pooled', 'robust', 'all8'):
            k = f'{test}_{stage}_flip'
            where = formal if test == 'formal' else board
            out[k+'_n'], out[k+'_pct'] = count(k, where)
    # Weight the group within each board panel before forming an interval:
    # hands from the same panel are not independent replicates.
    if board.any():
        display, objective = (np.average(score[:, i[board]], weights=w[board], axis=1)
                              for score in board_scores)
        move = np.average(data['shift_plus150_added'][i[board]], weights=w[board])
        for name, score in [('display', display), ('objective', objective),
                            ('minus150', objective-move), ('plus150', objective+move)]:
            _, lo, hi = interval(score)
            out[f'group_ci_{name}_low'], out[f'group_ci_{name}_high'] = lo, hi
    else:
        for name in ('display','objective','minus150','plus150'):
            out[f'group_ci_{name}_low'] = out[f'group_ci_{name}_high'] = ''
    out['a_policy_pct'] = 100*np.average([float(rows[j]['p_a']) for j in i], weights=w)
    for stage in ('objective','minus150','plus150'):
        g = data['formal_'+stage][i]
        have = np.isfinite(g)
        out[f'formal_greedy_a_{stage}_pct'] = 100*np.average(g[have] > EPS, weights=w[have]) if have.any() else ''
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--public', type=Path, default=ROOT/'public/six-232')
    parser.add_argument('--jam', type=Path, default=ROOT/'study232/jam')
    parser.add_argument('--panels', type=Path, default=ROOT/'study232/idall/panels.bin')
    parser.add_argument('--out', type=Path, default=ROOT/'study232/residual-live/gauge')
    args = parser.parse_args()
    rows, data, board_scores, checks, paths = load(args.public, args.jam, args.panels)
    groups = defaultdict(list)
    node_groups = defaultdict(list)
    detail = []
    for i, r in enumerate(rows):
        family = classify(r)
        free = 'opportunity_weight' in r
        h, seat, spot, pair = (r[k] for k in ('history','actor','spot','pair'))
        common = {k: r[k] for k in ('spot','pair','history','actor','hand','a','b','in_id','weight',
                                    'p_a','p_b','own_reach','node_reach_approx')}
        measures = {k: ('' if np.isnan(v[i]) else v[i].item()) for k, v in data.items()}
        a, b = float(r['p_a']), float(r['p_b'])
        detail.append(dict(**common, family=family, combos=COMBOS[CLASS[r['hand']]],
                           opportunity_weight=r.get('opportunity_weight',''),
                           policy_band='mixed_10pct' if min(a,b)>=.10 else 'a_below_10pct' if a<.10 else 'b_below_10pct',
                           fold_zero_translation=-data['ev_b_formal'][i] if r['b']=='fold' and
                           np.isfinite(data['ev_b_formal'][i]) else '',
                           fold_zero_objective=measures['formal_display'] if r['b']=='fold' else '',
                           **measures))
        if r['in_id']:
            groups['mixed','pair',spot,pair,'ALL'].append(i)
            groups['mixed','family',family,'ALL','ALL'].append(i)
            node_groups['mixed',spot,pair,seat,h].append(i)
            if free:
                groups['mixed','free_actor',spot,pair,seat].append(i)
        if free:
            groups['all_free','pair',spot,pair,'ALL'].append(i)
            groups['all_free','free_actor',spot,pair,seat].append(i)
            node_groups['all_free',spot,pair,seat,h].append(i)

    def report(group, node=False):
        output = []
        for key_, ix in sorted(group.items()):
            cohort = key_[0]
            cols = ('cohort','spot','pair','actor','history') if node else ('cohort','level','spot','pair','actor')
            base = dict(zip(cols, key_))
            weights = ('equal', 'id_weight' if cohort=='mixed' else 'opportunity_weight')
            for weighting in weights:
                if weighting == 'equal':
                    w = np.ones(len(ix))
                else:
                    col = 'weight' if weighting=='id_weight' else weighting
                    w = [float(rows[j][col]) for j in ix]
                output.append(dict(**base, weighting=weighting, **summarize(rows, data, board_scores, ix, w)))
        return output

    args.out.mkdir(parents=True, exist_ok=True)
    write_csv(args.out/'gauge-pairs.csv', detail)
    write_csv(args.out/'gauge-summary.csv', report(groups))
    write_csv(args.out/'gauge-nodes.csv', report(node_groups, node=True))
    write_csv(args.out/'gauge-validation.csv', checks)
    hashes = []
    for name, path in paths.items():
        with path.open('rb') as f:
            sha = hashlib.file_digest(f, 'sha256').hexdigest()
        hashes.append(dict(input=name, filename=path.name, size=path.stat().st_size, sha256=sha))
    write_csv(args.out/'gauge-inputs.csv', hashes)
    print(f'{len(detail)} pairs, {len(groups)} summary groups, {len(node_groups)} node groups, {len(checks)} checks')


if __name__ == '__main__':
    main()
