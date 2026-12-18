"""Decode each delivered bundle and independently audit original target-game quality."""
import argparse
from collections import Counter, defaultdict
import os
from pathlib import Path
from time import perf_counter

from run import (ENV, HERE, LIMIT, SCRATCH, STOCK, STOP, TARGET, guard, invoke, read,
                 require, sha, source_sha, stock_limits, strategy_id, validate_delivery, write)

ENDS = ((300, 400), (301, 399))
CONTROL = (378, 317)
MARGIN = 2e-8


def eq_score(a, b, tol):
    return all(abs(x - y) <= tol for k in ('ev_bb', 'br_bb', 'gain_bb') for x, y in zip(a[k], b[k], strict=True))


def same_geometry(game, coords):
    return all(game[key] == value for key, value in coords.items() if key != 'nodes') and [
        {'terminal': True} if 'raw_chips' in node else node for node in game['nodes']] == coords['nodes']


def metrics(model, rows, stock):
    f64 = model.score(rows)
    error = model.crosscheck(f64, stock)
    return {'original_f64': f64, 'stock_f32': stock, 'stock_vs_f64_abs_error_bb': error}


def audit(scratch, tracked):
    start = perf_counter()
    limits = stock_limits()
    os.environ.update({k: ENV[k] for k in ('OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'OMP_NUM_THREADS', 'RAYON_NUM_THREADS')})
    import numpy as np
    import psutil
    from certificate import Original, STOCK_TOL_BB, digest

    timing = read(scratch / 'timings.json')
    build = timing['build']
    exe = scratch / 'domain_cost.exe'
    require(sha(exe) == build['exe_sha256'], 'wrong audited native executable')
    config_dir = scratch / 'configs'
    out = scratch / 'audit'
    out.mkdir()
    proposals = defaultdict(lambda: defaultdict(list))
    earlier = defaultdict(lambda: defaultdict(list))
    geometry = None
    trial_summary = []
    for r in timing['trials']:
        folder = HERE.parents[2] / r['folder']
        require(read(folder / 'receipt.json') == r, 'trial receipt changed')
        caps = [330] if r['scope'] == 'one' else range(300, 401)
        val = validate_delivery(folder, r['receipt'], caps, build)
        if geometry is None:
            geometry = val['geometry']
        require(val['geometry'] == geometry, 'trial changed strategy coordinates')
        rows_by_id = val['policies']
        lane = Counter()
        for a in val['answers']:
            c, ref = a['input']['cap_chips'], a['policy_ref']
            proposals[c][ref].append((rows_by_id[ref], a))
            cert = a['certificate']
            method = cert['method']
            lane[method] += 1
            require(method == 'dcfr' if r['mode'] == 'direct' else method in ('parity_chord', 'donor_direct_br', 'fallback_dcfr'), 'wrong strategy acquisition method')
            if method in ('dcfr', 'fallback_dcfr'):
                it = cert['score']['iteration']
                prev = cert['prior_check']
                require(it > 0 and it % 10 == 0 and (prev is None if it == 10 else prev['iteration'] == it - 10), 'not the required 10-step cadence')
                for j in range(10, it, 10):
                    earlier[c][j].append(prev if j == it - 10 else None)
        if r['mode'] == 'certificate':
            proof = val['proof']
            require(r['proof'] == proof and proof['gain_margin_bb'] == MARGIN, 'proof receipt or margin changed')
            require(proof['counts'] == {'chord': lane['parity_chord'], 'direct': lane['donor_direct_br'], 'fallback': lane['fallback_dcfr']}, 'invalid proof coverage counts')
            donor = proof['donor']
            ref = donor['policy_ref']
            require(donor['input']['cap_chips'] == 299 and donor['score']['score']['half_nashconv_pct_pot'] <= 0.001, 'invalid tight donor')
            proposals[299][ref].append((rows_by_id[ref], {'input': donor['input'], 'certificate': {'method': 'donor', 'score': donor['score']['score']}}))
            for parity, panel in enumerate(proof['parity']):
                require([e['input']['cap_chips'] for e in panel['ends']] == list(ENDS[parity])
                        and panel['control']['input']['cap_chips'] == CONTROL[parity], 'wrong parity endpoint/control')
                for e in [*panel['ends'], panel['control']]:
                    c = e['input']['cap_chips']
                    proposals[c][ref].append((rows_by_id[ref], {'input': e['input'], 'certificate': {'method': 'panel', 'score': e['score']}}))
        else:
            require(val['proof'] is None, 'unexpected direct proof panel')
        trial_summary.append({'folder': r['folder'], 'bundle_sha256': r['receipt']['sha256'], 'methods': dict(lane)})

    coverage = {}
    panel_matrices = {}
    thresholds = None
    audit_s = {}
    for c in sorted(proposals):
        guard()
        config = config_dir / f'cap-{c}.toml'
        config_sha = sha(config)
        exported, _ = invoke(exe, 'export', config)
        game = exported['game']
        require(same_geometry(game, geometry), f'stock/delivery geometry disagreement at cap {c}')
        expected_id = {'cap_chips': c, 'config_sha256': config_sha, 'compatibility_hash': exported['compatibility_hash']}
        model = Original(game, {'percent': 5, 'when': 'flop_dealt', 'cap_chips': c}, np)
        uncapped = sorted({g * 5 // 100 for _, _, g, _ in model.report['rake_oracle_terminals_node_action_matched_chips_rake_chips']})
        if thresholds is None:
            thresholds = uncapped
        require(uncapped == thresholds, 'gross pot breakpoints not common across target inputs')
        if c == 299:
            require(model.require_constant() == (game['pot_chips'] - c) / game['chip_scale'], 'donor is not constant sum')
        if c in {*ENDS[0], *ENDS[1], *CONTROL}:
            panel_matrices[c] = model.raw
        quality_records = {}
        for ref, uses in proposals[c].items():
            rows = uses[0][0]
            require(strategy_id(rows) == ref and all(r == rows for r, _ in uses), 'mismatched deduplication or incomplete policy')
            saved = out / f'cap-{c}-{ref}.json'
            write(saved, {'compatibility_hash': expected_id['compatibility_hash'], 'policy': rows})
            replay, _ = invoke(exe, 'score', config, saved)
            require(replay['iterations'] == 0 and replay['compatibility_hash'] == expected_id['compatibility_hash'], 'not native same-game iteration-zero replay')
            drift = max(abs(x - y) for i, j in zip(rows, replay['policy'], strict=True)
                        for x, y in zip(i['probabilities'], j['probabilities'], strict=True))
            require(drift <= 2e-7, 'restoring a policy changed its behavior')
            original = metrics(model, rows, replay['metrics'])
            model.crosscheck(model.score(replay['policy']), replay['metrics'])
            score = original['original_f64']
            audit_s[(c, ref)] = score
            methods = Counter()
            for _, answer in uses:
                require(answer['input'] == expected_id, 'target input identity is not the stock native identity')
                cert = answer['certificate']
                method = cert['method']
                methods[method] += 1
                if method != 'panel':
                    target = 0.001 if method == 'donor' else TARGET
                    require(score['half_nashconv_pct_pot'] <= target, f'failed genuine {target}% at cap {c}, {ref}')
                    if 'upper_half_nashconv_pct_pot' in cert:
                        require(score['half_nashconv_pct_pot'] <= cert['upper_half_nashconv_pct_pot'] + 1e-12, 'published upper bound below independent score')
                if method == 'parity_chord':
                    require(cert['endpoint_caps'] == list(ENDS[c % 2]) and all(a <= b for a, b in zip(score['gain_bb'], cert['upper_gain_bb'], strict=True)), 'independent BR gain above parity envelope')
                elif method in ('dcfr', 'fallback_dcfr'):
                    check = cert['score']
                    tol = STOCK_TOL_BB if check['evaluator'] == 'stock_both_seats' else 1e-10
                    require(eq_score(score, check['score'], tol), 'delivered DCFR quality score disagrees with independent f64')
                else:
                    require(eq_score(score, cert['score'], 1e-10), 'online chip basis score disagrees with independent f64')
            quality_records[ref] = {**original, 'uses': dict(methods), 'stock_restore_max_probability_delta': drift, 'audit_input_sha256': sha(saved)}
        previous = []
        for it, checks in sorted(earlier[c].items()):
            replay, _ = invoke(exe, 'cadence', config_dir, c, it, STOP)
            require(replay['input'] == expected_id and replay['iteration'] == it, 'wrong stock predecessor replay')
            audit_prev = metrics(model, replay['policy'], replay['stock_score'])
            f64 = audit_prev['original_f64']
            require(f64['half_nashconv_pct_pot'] > TARGET, f'expected earlier genuine crossing at cap {c}, cadence {it}')
            for check in checks:
                if check is not None:
                    tol = STOCK_TOL_BB if check['evaluator'] == 'stock_both_seats' else 1e-10
                    require(eq_score(f64, check['score'], tol), 'recorded predecessor does not replay')
            previous.append({'iteration': it, 'policy_ref': strategy_id(replay['policy']), **audit_prev})
        coverage[c] = {'input': expected_id, 'stock_basis_export_content_sha256': digest(game),
            'raw_utility_sha256_by_seat': model.report['raw_utility_sha256_by_seat'], 'policies': quality_records, 'earlier_dcfr_cadences': previous}
        require(psutil.Process().memory_info().peak_wset <= LIMIT, 'offline audit working set exceeded 512 MiB')

    # Verify the published chord using independent endpoint scores and integer
    # controls, not merely a target score no larger than 0.1%.
    for parity, (lo, hi) in enumerate(ENDS):
        require(not any(lo < t < hi for t in thresholds), 'not affine within parity')
        c = CONTROL[parity]
        for t, b in panel_matrices[c].items():
            require(np.array_equal((hi-lo)*b, (hi-c)*panel_matrices[lo][t] + (c-lo)*panel_matrices[hi][t]), 'independent whole-matrix affine control failed')
    for c, policies in proposals.items():
        for ref, uses in policies.items():
            for _, a in uses:
                cert = a['certificate']
                if cert['method'] == 'parity_chord':
                    lo, hi = ENDS[c % 2]
                    independent = [(x*(hi-c) + y*(c-lo))/(hi-lo) + MARGIN for x, y in zip(
                        audit_s[(lo, ref)]['gain_bb'], audit_s[(hi, ref)]['gain_bb'], strict=True)]
                    require(all(abs(a - b) <= 1e-10 for a, b in zip(independent, cert['upper_gain_bb'], strict=True)), 'published gains do not follow independent endpoints')
    require(list(coverage) == list(range(299, 401)), 'offline audit missed a cap')
    max_error = max(err for v in coverage.values() for r in [*v['policies'].values(), *v['earlier_dcfr_cadences']]
                    for errs in r['stock_vs_f64_abs_error_bb'].values() for err in errs)
    quantities = {k: max(r['original_f64']['half_nashconv_pct_pot'] for c, v in coverage.items() if c >= 300
                          for r in v['policies'].values() if set(r['uses']) & set(methods)) for k, methods in (
        ('direct', ['dcfr']), ('certificate', ['parity_chord', 'donor_direct_br', 'fallback_dcfr']))}
    result = {'status': 'verified', 'timing': timing, 'offline_audit': {
        'trial_receipts': trial_summary, 'by_cap': coverage, 'uncapped_withhold_chips': thresholds,
        'distinct_target_policy_pairs': sum(len(v['policies']) for c, v in coverage.items() if c != 299),
        'distinct_donor_policies': len(coverage[299]['policies']),
        'earlier_dcfr_cadences_checked': sum(len(v['earlier_dcfr_cadences']) for v in coverage.values()),
        'max_target_half_nashconv_pct_pot_by_delivery_arm': quantities,
        'max_error_vs_native_bb': max_error, 'offline_wall_s': perf_counter() - start, 'limits': limits,
        'auditor_peak_working_set_bytes': psutil.Process().memory_info().peak_wset, 'numpy': np.__version__,
        'audit_driver_lf_sha256': source_sha(HERE / 'audit.py'), 'original_f64_helper_lf_sha256': source_sha(STOCK / 'certificate.py')}}
    write(tracked, result)
    print(result['offline_audit']['distinct_target_policy_pairs'], 'distinct qualifying target/policies;',
          result['offline_audit']['earlier_dcfr_cadences_checked'], 'earlier DCFR cadences;', quantities, 'max native error BB', max_error, flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--scratch', default=SCRATCH, type=Path)
    p.add_argument('--results', default=HERE / 'results-windows.json', type=Path)
    args = p.parse_args()
    scratch = args.scratch.resolve()
    results = args.results.resolve()
    require((scratch == SCRATCH or SCRATCH in scratch.parents) and results.parent == HERE, 'outside owned paths')
    audit(scratch, results)


if __name__ == '__main__':
    main()
