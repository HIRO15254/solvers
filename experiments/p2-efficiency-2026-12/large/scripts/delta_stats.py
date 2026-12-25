"""Grade frozen-policy physical-minus-legacy shifts from synchronized blocks."""

from collections import defaultdict
import math

import numpy as np

from deal_grade import Estimate, NOISE_BB, interval_sign, save, sign, summarize_estimates


CASE = ('spot', 'pair', 'history', 'hand', 'actor', 'a', 'b')


def estimate(blocks, center=None):
    n = len(blocks)
    return Estimate(float(blocks.mean()) if center is None else center,
                    float(blocks.var(ddof=1)) / n, n - 1)


def heldout(name, targets, corrections):
    """Targets are held-out gap residuals from the respective uncorrected reference."""
    # Fit on the other half in each direction. Score each mean once, not each
    # influence row as if it were an independent observation of true EV.
    before = [target ** 2 for target in targets]
    after = [(target - correction) ** 2
             for target, correction in zip(targets, reversed(corrections), strict=True)]
    improve = [u - c for u, c in zip(before, after, strict=True)]
    return {
        f'{name}_uncorrected_mse_bb2': math.fsum(before) / 2,
        f'{name}_corrected_mse_bb2': math.fsum(after) / 2,
        f'{name}_mse_improvement_bb2': math.fsum(improve) / 2,
        f'{name}_test_half1_improvement_bb2': improve[0],
        f'{name}_test_half2_improvement_bb2': improve[1],
        f'{name}_both_directions_improve': min(improve) > 0,
    }


def score(baseline, archived, model, physical):
    delta = physical - model
    split = len(delta) // 2
    archive_est = estimate(archived, baseline)
    model_est = estimate(model)
    physical_est = estimate(physical)
    shift = estimate(delta)
    adjusted = archive_est.combine(shift)
    half1, half2 = estimate(delta[:split]), estimate(delta[split:])
    archive_half1, archive_half2 = estimate(archived[:4]), estimate(archived[4:])
    # Equal n in both arms makes the ratio of mean variances the same as the
    # ratio of block variances. The unpaired denominator ignores covariance.
    unpaired = model_est.combine(physical_est, -1).sem2
    shift_sign = sign(shift.center)
    half1_sign, half2_sign = sign(half1.center), sign(half2.center)
    estimates = {
        'archived': archive_est,
        'model': model_est,
        'physical': physical_est,
        'model_minus_archived': model_est.combine(archive_est, -1),
        'physical_minus_model': shift,
        'adjusted': adjusted,
        'delta_half1': half1,
        'delta_half2': half2,
        'delta_half2_minus_half1': half2.combine(half1, -1),
        'archive_half2_minus_half1': archive_half2.combine(archive_half1, -1),
    }
    half_centers = (half1.center, half2.center)
    return dict(
        archived_panels=len(archived), blocks=len(delta), half1_blocks=split,
        half2_blocks=len(delta) - split, practical_noise_floor_bb=NOISE_BB,
        **summarize_estimates(estimates),
        physical_minus_model_unpaired_se_bb=math.sqrt(unpaired),
        paired_over_unpaired_variance_ratio=shift.sem2 / unpaired if unpaired else None,
        delta_sign=shift_sign,
        delta_ci95_sign=interval_sign(shift),
        abs_delta_bb=abs(shift.center),
        abs_delta_half2_minus_half1_bb=abs(half2.center - half1.center),
        abs_archive_half2_minus_half1_bb=abs(archive_half2.center - archive_half1.center),
        change_in_abs_gap_bb=abs(adjusted.center) - abs(baseline),
        point_sign_reversal=sign(baseline) * sign(adjusted.center) == -1,
        delta_halves_same_nonzero_sign=half1_sign * half2_sign == 1,
        delta_halves_ci95_same_nonzero_sign=interval_sign(half1) * interval_sign(half2) == 1,
        delta_halves_same_sign_over_floor=(half1_sign * half2_sign == 1
                                         and min(map(abs, half_centers)) > NOISE_BB),
        **heldout('heldout_delta', half_centers, half_centers),
        **heldout('heldout_physical_from_archive',
                  (float(physical[:split].mean()) - baseline,
                   float(physical[split:].mean()) - baseline), half_centers),
    )


DESCRIPTIVE_MEANS = (
    'abs_delta_bb', 'abs_delta_half2_minus_half1_bb', 'abs_archive_half2_minus_half1_bb',
    'change_in_abs_gap_bb',
    *(f'{target}_{metric}_bb2'
      for target in ('heldout_delta', 'heldout_physical_from_archive')
      for metric in ('uncorrected_mse', 'corrected_mse', 'mse_improvement')),
)
DESCRIPTIVE_COUNTS = (
    'point_sign_reversal', 'delta_halves_same_nonzero_sign', 'delta_halves_ci95_same_nonzero_sign',
    'delta_halves_same_sign_over_floor', 'heldout_delta_both_directions_improve',
    'heldout_physical_from_archive_both_directions_improve',
)


def group_report(spot, pair, indices, rows, cases):
    weights = [rows[i]['weight'] for i in indices]
    total = math.fsum(weights)
    if total <= 0:
        raise ValueError(f'{spot}/{pair}: group must have positive total weight')
    weights = [weight / total for weight in weights]

    def weighted(col, records):
        return math.fsum(w * records[i][col] for w, i in zip(weights, indices, strict=True))

    def synchronized(col):
        # One group observation per source block or archived seed. Blocks are
        # synchronized across cases, which can share more than one subtree.
        values = np.zeros(rows[indices[0]][col].shape, dtype=np.float64)
        scratch = np.empty_like(values)
        for w, i in zip(weights, indices, strict=True):
            np.multiply(rows[i][col], w, out=scratch, dtype=np.float64)
            values += scratch
        return values

    report = dict(scope='spot_pair' if pair is not None else 'spot', spot=spot, pair=pair,
                  cases=len(indices), weight=total,
                  p_a_weighted_mean=weighted('p_a', rows), p_b_weighted_mean=weighted('p_b', rows),
                  **score(weighted('baseline', rows), synchronized('archived'),
                          synchronized('model'), synchronized('physical')))
    for col in DESCRIPTIVE_MEANS:
        report[f'descriptive_weighted_mean_case_{col}'] = weighted(col, cases)
    for col in DESCRIPTIVE_COUNTS:
        report[f'case_{col}_count'] = sum(cases[i][col] for i in indices)
        report[f'case_{col}_weight_share'] = weighted(col, cases)
    for col in ('delta_sign', 'delta_ci95_sign'):
        for value, label in ((-1, 'negative'), (0, 'zero' if col == 'delta_sign' else 'unresolved'),
                             (1, 'positive')):
            matched = [w for w, i in zip(weights, indices, strict=True) if cases[i][col] == value]
            report[f'case_{col}_{label}_count'] = len(matched)
            report[f'case_{col}_{label}_weight_share'] = math.fsum(matched)
    return report


METHOD = {
    'population': 'Supplied cases only, on one frozen policy. No extrapolation to other hands, coverage of omitted cases, iterations, or new equilibrium. Gaps are A minus B in bb; signs of weighted gaps use the supplied A/B orientations.',
    'estimands': 'Physical minus model is the mean paired contrast. Adjusted is archived pooled display plus the paired contrast. Physical is the direct estimate; model minus archived is the agreement check. Archived SE uses the eight panels, not dispersion around the pooled display.',
    'weights': 'Fixed input weights normalized within the selected spot/pair or spot. Group signed estimates form one weighted observation per synchronized archived panel or fresh block before computing variance; hand cases are not independent replicates. Spot rows weight cases directly, not spot/pair means equally.',
    'intervals': 'Approximate pointwise Student intervals via deal_grade.Estimate, using block influence values (not raw EV observations). Independent-source variance terms are added and the smaller df used. No adjustment across rows, coverage for calibration or systematic bias, or inference on nonlinear scores. An abs_ci95_lower_bb is only the distance from zero to the signed interval.',
    'splits': 'Fresh blocks are split in supplied order at floor(n/2); archived panels split 4/4 in supplied seed order. delta_panel fits slopes and pools ratios separately in each fresh half. The frozen policy, checkdown tables and archived intercept are common. Half-sign and practical-floor flags are descriptive; requiring both marginal CIs is not a simultaneous confidence statement.',
    'variance_ratio': 'Paired variance divided by sum of marginal variances at the same block count (hypothetical independent arms, not an observed unpaired run). Blank if both marginal variances are zero.',
    'heldout_delta': 'Train the paired shift on one half and predict the held-out shift versus a zero-shift prediction. Average squared error over the two half directions equally. Positive improvement means lower error. This compares correction at matched legacy, not strategy or EV gain.',
    'heldout_physical_from_archive': 'Same train shifts, applied to the independent archived pooled display; score versus the held-out physical mean rather than the held-out paired delta. Shows whether correction also helps on the archived scale. Held-out means still have sampling noise; these are diagnostic scores, not independent raw-EV predictions or confidence intervals.',
    'magnitudes': 'Absolute gaps, split drifts, sign reversals and held-out scores are descriptive. Group-level scores of the weighted gap may cancel across cases; fields prefixed descriptive_weighted_mean_case instead summarize individual-case magnitudes and losses. Case counts and weight shares do not imply statistical independence.',
}


def grade(rows, dest):
    """Write delta-cases.csv, delta-groups.csv and delta-method.csv to dest."""
    if not rows:
        raise ValueError('at least one case is needed')
    shape = rows[0]['model'].shape
    if len(shape) != 1 or shape[0] < 4:
        raise ValueError('at least four fresh blocks are needed for two split SEs')
    cases, groups, spots = [], defaultdict(list), defaultdict(list)
    for i, row in enumerate(rows):
        key = {col: row[col] for col in CASE}
        archived, model, physical = (row[col] for col in ('archived', 'model', 'physical'))
        if archived.shape != (8,) or model.shape != shape or physical.shape != shape:
            raise ValueError(f'{key}: needs eight archived panels and shared fresh block shape {shape}')
        if not all(np.isfinite(values).all() for values in (archived, model, physical)):
            raise ValueError(f'{key}: nonfinite panel or block values')
        scalars = {col: row[col] for col in ('weight', 'p_a', 'p_b', 'baseline')}
        if not all(map(math.isfinite, scalars.values())) or scalars['weight'] < 0:
            raise ValueError(f'{key}: finite scalars and nonnegative weight required')
        cases.append(dict(**key, cases=1, **{k: scalars[k] for k in ('weight', 'p_a', 'p_b')},
                          **score(scalars['baseline'], archived, model, physical)))
        groups[row['spot'], row['pair']].append(i)
        spots[row['spot']].append(i)

    grouped = [group_report(spot, pair, indices, rows, cases)
               for (spot, pair), indices in sorted(groups.items())]
    grouped.extend(group_report(spot, None, indices, rows, cases)
                   for spot, indices in sorted(spots.items()))
    save(dest / 'delta-cases.csv', cases)
    save(dest / 'delta-groups.csv', grouped)
    save(dest / 'delta-method.csv', [dict(field=key, meaning=value) for key, value in METHOD.items()])
