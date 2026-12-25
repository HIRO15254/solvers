"""Study232 replay of fixed averaging rules, without re-solving or rewriting ranges.

Forward design (fixed before scoring): cutoffs 5000, 6000, 7000, primary
horizon +500, secondary +1000 when available. Include comparisons generated
from the tree whose two actions each have >=10% native probability and positive
approximate reach at 5000 (fixed membership AND weights), or at the cutoff
(contemporaneous membership/weights). All four RFI sites and six specified
small-pair call/fold rows are also reported without filtering for mixing.
Endpoint ID/physical cohorts are retrospective, never used for forward selection.

For each actor/action, its weighted realization to a prefix telescopes as the
product of the actor's own prior averaged action probabilities. Multiplying
by sum(t**2) gives cumulative mass. Differences at 25-step boundaries give
recent t**2 averaging; other exponents use a within-block constant ratio of
sum(t**gamma)/sum(t**2). Bounds cover u16 rounding, not within-block approximation.
When support cannot be certified the candidate leaves that pair unchanged.

A candidate changes only the split of the native mass on the selected pair,
not other actions, reach, opponents or downstream play. Evaluation is the
transferred probability times the frozen conditional action-EV difference.
Aggregates are weighted means of *separate* swaps; cases overlap and are not
additive or an exploitability estimate. Future formal scores use future frozen
continuations as a test, not as information available at the cutoff.
"""
import argparse
import csv
import itertools
import json
import os
from collections import defaultdict
from pathlib import Path

for variable in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS'):
    os.environ[variable] = '1'
import numpy as np

from deal_grade import Estimate, deals
from residual_gauge import CLASS, COMBOS, HANDS, SEATS, SEEDS, T95, compact, label, read_csv

ROOT = Path(__file__).resolve().parents[4] / 'runs/large'
STUDY = ROOT / 'study232'
STEP = 25
CUTOFFS = (5000, 6000, 7000, 7500)
FORWARD = {5000: (5500, 6000), 6000: (6500, 7000), 7000: (7500,)}
WINDOWS = (100, 500, 1500, 2500)
GAMMAS = (1, 3, 4)
RULES = ('native', *(f'last{n}_t2' for n in WINDOWS), *(f'full_gamma{g}_block25' for g in GAMMAS))
FOCUS = {'r3ffr12ff': 'UTG', 'fr3fr12ff': 'HJ'}
FOCUS_HANDS = ('66', '77', '88')
Q = 65535
HALF = .5 / Q
N = len(HANDS)


def read_plane(path, dtype, size, plane=0, planes=1):
    item = np.dtype(dtype).itemsize
    if path.stat().st_size != item * size * planes:
        raise ValueError(f'{path}: unexpected plane size')
    return np.memmap(path, dtype=dtype, offset=plane * size * item, shape=(size,), mode='r')


def ratio(num, den, fallback=0.):
    return np.divide(num, den, out=np.full_like(num, fallback, dtype=float), where=den > 0)


def emit(out, name, rows):
    path = out / f'window-{name}.csv'
    columns = list(dict.fromkeys(k for row in rows for k in row))
    with path.open('w', newline='', encoding='utf-8-sig') as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)
    print(path.name, len(rows), flush=True)


class Tree:
    def __init__(self, public):
        self.public = public
        self.nodes = {}
        self.slots = 0
        for path, seat, actions in json.loads((public / 'tree.json').read_bytes()):
            path, actions = tuple(path), tuple(actions)
            name = compact(path)
            labels = tuple(map(label, actions))
            assert name not in self.nodes and len(set(labels)) == len(labels)
            self.nodes[name] = (path, SEATS[seat], actions, labels, self.slots)
            self.slots += N * len(actions)

    def row(self, name, hand):
        _, _, actions, _, start = self.nodes[name]
        return start + len(actions) * hand + np.arange(len(actions))

    def branches(self, name):
        path = self.nodes[name][0]
        for i, action in enumerate(path):
            _, seat, actions, _, start = self.nodes[compact(path[:i])]
            yield seat, start + actions.index(action), len(actions)

    def snapshot(self, t):
        return read_plane(self.public / f'range-{t}.bin', '<u2', self.slots, 1, 2)

    def value(self, t):
        info = json.loads((self.public / f'eval-{t}.json').read_bytes())
        assert info['formal'] and info['boards'] == 1024 and info['t'] == t
        return read_plane(self.public / f'values-{t}.bin', '<f4', self.slots)

    def metadata(self, key):
        name, h, a, b = key
        path, seat, actions, labels, _ = self.nodes[name]
        assert a in labels and b in labels
        prior = [s for s in path if s.startswith('raise-to:')]
        if not prior:
            spot = 'RFI' if all(s == 'fold' for s in path) and b == 'fold' else f'{seat} unopened'
            aa = 'open' if a.startswith('raise to ') else a
            bb = 'open' if b.startswith('raise to ') else b
        else:
            spot = f'vs {len(prior) + 1}bet' + (' jam' if prior[-1].endswith(':all-in') else '')
            def describe(action):
                raw = actions[labels.index(action)]
                if raw.startswith('raise-to:'):
                    return f'{len(prior) + 2}bet' + (' jam' if raw.endswith(':all-in') else '')
                return action
            aa, bb = describe(a), describe(b)
        return dict(history=name, actor=seat, hand=HANDS[h], a=a, b=b, spot=spot, pair=f'{aa} - {bb}')

    def forward_cohorts(self, snapshot):
        mixed, all_rfi = {}, {}
        for name, (path, seat, actions, labels, start) in self.nodes.items():
            # Unopened check options have raise/check. The tree, not the
            # endpoint ID export, determines every admissible pair.
            if not any(s.startswith('raise-to:') for s in path) and not all(s in ('fold', 'check') for s in path):
                continue
            count = len(actions)
            code = snapshot[start:start + N * count].reshape(N, count)
            p = code / Q
            reach = np.ones((len(SEATS), N))
            for actor, offset, step in self.branches(name):
                reach[SEATS.index(actor)] *= snapshot[offset:offset + step * N:step] / Q
            i = SEATS.index(seat)
            exposure = COMBOS * reach[i] * np.prod((reach @ (COMBOS / 1326))[np.arange(len(SEATS)) != i])
            order = sorted(range(count), key=lambda j: (labels[j] not in ('fold', 'check', 'call'), labels[j] == 'call', j))
            for b, a in itertools.combinations(order, 2):
                w = exposure * p[:, a] * p[:, b]
                selected = np.flatnonzero((p[:, a] >= .1) & (p[:, b] >= .1) & (exposure > 0))
                mixed.update(((name, h, labels[a], labels[b]), w[h]) for h in selected)
                if b == 0 and labels[b] == 'fold' and all(s == 'fold' for s in path):
                    all_rfi.update(((name, h, labels[a], labels[b]), w) for h, w in enumerate(exposure))
        return mixed, all_rfi


class Rows:
    def __init__(self, tree, keys):
        self.keys = sorted(keys)
        self.number = {k: i for i, k in enumerate(self.keys)}
        self.names, self.hands = zip(*self.keys)
        menus = [tree.row(*k) for k in self.keys]
        branches = {name: [(off, step) for seat, off, step in tree.branches(name)
                           if seat == tree.nodes[name][1]] for name in set(self.names)}
        width = max(map(len, menus))
        self.slots = np.zeros((len(menus), width), dtype=np.intp)
        self.active = np.zeros(self.slots.shape, dtype=bool)
        depth = max(map(len, branches.values()))
        self.parents = np.zeros((len(menus), depth), dtype=np.intp)
        self.has_parent = np.zeros(self.parents.shape, dtype=bool)
        for i, ((name, hand), menu) in enumerate(zip(self.keys, menus, strict=True)):
            self.slots[i, :len(menu)] = menu
            self.active[i, :len(menu)] = True
            for j, (offset, step) in enumerate(branches[name]):
                self.parents[i, j] = offset + step * hand
                self.has_parent[i, j] = True

    def realization(self, snapshot, mass):
        action = snapshot[self.slots] / Q
        parent = snapshot[self.parents] / Q
        result = []
        for edge in (0, -HALF, HALF):
            own = np.prod(np.where(self.has_parent, np.clip(parent + edge, 0, 1), 1), axis=1)
            result.append((mass * own)[:, None] * np.where(self.active, np.clip(action + edge, 0, 1), 0.))
        return np.stack(result)

    def native(self, plane):
        policy = np.where(self.active, plane[self.slots], 0.).astype(float, copy=False)
        den = policy.sum(axis=1, keepdims=True)
        return np.divide(policy, den, out=self.active / self.active.sum(axis=1, keepdims=True), where=den > 0)


def archive_key(row):
    return row['history'], CLASS[row['hand']], row['a'], row['b']


def archived_rows(public):
    gauge = {archive_key(r): r for r in read_csv(public / 'gauge-pairs.csv')}
    pairs = {archive_key(r): r for r in read_csv(public / 'id-all-7500-pairs.csv')}
    physical = {archive_key(r): r for r in read_csv(public / 'deal-cases.csv')}
    assert len(gauge) == 9744 and len(pairs) == 8880 and len(physical) == 88
    assert set(physical) <= set(pairs) == {k for k in gauge if gauge[k]['in_id'] == '1'}
    return gauge, pairs, physical


def average_weights():
    t = np.arange(1, CUTOFFS[-1] + 1, dtype=float)
    cumulative_mass = np.r_[0., np.cumsum(t ** 2)]
    block_ratios = {g: (t ** g).reshape(-1, STEP).sum(axis=1) / np.diff(cumulative_mass[::STEP])
                    for g in GAMMAS}
    request = {t for t in CUTOFFS} | {t - n for t in CUTOFFS for n in WINDOWS}
    return cumulative_mass, block_ratios, request


def scale_interval(mass, scale):
    return scale * mass if scale >= 0 else scale * mass[[0, 2, 1]]


def trajectory(tree, rows):
    weights, block_ratios, request = average_weights()
    masses, tilted = {}, {}
    partial = {g: np.zeros((3, *rows.slots.shape)) for g in GAMMAS}
    for j, t in enumerate(range(STEP, CUTOFFS[-1] + 1, STEP)):
        mass = rows.realization(tree.snapshot(t), weights[t])
        if t in request:
            masses[t] = mass
        # Summation by parts: use each uncertain cumulative endpoint only
        # once. This keeps the quantization bounds from growing with 300
        # redundant and opposing copies of the same rounding error.
        if t in CUTOFFS:
            tilted[t] = {g: partial[g] + scale_interval(mass, b[j]) for g, b in block_ratios.items()}
        if j + 1 < CUTOFFS[-1] // STEP:
            for g, b in block_ratios.items():
                partial[g] += scale_interval(mass, b[j] - b[j + 1])
    return masses, tilted


def candidates(cutoff, masses, tilted):
    current = masses[cutoff]
    for n in WINDOWS:
        past = masses[cutoff - n]
        yield f'last{n}_t2', current - past[[0, 2, 1]], n
    for g in GAMMAS:
        yield f'full_gamma{g}_block25', tilted[cutoff][g], cutoff


def probabilities(raw):
    # Cancellation can give a slightly negative estimate when a cumulative
    # action was unplayed. Clip individual realization masses, then normalize.
    center, lo, hi = np.maximum(raw, 0.)
    lo = np.minimum(lo, hi)  # only relevant to floating point cancellation at zero
    return center, lo, hi


def score_inputs(tree, keys, rows, native, variant):
    ix = np.array([rows.number[k[:2]] for k in keys])
    a = np.array([tree.nodes[k[0]][3].index(k[2]) for k in keys])
    b = np.array([tree.nodes[k[0]][3].index(k[3]) for k in keys])
    take_a, take_b = (ix, a), (ix, b)
    pa, pb = native[take_a], native[take_b]
    pair = pa + pb
    if variant is None:
        picked, low, high, active = pa, pa, pa, pair > 0
        full = native[ix]
        negative = np.zeros_like(active)
    else:
        center, lo, hi = probabilities(variant)
        ac, bc, al, bl, ah, bh = (x[index] for x in (center, lo, hi) for index in (take_a, take_b))
        active = (al + bl > 0) & (ac + bc > 0)
        picked = np.where(active, pair * ratio(ac, ac + bc), pa)
        low = np.where(active, pair * ratio(al, al + bh), pa)
        high = np.where(active, pair * ratio(ah, ah + bl, 1.), pa)
        row_center = center[ix]
        den = row_center.sum(axis=1, keepdims=True)
        full = np.divide(row_center, den, out=np.full_like(row_center, np.nan), where=den > 0)
        negative = (variant[0, take_a[0], take_a[1]] < 0) | (variant[0, take_b[0], take_b[1]] < 0)
        assert np.all((low <= picked + 1e-10) & (picked <= high + 1e-10))
    return picked, pa, pb, low, high, active, negative, full, rows.slots[take_a], rows.slots[take_b]


def summaries(keys, specs, weights, scores, panels, contrasts, metadata, inputs):
    picked, pa, pb, lo, hi, active, negative, _, _, _ = inputs
    if panels is not None:
        assert panels.shape == (len(SEEDS), len(keys))
    valid = np.isfinite(scores)
    delta = picked - pa
    effect = delta * scores
    native_loss = np.where(scores >= 0, pb, -pa) * scores
    groups = defaultdict(list)
    for i, spec in enumerate(specs):
        groups['all', 'all'].append(i)
        groups[spec['spot'], 'all'].append(i)
        groups[spec['spot'], spec['pair']].append(i)
        if spec['spot'] == 'RFI':
            groups['RFI', spec['actor']].append(i)
    for (spot, pair), ids in sorted(groups.items()):
        ids = np.asarray(ids)
        scored = ids[valid[ids]]
        w = weights[ids]
        ws = weights[scored]
        def mean(xs, weighted=w, index=ids):
            den = weighted.sum()
            return np.dot(weighted, xs[index]) / den if den else ''
        row = dict(metadata, spot=spot, pair=pair, rows=len(ids), scored=len(scored),
                   histories=len({keys[i][0] for i in ids}), weight=w.sum(), scored_weight=ws.sum(),
                   supported=int(active[ids].sum()), supported_weight_share=mean(active),
                   negative_estimate_rows=int(negative[ids].sum()),
                   quant_swap_probability_width_pp=100 * mean(hi - lo) if w.sum() else '',
                   mean_abs_shift_pp=100 * mean(np.abs(delta)) if w.sum() else '',
                   gap_bb=mean(scores, ws, scored), native_pair_loss_bb=mean(native_loss, ws, scored),
                   candidate_pair_loss_bb=mean(native_loss - effect, ws, scored),
                   gain_bb=mean(effect, ws, scored),
                   gain_lower_rounding_bb=mean(np.minimum((lo - pa) * scores, (hi - pa) * scores), ws, scored),
                   gain_upper_rounding_bb=mean(np.maximum((lo - pa) * scores, (hi - pa) * scores), ws, scored))
        if panels is not None and ws.sum():
            wd = delta[scored] * (ws / ws.sum())
            by_seed = panels[:, scored] @ wd
            if contrasts is None:
                half = T95 * by_seed.std(ddof=1) / np.sqrt(len(SEEDS))
                row.update(seed_positive=int(np.count_nonzero(by_seed > 0)),
                           seed_gain_ci95_low_bb=by_seed.mean() - half,
                           seed_gain_ci95_high_bb=by_seed.mean() + half)
            else:
                # Keep cross-case correlation within the board panels and
                # within the synchronized physical-minus-model deal blocks.
                adjusted = Estimate.sample(by_seed).combine(Estimate.sample(contrasts[:, scored] @ wd))
                np.testing.assert_allclose(row['gain_bb'], adjusted.center, atol=1e-13, rtol=0)
                ci_lo, ci_hi = adjusted.bounds()
                row.update(physical_gain_ci95_low_bb=ci_lo, physical_gain_ci95_high_bb=ci_hi)
        yield row


def quantify_rfi(study, rows, masses, tilted):
    # Retained f64 regret state AFTER each update; native stores the policy
    # used DURING the update, i.e. RM on the previous regret state.
    regrets = []
    for start, end in ((1, 4998), (4999, 7500)):
        with np.load(study / 'rfi-attribution' / f'focus-rfi-{start}-{end}.npz') as z:
            regrets.append(z['regret'])
    regret = np.concatenate(regrets)
    assert regret.shape == (7500, 4, N, 2)
    pre = np.concatenate((np.zeros_like(regret[:1]), regret[:-1]))
    pos = np.maximum(pre, 0.)
    exact_step = ratio(pos[..., 1], pos.sum(axis=-1), .5)
    ix = [rows.number[(name, h)] for name in ('root', 'f', 'ff', 'fff') for h in range(N)]
    t = np.arange(1, len(exact_step) + 1, dtype=float)
    for cutoff in CUTOFFS:
        data = [('native', masses[cutoff], cutoff), *candidates(cutoff, masses, tilted)]
        for rule, raw, count in data:
            center, low, high = probabilities(raw[:, ix, :2])
            gamma = int(rule[len('full_gamma')]) if rule.startswith('full_gamma') else 2
            exact = np.average(exact_step[cutoff - count:cutoff], weights=t[cutoff - count:cutoff] ** gamma, axis=0).ravel()
            est = ratio(center[:, 1], center.sum(axis=1))
            lo = ratio(low[:, 1], low[:, 1] + high[:, 0])
            hi = ratio(high[:, 1], high[:, 1] + low[:, 0], 1.)
            # Compare gamma approximations against the exact desired gamma;
            # their residual need not stay inside a rounding-only interval.
            gap = np.abs(est - exact)
            outside = (exact < lo - 1e-10) | (exact > hi + 1e-10)
            if gamma == 2:
                assert not outside.any()
            yield dict(check='exact_RFI_open', cutoff=cutoff, rule=rule, rows=len(ix),
                       mae_pp=100 * gap.mean(), max_error_pp=100 * gap.max(),
                       max_quant_width_pp=100 * np.max(hi - lo), outside_rounding_bounds=int(outside.sum()))


def run(public, study, out):
    tree = Tree(public)
    gauge, panels, physical = archived_rows(public)
    focus = {(name, CLASS[h], 'call', 'fold') for name in FOCUS for h in FOCUS_HANDS}
    focus_rfi = {(name, CLASS[h], 'raise to 3', 'fold') for name in ('root', 'f') for h in FOCUS_HANDS}
    physical_keys = {(name, HANDS[h], a, b): (name, h, a, b) for name, h, a, b in physical}
    block_deals, block_ids = deals(study / 'physical-live/deals.csv', physical_keys)
    block_contrasts = {physical_keys[k]: np.array([draw[b][1] - draw[b][2] for b in block_ids])
                       for k, draw in block_deals.items()}
    assert len(block_ids) == 16 and block_contrasts.keys() == physical.keys()
    assert all(tree.nodes[name][1] == seat for name, seat in FOCUS.items())
    at_cutoff = {t: tree.forward_cohorts(tree.snapshot(t)) for t in FORWARD}
    fixed, all_rfi = at_cutoff[min(FORWARD)]
    keys = set(gauge) | focus
    for cohort, rfi in at_cutoff.values():
        keys.update(cohort)
        assert rfi.keys() == all_rfi.keys()
    rows = Rows(tree, {k[:2] for k in keys})
    masses, tilted = trajectory(tree, rows)
    summaries_out, detail, checks = [], [], list(quantify_rfi(study, rows, masses, tilted))
    exact_sums = read_plane(study / 'jam/profile-sums.f64', '<f8', tree.slots)
    actual = np.where(rows.active, exact_sums[rows.slots], 0.)
    estimate, low, high = masses[7500]
    # Allow f64 rounding in normalized realization units.
    cutoff = CUTOFFS[-1]
    denom = cutoff * (cutoff + 1) * (2 * cutoff + 1) / 6
    outside = (actual < low - denom * 1e-12) | (actual > high + denom * 1e-12)
    assert not outside.any()
    checks.append(dict(check='endpoint_exact_accumulator_in_realization_bounds', cutoff=cutoff,
                       rows=len(rows.keys), action_slots=int(rows.active.sum()),
                       max_abs_error_over_sum_t2=float(np.abs(estimate - actual).max() / denom),
                       outside_rounding_bounds=int(outside.sum())))
    for cutoff in CUTOFFS:
        cutoff_snapshot = tree.snapshot(cutoff)
        native = rows.native(exact_sums if cutoff == 7500 else cutoff_snapshot)
        if cutoff != 7500:
            mixed, rfi = at_cutoff[cutoff]
            cohorts = {'fixed_mix5000': fixed, 'contemporaneous_mix': mixed, 'rfi_all': rfi,
                       'focus_six': dict.fromkeys(focus, 1.), 'focus_rfi': dict.fromkeys(focus_rfi, 1.)}
        else:
            cohorts = {'endpoint_published_mix': {k: float(r['weight']) for k, r in panels.items()},
                       'endpoint_rfi_all': {k: float(r['opportunity_weight']) for k, r in gauge.items() if r['spot'] == 'RFI'},
                       'physical_88': {k: float(r['published_weight']) for k, r in physical.items()},
                       'focus_six': dict.fromkeys(focus, 1.), 'focus_rfi': dict.fromkeys(focus_rfi, 1.)}
        value_maps = {t: tree.value(t) for t in FORWARD.get(cutoff, (cutoff,))}
        for cohort, w_by_key in cohorts.items():
            subset = sorted(w_by_key)
            w = np.array([w_by_key[k] for k in subset])
            specs = [tree.metadata(k) if cutoff != 7500 else {col: gauge[k][col] for col in ('spot', 'pair', 'actor')} for k in subset]
            native_inputs = score_inputs(tree, subset, rows, native, None)
            ia, ib = native_inputs[-2:]
            gaps = [(f'formal_{t}', t, values[ia].astype(float) - values[ib].astype(float), None, None)
                    for t, values in value_maps.items()]
            if cutoff == 7500:
                deltas = np.array([[float(panels[k][f'seed_{s}']) if k in panels else np.nan for s in SEEDS]
                                   for k in subset]).T
                _, pa, pb, *_ = native_inputs
                error = max(np.max(abs(pa - cutoff_snapshot[ia] / Q)), np.max(abs(pb - cutoff_snapshot[ib] / Q)))
                np.testing.assert_allclose(pa, [float(gauge[k]['p_a']) for k in subset], atol=2e-15, rtol=0)
                np.testing.assert_allclose(pb, [float(gauge[k]['p_b']) for k in subset], atol=2e-15, rtol=0)
                np.testing.assert_allclose(gaps[0][2], [float(gauge[k]['formal_display']) for k in subset], atol=1e-13, rtol=0)
                assert error <= HALF + 1e-15
                checks.append(dict(check='endpoint_exact_vs_u16_and_gauge', cutoff=cutoff, cohort=cohort,
                                   rows=len(subset), max_error_pp=100 * error))
                archived = deltas.mean(axis=0)
                if np.isfinite(archived).any():
                    valid = np.isfinite(archived)
                    np.testing.assert_allclose(archived[valid], [float(gauge[k]['pooled_display']) for k, ok in zip(subset, valid) if ok], atol=1e-13, rtol=0)
                    gaps.append(('archived8', cutoff, archived, deltas, None))
                if cohort in ('physical_88', 'focus_six'):
                    adjusted = np.array([float(physical[k]['adjusted_bb']) for k in subset])
                    contrasts = np.array([block_contrasts[k] for k in subset]).T
                    np.testing.assert_allclose(archived, [float(physical[k]['archived_bb']) for k in subset], atol=1e-13, rtol=0)
                    np.testing.assert_allclose(adjusted, archived + contrasts.mean(axis=0), atol=1e-13, rtol=0)
                    gaps.append(('physical_adjusted', cutoff, adjusted, deltas, contrasts))
            for rule, raw, _ in [('native', None, cutoff), *candidates(cutoff, masses, tilted)]:
                inputs = native_inputs if rule == 'native' else score_inputs(tree, subset, rows, native, raw)
                for source, t, gap, seeds, contrasts in gaps:
                    meta = dict(cutoff=cutoff, score_iteration=t, judgment=source, cohort=cohort, rule=rule)
                    summaries_out.extend(summaries(subset, specs, w, gap, seeds, contrasts, meta, inputs))
                    if cohort not in ('focus_six', 'focus_rfi', 'physical_88'):
                        continue
                    picked, pa, pb, lo, hi, active, negative, full, *_ = inputs
                    for i, k in enumerate(subset):
                        row = dict(meta, **tree.metadata(k), weight=w[i], native_a=pa[i], native_b=pb[i],
                                   frozen_other=max(0., 1 - pa[i] - pb[i]), swap_a=picked[i],
                                   swap_b=pa[i] + pb[i] - picked[i], swap_a_rounding_low=lo[i],
                                   swap_a_rounding_high=hi[i], support_certified=bool(active[i]),
                                   negative_estimate=bool(negative[i]), gap_bb=gap[i],
                                   local_gain_bb=(picked[i] - pa[i]) * gap[i])
                        if cohort in ('focus_six', 'focus_rfi'):
                            labels = tree.nodes[k[0]][3]
                            row.update(candidate_policy=json.dumps({a: float(p) if np.isfinite(p) else None
                                                                    for a, p in zip(labels, full[i], strict=False)}))
                        if cutoff == 7500 and k in physical:
                            reach = float(physical[k]['reach'])
                            delta = picked[i] - pa[i]
                            row.update(fixed_physical_reach=reach, local_gain_bb_per100=100 * reach * delta * gap[i])
                            if source == 'physical_adjusted':
                                low, high = (float(physical[k][f'adjusted_ci95_{edge}_bb']) for edge in ('low', 'high'))
                                row.update(gap_ci95_low_bb=low, gap_ci95_high_bb=high,
                                           gain_ci95_low_bb_per100_at_fixed_reach=100 * reach * min(delta * low, delta * high),
                                           gain_ci95_high_bb_per100_at_fixed_reach=100 * reach * max(delta * low, delta * high))
                        detail.append(row)
    out.mkdir(parents=True, exist_ok=True)
    for name, data in [('summary', summaries_out), ('cases', detail), ('verification', checks)]:
        emit(out, name, data)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--public', type=Path, default=ROOT / 'public/six-232')
    parser.add_argument('--study', type=Path, default=STUDY)
    parser.add_argument('--out', type=Path, default=STUDY / 'convergence/averages')
    args = parser.parse_args()
    run(args.public, args.study, args.out)
