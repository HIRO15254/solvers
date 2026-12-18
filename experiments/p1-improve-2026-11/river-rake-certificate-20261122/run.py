"""Build and run the bounded, preselected stock river rake experiment (Python 3.12+)."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
from time import perf_counter

from certificate import LP_TOL_BB, NODE_CAP, RAW_CAP, STOCK_TOL_BB, Original, VariableTotal, check, digest

START = perf_counter()
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.with_name('river-sequence-lp-20261122')
DUAL = HERE.with_name('river-lp-dual-20261122')
BASELINE = '4d15a79a628056db579bec0f926b005070a9b4da'
LIBS = ('anyhow', 'economics', 'hu_engine', 'hu_postflop', 'nlh', 'rayon', 'serde', 'serde_json')
EXAMPLE = 'river_rake_certificate'
TARGETS = (0.1, 0.001)
CASES = {
    'prior-flush': (PRIOR / 'flush.toml', None, True),
    'capped': (DUAL / 'asymmetric.toml', {'percent': 5, 'cap_chips': 299, 'when': 'flop_dealt'}, True),
    'near-cap': (DUAL / 'asymmetric.toml', {'percent': 5, 'cap_chips': 330, 'when': 'flop_dealt'}, False),
    'strong': (DUAL / 'asymmetric.toml', {'percent': 5, 'cap_chips': 1500, 'when': 'flop_dealt'}, False),
    'showdown-cap': (DUAL / 'asymmetric.toml', {'percent': 5, 'cap_chips': 299, 'when': 'showdown'}, False),
    'thin-call': (HERE / 'thin-call.toml', {'percent': 5, 'cap_chips': 1000, 'when': 'flop_dealt'}, False),
}
sys.path.insert(0, str(DUAL))
# Reuse the repo-authored, reviewed sparse sequence constraints and single-LP
# dual recovery. This is not the old bridge or old constant-total verifier.
import experiment as paired

prior = paired.prior


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def source_hash(path):
    return hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest()


def emit(path, value):
    with path.open('x', encoding='utf-8', newline='\n') as f:
        json.dump(value, f, separators=(',', ':'), allow_nan=False)
        f.write('\n')


def run(args, *, cwd=ROOT, env=None, timeout=120, stdout=subprocess.PIPE):
    return subprocess.run(args, cwd=cwd, env=env, timeout=timeout, check=True, stdout=stdout).stdout


def git(*args):
    return run(['git', *args]).decode().strip()


def check_archive(path):
    with path.open('rb') as f:
        rev = subprocess.check_output(['git', 'get-tar-commit-id'], stdin=f, cwd=ROOT, timeout=20).decode().strip()
    check(rev == BASELINE, f'archive is {rev}, not {BASELINE}')


def build(out, cargo_log, archive):
    env = os.environ.copy()
    for key in ('CARGO_TARGET_DIR', 'CARGO_ENCODED_RUSTFLAGS', 'RUSTFLAGS'):
        env.pop(key, None)
    env['CARGO_BUILD_JOBS'] = '1'
    exe = '.exe' if os.name == 'nt' else ''
    if cargo_log is None:
        archive = out / 'source.tar'
        run(['git', 'archive', '--format=tar', '--output', archive, BASELINE])
        source = out / 'source'
        check_archive(archive)
        with tarfile.open(archive) as repo:
            repo.extractall(source, filter='data')
        example = source / 'crates' / 'hu-postflop' / 'examples' / f'{EXAMPLE}.rs'
        example.parent.mkdir(exist_ok=True)
        shutil.copyfile(HERE / 'bridge.rs', example)
        command = ['cargo', 'build', '--locked', '--release', '-p', 'hu-postflop', '--example', EXAMPLE, '-j', '1']
        run(command, cwd=source, env=env, timeout=300, stdout=sys.stderr)
        bridge = source / 'target' / 'release' / 'examples' / (EXAMPLE + exe)
        build_evidence = {'mode': 'fresh archived cargo release build', 'command': command}
    else:
        check_archive(archive)
        rows = [json.loads(line) for line in cargo_log.read_text(encoding='utf-8').splitlines()]
        check(rows[-1].get('reason') == 'build-finished' and rows[-1]['success'], 'incomplete Cargo log')
        libs = {}
        for row in rows:
            if row.get('reason') != 'compiler-artifact' or row['target']['name'] not in LIBS:
                continue
            for f in row['filenames']:
                if f.endswith('.rlib'):
                    name = row['target']['name']
                    check(name not in libs, f'ambiguous stock Cargo library: {name}')
                    libs[name] = Path(f).resolve(strict=True)
        check(set(libs) == set(LIBS) and len({p.parent for p in libs.values()}) == 1, 'missing release rlibs')
        deps = libs['hu_postflop'].parent
        check(deps.parts[-3:] == ('target', 'release', 'deps'), 'not an archived release build')
        source = deps.parents[2]
        prefixes = ('crates/', '.cargo/', 'third_party/')
        with tarfile.open(archive) as archived:
            for member in archived:
                if member.isfile() and (member.name in ('Cargo.toml', 'Cargo.lock') or member.name.startswith(prefixes)):
                    check((source / member.name).read_bytes() == archived.extractfile(member).read(),
                          f'linked source differs from supplied stock archive: {member.name}')
        bridge = out / (EXAMPLE + exe)
        command = ['rustc', '--edition=2024', '-C', 'opt-level=3', '-C', 'lto=thin', '-C', 'codegen-units=1',
                   '--crate-name', EXAMPLE, '-L', f'dependency={deps}']
        for name in LIBS:
            command.extend(('--extern', f'{name}={libs[name]}'))
        run([*command, HERE / 'bridge.rs', '-o', bridge], cwd=source, env=env)
        build_evidence = {'mode': 'linked archived release rlibs', 'cargo_log_sha256': sha(cargo_log),
                          'rlib_sha256': {name: sha(path) for name, path in libs.items()},
                          'command_flags': command[1:10]}
    return bridge, {**build_evidence, 'source_revision': BASELINE, 'source_tree': git('rev-parse', f'{BASELINE}^{{tree}}'),
                    'archive_sha256': sha(archive), 'cargo_lock_sha256': sha(source / 'Cargo.lock'),
                    'cargo_config_sha256': sha(source / '.cargo' / 'config.toml'),
                    'bridge_sha256': sha(bridge), 'rustc': run(['rustc', '-Vv']).decode().strip(),
                    'cargo': run(['cargo', '-V']).decode().strip()}


def set_limits(cpu):
    # Same affinity/address-space controls as the previous campaign runner. It
    # holds its Windows Job Object handle open until this invocation exits.
    spec = importlib.util.spec_from_file_location('prior_limits', DUAL / 'run.py')
    limits = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(limits)
    return limits.setup_limits(cpu)


def make_config(case, path):
    base, rake, _ = CASES[case]
    content = base.read_text(encoding='utf-8')
    if rake and case != 'thin-call':
        marker = 'kind = "cash"\n'
        check(content.count(marker) == 1 and '[economics.rake]' not in content, 'unexpected base asymmetric input')
        content = content.replace(marker, marker + '\n[economics.rake]\n'
                                  f'rate = {rake["percent"] / 100}\ncap = "{rake["cap_chips"]}c"\n'
                                  f'when = "{rake["when"]}"\nrounding = "down"\nrounding_unit = "1c"\n')
    with path.open('x', encoding='utf-8', newline='\n') as f:
        f.write(content)


def native(bridge, mode, config, *args):
    start = perf_counter()
    data = json.loads(run([bridge, mode, config, *args]))
    data['process_wall_seconds'] = perf_counter() - start
    return data


def replay(bridge, config, path, policy, original, identity):
    f64 = original.score(policy)
    emit(path, {'compatibility_hash': identity, 'policy': policy})
    stock = native(bridge, 'score', config, path)
    check(stock.pop('iterations') == 0 and stock['compatibility_hash'] == identity, 'not an iteration-zero same-game replay')
    loaded = stock.pop('policy')
    readback = original.score(loaded)
    native_metrics = stock.pop('metrics')
    readback_errors = original.crosscheck(readback, native_metrics)
    frozen_errors = original.crosscheck(f64, native_metrics)
    probability_drift = max(abs(a - b) for i, j in zip(policy, loaded, strict=True)
                            for a, b in zip(i['probabilities'], j['probabilities'], strict=True))
    check(probability_drift <= 2e-7, 'stock replay changed the saved policy')
    return {'original_f64': f64, 'stock_f32': native_metrics, 'f64_on_stock_readback': readback,
            'abs_stock_error_bb': readback_errors, 'abs_stock_vs_saved_f64_bb': frozen_errors,
            'max_probability_drift_after_stock_restore': probability_drift, 'saved_policy_sha256': sha(path),
            'policy_rows_sha256': digest(policy), 'stock_readback_policy_sha256': digest(loaded)}, stock


def solve_lp(mode, bridge, config, path, original, identity, numeric):
    start = perf_counter()
    np, _, sp, _, _ = numeric
    seq = prior.SequenceForm(original.lp_game(mode), np, sp)
    program = paired.first_program(seq, sp)
    built = perf_counter()
    sol, lp, geometry, seconds = paired.solve_program(program, numeric)
    plans, flow, dual = paired.from_dual(seq, sol)
    policy, own_zero = seq.decode(plans)
    sequence_score, realized = seq.certify(policy)
    drift = [paired.maxabs(np, a - b) for a, b in zip(plans, realized, strict=True)]
    residual = sequence_score['p0_upper_bb'] - sequence_score['p0_lower_bb']
    check(max(*drift, abs(residual)) <= LP_TOL_BB, 'decoded policy fails LP objective')
    optimized = perf_counter()
    validation, native_timing = replay(bridge, config, path, policy, original, identity)
    original_f64 = validation['original_f64']
    proxy = original.score(policy, proxy=True)
    bound = original.bound(original_f64, proxy)
    score = original_f64 if mode == 'constant_actual_p0' else proxy
    proxy_or_k = original.require_constant() if mode == 'constant_actual_p0' else 0.0
    endpoints = proxy_or_k - score['br_bb'][1], score['br_bb'][0]
    check(max(abs(endpoints[0] - sequence_score['p0_lower_bb']), abs(endpoints[1] - sequence_score['p0_upper_bb']),
              abs(score['ev_bb'][0] - sequence_score['ev_p0_bb'])) <= LP_TOL_BB,
          'independent response or utility differs from sequence-form objective')
    check(max(map(abs, proxy['gain_bb'])) <= LP_TOL_BB, 'difference proxy residual too large')
    if mode == 'constant_actual_p0':
        check(max(map(abs, original_f64['gain_bb'])) <= LP_TOL_BB, 'actual constant-total saddle failed')
        check(validation['stock_f32']['half_nashconv_pct_pot'] < TARGETS[1], 'constant-total native positive control failed')
    return {'mode': mode, 'lp_calls': 1, 'lp': lp, 'geometry': geometry, 'plan_flow': flow, 'dual': dual,
            'decoded_realization_drift': drift, 'decoded_zero_own_reach_columns': own_zero,
            'optimized_objective_oop_interval_bb': list(endpoints), 'optimized_objective_gap_bb': residual,
            'validation': validation, 'difference_proxy_f64': proxy, 'original_deviation_bound': bound}, {
               'construct_seconds': built - start, 'highs_seconds': seconds, 'lp_and_decode_seconds': optimized - built,
               'original_f64_and_native_seconds': perf_counter() - optimized, 'wall_seconds': perf_counter() - start,
               'fresh_native_replay': native_timing}


def case_worker(case, bridge, folder):
    start = perf_counter()
    numeric = prior.numeric()
    imported = perf_counter()
    np, scipy, *_ = numeric
    _, rake, expected_constant = CASES[case]
    config = folder / 'stock.toml'
    make_config(case, config)
    exported = native(bridge, 'export', config)
    game = exported.pop('game')
    emit(folder / 'stock-export.json', game)
    original = Original(game, rake, np)
    identity = exported['compatibility_hash']
    check(original.cells == exported['raw_scalar_cells'], 'stock vs independent cell count differs')
    try:
        constant = original.require_constant()
    except VariableTotal as error:
        constant = None
        rejection = str(error)
    else:
        rejection = None
    check((constant is not None) == expected_constant, 'unexpected terminal K classification or false certification')
    if rejection is not None:
        try:
            original.lp_game('constant_actual_p0')
        except VariableTotal:
            pass
        else:
            raise ValueError('varying case passed the constant LP entry point')
    mode = 'constant_actual_p0' if expected_constant else 'difference_proxy'
    if case == 'capped':
        check(not game['engine_zero_sum'] and original.report['odd_net_tie_cells_oop_awarded_odd_chip'] > 0,
              'positive capped case did not exercise general-sum flag and odd chips')
    audited = perf_counter()
    candidate, cold = solve_lp(mode, bridge, config, folder / 'candidate.json', original, identity, numeric)
    cold_elapsed = perf_counter() - START
    warm, warm_timing = solve_lp(mode, bridge, config, folder / 'warm-candidate.json', original, identity, numeric)
    check(warm == candidate, 'cold and warm policies or certificates differ')
    result = {'game': {**original.report, 'compatibility_hash': identity, 'config_sha256': sha(config), 'configured_rake': rake,
                       'constant_total_k_bb': constant, 'constant_lp_rejection': rejection},
              'candidate': candidate, 'timings_seconds': {'cold_worker_start_to_candidate': cold_elapsed,
                  'numeric_import': imported - start, 'audit_config_export_and_capture': audited - imported,
                  'cold_export': exported, 'cold_lp_replay': cold, 'warm_lp_replay': warm_timing}}
    gains = candidate['validation']
    if case == 'thin-call':
        check(min(gains[k]['half_nashconv_pct_pot'] for k in ('original_f64', 'stock_f32')) > TARGETS[0],
              'diagnostic proxy did not fail original-game quality target')
    if case == 'strong':
        uniform, timing = replay(bridge, config, folder / 'uniform.json', original.uniform(), original, identity)
        check(min(uniform[k]['half_nashconv_pct_pot'] for k in ('original_f64', 'stock_f32')) > TARGETS[0],
              'uniform negative control erroneously passed original-game quality target')
        result['uniform_bad_policy_guard'] = {**uniform, 'native_replay_seconds': timing}
    baseline = native(bridge, 'cfr', config)
    check(baseline['compatibility_hash'] == identity, 'DCFR was not run on the same original game')
    result['dcfr'] = {'run': {k: v for k, v in baseline.items() if k != 'targets'}, 'stops': []}
    check(tuple(s['target_pct_pot'] for s in baseline['targets']) == TARGETS, 'missing or wrong DCFR target')
    for j, stop in enumerate(baseline['targets']):
        check(stop['hit_native_stop'] or stop['iterations'] == 40_000, 'baseline stopped without reaching target or cap')
        validation, timing = replay(bridge, config, folder / f'dcfr-stop-{j}.json', stop.pop('policy'), original, identity)
        original.crosscheck(validation['original_f64'], stop['metrics'])
        result['dcfr']['stops'].append({**stop, 'saved_policy_replay': validation, 'replay_seconds': timing})
    return {'result': result, 'numpy': np.__version__, 'scipy': scipy.__version__}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--scratch', type=Path)
    p.add_argument('--results', type=Path)
    p.add_argument('--cargo-log', type=Path, help='optional prebuilt archived stock Cargo JSON log')
    p.add_argument('--archive', type=Path, help='required with --cargo-log; archive underlying the release rlibs')
    p.add_argument('--cpu', type=int)
    p.add_argument('--worker', nargs=3, help=argparse.SUPPRESS)
    args = p.parse_args()
    if args.worker:
        case, exe, folder = args.worker
        print(json.dumps(case_worker(case, Path(exe), Path(folder)), allow_nan=False))
        return
    check(bool(args.cargo_log) == bool(args.archive), '--cargo-log and --archive must be supplied together')
    check(args.scratch is not None and args.results is not None, '--scratch and --results are required')
    check(not args.results.exists(), '--results already exists')
    out = args.scratch.resolve()
    out.mkdir(parents=True, exist_ok=False)
    bridge, origin = build(out, args.cargo_log, args.archive)
    limits = set_limits(args.cpu)
    cases = {}
    versions = set()
    for case in CASES:
        folder = out / case
        folder.mkdir()
        started = perf_counter()
        payload = json.loads(run([sys.executable, '-B', __file__, '--worker', case, bridge, folder]))
        elapsed = perf_counter() - started
        value = payload['result']
        value['timings_seconds']['case_process_including_baseline'] = elapsed
        cases[case] = value
        versions.add((payload['numpy'], payload['scipy']))
        print(f"{case}: {value['game']['all_reported_totals_chips']} chips, "
              f"{value['candidate']['validation']['original_f64']['half_nashconv_pct_pot']:.8g}% gross pot", flush=True)
    check(len(versions) == 1, 'numeric environment changed across cases')
    numpy, scipy = versions.pop()
    inputs = (HERE / 'protocol.md', HERE / 'bridge.rs', HERE / 'certificate.py', HERE / 'run.py', HERE / 'thin-call.toml',
              PRIOR / 'flush.toml', PRIOR / 'solve.py', DUAL / 'asymmetric.toml', DUAL / 'experiment.py', DUAL / 'run.py')
    result = {'source': origin, 'input_lf_sha256': {str(path.relative_to(ROOT).as_posix()): source_hash(path) for path in inputs},
              'execution': {'platform': platform.platform(), 'python': sys.version, 'numpy': numpy, 'scipy': scipy,
                            'cpu': platform.processor(), 'limits': limits, 'command': sys.argv},
              'axes': {'public_node_cap': NODE_CAP, 'raw_scalar_payoff_cell_cap': RAW_CAP, 'native_numeric_threads': 1,
                       'highs_time_limit_seconds': paired.LP_SECONDS, 'dcfr_max_iterations': 40_000, 'check_every': 10,
                       'dcfr_target_pct_gross_pot': TARGETS, 'stock_vs_f64_tol_bb': STOCK_TOL_BB, 'lp_cert_tol_bb': LP_TOL_BB},
              'cases': cases}
    emit(args.results.resolve(), result)


if __name__ == '__main__':
    main()
