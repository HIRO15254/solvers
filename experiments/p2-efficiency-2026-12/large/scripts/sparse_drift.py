"""Test cached call/fold adjustments on archived Study232 average profiles.

Native is the call-mass-normalized objective from switch_archive, not the
common-mass display gap. Ordered is a model-to-model self-consistency target;
archived physical Monte Carlo prices are independent of both model formulas.
No strategy updates or new deals. Each checkpoint is scored before it can
refresh the cache, and a branch never borrows another branch's residual.
"""
import argparse
import json
import os
from pathlib import Path
from statistics import NormalDist

from switch_archive import Archive, PUBLIC, indexed, jc, jt, np
from switch_physical import save

BASE = 7500
TIMES = (7625, 7750, 8000)
MODELS = ('native', 'refresh_7500_only', 'progressive_refresh', 'ordered')


def physical_panel(folder, t, refs):
    rows = indexed(jt.load(folder / f'physical-{t}.csv'))
    if rows.keys() != refs.keys():
        raise ValueError(f'{folder.name}/{t}: physical panel keys differ from the baseline')
    seeds = {int(r['seed']) for r in rows.values()}
    if len(seeds) != len(rows):
        raise ValueError(f'{folder.name}/{t}: physical seeds are not distinct across the panel')
    return rows


def branch_snapshot(folder, t, layout, cases, physical):
    meta = json.loads((folder / f'eval-{t}.json').read_bytes())
    if (meta['t'], meta['formal'], meta['boards']) != (t, True, 1024):
        raise ValueError(f'{folder.name}/{t}: expected a formal 1024-board value export')
    raw = np.fromfile(folder / f'avg-{t}.f64', '<f8')
    values = np.fromfile(folder / f'values-{t}.bin', '<f4')
    if (raw.size != layout.size or values.size != layout.size
            or not (np.isfinite(raw) & (raw >= 0)).all()):
        raise ValueError(f'{folder.name}/{t}: invalid strategy or value export')
    nodes = {}
    for h, (path, menu) in layout.path.items():
        start = layout.start[h]
        nodes[h] = path, menu, raw[start:start + 169 * len(menu)].reshape(169, -1)

    prices = {}
    for k, (c, fold, call) in cases.items():
        h, _ = k
        policy, cost, pot, tie, villain, folds = jc.site(nodes, layout.actors, h)
        np.testing.assert_allclose(policy[c, 1], float(physical[k]['call']), rtol=0, atol=1e-12)
        mf, mc, eq, tied, *_ = jc.kernel(folds)
        fold_mass, call_mass = mf[c] @ villain, mc[c] @ villain
        odd = tie - pot / 2
        ordered_mass, paid = jc.joint(c, villain, jt.informative_first(np.asarray(folds)), pot, odd)
        fold_ev = float(values[fold])
        if min(fold_mass, call_mass, ordered_mass) <= 0:
            raise ValueError(f'{folder.name}/{t}/{k}: unreachable price')
        display = ((mc[c] * villain) @ (eq[c] * pot + tied[c] * odd)) / call_mass - cost
        native = display + (1 - fold_mass / call_mass) * fold_ev
        archived_display = float(values[call]) - fold_ev
        if not np.isfinite([native, paid, archived_display]).all():
            raise ValueError(f'{folder.name}/{t}/{k}: nonfinite price')
        prices[k] = dict(native_bb=native, ordered_bb=paid - cost, native_display_bb=display,
                         archive_display_bb=archived_display, native_fold_ev_bb=fold_ev,
                         native_call_mass=call_mass, native_fold_mass=fold_mass, ordered_mass=ordered_mass)
    return prices


def replay():
    layout = Archive()
    refs = indexed([r for r in jt.load(PUBLIC / 'switch-archive-matched.csv') if int(r['iteration']) == BASE])
    ranks = {r['history']: int(r['rank']) for r in jt.load(PUBLIC / 'switch-priority.csv')}
    if len(refs) != 64 or len({h for h, _ in refs}) != 64 or not {h for h, _ in refs} <= ranks.keys():
        raise ValueError('expected all 64 distinct matched histories in switch-priority.csv')
    cases = {k: (jc.CLASSES.index(k[1]), *layout.slots(k)) for k in refs}
    tree = json.loads((PUBLIC / 'tree.json').read_bytes())
    root = PUBLIC / 'switch'
    base_physical = physical_panel(root / 'base', BASE, refs)
    base_delta, reach = {}, {}
    for k, r in refs.items():
        np.testing.assert_allclose(float(base_physical[k]['call']), float(r['average_call']), rtol=0, atol=1e-12)
        base_delta[k] = float(r['ordered_bb']) - float(r['native_update_per_call_mass_bb'])
        # Fixed ex-ante exposure from the archive reach bank, not the evolving branch's physical mass.
        reach[k] = float(r['physical_reach'])
        np.testing.assert_allclose(reach[k], float(r['hero_prefix_combo_prior']) * float(r['reach_mass']),
                                   rtol=1e-12, atol=0)
        if not np.isfinite([base_delta[k], reach[k]]).all() or reach[k] <= 0:
            raise ValueError(f'{k}: invalid baseline correction or reach')

    for branch in 'ABC':
        folder = root / branch
        if json.loads((folder / 'tree.json').read_bytes()) != tree:
            raise ValueError(f'{branch}: tree differs from the 7500 archive')
        last_t, last_delta = BASE, base_delta
        for t in TIMES:
            physical = physical_panel(folder, t, refs)
            prices = branch_snapshot(folder, t, layout, cases, physical)
            for k, r in refs.items():
                h, hand = k
                p, q = physical[k], prices[k]
                y, se = float(p['price']), float(p['se'])
                if p['panel'] != r['panel'] or not np.isfinite([y, se]).all() or se <= 0:
                    raise ValueError(f'{branch}/{t}/{k}: invalid matched physical reference')
                yield dict(branch=branch, t=t, history=h, hand=hand, seat=r['seat'], cohort=r['panel'],
                           priority_rank=ranks[h], panel='selected' if ranks[h] <= 48 else 'other',
                           fixed_reach_7500=reach[k], baseline_reach_mass=float(r['reach_mass']),
                           baseline_reach_seed=r['reach_mass_seed'],
                           baseline_hero_prefix_combo_prior=float(r['hero_prefix_combo_prior']),
                           average_call=float(p['call']), **q, progressive_source_t=last_t,
                           baseline_native_bb=float(r['native_update_per_call_mass_bb']),
                           baseline_ordered_bb=float(r['ordered_bb']),
                           residual_7500_bb=base_delta[k], residual_progressive_bb=last_delta[k],
                           residual_current_bb=q['ordered_bb'] - q['native_bb'],
                           refresh_7500_only_bb=q['native_bb'] + base_delta[k],
                           progressive_refresh_bb=q['native_bb'] + last_delta[k],
                           physical_bb=y, physical_se_bb=se, physical_mass=float(p['mass']),
                           physical_mass_se=float(p['mass_se']), physical_seed=int(p['seed']),
                           physical_accepted=int(p['accepted']), physical_samples=int(p['samples']))
            last_t = t
            last_delta = {k: q['ordered_bb'] - q['native_bb'] for k, q in prices.items()}


def score(part, branch, t, panel):
    def col(name):
        return np.array([r[name] for r in part])

    w = col('fixed_reach_7500')
    reach = w.sum()
    w /= reach
    once = col('refresh_7500_only_bb')
    for reference in ('ordered', 'physical'):
        y = col(reference + '_bb')
        physical = reference == 'physical'
        if physical:
            se = col('physical_se_bb')
            resolved = abs(y) > 1.96 * se
            signed_se = np.linalg.norm(w * se)
            # Simultaneous bounds within this panel, conditional on the fixed weights.
            # Bonferroni does not require independence between the case intervals.
            half_width = NormalDist().inv_cdf(1 - .025 / len(y)) * se
            lo, hi = y - half_width, y + half_width
        else:
            resolved = y != 0
            signed_se = None
        resolved_weight = w @ resolved
        for model in MODELS:
            x = col(model + '_bb')
            err = x - y
            same = np.sign(x) == np.sign(y)
            bias = w @ err
            mae_delta = w @ (abs(err) - abs(once - y))
            mae_lo = mae_hi = delta_lo = delta_hi = coverage = None
            if physical:
                coverage = w @ (abs(err) <= 1.96 * se)
                mae_lo = w @ np.maximum(0, np.maximum(lo - x, x - hi))
                mae_hi = w @ np.maximum(abs(x - lo), abs(x - hi))
                # Both predictions use the same noisy price. The paired MAE difference
                # is monotone in that price between the two allowed endpoints.
                d_lo = abs(x - lo) - abs(once - lo)
                d_hi = abs(x - hi) - abs(once - hi)
                delta_lo, delta_hi = w @ np.minimum(d_lo, d_hi), w @ np.maximum(d_lo, d_hi)
            yield dict(branch=branch, t=t, panel=panel, cases=len(part), fixed_reach_7500=reach,
                       model=model, cache_t=(BASE if model == 'refresh_7500_only' else
                                            part[0]['progressive_source_t'] if model == 'progressive_refresh' else None),
                       reference='physical_mc' if physical else 'ordered_self_consistency',
                       signed_error_bb=bias, mae_bb=w @ abs(err), mae_delta_vs_7500_only_bb=mae_delta,
                       sign_match_weight=w @ same, resolved_cases=int(resolved.sum()),
                       resolved_reach_fraction=resolved_weight,
                       resolved_sign_match_weight=(w[resolved] @ same[resolved]) / resolved_weight if resolved_weight else None,
                       signed_mc_se_bb=signed_se,
                       signed_lo95_bb=bias - 1.96 * signed_se if physical else None,
                       signed_hi95_bb=bias + 1.96 * signed_se if physical else None,
                       within_pointwise_physical_ci95_weight=coverage,
                       mae_simultaneous_lo95_bb=mae_lo, mae_simultaneous_hi95_bb=mae_hi,
                       mae_delta_simultaneous_lo95_bb=delta_lo, mae_delta_simultaneous_hi95_bb=delta_hi)


def summarize(rows):
    for branch in 'ABC':
        for t in TIMES:
            point = [r for r in rows if r['branch'] == branch and r['t'] == t]
            for panel in ('selected', 'other', 'all'):
                part = point if panel == 'all' else [r for r in point if r['panel'] == panel]
                yield from score(part, branch, t, panel)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    default = Path(os.environ.get('LOCALAPPDATA', Path.home() / '.cache')) / 'solvers/p2-trunk'
    parser.add_argument('--cache', type=Path, default=default, help='directory of existing T2 equity tables')
    cache = parser.parse_args().cache
    ordinary = cache / 't2-v1.bin'
    jc.VALID, jc.WON = jc.equity_table(ordinary)
    jc.EQUITY, jc.TIE_GAIN, jc.TIES = jc.rank_slope(ordinary, cache / 't2-ranks-v1.bin')
    rows = list(replay())
    summary = list(summarize(rows))
    out = PUBLIC / 'sparse-refresh'
    out.mkdir(exist_ok=True)
    save(out / 'sparse-drift-audit.csv', rows)
    save(out / 'sparse-drift-summary.csv', summary)
    print(f'{len(rows)} branch/checkpoint/case prices; {len(summary)} weighted comparisons in {out}')


if __name__ == '__main__':
    main()
