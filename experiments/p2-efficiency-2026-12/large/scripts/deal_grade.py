"""Grade physical-deal repricing on the frozen study232 policy (no best response)."""

import argparse
from bisect import bisect_right
from collections import defaultdict
import csv
from dataclasses import dataclass
import math
from pathlib import Path
from statistics import fmean, variance


PUBLIC = Path(__file__).resolve().parents[4] / 'runs/large/public/six-232'
KEY = ('history', 'hand', 'a', 'b')
GROUP = ('spot', 'pair')
DRAW = ('reach', 'physical_gap', 'model_gap')
NOISE_BB = 0.005  # Existing ID study noise floor; separate from sampling uncertainty.
EPS = 1e-10

# Student-t quantiles rounded up. For unlisted df use the next smaller tabulated df.
DF = (*range(1, 16), 20, 30, 60, 120, 500)
T95 = (12.706205, 4.302653, 3.182447, 2.776446, 2.570582, 2.446912,
       2.364625, 2.306005, 2.262158, 2.228139, 2.200986, 2.178813,
       2.160369, 2.144787, 2.131450, 2.085964, 2.042273, 2.000298, 1.979931, 1.964720)
T975 = (25.451700, 6.205347, 4.176535, 3.495406, 3.163382, 2.968687,
        2.841245, 2.751524, 2.685011, 2.633767, 2.593093, 2.560033,
        2.532638, 2.509570, 2.489880, 2.423117, 2.359563, 2.299046, 2.269875, 2.248174)


@dataclass(frozen=True)
class Estimate:
    center: float
    sem2: float
    df: int

    @classmethod
    def sample(cls, samples, center=None):
        n = len(samples)
        return cls(fmean(samples) if center is None else center, variance(samples) / n, n - 1)

    def bounds(self, critical=T95):
        half = critical[bisect_right(DF, self.df) - 1] * math.sqrt(self.sem2)
        return self.center - half, self.center + half

    def combine(self, other, sign=1):
        # Separate independent panels and deal blocks. The smaller df is conservative
        # relative to Welch-Satterthwaite and avoids a fragile effective df with zero variance.
        return Estimate(self.center + sign * other.center, self.sem2 + other.sem2,
                        min(self.df, other.df))


def key(row, cols=KEY):
    return tuple(row[k] for k in cols)


def read_rows(path, required):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        missing = set(required).difference(reader.fieldnames or ())
        if missing:
            raise ValueError(f'{path}: missing columns {sorted(missing)}')
        yield from reader


def number(row, col):
    value = float(row[col])
    if not math.isfinite(value):
        raise ValueError(f'{key(row)}: {col} must be finite')
    return value


def unique(rows):
    out = {}
    for row in rows:
        k = key(row)
        if k in out:
            raise ValueError(f'duplicate archived key {k}')
        out[k] = row
    return out


def archived(public):
    gauge = unique(read_rows(public / 'gauge-pairs.csv',
                             KEY + GROUP + ('actor', 'in_id', 'family', 'weight', 'p_a', 'p_b',
                                            'pooled_display')))
    seeds = tuple(f'seed_{i}' for i in range(232501, 232509))
    panels = unique(read_rows(public / 'id-all-7500-pairs.csv', KEY + GROUP + ('actor',) + seeds))
    comparable = defaultdict(list)
    for k, row in gauge.items():
        if row['in_id'] == '1' and row['family'] != 'jam control' and row['pooled_display']:
            panel = panels.get(k)
            if panel is None or key(panel, GROUP + ('actor',)) != key(row, GROUP + ('actor',)):
                raise ValueError(f'{k}: no matching saved eight-panel row')
            gauge_weight = number(row, 'weight')
            if gauge_weight <= 0:
                raise ValueError(f'{k}: mixed gauge weight must be positive')
            comparable[key(row, GROUP)].append((k, gauge_weight))
    return gauge, panels, seeds, comparable


def deals(path, eligible):
    cases = defaultdict(dict)
    for row in read_rows(path, KEY + ('block',) + DRAW):
        k = key(row)
        if k not in eligible:
            raise ValueError(f'{k}: not an exact non-jam mixed gauge key with archived panels')
        block = int(row['block'])
        if block in cases[k]:
            raise ValueError(f'{k}: duplicate deal block {block}')
        draw = tuple(number(row, col) for col in DRAW)
        if not 0 <= draw[0] <= 1:
            raise ValueError(f'{k}, block {block}: reach must be a probability')
        cases[k][block] = draw
    if not cases:
        raise ValueError(f'{path}: no deal rows')
    blocks = sorted(next(iter(cases.values())))
    if len(blocks) < 2:
        raise ValueError('at least two synchronized deal blocks are needed')
    for k, draws in cases.items():
        if sorted(draws) != blocks:
            raise ValueError(f'{k}: deal block IDs must agree across cases')
    return cases, blocks


@dataclass(frozen=True)
class Samples:
    baseline: float
    panels: tuple
    physical: tuple
    model: tuple
    reach: tuple

    def estimates(self):
        archived = Estimate.sample(self.panels, self.baseline)
        physical = Estimate.sample(self.physical)
        model = Estimate.sample(self.model)
        contrast = Estimate.sample([p - m for p, m in zip(self.physical, self.model, strict=True)])
        return dict(archived=archived, model=model, model_minus_archived=model.combine(archived, -1),
                    raw_physical=physical, physical_minus_model=contrast,
                    adjusted=archived.combine(contrast))


def summarize_estimates(estimates):
    result = {}
    for name, est in estimates.items():
        low, high = est.bounds()
        result.update({f'{name}_bb': est.center, f'{name}_se_bb': math.sqrt(est.sem2),
                       f'{name}_ci95_low_bb': low, f'{name}_ci95_high_bb': high,
                       f'{name}_abs_ci95_lower_bb': abs_lower(low, high)})
    return result


def abs_lower(low, high):
    return max(0, low, -high)


def sign(value):
    return 1 if value > EPS else -1 if value < -EPS else 0


def interval_sign(est, critical=T95):
    lo, hi = est.bounds(critical)
    return 1 if lo > EPS else -1 if hi < -EPS else 0


def gain(reach, gap, pa, pb):
    return 100 * reach * (pb * gap if gap > 0 else pa * -gap)


def case_report(row, weight, samples):
    est = samples.estimates()
    reach = Estimate.sample(samples.reach)
    reach_lo, reach_hi = reach.bounds()
    reach_lo = max(0, reach_lo)
    pa, pb = (number(row, col) for col in ('p_a', 'p_b'))
    archived, contrast, adjusted = (est[k] for k in ('archived', 'physical_minus_model', 'adjusted'))
    alo, ahi = adjusted.bounds(T975)
    # Two-sided 97.5% gap CI and one-sided 97.5% reach lower bound give a
    # pointwise joint 95% lower gain, even if gap and reach share the deal blocks.
    gap_lower = alo if alo > 0 else ahi if ahi < 0 else 0
    excess = math.copysign(max(0, abs(gap_lower) - NOISE_BB), gap_lower)
    point_flip = sign(archived.center) * sign(adjusted.center) == -1
    joint_flip = interval_sign(archived, T975) * interval_sign(adjusted, T975) == -1
    return dict(
        **{col: row[col] for col in GROUP + KEY + ('actor', 'family')},
        blocks=len(samples.reach), published_weight=weight, p_a=pa, p_b=pb,
        p_other=max(0, 1 - pa - pb), reach=reach.center, reach_se=math.sqrt(reach.sem2),
        reach_ci95_low=reach_lo, reach_ci95_high=min(1, reach_hi),
        **summarize_estimates(est),
        model_check_ci95_excludes_zero=bool(interval_sign(est['model_minus_archived'])),
        abs_shift_bb=abs(contrast.center),
        adjusted_abs_gap_bb=abs(adjusted.center),
        change_in_abs_gap_bb=abs(adjusted.center) - abs(archived.center),
        adjusted_abs_gap_ci95_lower_over_noise_bb=max(0, abs_lower(*adjusted.bounds()) - NOISE_BB),
        point_sign_reversal=point_flip, joint95_sign_reversal=joint_flip,
        reversal_status='joint95' if joint_flip else 'unresolved_point_flip' if point_flip else 'no_point_flip',
        archived_gain_bb_per_100=gain(reach.center, archived.center, pa, pb),
        raw_physical_gain_bb_per_100=gain(reach.center, est['raw_physical'].center, pa, pb),
        adjusted_gain_bb_per_100=gain(reach.center, adjusted.center, pa, pb),
        adjusted_gain_joint95_lower_bb_per_100=gain(reach_lo, gap_lower, pa, pb),
        adjusted_gain_joint95_lower_over_noise_bb_per_100=gain(reach_lo, excess, pa, pb),
    )


def group_report(group, comparable, reports, samples):
    selected = [k for k, _ in comparable if k in reports]
    weight = math.fsum(w for _, w in comparable)
    covered = math.fsum(reports[k]['published_weight'] for k in selected)
    result = dict(zip(GROUP, group, strict=True), comparable_cases=len(comparable),
                  selected_cases=len(selected), comparable_weight=weight, selected_weight=covered,
                  published_weight_coverage=covered / weight)
    if not selected:
        return result
    detail = [reports[k] for k in selected]
    w = [r['published_weight'] / covered for r in detail]

    def avg(values):
        return math.fsum(a * b for a, b in zip(w, values, strict=True))

    # Form one weighted group observation per synchronized block/archived panel;
    # do not count hands as independent Monte Carlo replicates.
    cohort = [samples[k] for k in selected]
    group_samples = Samples(avg(s.baseline for s in cohort), *(
        tuple(avg(row) for row in zip(*(getattr(s, col) for s in cohort), strict=True))
        for col in ('panels', 'physical', 'model', 'reach')
    ))
    estimates = group_samples.estimates()
    result.update(summarize_estimates(estimates))
    result['model_check_ci95_excludes_zero'] = bool(interval_sign(estimates['model_minus_archived']))
    for col in ('p_a', 'p_b', 'p_other', 'reach'):
        result.update({f'{col}_min': min(r[col] for r in detail),
                       f'{col}_weighted_mean': avg(r[col] for r in detail),
                       f'{col}_max': max(r[col] for r in detail)})
    for col in ('abs_shift_bb', 'change_in_abs_gap_bb', 'adjusted_abs_gap_bb',
                'physical_minus_model_abs_ci95_lower_bb', 'adjusted_abs_ci95_lower_bb',
                'adjusted_abs_gap_ci95_lower_over_noise_bb'):
        result[f'descriptive_weighted_mean_{col}'] = avg(r[col] for r in detail)
    for col in ('point_sign_reversal', 'joint95_sign_reversal', 'model_check_ci95_excludes_zero'):
        result[f'case_{col}_count'] = sum(r[col] for r in detail)
        result[f'case_{col}_selected_weight_share'] = avg(r[col] for r in detail)
    for col in ('adjusted_gain_bb_per_100', 'adjusted_gain_joint95_lower_bb_per_100',
                'adjusted_gain_joint95_lower_over_noise_bb_per_100'):
        result[f'max_single_case_{col}'] = max(r[col] for r in detail)
    return result


METHOD = {
    'selection': 'Largest eight published ID weights per spot/pair among decisions with four folds, prior to physical scoring. RFI is separate: all 36 mixed hands with only the subtree after all non-BB opponents fold replaced, leaving other continuations at archived values.',
    'sampling': 'Pre-board mass integrates all compatible villain combos with sampled disjoint folded hands. Board likelihood averages the product of fold lines given both live hands and five board cards. Inference uses synchronized ratio and regression influence values over 16 blocks, not independent hands. Intervals are approximate, not bounds on systematic error.',
    'control': 'Matched archived control: fitted checkdown slope on full live ranges. The physical estimator centers on enumerated plain T2, not tilted T2. The common population slope is estimated on fresh boards; finite-panel fitting bias is not included. The native replay validation uses the archived split regression and saved seed 232501.',
    'population': 'Parent-selected non-jam mixed pairs on one frozen policy, not a random sample; no extrapolation. Coverage is selected published ID weight divided by all non-jam mixed gauge weight with archived panel estimates in the same (spot,pair).',
    'gap': 'All gaps are paid A minus B in bb. The physical-minus-model contrast is a matched block difference. The adjusted physical gap is pooled_display plus mean paired contrast. Raw physical is the direct benchmark; model minus archived is an agreement diagnostic, not the correction.',
    'intervals': 'Independent saved eight-panel baseline and synchronized deal blocks; conservative Student intervals combine independent SEs in quadrature and use the smaller df. Group signed gaps are weighted within each synchronized block/seed before estimating SEs.',
    'magnitudes': 'abs_ci95_lower_bb is the distance from zero to the 95% interval, or zero if it touches zero. Group descriptive weighted means of absolute case gaps and their lower bounds are not group confidence bounds.',
    'reversal': 'Point reversal means archived and adjusted signs differ. A joint95 reversal requires both 97.5% intervals to exclude zero in opposite directions (pointwise Bonferroni). Reported case intervals and counts do not adjust for testing many cases.',
    'freq_and_reach': 'p_a and p_b are the original action frequencies (not normalized to the pair); reach includes the hero hand probability and own path, but neither alternative frequency. Group frequency and reach summaries are for the selected cases only.',
    'local_gain': 'bb per 100 hands for one unilateral probability swap: 100 * reach * inferior action frequency * abs(gap). Joint95 lower gain uses the one-sided 97.5% reach lower bound and two-sided 97.5% adjusted gap interval; over_noise subtracts the gap floor before conversion. Group maxima are descriptive maxima of individual cases, not simultaneous bounds or sums.',
    'interpretation': 'Model shift and remaining physical non-indifference are distinct. The latter is not a pure convergence measure. Variants and histories can overlap; no combined exploitability is estimated.',
}


def save(path, rows):
    fields = dict.fromkeys(col for row in rows for col in row)
    with path.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('work', type=Path, help='directory containing deals.csv')
    ap.add_argument('--public', type=Path, default=PUBLIC, help='study232 gauge and panel CSV directory')
    args = ap.parse_args()
    try:
        gauge, panel, seeds, comparable = archived(args.public)
        weights = dict(item for group in comparable.values() for item in group)
        cases, blocks = deals(args.work / 'deals.csv', weights)
        reports, samples = {}, {}
        for k, draws in sorted(cases.items()):
            row = gauge[k]
            r, p, m = zip(*(draws[b] for b in blocks), strict=True)
            s = Samples(number(row, 'pooled_display'), tuple(number(panel[k], col) for col in seeds), p, m, r)
            samples[k] = s
            reports[k] = case_report(row, weights[k], s)
        groups = [group_report(g, v, reports, samples) for g, v in sorted(comparable.items())]
    except (OSError, ValueError) as error:
        ap.error(str(error))
    out = args.work / 'report'
    out.mkdir(parents=True, exist_ok=True)
    save(out / 'deal-cases.csv', list(reports.values()))
    save(out / 'deal-groups.csv', groups)
    save(out / 'deal-method.csv', [dict(topic=k, definition=v) for k, v in METHOD.items()]
         + [dict(topic='noise_floor_bb', definition=NOISE_BB)])
    print(f'{len(reports)} cases, {len(blocks)} synchronized blocks, '
          f'{sum(g["selected_cases"] > 0 for g in groups)} / {len(groups)} comparable groups: {out}')


if __name__ == '__main__':
    main()
