"""Prespecified six-game trial; consume frozen exports, with no stock build or solve."""
import argparse
import json
import os
from pathlib import Path
import platform
import sys
from time import perf_counter

from support import (FLOW_TOL, LP_SECONDS, MAX_CANDIDATES, PAYOFF_TOL_BB, THRESHOLDS,
                     build, mask_for, original_witness, require, solve_support, wrong_support_control)

START = perf_counter()
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
RAKE = HERE.with_name('river-rake-certificate-20261122')
sys.path.insert(0, str(RAKE))
import run as previous

PROTOCOL_SHA = 'ed620be45c6b52f187c7bbf9a0536c2297dc4490738491699ba4e7c195784681'
FROZEN_SHA = '0408e5460b340c10b0fae7ef3b030bfc504bdd9dee76fdd26af3b13938542fc2'
CASE_NAMES = ('prior-flush', 'capped', 'near-cap', 'strong', 'showdown-cap', 'thin-call')
SEED_NAMES = ('proxy', 'dcfr_0.1_pct', 'dcfr_0.001_pct')


def read(path):
    return json.loads(path.read_bytes())


def acquisition(record):
    timing = record['timings_seconds']
    dcfr = record['dcfr']
    return {
        'scope': ('Historical measurements from the authenticated preceding Windows trial, not measured again here. '
                  'The two DCFR endpoints are checkpoints from one run; training/check times are cumulative, not additive. '
                  'Proxy cost is separately measured and includes prior export in its cold boundary. '
                  'No true standalone per-target DCFR wall was measured; the reported full process ran to the second endpoint.'),
        'proxy_or_equivalent_control': {'formulation': record['candidate']['mode'],
            'cold_worker_start_to_saved_candidate_seconds': timing['cold_worker_start_to_candidate'],
            'numeric_import_seconds': timing['numeric_import'],
            'audit_config_export_capture_seconds': timing['audit_config_export_and_capture'],
            'stock_export': timing['cold_export'], 'cold_lp_validation_replay': timing['cold_lp_replay'],
            'warm_lp_validation_replay': timing['warm_lp_replay']},
        'dcfr_shared_process_to_tight_endpoint': dcfr['run'],
        'dcfr_endpoints': [{k: d[k] for k in ('target_pct_pot', 'iterations', 'hit_native_stop', 'cfr_seconds',
                                             'native_check_seconds', 'metrics', 'replay_seconds')}
                           for d in dcfr['stops']],
        'previous_full_case_process_including_diagnostics_seconds': timing['case_process_including_baseline'],
    }


def seed_policies(folder, saved, original, identity, seq):
    np = original.np
    policy_manifest = [saved['candidate']['validation'], *(d['saved_policy_replay'] for d in saved['dcfr']['stops'])]
    candidates = {}
    seed_evidence = {}
    for name, filename, expect in zip(SEED_NAMES, ('candidate.json', 'dcfr-stop-0.json', 'dcfr-stop-1.json'),
                                      policy_manifest, strict=True):
        started = perf_counter()
        path = folder / filename
        file_sha = previous.sha(path)
        require(file_sha == expect['saved_policy_sha256'], f'mismatched frozen seed file: {path}')
        seed = read(path)
        policy = seed['policy']
        require(seed['compatibility_hash'] == identity and previous.digest(policy) == expect['policy_rows_sha256'],
                f'frozen seed belongs to a different game or profile: {path}')
        columns = original.columns(policy)
        for threshold in THRESHOLDS:
            masks = mask_for(seq, columns, threshold)
            key = tuple(mask.tobytes() for mask in masks)
            if key not in candidates:
                ids = [np.flatnonzero(mask).tolist() for mask in masks]
                candidates[key] = (masks, {'allowed_sequences_by_seat': ids, 'support_sha256': previous.digest(ids), 'labels': []})
            candidates[key][1]['labels'].append({'seed': name, 'threshold': threshold})
        seed_evidence[name] = {'file': filename, 'file_sha256': file_sha, 'policy_rows_sha256': expect['policy_rows_sha256'],
                               'original_f64_before_support_lp': expect['original_f64'],
                               'read_validate_and_generate_seconds': perf_counter() - started}
    require(0 < len(candidates) <= MAX_CANDIDATES, 'prespecified support count exceeded')
    return list(candidates.values()), seed_evidence


def trial_case(case, folder, saved, scratch, bridge, numeric):
    started = perf_counter()
    np, _, sp, *_ = numeric
    config = folder / 'stock.toml'
    export_path = folder / 'stock-export.json'
    record = saved['game']
    config_sha = previous.sha(config)
    require(config_sha == record['config_sha256'], f'changed stock input: {config}')
    actual = read(export_path)
    _, rake, constant_expected = previous.CASES[case]
    original = previous.Original(actual, rake, np)
    require(all(record[k] == v for k, v in original.report.items()), f'frozen stock export or original settlement differed: {case}')
    identity = record['compatibility_hash']
    require((len(original.totals) == 1) == constant_expected and
            tuple(d['target_pct_pot'] for d in saved['dcfr']['stops']) == previous.TARGETS,
            'case classification or DCFR axes changed')
    audited = perf_counter()
    seq, payoffs = build(original, np, sp, previous.prior.SequenceForm)
    matrices = []
    for pay in payoffs:
        matrices.append({'shape': list(pay.shape), 'nnz': pay.nnz, 'csr_sha256': previous.digest({
            'indptr': pay.indptr.tolist(), 'indices': pay.indices.tolist(), 'values_bb': pay.data.tolist()})})
    assembled = perf_counter()
    candidates, seeds = seed_policies(folder, saved, original, identity, seq)
    ready = perf_counter()
    evidence = []
    first = None
    case_scratch = scratch / case
    case_scratch.mkdir()
    attempts_started = perf_counter()
    for rank, (masks, choice) in enumerate(candidates, 1):
        attempt_started = perf_counter()
        status, lps, witness = solve_support(seq.flow, seq.rhs, payoffs, masks, numeric)
        report = {**choice, 'ordinal': rank, 'outcome': status, 'split_lps_oop_ip': lps}
        if status == 'feasible':
            cert_started = perf_counter()
            try:
                policy, score, checks = original_witness(seq, payoffs, masks, witness, original)
                postchecked = perf_counter()
                trial_path = case_scratch / f'candidate-{rank:02d}.json'
                validation, native_times = previous.replay(bridge, config, trial_path, policy, original, identity)
                require(score == validation['original_f64'], 'independent f64 result changed during replay')
            except ValueError as error:
                report.update(outcome='rejected_postcheck', rejection=str(error))
            else:
                report.update(outcome='certified', full_residuals=checks, metrics=validation,
                              cert_checks_wall_seconds=postchecked - cert_started,
                              replay_and_readback_wall_seconds=perf_counter() - postchecked, native_replay=native_times,
                              saved_policy_scratch=trial_path.relative_to(scratch).as_posix())
                if first is None:
                    plans, duals = witness
                    first = {'ordinal': rank, 'first_seed_and_threshold': choice['labels'][0],
                             'support_sha256': choice['support_sha256'], 'allowed_sequences_by_seat': choice['allowed_sequences_by_seat'],
                             'compatibility_hash': identity, 'policy': policy,
                             'realizations_oop_ip': [r.tolist() for r in plans], 'dual_potentials_oop_ip': [d.tolist() for d in duals],
                             'policy_rows_sha256': validation['policy_rows_sha256'],
                             'saved_policy_sha256': validation['saved_policy_sha256']}
                    report['incremental_attempt_wall_through_first_certificate_seconds'] = perf_counter() - attempts_started
                    report['incremental_case_wall_through_first_certificate_seconds'] = perf_counter() - started
        report['attempt_wall_seconds'] = perf_counter() - attempt_started
        evidence.append(report)
    require(sum(len(a['labels']) for a in evidence) == len(SEED_NAMES) * len(THRESHOLDS), 'incomplete prespecified schedule')
    counts = {name: sum(a['outcome'] == name for a in evidence)
              for name in ('certified', 'infeasible', 'rejected_postcheck', 'indeterminate')}
    if constant_expected:
        require(first is not None and evidence[0]['outcome'] == 'certified', 'constant-game saddle positive control failed')
    return {'inputs': {'config_sha256': config_sha, 'stock_export_file_sha256': previous.sha(export_path),
                       'stock_export_content_sha256': original.report['export_sha256'], 'compatibility_hash': identity,
                       'raw_matrix_hashes_oop_ip': record['raw_utility_sha256_by_seat'], 'seed_sources': seeds},
            'game': {'board': actual['board'], 'root_mass': original.normalizer, 'public_nodes': len(original.nodes),
                     'raw_scalar_cells_both_seats': original.cells, 'integer_chips_per_bb': original.scale,
                     'gross_pot_bb': original.pot, 'raw_matrix_offsets_bb': original.offset.tolist(),
                     'reported_terminal_totals_chips': original.totals},
            'actual_sequence_matrices': matrices, 'statuses': counts, 'attempts': evidence,
            'first_certificate_ordinal': None if first is None else first['ordinal'],
            'first_certificate_seed_and_threshold': None if first is None else first['first_seed_and_threshold'],
            'historical_costs': acquisition(saved), 'incremental_costs_seconds': {
                'load_and_independent_integer_audit': audited - started, 'build_both_matrices': assembled - audited,
                'read_validate_seed_and_deduplicate_schedule': ready - assembled,
                'all_assembly_highs_validation_readback_and_policy_writes': perf_counter() - attempts_started,
                'all_highs_calls': sum(lp['highs_seconds'] for a in evidence for lp in a['split_lps_oop_ip']),
                'case_total': perf_counter() - started}}, first


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--frozen', type=Path, help='prior Windows scratch (default: path recorded by prior manifest)')
    p.add_argument('--bridge', type=Path, help='prebuilt bridge (default: from prior Windows scratch)')
    p.add_argument('--scratch', type=Path, required=True, help='fresh ignored directory for replay inputs')
    p.add_argument('--results', type=Path, required=True)
    p.add_argument('--certificates', type=Path, required=True, help='first complete primal-dual and policy witness per certified game')
    p.add_argument('--cpu', type=int)
    args = p.parse_args()
    require(args.results.resolve() != args.certificates.resolve() and not args.results.exists()
            and not args.certificates.exists(), 'results and certificates must be distinct new files')
    require(previous.source_hash(HERE / 'protocol.md') == PROTOCOL_SHA, 'prespecified protocol changed')
    manifest_path = RAKE / 'results-windows.json'
    require(previous.source_hash(manifest_path) == FROZEN_SHA, 'Windows source manifest differs')
    frozen = read(manifest_path)
    require(tuple(frozen['cases']) == CASE_NAMES, 'wrong six-game source panel')
    for path, expected in frozen['input_lf_sha256'].items():
        require(previous.source_hash(ROOT / path) == expected, f'previous input changed: {path}')
    command = frozen['execution']['command']
    prior_dir = (args.frozen or ROOT / command[command.index('--scratch') + 1]).resolve(strict=True)
    bridge = (args.bridge or prior_dir / 'river_rake_certificate.exe').resolve(strict=True)
    bridge_sha = previous.sha(bridge)
    require(bridge_sha == frozen['source']['bridge_sha256'], 'not the frozen Windows native bridge')
    scratch = args.scratch.resolve()
    scratch.mkdir(parents=True, exist_ok=False)
    os.environ['RAYON_NUM_THREADS'] = '1'
    limits = previous.set_limits(args.cpu)
    import_started = perf_counter()
    numeric = previous.prior.numeric()
    numeric_seconds = perf_counter() - import_started
    control = wrong_support_control(numeric)
    cases, certificates = {}, {}
    for case in CASE_NAMES:
        cases[case], witness = trial_case(case, prior_dir / case, frozen['cases'][case], scratch, bridge, numeric)
        report = cases[case]
        if witness is not None:
            certificates[case] = witness
        print(f"{case}: {report['statuses']}, first={report['first_certificate_seed_and_threshold']}", flush=True)
    previous.emit(args.certificates, {'protocol_lf_sha256': PROTOCOL_SHA, 'frozen_manifest_lf_sha256': FROZEN_SHA,
                                     'first_certificate_by_case': certificates})
    sources = [HERE / f for f in ('trial.py', 'support.py', 'protocol.md')]
    previous.emit(args.results, {'protocol_lf_sha256': PROTOCOL_SHA, 'frozen_manifest_lf_sha256': FROZEN_SHA,
        'input_lf_sha256': {p.relative_to(ROOT).as_posix(): previous.source_hash(p) for p in sources} | frozen['input_lf_sha256'],
        'frozen_manifest_relative_path': manifest_path.relative_to(ROOT).as_posix(),
        'certificates_file_sha256': previous.sha(args.certificates), 'stock_source': frozen['source'],
        'execution': {'os': platform.platform(), 'processor': platform.processor(), 'python': sys.version,
                      'numpy': numeric[0].__version__, 'scipy': numeric[1].__version__, 'limits': limits,
                      'command': sys.argv, 'prior_frozen_dir': str(prior_dir), 'bridge': str(bridge),
                      'numeric_import_wall_seconds': numeric_seconds, 'process_elapsed_seconds': perf_counter() - START},
        'limits': {'max_nodes': previous.NODE_CAP, 'raw_scalar_cells_both_seats': previous.RAW_CAP,
                   'candidate_cap_per_case': MAX_CANDIDATES, 'seed_order': SEED_NAMES, 'threshold_order': THRESHOLDS,
                   'highs_seconds_per_lp': LP_SECONDS, 'flow_tol': FLOW_TOL, 'payoff_tol_bb': PAYOFF_TOL_BB,
                   'native_f64_tol_bb': previous.STOCK_TOL_BB}, 'wrong_support_control': control, 'cases': cases})


if __name__ == '__main__':
    main()
