"""Local Windows gate 1: repair once, or check saved witnesses without fitting LPs."""
import argparse
import ctypes as c
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from time import perf_counter

START = perf_counter()
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
RAKE = HERE.with_name('river-rake-certificate-20261122')
SUPPORT = HERE.with_name('river-rake-support-20261122')
sys.path[:0] = [str(RAKE), str(SUPPORT)]
import run as previous
from support import FLOW_TOL, PAYOFF_TOL_BB, build, mask_for, original_witness, require
from pivot import EDIT_CAP, SEED_THRESHOLD, VIOLATION_TOL, SupportSpace, repair, synthetic_controls

PROTOCOL = 'b2aaa62bbd9ccb3e387784ab88a75f31ab8018f12b8ea2287078be023abe4422'
FROZEN = '0408e5460b340c10b0fae7ef3b030bfc504bdd9dee76fdd26af3b13938542fc2'
PREVIOUS_SUPPORT = '9b6c14a47a50a8804861e8a1f18d4503395412988eed185be514c4292631bef4'
WAVE_SOURCE = 'bd974be6104b3ff5a88115601c16aae71e751663'
HOLDOUT = 'mid-cap-915'
GAMES = {'near-cap': 330, 'strong': 1500, HOLDOUT: 915}
STOP = ROOT / 'runs/p1-continuation/stop'
PROCESS_SECONDS = 120


def stop():
    if STOP.exists():
        raise InterruptedError(f'continuation stopped by {STOP}')


def read(path):
    return json.loads(path.read_bytes())


def authenticate():
    stop()
    require(previous.source_hash(HERE / 'protocol.md') == PROTOCOL, 'frozen protocol changed')
    require(previous.source_hash(SUPPORT / 'support.py') == PREVIOUS_SUPPORT, 'previous verifier changed')
    manifest = RAKE / 'results-windows.json'
    require(previous.source_hash(manifest) == FROZEN, 'frozen manifest changed')
    frozen = read(manifest)
    for path, expected in frozen['input_lf_sha256'].items():
        require(previous.source_hash(ROOT / path) == expected, f'frozen verifier input changed: {path}')
    command = frozen['execution']['command']
    old = ROOT / command[command.index('--scratch') + 1]
    bridge = old / 'river_rake_certificate.exe'
    require(previous.sha(bridge) == frozen['source']['bridge_sha256'], 'frozen native bridge changed')
    return frozen, old, bridge


class MemoryCounters(c.Structure):
    _fields_ = [('cb', w.DWORD), ('page_faults', w.DWORD), ('peak_working_set', c.c_size_t),
                ('working_set', c.c_size_t), ('quota_fields', c.c_size_t * 4),
                ('pagefile', c.c_size_t), ('peak_pagefile', c.c_size_t)]


class Native:
    def __init__(self, bridge, raw):
        self.bridge, self.raw = bridge, raw
        self.k = c.WinDLL('kernel32', use_last_error=True)
        self.k.K32GetProcessMemoryInfo.argtypes = [w.HANDLE, c.POINTER(MemoryCounters), w.DWORD]
        self.k.K32GetProcessMemoryInfo.restype = w.BOOL
        self.k.GetCurrentProcess.argtypes = []
        self.k.GetCurrentProcess.restype = w.HANDLE

    def peak(self, handle):
        mc = MemoryCounters()
        mc.cb = c.sizeof(mc)
        if self.k.K32GetProcessMemoryInfo(handle, c.byref(mc), mc.cb):
            return int(mc.peak_working_set)
        return None

    def python_peak(self):
        peak = self.peak(self.k.GetCurrentProcess())
        require(peak is not None and peak > 0, 'no Python high-water working-set counter')
        return peak

    def run(self, tag, mode, config, *extra):
        stop()
        before = perf_counter()
        out = self.raw / f'{tag}.stdout.json'
        err = self.raw / f'{tag}.stderr'
        count, high, gap = 0, 0, 0.
        last = before
        with out.open('xb') as stdout, err.open('xb') as stderr, subprocess.Popen(
            [self.bridge, mode, config, *extra], cwd=ROOT, stdout=stdout, stderr=stderr
        ) as proc:
            handle = int(proc._handle)  # Windows Popen owns the real process handle until this context ends.
            try:
                while True:
                    at = perf_counter()
                    peak = self.peak(handle)
                    if peak:
                        count += 1
                        high = max(high, peak)
                        gap = max(gap, at - last)
                        last = at
                    stop()
                    if at - before > PROCESS_SECONDS:
                        raise TimeoutError(f'native {mode} timed out')
                    try:
                        proc.wait(timeout=.004)
                    except subprocess.TimeoutExpired:
                        continue
                    final = self.peak(handle)
                    break
            except BaseException:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                raise
        ended = perf_counter()
        stop()
        if proc.returncode:
            raise RuntimeError(f'native {mode} exited {proc.returncode}: {err.read_text(errors="replace")}')
        require(high > 0 or final, f'no native working-set counter for {mode}')
        output = read(out)
        output['process_wall_seconds'] = ended - before
        output['memory'] = {'peak_working_set_bytes': max(high, final or 0), 'final_counter_available': bool(final),
                            'successful_live_samples': count, 'max_live_sample_gap_seconds': gap,
                            'last_live_sample_to_exit_seconds': ended - last}
        output['raw_stdout_sha256'] = previous.sha(out)
        return output


def inputs(case, folder, frozen, old, native, numeric):
    np = numeric[0]
    source_case = 'near-cap' if case == HOLDOUT else case
    record = frozen['cases'][source_case]
    source_config = old / source_case / 'stock.toml'
    require(previous.sha(source_config) == record['game']['config_sha256'], 'wrong frozen config')
    rake = {'percent': 5, 'cap_chips': GAMES[case], 'when': 'flop_dealt'}
    export_clocks = None
    if case == HOLDOUT:
        config, export = folder / 'stock.toml', folder / 'stock-export.json'
        marker = b'cap = "330c"'
        data = source_config.read_bytes()
        require(data.count(marker) == 1, 'expected one cap change only')
        with config.open('xb') as f:
            f.write(data.replace(marker, b'cap = "915c"'))
        capture = native.run('export', 'export', config)
        game = capture.pop('game')
        previous.emit(export, game)
        identity = capture['compatibility_hash']
        require(identity != record['game']['compatibility_hash'], 'holdout did not change game identity')
        export_clocks = capture
    else:
        config, export = source_config, old / case / 'stock-export.json'
        game = read(export)
        identity = record['game']['compatibility_hash']
        require(record['game']['configured_rake'] == rake, 'frozen rake is not the preregistered rake')
    original = previous.Original(game, rake, np)
    require(original.dims == (21, 24) and len(original.totals) > 1, 'wrong asymmetric original-game panel')
    if case == HOLDOUT:
        require(original.cells == export_clocks['raw_scalar_cells']
                and original.totals == [5085, 5400, 5700], 'wrong holdout terminal rake levels')
    else:
        require(all(record['game'][k] == v for k, v in original.report.items()), 'frozen export or terminal settlement changed')
    description = {**original.report, 'compatibility_hash': identity, 'rake': rake,
                   'config_sha256': previous.sha(config), 'stock_export_file_sha256': previous.sha(export)}
    return config, original, description, export_clocks


def native_dcfr(native, config, original, identity):
    process = native.run('dcfr', 'cfr', config)
    require(process['compatibility_hash'] == identity and process['raw_scalar_cells'] == original.cells,
            'DCFR did not run on the audited actual game')
    stops = process.pop('targets')
    require(tuple(r['target_pct_pot'] for r in stops) == previous.TARGETS, 'native targets changed')
    for r in stops:
        policy = r.pop('policy')
        score = original.score(policy)
        frozen_endpoint = r['metrics']['half_nashconv_pct_pot']
        require(0 < r['iterations'] <= 40_000 and r['iterations'] % 10 == 0
                and r['hit_native_stop'] == (frozen_endpoint <= r['target_pct_pot'])
                and (r['hit_native_stop'] or r['iterations'] == 40_000), 'invalid observed native stop')
        r['independent_f64'] = score
        r['native_vs_f64_abs_error_bb'] = original.crosscheck(score, r['metrics'])
        r['policy_rows_sha256'] = previous.digest(policy)
    require(stops[0]['iterations'] <= stops[1]['iterations'], 'native endpoints ran out of order')
    return {'run': process, 'stops': stops}, policy


def matrix_description(payoffs):
    return [{'shape': list(pay.shape), 'nnz': pay.nnz,
             'csr_sha256': previous.digest([pay.indptr.tolist(), pay.indices.tolist(), pay.data.tolist()])}
            for pay in payoffs]


def check_witness(native, config, original, seq, payoffs, masks, witness, identity, save, tag):
    stop()
    start = perf_counter()
    policy, score, checks = original_witness(seq, payoffs, masks, witness, original)
    local = perf_counter()
    previous.emit(save, {'compatibility_hash': identity, 'policy': policy})
    stock = native.run(tag, 'score', config, save)
    require(stock['iterations'] == 0 and stock['compatibility_hash'] == identity
            and stock['raw_scalar_cells'] == original.cells, 'not a stock iteration-zero same-game replay')
    readback_policy = stock.pop('policy')
    readback = original.score(readback_policy)
    stock_metrics = stock.pop('metrics')
    f64_errors = original.crosscheck(score, stock_metrics)
    readback_errors = original.crosscheck(readback, stock_metrics)
    require([r['node'] for r in policy] == [r['node'] for r in readback_policy], 'native altered the policy nodes')
    drift = max(abs(a - b) for x, y in zip(policy, readback_policy, strict=True)
                for a, b in zip(x['probabilities'], y['probabilities'], strict=True))
    require(drift <= 2e-7, 'native replay changed the saved probability')
    stop()
    plans, duals = witness
    ids = [seq.np.flatnonzero(m).tolist() for m in masks]
    report = {'exact_checks': checks, 'original_f64': score, 'stock_f32': stock_metrics,
              'f64_on_stock_readback': readback, 'native_vs_saved_abs_error_bb': f64_errors,
              'native_vs_readback_abs_error_bb': readback_errors, 'max_probability_drift': drift,
              'native': stock, 'independent_checks_seconds': local - start,
              'native_replay_through_readback_wall_seconds': perf_counter() - local,
              'stock_readback_policy_sha256': previous.digest(readback_policy)}
    return report, {'compatibility_hash': identity, 'allowed_sequences_oop_ip': ids,
                    'support_sha256': previous.digest(ids), 'policy': policy,
                    'policy_rows_sha256': previous.digest(policy), 'saved_policy_file_sha256': previous.sha(save),
                    'realizations_oop_ip': [v.tolist() for v in plans], 'dual_potentials_oop_ip': [v.tolist() for v in duals]}


def worker(case, folder):
    frozen, old, bridge = authenticate()
    imported_from = perf_counter()
    numeric = previous.prior.numeric()
    imported = perf_counter()
    np, scipy, sp, *_ = numeric
    native = Native(bridge, folder)
    audit_start = perf_counter()
    config, original, game, export_clocks = inputs(case, folder, frozen, old, native, numeric)
    identity = game['compatibility_hash']
    audited = perf_counter()
    seq, payoffs = build(original, np, sp, previous.prior.SequenceForm)
    matrix_ids = matrix_description(payoffs)
    built = perf_counter()
    historical, control = None, None
    seed_start = perf_counter()
    if case == HOLDOUT:
        control, policy = native_dcfr(native, config, original, identity)
        seed_path = folder / 'seed.json'
        previous.emit(seed_path, {'compatibility_hash': identity, 'policy': policy})
        seed_mode = 'fresh-native-tight-endpoint'
    else:
        record = frozen['cases'][case]['dcfr']
        endpoint = record['stops'][-1]
        expect = endpoint['saved_policy_replay']
        seed_path = old / case / 'dcfr-stop-1.json'
        seed = read(seed_path)
        policy = seed['policy']
        require(seed['compatibility_hash'] == identity and previous.sha(seed_path) == expect['saved_policy_sha256']
                and previous.digest(policy) == expect['policy_rows_sha256'], 'frozen seed failed authentication')
        historical = {k: endpoint[k] for k in ('iterations', 'hit_native_stop', 'cfr_seconds', 'native_check_seconds', 'metrics')}
        historical['full_native_process'] = record['run']
        historical['prior_capture_and_check_seconds'] = endpoint['replay_seconds']
        seed_mode = 'authenticated-frozen-native-tight-endpoint'
    acquired = perf_counter()
    seed_report = {'mode': seed_mode, 'target_pct_pot': previous.TARGETS[-1], 'file_sha256': previous.sha(seed_path),
                   'policy_rows_sha256': previous.digest(policy), 'independent_f64': original.score(policy),
                   'historical_acquisition': historical}
    columns = original.columns(policy)
    masks = mask_for(seq, columns, SEED_THRESHOLD)
    space = SupportSpace(np, seq.nseq, seq.groups, columns)
    edit_start = perf_counter()
    report, witness = repair(space, seq.flow, seq.rhs, payoffs, masks, numeric, stop, previous.digest,
                             lambda m, v: check_witness(native, config, original, seq, payoffs, m, v, identity,
                                                        folder / 'certificate-policy.json', 'score'))
    end = perf_counter()
    repair_peak = native.python_peak()
    if control is None:
        control, _ = native_dcfr(native, config, original, identity)
        require(control['stops'][-1]['policy_rows_sha256'] == seed_report['policy_rows_sha256'],
                'fresh native tight endpoint differs from the authenticated repair seed')
    require(control['stops'][-1]['independent_f64'] == seed_report['independent_f64'], 'native seed score changed')
    return {'game': game, 'actual_sequence_matrices': matrix_ids, 'seed': seed_report, 'repair': report,
            'fresh_native_export': export_clocks, 'fresh_native_dcfr_control': control,
            'wall_seconds': {'numeric_import': imported - imported_from,
                             'input_export_load_settlement_audit': audited - audit_start,
                             'both_sequence_matrices': built - audited, 'seed_acquisition': acquired - seed_start,
                             'seed_f64_and_initial_support': edit_start - acquired,
                             'incremental_audit_through_repair_stop': end - audit_start,
                             'worker_start_through_repair_stop': end - START,
                             'worker_start_through_certificate': end - START if witness is not None else None},
            'memory': {'worker_peak_working_set_through_repair_bytes': repair_peak,
                       'worker_peak_working_set_through_comparison_bytes': native.python_peak()},
            'numpy': np.__version__, 'scipy': scipy.__version__}, witness


def sources(frozen):
    files = [HERE / f for f in ('protocol.md', 'pivot.py', 'repair_trial.py')] + [SUPPORT / 'support.py']
    return {f.relative_to(ROOT).as_posix(): previous.source_hash(f) for f in files} | frozen['input_lf_sha256']


def verify(scratch, results, certificates, frozen, old, bridge):
    require(previous.sha(certificates) == results['certificates_file_sha256']
            and sources(frozen) == results['input_lf_sha256'], 'results, witness, or input identity changed')
    out = scratch / 'replay-proof'
    out.mkdir(exist_ok=False)
    numeric = previous.prior.numeric()
    np, _, sp, *_ = numeric
    saved = read(certificates)['first_certificate_by_case']
    proof = {}
    for case, result in results['cases'].items():
        stop()
        report = result['repair']
        require((case in saved) == (report['stop'] == 'certified'), 'results/witness disagree')
        if case not in saved:
            continue
        game_dir = scratch / case if case == HOLDOUT else old / case
        config, export = game_dir / 'stock.toml', game_dir / 'stock-export.json'
        game = result['game']
        require(previous.sha(config) == game['config_sha256'] and previous.sha(export) == game['stock_export_file_sha256'],
                'saved game inputs have changed')
        original = previous.Original(read(export), game['rake'], np)
        require(all(game[k] == v for k, v in original.report.items()), 'saved game audit changed')
        seq, payoffs = build(original, np, sp, previous.prior.SequenceForm)
        require(matrix_description(payoffs) == result['actual_sequence_matrices'], 'saved matrices changed')
        witness = saved[case]
        ids = witness['allowed_sequences_oop_ip']
        require(previous.digest(ids) == report['attempts'][-1]['support_sha256']
                and witness['compatibility_hash'] == game['compatibility_hash'], 'saved support identity differs')
        values = tuple(tuple(np.asarray(v) for v in witness[k]) for k in ('realizations_oop_ip', 'dual_potentials_oop_ip'))
        masks = tuple(np.isin(np.arange(n), allowed) for n, allowed in zip(seq.nseq, ids, strict=True))
        native = Native(bridge, out)
        checks, recomputed = check_witness(native, config, original, seq, payoffs, masks, values,
                                           game['compatibility_hash'], out / f'{case}-policy.json', case)
        require(recomputed == witness and checks['original_f64'] == report['attempts'][-1]['certificate_checks']['original_f64'],
                'saved witness or policy score changed on replay')
        proof[case] = checks
        print(f'{case}: saved f64/native iteration-zero witness verified', flush=True)
    require('strong' in proof, 'positive control missing from witnesses')
    previous.emit(out / 'results.json', {'replayed': proof, 'certificates_file_sha256': previous.sha(certificates)})


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--scratch', type=Path, required=True)
    p.add_argument('--results', type=Path, required=True)
    p.add_argument('--certificates', type=Path, required=True)
    p.add_argument('--cpu', type=int, default=15)
    p.add_argument('--verify-only', action='store_true')
    p.add_argument('--worker', choices=GAMES, help=argparse.SUPPRESS)
    args = p.parse_args()
    stop()
    require(os.name == 'nt', 'this controlled capture uses Windows working-set counters')
    for name in ('OMP', 'OPENBLAS', 'MKL', 'BLIS', 'NUMEXPR', 'RAYON'):
        os.environ[f'{name}_NUM_THREADS'] = '1'
    scratch = args.scratch.resolve()
    if args.worker:
        report, witness = worker(args.worker, scratch)
        previous.emit(scratch / 'case.json', {'report': report, 'witness': witness})
        return
    frozen, old, bridge = authenticate()
    limits = previous.set_limits(args.cpu)
    if args.verify_only:
        verify(scratch, read(args.results), args.certificates, frozen, old, bridge)
        return
    require(args.results.resolve() != args.certificates.resolve() and not args.results.exists()
            and not args.certificates.exists(), 'results and certificates must be distinct and new')
    scratch.mkdir(parents=True, exist_ok=False)
    controls = synthetic_controls(previous.prior.numeric(), stop, previous.digest)
    cases, certs = {}, {}
    for case in GAMES:
        stop()
        folder = scratch / case
        folder.mkdir()
        now = perf_counter()
        subprocess.run([sys.executable, '-B', __file__, '--scratch', folder, '--results', args.results,
                        '--certificates', args.certificates, '--worker', case], check=True, cwd=ROOT, timeout=PROCESS_SECONDS)
        worker_wall = perf_counter() - now
        stop()
        results = read(folder / 'case.json')
        report = cases[case] = results['report']
        report['wall_seconds']['fresh_worker_total_including_comparison'] = worker_wall
        if results['witness'] is not None:
            certs[case] = results['witness']
        print(f"{case}: {report['repair']['stop']}; {report['repair']['applied_edits']} applied edits", flush=True)
    previous.emit(args.certificates, {'protocol_lf_sha256': PROTOCOL, 'first_certificate_by_case': certs})
    previous.emit(args.results, {'wave_source': WAVE_SOURCE, 'protocol_lf_sha256': PROTOCOL,
        'frozen_manifest_lf_sha256': FROZEN, 'input_lf_sha256': sources(frozen),
        'stock_source': frozen['source'], 'certificates_file_sha256': previous.sha(args.certificates),
        'execution': {'platform': platform.platform(), 'processor': platform.processor(), 'python': sys.version,
                      'limits': limits, 'command': sys.argv, 'elapsed_seconds': perf_counter() - START},
        'parameters': {'edit_cap': EDIT_CAP, 'phase_tol_bb': VIOLATION_TOL, 'seed_conditional_threshold': SEED_THRESHOLD,
                       'flow_tol': FLOW_TOL, 'payoff_tol_bb': PAYOFF_TOL_BB, 'stock_f64_tol_bb': previous.STOCK_TOL_BB},
        'synthetic_controls': controls, 'cases': cases})
    require('strong' in certs, 'positive stock control failed; retained the evidence')


if __name__ == '__main__':
    main()
