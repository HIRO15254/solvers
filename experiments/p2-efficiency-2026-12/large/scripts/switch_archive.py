"""Local Study232 closing-HU archive comparison; no solve or network.

Run `python -B experiments/p2-efficiency-2026-12/large/scripts/switch_archive.py`.
Only archived, physically priced histories are included, not the whole tree.
Native update on a frozen profile is (m_call EV_call - m_fold EV_fold)/m_call
in the actual solver utility gauge. Display/mass-only is EV_call - EV_fold.
Neither quantity is the realized historical update; the latter is recovered
separately from logged post-DCFR regrets where consecutive iterations exist.
Ordered abbreviates the informative-first physical-combo fractional fold walk
with first-order rank board pricing (not exact). On one shared mass its update
sign equals its conditional chip gap sign. Fresh 5000 walks and Monte Carlo use
the saved uint16 average; there is no local exact 5000 checkpoint. At 7500,
the original f64 average is used; repricing its uint16 export measures
quantization sensitivity. Do not interpret the sparse, narrow rows as precise
estimates of the full-precision 5000 policy.

Public reference cohorts are disjoint selections, not random tree samples.
Stress was selected for narrow folds; the archived history holdout was not
used for that selection. Replicate deals/boards are independent of primary
references, not additional hands. Individual 1.96-SE screens and MC-only SEs
are descriptive, with no familywise or population coverage claim. Simple
one-sided policy moves are priced against frozen opponents, not trained and
not combined into a global bound. Physical reach is the hero's combo prior
times its own prefix probability times the conditioned chance of the other
five hands following the prefix. Fixed ID weights also favor mixed hands,
and are not root probabilities. The live feedback sign is compared
descriptively to the frozen average, not to a physical replay of the live
iterate. Interval-lag correlations are descriptive.
"""
import argparse
from collections import defaultdict
from hashlib import file_digest
import json
import os
from pathlib import Path
import subprocess

for name in ('OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'OMP_NUM_THREADS',
             'BLIS_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS', 'RAYON_NUM_THREADS'):
    os.environ[name] = '1'

import numpy as np

import jam_consistency as jc
import jam_transfer as jt
from path_curves import SEATS
from rank_multi import estimate

ROOT = Path(__file__).resolve().parents[4] / 'runs/large'
PUBLIC = ROOT / 'public/six-232'
STUDY = ROOT / 'study232'
JAM = STUDY / 'jam'
DEFAULT_MONITOR = Path('E:/Solvers/large-6max/study232/monitor')
OUT = STUDY / 'late-switch/archive'
STAGES = (5000, 7500)


def key(row):
    return row.get('case', row.get('history')), row['hand']


def indexed(rows):
    out = {key(r): r for r in rows}
    assert len(out) == len(rows)
    return out


def optional(row, name):
    return float(row[name]) if row.get(name) else None


def references():
    def read(name):
        return jt.load(PUBLIC / (name + '.csv'))

    jam = indexed(read('jam-consistency-physical'))
    repeated = indexed(read('jam-consistency-repeated'))
    stress = {r['case']: r for r in read('rank-multi-crosscheck') if r['cohort'] == 'real'}
    collision = indexed([r for r in read('ordered-collision-prices')
                         if r['model'] == 'ordered' and r['cohort'] == 'real'])
    rows = []
    for r in read('third-hand-prices'):
        q = repeated.get(key(r), {})
        j = jam.get(key(r), {})
        if j:
            np.testing.assert_equal(float(j['physical']), float(r['physical']))
        if q:
            np.testing.assert_equal(float(q['ev2']), float(r['physical']))
        rows.append(dict(r, cohort='third_' + r['cohort'], source='third-hand-prices',
                         archived_ordered=float(r['ordered']),
                         archived_ordered_mass=None, archived_native=None, archived_display=None,
                         physical_se=float(r['se']), physical_mass_se=optional(j, 'mass_se'),
                         second=optional(q, 'ev1'), second_se=optional(q, 'se1'),
                         second_seed=optional(q, 'seed1'), second_mass=None, second_mass_se=None))
    for r in read('rank-multi-prices'):
        if r['cohort'] != 'real':
            continue
        c, q = collision[key(r)], stress[r['case']]
        np.testing.assert_allclose([float(c['physical_price_bb']), float(c['mass'])],
                                   [float(r['physical']), float(r['joint_sorted_mass'])], atol=1e-10, rtol=1e-11)
        rows.append(dict(r, cohort='narrow_stress', source='rank-multi-prices',
                         archived_ordered=float(r['joint_sorted']),
                         archived_ordered_mass=float(r['joint_sorted_mass']),
                         archived_native=float(r['training_gap']), archived_display=float(r['display']),
                         second=float(q['jam_reference']), second_se=float(q['jam_reference_se']),
                         second_seed=int(q['seed']), second_mass=float(q['jam_reference_mass']),
                         second_mass_se=float(q['jam_reference_mass_se'])))
    for r in read('ordered-holdout'):
        rows.append(dict(r, cohort='history_holdout_' + r['cohort'], source='ordered-holdout',
                         archived_ordered=float(r['ordered']), archived_ordered_mass=None,
                         archived_native=float(r['raw']), archived_display=float(r['native']),
                         second=float(r['independent']), second_se=float(r['independent_se']),
                         second_mass=None, second_mass_se=None))
    assert len({r.get('case', r.get('history')) for r in rows}) == len(rows)
    return indexed(rows)


class Archive:
    def __init__(self):
        self.path = {}
        self.actors = {}
        self.start = {}
        self.size = 0
        tree = json.loads((PUBLIC / 'tree.json').read_bytes())
        for path, seat, menu in tree:
            h = ''.join(map(jc.token, path))
            self.path[h] = tuple(path), tuple(menu)
            self.actors[tuple(path)] = seat
            self.start[h] = self.size
            self.size += 169 * len(menu)
        assert len(self.path) == len(tree) and self.size == 966342

    def slots(self, k):
        h, hand = k
        assert self.path[h][1][0] == 'fold' and self.path[h][1][1].startswith('call:')
        f = self.start[h] + 2 * jc.CLASSES.index(hand)
        return f, f + 1

    def profile(self, t, precise):
        q = np.fromfile(PUBLIC / f'range-{t}.bin', '<u2').reshape(2, self.size)
        raw = np.fromfile(JAM / 'profile-sums.f64', '<f8') if precise else q[1].astype(float)
        assert raw.size == self.size
        nodes = {}
        for h, (path, menu) in self.path.items():
            off = self.start[h]
            s = raw[off:off + 169 * len(menu)].reshape(169, -1)
            den = s.sum(axis=1, keepdims=True)
            strategy = np.divide(s, den, where=den > 0, out=np.full_like(s, 1 / len(menu)))
            if precise:
                codes = q[1, off:off + s.size].reshape(s.shape)
                np.testing.assert_allclose(strategy, codes / 65535, atol=2 / 65535, rtol=0)
            nodes[h] = path, menu, strategy
        return nodes, q[0]

    def values(self, t):
        meta = json.loads((PUBLIC / f'eval-{t}.json').read_bytes())
        assert meta['t'] == t and meta['formal'] and meta['boards'] == 1024
        values = np.fromfile(PUBLIC / f'values-{t}.bin', '<f4')
        assert values.size == self.size
        return values

    def feedback(self, monitor, t, slots, verify=False):
        path = monitor / f'feedback-{t}.bin'
        assert path.stat().st_size == 16 * self.size
        if verify:
            proof = json.loads((monitor / f'sha256-{t}.json').read_bytes())
            with path.open('rb') as f:
                assert file_digest(f, 'sha256').hexdigest() == proof[path.name]
        return np.memmap(path, '<f8', 'r', shape=(2, self.size))[:, slots]


def own_reach(nodes, actors, h, c):
    path = nodes[h][0]
    hero = actors[path]
    reach, prefix = 1., ''
    for i, a in enumerate(path):
        if actors[path[:i]] == hero:
            _, actions, p = nodes[prefix]
            reach *= p[c, actions.index(a)]
        prefix += jc.token(a)
    return reach


def verify_realized_7500(archive, slots, endpoint, refs, pairs):
    previous = np.memmap(JAM / 'last-7499.bin', '<f8', 'r', shape=(2, archive.size))[1, slots]
    current = endpoint[1]
    new = current * (1 + np.where(current > 0, 7500**-1.5, 1/7500))
    steps = new - previous
    gap = steps[:, 1] - steps[:, 0]
    recorded = np.array([float(pairs[k]['gain_final']) for k in refs])
    # Two equivalent inversions (post times factor or post plus post/age)
    # can differ by a few ulps of the cumulative regrets, not of the delta.
    tol = 16 * np.finfo(float).eps * (abs(current) + abs(previous)).sum(1)
    assert np.all(abs(recorded - gap) <= tol)
    assert np.all((abs(recorded) <= tol) | (np.sign(recorded) == np.sign(gap)))
    return np.where(abs(recorded) > tol, recorded, 0.)


def frozen(archive, t, refs, pairs, current_end, traces, realized_7500, *, precise):
    nodes, current = archive.profile(t, precise)
    values = archive.values(t)
    rows, requests = [], []
    for i, (k, r) in enumerate(refs.items()):
        h, hand = k
        p = pairs[k]
        c = jc.CLASSES.index(hand)
        f, a = archive.slots(k)
        assert SEATS[archive.actors[archive.path[h][0]]] == r['seat'] == p['actor']
        policy, cost, pot, tie, v, folds = jc.site(nodes, archive.actors, h)
        base = float(values[f])
        x, y, eq, ties, *_ = jc.kernel(folds)
        m_fold, m_call = x[c] @ v, y[c] @ v
        assert m_fold > 0 and m_call > 0
        display = ((y[c] * v) @ (eq[c] * pot + ties[c] * (tie - pot / 2))) / m_call - cost
        native = display + (1 - m_fold / m_call) * base
        m_ordered, paid = jc.joint(c, v, jt.informative_first(np.array(folds)), pot, tie - pot / 2)
        ordered = paid - cost
        assert m_ordered > 0 and np.isfinite(ordered)
        display_archive = float(values[a]) - base
        if precise:
            assert abs(display_archive - display) < 6e-5, (t, k, display_archive, display)
            np.testing.assert_allclose([policy[c, 1], m_fold / m_call, native, ordered],
                [float(p['avg_a']), float(p['m_b_over_m_a']), float(p['objective_gap_per_mass_a']),
                 r['archived_ordered']], rtol=1e-9, atol=6e-5)
            if r['archived_ordered_mass'] is not None:
                np.testing.assert_allclose(m_ordered, r['archived_ordered_mass'], atol=1e-16, rtol=1e-10)
            if r['archived_native'] is not None:
                np.testing.assert_allclose([native, display], [r['archived_native'], r['archived_display']],
                                           atol=1e-9, rtol=1e-10)
        else:
            assert abs(policy[c, 1] - float(p['avg_a_5000' if t == 5000 else 'avg_a'])) < 2/65535
        endpoint = current_end[t][:, i, :]
        live_ev = endpoint[0, 1] - endpoint[0, 0]
        if t == 7500:
            expected = optional(p, 'train_final')
            if expected is None:
                assert not np.isfinite(live_ev)
            else:
                np.testing.assert_allclose(live_ev, expected, atol=1e-10, rtol=1e-10)
            innovation = realized_7500[i]
        elif k in traces:
            innovation = traces[k][t - 1, 7]
        else:
            innovation = None
        if k in traces:
            np.testing.assert_allclose(traces[k][t - 1, 5:7], endpoint[1, ::-1], rtol=1e-12)
            np.testing.assert_allclose(traces[k][t - 1, 7], innovation, rtol=1e-12)
        rows.append(dict(iteration=t, history=h, hand=hand, seat=r['seat'], panel=r['cohort'],
            profile_precision='f64 sums' if precise else 'uint16 average export',
            primary_source=r['source'] if t == 7500 else 'jam_reference fresh',
            fixed_7500_id_weight=float(p['weight']), node_reach_approx_7500=float(p['node_reach_approx']),
            hero_prefix_combo_prior=own_reach(nodes, archive.actors, h, c) * jc.N[c] / 1326,
            average_call=policy[c, 1], post_update_current_call=float(current[a]) / sum(map(int, current[f:a+1])),
            native_display_bb=display, archive_display_bb=display_archive, native_update_per_call_mass_bb=native,
            ordered_bb=ordered, native_call_mass=m_call, native_fold_mass=m_fold, ordered_mass=m_ordered,
            stored_training_display_bb=live_ev if np.isfinite(live_ev) else None,
            actual_update_sign=np.sign(innovation) if innovation is not None else None,
            actual_innovation_root_bb=innovation / (1225. ** 5) if innovation is not None else None,
            actual_regret_gap_root_bb=(endpoint[1, 1] - endpoint[1, 0]) / (1225. ** 5)))
        requests.append(dict(hero=c, ranges=np.vstack((v, folds)).tolist(), pot=pot, tie=tie, cost=cost))
    return rows, requests


def simulate(requests, exe, samples):
    req = [{k: v for k, v in r.items() if k != 'cost'} for r in requests]
    raw = subprocess.check_output([str(exe)], input=''.join(json.dumps(dict(r, samples=samples)) + '\n' for r in req), text=True)
    out = []
    for r, line in zip(requests, raw.splitlines(), strict=True):
        scale, blocks = json.loads(line)
        den, num = np.asarray(blocks, dtype=float).T
        assert len(den) == 32 and np.all((den >= 0) & (den <= samples / 32)) and den.sum() > 0
        mass, mass_se = estimate(scale * den, np.full(32, samples / 32))
        price, price_se = estimate(num - r['cost'] * den, den)
        assert 0 < mass < 1 and price_se > 0 and -r['cost'] <= price <= r['pot'] - r['cost']
        out.append(dict(price=price, se=price_se, mass=mass, mass_se=mass_se, seed=r['seed'],
                        accepted=int(den.sum()), samples=samples))
    return out


def price_rows(rows, requests, refs, exe, samples):
    # Each bank is independent. Let the published 7500 primary stay untouched;
    # fill missing independent references with a new bank instead of pooling.
    banks = ('primary', 'secondary', 'mass')
    which = [(i, bank) for i, row in enumerate(rows) for bank in banks
             if ((row['iteration'] == 5000 and bank != 'mass')
                 or (row['iteration'] == 7500 and bank == 'secondary' and refs[key(row)]['second'] is None)
                 or (row['iteration'] == 7500 and bank == 'mass' and not refs[key(row)].get('physical_mass')))]
    fresh = simulate([dict(requests[i], seed=93_450_001 + 2*i + (bank == 'secondary') +
                           (2*len(rows) if bank == 'mass' else 0))
                      for i, bank in which], exe, samples)
    sampled = dict(zip(which, fresh, strict=True))
    for i, row in enumerate(rows):
        r = refs[key(row)]
        primary = sampled.get((i, 'primary'))
        if primary is None:
            primary = dict(price=float(r['physical']), se=float(r['physical_se']), mass=optional(r, 'physical_mass'),
                           mass_se=optional(r, 'physical_mass_se'), seed=int(r['seed']),
                           accepted=optional(r, 'accepted'), samples=optional(r, 'samples_each') or optional(r, 'samples'))
        secondary = sampled.get((i, 'secondary'))
        if secondary is None:
            secondary = dict(price=r['second'], se=r['second_se'], mass=r['second_mass'], mass_se=r['second_mass_se'],
                             seed=int(r['second_seed']), accepted=None, samples=None)
        row['secondary_source'] = 'jam_reference fresh' if (i, 'secondary') in sampled else 'independent archive'
        mass_sample = sampled.get((i, 'mass'), primary)
        row.update({f'{bank}_{k}': v for bank, stats in [('primary', primary), ('secondary', secondary)] for k, v in stats.items()})
        row.update(reach_mass=mass_sample['mass'], reach_mass_se=mass_sample['mass_se'],
                   reach_mass_source='jam_reference separate bank' if (i, 'mass') in sampled else row['primary_source'],
                   reach_mass_seed=mass_sample['seed'], reach_mass_samples=mass_sample['samples'])
        row['physical_reach'] = row['hero_prefix_combo_prior'] * mass_sample['mass']
        row['physical_reach_secondary'] = row['hero_prefix_combo_prior'] * secondary['mass'] if secondary['mass'] is not None else None
        row['reference_z'] = (primary['price'] - secondary['price']) / np.hypot(primary['se'], secondary['se'])
        assert primary['seed'] != secondary['seed']


def weights_for(rows, weighting):
    if weighting == 'equal':
        return np.ones(len(rows))
    return np.array([r[weighting] or 0 for r in rows])


def summary(rows):
    by_stage = defaultdict(list)
    for r in rows:
        by_stage[r['iteration']].append(r)
    report = []
    for t, panel in by_stage.items():
        groups = {'all': panel, 'history_holdout_all': [r for r in panel if r['panel'].startswith('history_holdout_')]}
        for r in panel:
            groups.setdefault(r['panel'], []).append(r)
        for start, end in ((0, 1e-8), (1e-8, 1e-5), (1e-5, np.inf)):
            groups[f'node_reach_{start:g}_to_{end:g}'] = [r for r in panel if start <= r['node_reach_approx_7500'] < end]
        for group, part in groups.items():
            for bank in ('primary', 'secondary'):
                for weighting in ('equal', 'fixed_7500_id_weight', 'physical_reach'):
                    if weighting == 'physical_reach':
                        # Either bank may use the same primary exposure estimates.
                        available = [r for r in part if r[weighting] is not None]
                    else:
                        available = part
                    if not available:
                        continue
                    report.extend(score(t, group, bank, weighting, available, len(part)))
    return report


def score(t, group, bank, weighting, rows, total):
    def col(name):
        return np.array([r[name] for r in rows], float)

    w = weights_for(rows, weighting)
    mass = w.sum()
    if not mass:
        return
    w /= mass
    truth, se, policy = col(bank + '_price'), col(bank + '_se'), col('average_call')
    other = col(('secondary' if bank == 'primary' else 'primary') + '_price')
    other_se = col(('secondary' if bank == 'primary' else 'primary') + '_se')
    raw = col('native_update_per_call_mass_bb')
    display = col('native_display_bb')
    robust = (abs(truth) > 1.96 * se) & (abs(other) > 1.96 * other_se) & (truth * other > 0)
    baseline_greedy = np.where(raw == 0, policy, raw > 0)
    baseline_nudge = np.clip(policy + .1 * np.sign(raw), 0, 1)
    mass_nudge = np.clip(policy + .1 * np.sign(display), 0, 1)
    opportunity = np.maximum(truth, 0) - truth * policy
    for model, model_mass in [('native_update_per_call_mass_bb', 'native_call_mass'), ('native_display_bb', 'native_call_mass'),
                              ('ordered_bb', 'ordered_mass'), ('stored_training_display_bb', None), ('actual_update_sign', None)]:
        x = col(model)
        observed = np.isfinite(x)
        if not observed.any():
            continue
        v = w[observed].sum()
        if not v:
            continue
        z = np.where(observed, w / v, 0.)
        x = np.where(observed, x, 0.)
        matched = np.sign(x) == np.sign(truth)
        hard = robust & observed
        greedy = np.where(x == 0, policy, x > 0)
        nudge = np.clip(policy + .1 * np.sign(x), 0, 1)
        greedy_delta = (greedy - baseline_greedy) * truth
        nudge_delta = (nudge - baseline_nudge) * truth
        mass_truth = col('reach_mass' if bank == 'primary' else 'secondary_mass')
        ma = np.isfinite(mass_truth) & (mass_truth > 0) & observed
        mr = col(model_mass)[ma] / mass_truth[ma] - 1 if model_mass else None
        mf = col('native_fold_mass')[ma] / mass_truth[ma] - 1 if model_mass == 'native_call_mass' else None
        # Frozen/realized signals are not both measured in comparable units.
        frozen = model in ('native_update_per_call_mass_bb', 'native_display_bb', 'ordered_bb')
        err = x - truth
        mse_delta = (x - raw) * (x + raw - 2 * truth)
        loo = ((z @ mse_delta - z[observed] * mse_delta[observed]) / (1 - z[observed])
               if observed.sum() > 1 and z.max() < 1 else [])
        yield dict(iteration=t, group=group, bank=bank, weighting=weighting, model=model, n_total=total,
            n_available=int(observed.sum()), weight_available=mass*v, n_match=int((matched & observed).sum()),
            sign_accuracy=z @ matched, n_dual_resolved=int(hard.sum()), dual_resolved_weight=z @ hard,
            dual_resolved_accuracy=z[hard] @ matched[hard] / z[hard].sum() if z[hard].sum() else None,
            mae_bb=z @ abs(err) if frozen else None, relative_mae=(z @ abs(err)) / (z @ abs(truth)) if frozen else None,
            bias_bb=z @ err if frozen else None, mse_delta_vs_native_bb2=z @ mse_delta if frozen else None,
            mse_delta_mc_se_bb2=2*np.linalg.norm(z * (x - raw) * se) if frozen else None,
            loo_mse_delta_min=min(loo) if frozen and len(loo) else None,
            loo_mse_delta_max=max(loo) if frozen and len(loo) else None,
            n_mass=int(ma.sum()) if model_mass else None,
            mass_relative_bias=z[ma] @ mr / z[ma].sum() if model_mass and z[ma].sum() else None,
            mass_relative_mae=z[ma] @ abs(mr) / z[ma].sum() if model_mass and z[ma].sum() else None,
            native_fold_mass_relative_mae=z[ma] @ abs(mf) / z[ma].sum() if mf is not None and z[ma].sum() else None,
            average_opportunity_bb=z @ opportunity if frozen else None,
            greedy_loss_bb=z @ (np.maximum(truth, 0) - truth * greedy) if frozen else None,
            greedy_gain_vs_native_bb=z @ greedy_delta if frozen else None,
            greedy_gain_vs_native_mc_se_bb=np.linalg.norm(z * (greedy-baseline_greedy) * se) if frozen else None,
            nudge_gain_vs_average_bb=z @ ((nudge-policy) * truth) if frozen else None,
            nudge_gain_vs_native_bb=z @ nudge_delta if frozen else None,
            nudge_gain_vs_native_mc_se_bb=np.linalg.norm(z * (nudge-baseline_nudge) * se) if frozen else None,
            nudge_gain_vs_mass_only_bb=z @ ((nudge-mass_nudge) * truth) if frozen else None,
            nudge_gain_vs_mass_only_mc_se_bb=np.linalg.norm(z * (nudge-mass_nudge) * se) if frozen else None,
            weighted_opportunity=mass * (w @ (opportunity * observed)) if frozen else None,
            weighted_nudge_gain_vs_native=mass * (w @ (nudge_delta * observed)) if frozen else None)


def trace_stats(series, lags):
    valid = np.isfinite(series)
    finite = series[valid]
    positive = np.sign(series)
    for lag in lags:
        m = valid[:-lag] & valid[lag:]
        a, b = series[:-lag][m], series[lag:][m]
        nonzero = (a != 0) & (b != 0)
        x, y = positive[:-lag][m][nonzero], positive[lag:][m][nonzero]
        def corr(u, v):
            return np.corrcoef(u,v)[0,1] if len(u) >= 3 and np.ptp(u) and np.ptp(v) else None
        yield dict(lag_observations=lag, n=len(finite), n_pairs=len(a), n_nonzero_pairs=len(x),
                   mean=float(finite.mean()) if len(finite) else None,
                   mean_abs=float(abs(finite).mean()) if len(finite) else None,
                   positive_share=float((finite > 0).mean()) if len(finite) else None,
                   zero_share=float((finite == 0).mean()) if len(finite) else None,
                   sign_flip_share=float((x != y).mean()) if len(x) else None,
                   lag_pearson=corr(a,b), lag_sign_pearson=corr(x,y))


def trace_output(refs, traces, sampled):
    rows = []
    def add(k, t, label, series, stride):
        for r in trace_stats(series, (1, 2, 4, 10) if stride == 25 else (1, 5, 25, 100)):
            rows.append(dict(iteration_end=t, history=k[0], hand=k[1], series=label, stride=stride,
                             lag_iterations=r['lag_observations']*stride, **r))
    for t, block in sampled.items():
        for i, k in enumerate(refs):
            add(k, t, 'training_display_gap_bb', block[:, 0, i, 1] - block[:, 0, i, 0], 25)
            add(k, t, 'cumulative_regret_gap_root_bb', (block[:, 1, i, 1] - block[:, 1, i, 0]) / (1225.**5), 25)
        for k, full in traces.items():
            if k not in refs:
                continue
            b = full[t-500:t]
            add(k, t, 'training_display_gap_bb', b[:, 3] - b[:, 4], 1)
            add(k, t, 'actual_innovation_root_bb', b[:, 7] / (1225.**5), 1)
    return rows


def load_traces(archive, pair_rows):
    spec = json.loads((JAM / 'spec.json').read_bytes())
    out = {}
    with np.load(JAM / 'jam.npz') as z:
        for i in spec['examples']:
            r = pair_rows[i]
            k = key(r)
            if r['pair'] != 'call - fold' or k[0].count('f') != 4:
                continue
            scenario = spec['spec'][i][0]
            assert [scenario[0] + a for a in scenario[2:]] == list(archive.slots(k))[::-1]
            trace = z[f'ex{i}']
            assert trace.shape == (7500, 10)
            t = np.arange(2, 7501, dtype=float)
            post = trace[1:, 5:7]
            pre_discount = post * (1 + np.where(post > 0, t[:, None]**-1.5, 1/t[:, None]))
            gain = pre_discount - trace[:-1, 5:7]
            np.testing.assert_allclose(gain[:, 0] - gain[:, 1], trace[1:, 7], atol=16, rtol=1e-10)
            out[k] = trace
    return out


def stage_diff(rows):
    early = {key(r): r for r in rows if r['iteration'] == 5000}
    late = {key(r): r for r in rows if r['iteration'] == 7500}
    fields = ('average_call', 'native_update_per_call_mass_bb', 'native_display_bb', 'ordered_bb',
              'primary_price', 'secondary_price', 'native_call_mass', 'ordered_mass', 'reach_mass',
              'actual_update_sign', 'actual_innovation_root_bb', 'actual_regret_gap_root_bb')
    out = []
    for k, a in early.items():
        b = late[k]
        row = dict(history=k[0], hand=k[1], panel=a['panel'], fixed_7500_id_weight=a['fixed_7500_id_weight'])
        for field in fields:
            x, y = a[field], b[field]
            row.update({field + '_5000': x, field + '_7500': y, field + '_change': y-x if x is not None and y is not None else None})
        for ref in ('primary', 'secondary'):
            for model in ('native_update_per_call_mass_bb', 'native_display_bb', 'ordered_bb'):
                diff = [abs(r[model] - r[ref + '_price']) for r in (a,b)]
                row[f'{ref}_{model}_abs_error_change'] = diff[1]-diff[0]
            row[f'{ref}_price_change_mc_se'] = np.hypot(a[ref + '_se'], b[ref + '_se'])
        out.append(row)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--out', type=Path, default=OUT)
    ap.add_argument('--monitor', type=Path, default=DEFAULT_MONITOR)
    ap.add_argument('--cache', type=Path, default=Path(os.environ['LOCALAPPDATA']) / 'solvers/p2-trunk')
    ap.add_argument('--samples', type=int, default=512_000, help='proposals per fresh profile/seed (multiple of 32)')
    args = ap.parse_args()
    if args.samples < 32 or args.samples % 32:
        ap.error('--samples must be a positive multiple of 32')
    jc.VALID, jc.WON = jc.equity_table(args.cache / 't2-v1.bin')
    jc.EQUITY, jc.TIE_GAIN, jc.TIES = jc.rank_slope(args.cache / 't2-v1.bin', args.cache / 't2-ranks-v1.bin')
    archive = Archive()
    refs = references()
    pair_rows = jt.load(PUBLIC / 'jam-7500-pairs.csv')
    pairs = indexed([r for r in pair_rows if r['pair'] == 'call - fold' and r['history'].count('f') == 4])
    slots = np.array([archive.slots(k) for k in refs])
    traces = load_traces(archive, pair_rows)
    sampled, end = {}, {}
    for t in STAGES:
        end[t] = archive.feedback(args.monitor, t, slots, verify=True)
        sampled[t] = np.stack([archive.feedback(args.monitor, i, slots) for i in range(t-475, t, 25)] + [end[t]])
    realized_7500 = verify_realized_7500(archive, slots, end[7500], refs, pairs)
    rows, requests = [], []
    for t in STAGES:
        stage, req = frozen(archive, t, refs, pairs, end, traces, realized_7500, precise=t == 7500)
        rows.extend(stage)
        requests.extend(req)
    quantized, _ = frozen(archive, 7500, refs, pairs, end, traces, realized_7500, precise=False)
    quantization = []
    for raw, q in zip(rows[len(refs):], quantized, strict=True):
        assert key(raw) == key(q)
        quantization.append(dict(history=q['history'], hand=q['hand'], panel=q['panel'],
             node_reach_approx_7500=q['node_reach_approx_7500'],
             **{field + '_quantized_minus_exact': q[field]-raw[field] for field in (
                 'native_display_bb', 'native_update_per_call_mass_bb', 'ordered_bb', 'ordered_mass',
                 'native_call_mass', 'native_fold_mass')}))
    price_rows(rows, requests, refs, JAM / 'jam_reference.exe', args.samples)
    reports = dict(matched=rows, summary=summary(rows), stage=stage_diff(rows),
                   temporal=trace_output(refs, traces, sampled), quantization=quantization)
    args.out.mkdir(parents=True, exist_ok=True)
    for name, report in reports.items():
        jc.output(args.out / f'switch-{name}.csv', report)
    print(f'{len(refs)} distinct frozen hands × {len(STAGES)} stages; {len(set(refs) & set(traces))} with dense actual updates')


if __name__ == '__main__':
    main()
