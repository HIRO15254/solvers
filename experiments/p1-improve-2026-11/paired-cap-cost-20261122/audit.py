"""Audit all delivered policies, all donor transfers and every earlier cadence."""
import argparse
from collections import Counter, defaultdict
import gzip
import json
from pathlib import Path
from statistics import median
from time import perf_counter

from run import (BRIDGE, HERE, LIMIT, ROOT, SCOPES, STOP, TARGET, invoke, limits, load_numpy, old, owned,
                 provenance, psutil, read, require, scratch_arg, sha, verified, write)

DONOR, DONOR_TARGET = 750, 0.001
MARGIN = 2e-8
INTERVALS = {'one': [[750, 750]], 'stride10': [[700, 750], [750, 800]],
             'family': [[700, 750], [701, 749], [750, 800], [751, 799]]}
SCORE_FIELDS = ('ev_bb', 'br_bb', 'gain_bb')


def eq_score(a, b, tol):
    return all(abs(x-y) <= tol for key in SCORE_FIELDS for x, y in zip(a[key], b[key], strict=True))


def geometry_matches(game, geometry):
    return all(game[k] == v for k, v in geometry.items() if k != 'nodes') and geometry['nodes'] == [
        {'terminal': True} if 'raw_chips' in n else n for n in game['nodes']]


def chord(cap, ends, base, ref):
    lo, hi = ends
    require(lo <= cap <= hi and lo % 2 == cap % 2 == hi % 2, 'chord extrapolation')
    low, high = (base[c][ref]['original_f64']['gain_bb'] for c in ends)
    w = (cap-lo)/(hi-lo) if hi > lo else 0
    return [(1-w)*x + w*y + MARGIN for x, y in zip(low, high, strict=True)]


def read_trials(scratch, timing, gate):
    geometry = None
    policies = {}
    donors = set()
    deliveries = defaultdict(list)
    panel = defaultdict(list)
    benchmark = []
    for r in timing['trials']:
        old.guard()
        folder = ROOT / r['folder']
        require(folder.parent == scratch / 'timed' and read(folder / 'receipt.json') == r, 'changed trial location or receipt')
        caps = SCOPES[r['scope']]
        b = old.validate_delivery(folder, r['receipt'], caps, gate)
        if geometry is None:
            geometry = b['geometry']
        require(b['geometry'] == geometry, 'trial changed stock coordinates')
        for ref, rows in b['policies'].items():
            require(policies.setdefault(ref, rows) == rows, 'same f32 identity has different rows')
        methods = Counter()
        stages = defaultdict(float)
        answers = []
        for item in b['answers']:
            cap, ref, cert = item['input']['cap_chips'], item['policy_ref'], item['certificate']
            method = cert['method']
            require(method == 'dcfr' if r['mode'] == 'direct' else method in ('parity_chord', 'fallback_dcfr'), 'answer method mismatches arm')
            methods[method] += 1
            deliveries[cap].append((r['mode'], item))
            stages['requested_prepare_identity_s'] += cert['prepare_s']
            if method != 'parity_chord':
                stages['requested_tree_build_s'] += cert['build_s']
                for k, v in cert['training'].items():
                    stages['requested_training_' + k] += v
            answers.append({'cap_chips': cap, 'policy_ref': ref, 'method': method,
                            'upper_half_nashconv_pct_pot': cert['upper_half_nashconv_pct_pot']})
        proof = b['proof']
        if r['mode'] == 'certificate':
            require(proof['intervals'] == INTERVALS[r['scope']] and proof['gain_margin_bb'] == MARGIN
                    and proof['uncapped_withhold_chips'] == [300, 750, 1900]
                    and proof['counts'] == r['method_counts'] == {'chord': methods['parity_chord'], 'fallback': methods['fallback_dcfr']}, 'bad proof coverage')
            donor = proof['donor']
            ref = donor['policy_ref']
            donors.add(ref)
            require(donor['input']['cap_chips'] == DONOR and ref in b['policies'], 'missing fresh donor')
            panel[DONOR].append((ref, donor, 'donor'))
            require({x['input']['cap_chips'] for x in proof['endpoints']} == {DONOR, *(c for ends in proof['intervals'] for c in ends)}, 'wrong endpoints')
            for item in proof['endpoints']:
                panel[item['input']['cap_chips']].append((ref, item, 'endpoint'))
            for item, ends in zip(proof['controls'], (ends for ends in proof['intervals'] if ends[1]-ends[0] >= 4), strict=True):
                point = item['point']
                require(item['endpoint_caps'] == ends and point['input']['cap_chips'] == ends[0]+2*((ends[1]-ends[0])//4), 'wrong interior control')
                panel[point['input']['cap_chips']].append((ref, point, 'control'))
            for a, original in zip(answers, b['answers'], strict=True):
                method = a['method']
                require(method != 'parity_chord' or original['policy_ref'] == ref, 'unbound donor reference')
                expect = next(ends for ends in proof['intervals'] if ends[0] <= a['cap_chips'] <= ends[1] and a['cap_chips'] % 2 == ends[0] % 2)
                cert = original['certificate'] if method == 'parity_chord' else original['certificate']['rejected_chord']
                require(cert['endpoint_caps'] == expect, 'unexpected proof interval assignment')
                a['donor_chord'] = {k: cert[k] for k in ('endpoint_caps', 'upper_gain_bb', 'upper_half_nashconv_pct_pot')}
                panel[a['cap_chips']].append((ref, cert, method))
            stages.update({'paid_donor_s': donor['wall_s'], 'paid_endpoints_and_controls_s': proof['panel_s'],
                'paid_fallback_excluding_identity_s': proof['fallback_wall_s_excluding_already_charged_identity'],
                'target_delivery_s': proof['target_delivery_s']})
        else:
            require(proof is None, 'unexpected direct proof')
        require(set(b['policies']) == {a['policy_ref'] for a in answers} | ({proof['donor']['policy_ref']} if proof else set()), 'orphan policy in delivered bundle')
        benchmark.append({**r, 'stage_s': dict(stages), 'answer_manifest': answers, 'proof_panel': proof})
    require(len(benchmark) == 24 and donors and len(deliveries) == 101, 'missing workloads or donors')
    return geometry, policies, donors, deliveries, panel, benchmark


def save_policy(path, identity, rows):
    with path.open('w', encoding='utf-8', newline='\n') as f:
        json.dump({'compatibility_hash': identity['compatibility_hash'], 'policy': rows}, f, separators=(',', ':'), allow_nan=False)
        f.write('\n')


def audit(scratch, result_path, compact):
    start = perf_counter()
    old.guard()
    resource = limits()
    exe, gate, build = verified(scratch)
    np, Original, digest = load_numpy()
    from certificate import STOCK_TOL_BB
    timing = read(scratch / 'timings.json')
    require(timing['exe_sha256'] == build['exe_sha256'], 'timing is not from the audited executable')
    geometry, policies, donors, deliveries, panels, trials = read_trials(scratch, timing, gate)
    configs = scratch / 'configs'
    replay_input = scratch / 'replay.json'
    quality, cap_provenance, cadence_evidence, maxima = {}, {}, {}, defaultdict(float)
    stock_error = 0.0
    affine_cells = 0
    all_ends = {c for ends in INTERVALS['family'] for c in ends}
    matrices = {}
    thresholds = [300, 750, 1900]
    trial_donor_refs = {(x['scope'], x['pair']): x['proof_panel']['donor']['policy_ref']
                        for x in trials if x['mode'] == 'certificate'}
    for cap in SCOPES['family']:
        old.guard()
        cfg = configs / f'cap-{cap}.toml'
        exported, _ = invoke(exe, 'export', cfg)
        game = exported['game']
        require(geometry_matches(game, geometry), f'stock/game coordinates differ at cap {cap}')
        identity = {'cap_chips': cap, 'config_sha256': sha(cfg), 'compatibility_hash': exported['compatibility_hash']}
        model = Original(game, {'percent': 5, 'when': 'flop_dealt', 'cap_chips': cap}, np)
        settlements = model.report['rake_oracle_terminals_node_action_matched_chips_rake_chips']
        require(sorted({g*5//100 for _, _, g, _ in settlements}) == thresholds, 'stock cap breakpoint geometry changed')
        cap_provenance[cap] = {'input': identity, 'export_content_sha256': digest(game),
            'raw_utility_sha256_by_seat': model.report['raw_utility_sha256_by_seat'],
            'rake_by_terminal': [[t, rake] for t, _, _, rake in settlements]}
        matrices[cap] = model.raw
        by_ref = defaultdict(Counter)
        acquisition = defaultdict(list)
        for arm, answer in deliveries[cap]:
            require(answer['input'] == identity, 'wrong actual stock compatibility identity')
            ref, cert = answer['policy_ref'], answer['certificate']
            by_ref[ref][arm + ':' + cert['method']] += 1
            if cert['method'] in ('dcfr', 'fallback_dcfr'):
                check = cert['score']
                acquisition[TARGET].append((ref, check, cert['prior_check']))
        for ref, entry, tag in panels[cap]:
            if tag in ('donor', 'endpoint', 'control'):
                require(entry['input'] == identity, 'wrong panel input identity')
                by_ref[ref][tag] += 1
            if tag == 'donor':
                acquisition[DONOR_TARGET].append((ref, entry['score'], entry['prior_check']))
        for ref in donors:
            by_ref[ref]['donor_transfer_audit'] += 1
        quality[cap] = {}
        for ref, usage in by_ref.items():
            rows = policies[ref]
            save_policy(replay_input, identity, rows)
            replay, _ = invoke(exe, 'score', cfg, replay_input)
            require(replay['compatibility_hash'] == identity['compatibility_hash'] and replay['iterations'] == 0,
                    'not iteration-zero stock policy readback')
            drift = max(abs(x-y) for a, b in zip(rows, replay['policy'], strict=True)
                        for x, y in zip(a['probabilities'], b['probabilities'], strict=True))
            require(drift <= 2e-7, 'stock restore changed policy')
            score = model.score(rows)
            error = model.crosscheck(score, replay['metrics'])
            model.crosscheck(model.score(replay['policy']), replay['metrics'])
            stock_error = max(stock_error, *(x for v in error.values() for x in v))
            quality[cap][ref] = {'original_f64': score, 'stock_f32_iteration_zero': replay['metrics'],
                'max_restore_prob_delta': drift, 'uses': dict(usage)}
        for arm, answer in deliveries[cap]:
            ref, cert = answer['policy_ref'], answer['certificate']
            score = quality[cap][ref]['original_f64']
            pct = score['half_nashconv_pct_pot']
            require(pct <= TARGET and pct <= cert['upper_half_nashconv_pct_pot'] + 1e-12, f'unqualified delivered {arm}, cap {cap}')
            maxima[arm] = max(maxima[arm], pct)
            if cert['method'] in ('dcfr', 'fallback_dcfr'):
                native = cert['score']
                require(eq_score(score, native['score'], STOCK_TOL_BB if native['evaluator'] == 'stock_both_seats' else 1e-10), 'online DCFR score disagrees')
        for ref, entry, tag in panels[cap]:
            score = quality[cap][ref]['original_f64']
            if tag == 'donor':
                require(score['half_nashconv_pct_pot'] <= DONOR_TARGET and eq_score(score, entry['score']['score'], 1e-10), 'donor did not achieve its independent target')
            elif tag in ('endpoint', 'control'):
                require(eq_score(score, entry['score'], 1e-10), 'panel BR disagrees with independent BR')

        max_stop = max(x[1]['iteration'] for xs in acquisition.values() for x in xs)
        replay, _ = invoke(exe, 'cadences', configs, cap, max_stop, STOP)
        require(replay['input'] == identity, 'cadence replay identity mismatch')
        checks = []
        for it, x in zip(range(10, max_stop+1, 10), replay['checks'], strict=True):
            if it % 200 == 0:
                old.guard()
            rows = x['policy']
            require(x['iteration'] == it, 'cadence replay skipped an iteration')
            score = model.score(rows)
            err = model.crosscheck(score, x['score'])
            stock_error = max(stock_error, *(v for vs in err.values() for v in vs))
            checks.append({'iteration': it, 'policy_ref': old.strategy_id(rows), 'score': score})
        cadences = []
        for target, records in sorted(acquisition.items()):
            at = next(x for x in checks if x['score']['half_nashconv_pct_pot'] <= target)
            it = at['iteration']
            previous = checks[:it//10-1]
            for ref, check, prior in records:
                require((ref, check['iteration']) == (at['policy_ref'], it), f'not the first genuine {target}% cadence at cap {cap}')
                if it == 10:
                    require(prior is None, 'unexpected prior cadence')
                else:
                    require(prior['iteration'] == it-10 and eq_score(prior['score'], previous[-1]['score'],
                            STOCK_TOL_BB if prior['evaluator'] == 'stock_both_seats' else 1e-10), 'native predecessor differs from independent replay')
            cadences.append({'target_pct_pot': target, 'first_qualifying': at, 'prior_count': len(previous),
                'sha256_of_ordered_prior_scores_and_policies': digest(previous), 'last_earlier': previous[-1] if previous else None,
                'smallest_prior_half_nashconv_pct_pot': min((x['score']['half_nashconv_pct_pot'] for x in previous), default=None)})
        cadence_evidence[cap] = cadences
        require(psutil.Process().memory_info().peak_wset <= LIMIT, 'independent audit exceeded 512 MiB working set')
        if cap % 10 == 0:
            print(f'independently audited cap {cap}', flush=True)
    require(all_ends <= matrices.keys(), 'missing payoff interpolation endpoint matrices')
    for lo, hi in INTERVALS['family']:
        require(not any(lo < t < hi for t in thresholds), 'interior withholding breakpoint')
        for cap in range(lo+2, hi, 2):
            for t, raw in matrices[cap].items():
                require(np.array_equal((hi-lo)*raw, (hi-cap)*matrices[lo][t] + (cap-lo)*matrices[hi][t]), 'stock integer cell is nonaffine')
                affine_cells += raw.size
    for cap, uses in panels.items():
        for ref, entry, tag in uses:
            if tag in ('parity_chord', 'fallback_dcfr'):
                expected = chord(cap, entry['endpoint_caps'], quality, ref)
                exact = quality[cap][ref]['original_f64']['gain_bb']
                require(all(abs(x-y) <= 1e-10 for x, y in zip(expected, entry['upper_gain_bb'], strict=True))
                        and all(x <= y for x, y in zip(exact, expected, strict=True)), 'independent original BR breaks chord')
                require(abs(sum(expected)*50/6 - entry['upper_half_nashconv_pct_pot']) <= 1e-10, 'wrong cap bound units')
                require((entry['upper_half_nashconv_pct_pot'] <= TARGET) == (tag == 'parity_chord'), 'fallback decision differs from published chord')
    for r in trials:
        scope, arm, pair = r['scope'], r['mode'], r['pair']
        for a in r['answer_manifest']:
            a['original_f64_half_nashconv_pct_pot'] = quality[a['cap_chips']][a['policy_ref']]['original_f64']['half_nashconv_pct_pot']
            if arm == 'certificate':
                ref = trial_donor_refs[scope, pair]
                a['unconditional_donor_transfer_half_nashconv_pct_pot'] = quality[a['cap_chips']][ref]['original_f64']['half_nashconv_pct_pot']
    for scope, datum in timing['summary'].items():
        group = [r for r in trials if r['scope'] == scope and not r['warmup']]
        datum['local_batch_win'] = datum['paired_median_wall_ratio'] <= .90 and datum['certificate_over_direct_peak_ratio'] <= 1.10
        arms = {a: [r for r in group if r['mode'] == a] for a in ('direct', 'certificate')}
        datum['stage_medians_s'] = {a: {k: median(r['stage_s'][k] for r in rs) for k in rs[0]['stage_s']} for a, rs in arms.items()}
        datum['materialization_medians_s'] = {a: {k: median(r['receipt'][k] for r in rs) for k in ('write_s', 'readback_s')} for a, rs in arms.items()}
    # Retain one content-addressed copy of the decoded policy rows and geometry.
    # Answer manifests and original bundle hashes are stored per timed process.
    archive = scratch / 'policies.json.gz'
    with archive.open('xb') as f, gzip.GzipFile(filename='', fileobj=f, mode='wb', mtime=0) as gz:
        gz.write(json.dumps({'geometry': geometry, 'policies': policies}, separators=(',', ':'), allow_nan=False).encode())
    with gzip.open(archive, 'rb') as f:
        restored = json.load(f)
    require(restored['geometry'] == geometry and restored['policies'] == policies, 'compact archive did not roundtrip')
    result = {'status': 'verified', 'gate': gate, 'build': build, 'timing': {**timing, 'trials': trials},
        'independent_audit': {'driver_lf_sha256': {**provenance(HERE / 'audit.py'), **provenance(BRIDGE / 'certificate.py')},
            'wall_s_outside_both_arms': perf_counter()-start, 'limits': resource, 'numpy': np.__version__,
            'peak_working_set_bytes': psutil.Process().memory_info().peak_wset, 'stock_f64_max_abs_delta_bb': stock_error,
            'all_answers_passing': sum(len(x) for x in deliveries.values()), 'distinct_delivered_cap_policy_pairs': len({(c, a['policy_ref']) for c, xs in deliveries.items() for _, a in xs}),
            'distinct_donor_transfers': len(donors)*len(quality), 'uncapped_withhold_chips': thresholds,
            'interior_whole_matrix_values_checked': affine_cells, 'largest_delivered_pct_pot': dict(maxima),
            'largest_unconditional_donor_transfer_pct_pot': max(q[ref]['original_f64']['half_nashconv_pct_pot'] for q in quality.values() for ref in donors),
            'earlier_cadences_checked': sum(v['prior_count'] for xs in cadence_evidence.values() for v in xs),
            'by_cap': cap_provenance, 'quality_by_cap_and_policy_ref': quality, 'first_cadence_by_cap': cadence_evidence},
        'compact_policy_archive': {'path': old.rel(archive), 'bytes': archive.stat().st_size, 'sha256': sha(archive),
            'policy_count': len(policies), 'availability': 'ignored local scratch; recreate from staged inputs and measured trials'}}
    old.guard()
    write(result_path, result)
    replay_input.unlink()
    if compact:
        for r in trials:
            folder = ROOT / r['folder']
            (folder / r['receipt']['file']).unlink()
            (folder / 'receipt.json').unlink()
            folder.rmdir()
        (scratch / 'timed').rmdir()
        for path in (configs / f'cap-{c}.toml' for c in SCOPES['family']):
            path.unlink()
        configs.rmdir()
        for path in (exe, exe.with_suffix('.pdb'), scratch / 'linked.rs'):
            path.unlink(missing_ok=True)
    print(result['independent_audit']['all_answers_passing'], 'qualified deliveries;', result['independent_audit']['earlier_cadences_checked'],
          'earlier checks; max original/native BB delta', stock_error, flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    scratch_arg(p)
    p.add_argument('--results', type=Path, default=HERE / 'results-windows.json')
    p.add_argument('--compact', action='store_true', help='remove generated configs, executable, and redundant bundles after verified write')
    a = p.parse_args()
    result = a.results.resolve()
    require(result.parent == HERE, 'result must stay in this experiment directory')
    audit(owned(a.scratch), result, a.compact)


if __name__ == '__main__':
    main()
