"""Run the fixed river checkpoint hull, original BR certificates and paired stock controls."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
from statistics import median
import subprocess
import sys
import tarfile
from time import perf_counter

START = perf_counter()
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.with_name('river-sequence-lp-20261122')
DUAL = HERE.with_name('river-lp-dual-20261122')
sys.path.extend((str(PRIOR), str(DUAL)))
import solve as prior
import hull
from hull import CERT_TOL, STOCK_TOL, check

BASELINE = '4d15a79a628056db579bec0f926b005070a9b4da'
NAME = 'p1_realization_hull'
LIBS = ('anyhow', 'economics', 'hu_engine', 'hu_postflop', 'nlh', 'rayon', 'serde', 'serde_json')
BUDGETS = {'primary': (50, 100, 150), 'secondary': (100, 200, 300)}
CHECKPOINTS = sorted(set().union(*BUDGETS.values()))
TARGETS = (0.2, 0.1, 0.05, 0.02, 0.01, 0.001)
CASES = (PRIOR / 'flush.toml', DUAL / 'medium.toml')


def setup_limits(cpu):
    spec = importlib.util.spec_from_file_location('previous_river_limits', DUAL / 'run.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.setup_limits(cpu)


def run(args, *, timeout=120, cwd=ROOT, env=None):
    return subprocess.check_output(list(map(str, args)), timeout=timeout, cwd=cwd, env=env)


def normalized(path):
    return path.read_bytes().replace(b'\r\n', b'\n')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(data):
    return json.dumps(data, separators=(',', ':'), allow_nan=False).encode()


def load(path):
    return json.loads(path.read_bytes())


def emit(path, value):
    with path.open('xb') as f:
        f.write(encode(value) + b'\n')


def committed(path):
    return run(['git', 'show', f'{BASELINE}:{path.relative_to(ROOT).as_posix()}'])


def archive_revision(file):
    with file.open('rb') as f:
        return subprocess.check_output(['git', 'get-tar-commit-id'], stdin=f, cwd=ROOT, timeout=30).decode().strip()


def build(out, log, archive, vcvars):
    tick = perf_counter()
    out.mkdir(parents=True, exist_ok=False)
    old = PRIOR / 'river_lp_bridge.rs'
    old_source = normalized(old)
    check(old_source == committed(old) and old_source.count(b'\nfn run_mode(') == 1, 'unexpected exporter source')
    prefix, _ = old_source.split(b'\nfn run_mode(', 1)
    combined = prefix + b'\n' + normalized(HERE / 'bridge.rs')
    env = os.environ.copy()
    for key in ('CARGO_TARGET_DIR', 'RUSTFLAGS', 'CARGO_ENCODED_RUSTFLAGS'):
        env.pop(key, None)
    env['CARGO_BUILD_JOBS'] = '1'
    if vcvars:
        cmd = f'cmd.exe /d /c call "{vcvars}" > nul && set'
        vals = subprocess.check_output(cmd, cwd=ROOT, timeout=30).decode(errors='replace').splitlines()
        env.update({k.upper(): v for k, v in (line.split('=', 1) for line in vals if '=' in line and not line.startswith('='))})
        check(env.get('VCTOOLSINSTALLDIR'), 'MSVC activation did not set VCToolsInstallDir')
    suffix = '.exe' if os.name == 'nt' else ''
    if log is None:
        archive = out / 'source.tar'
        run(['git', 'archive', '--format=tar', '--output', archive, BASELINE])
        check(archive_revision(archive) == BASELINE, 'unexpected fresh archive')
        source = out / 'source'
        with tarfile.open(archive) as repo:
            repo.extractall(source, filter='data')
        example = source / 'crates' / 'hu-postflop' / 'examples' / (NAME + '.rs')
        example.parent.mkdir(exist_ok=True)
        example.write_bytes(combined)
        command = ['cargo', 'build', '--locked', '--release', '-p', 'hu-postflop', '--example', NAME, '-j', '1']
        run(command, cwd=source, env=env, timeout=600)
        binary = source / 'target' / 'release' / 'examples' / (NAME + suffix)
        provenance = {'mode': 'fresh Cargo release archive build', 'command': command}
    else:
        check(archive is not None and archive_revision(archive) == BASELINE, 'wrong pilot source archive')
        rows = list(map(json.loads, log.read_text(encoding='utf-8').splitlines()))
        check(rows[-1] == {'reason': 'build-finished', 'success': True}, 'failed pilot Cargo run')
        libs = {}
        for row in rows:
            if row['reason'] == 'compiler-artifact' and row['target']['name'] in LIBS:
                for name in row['filenames']:
                    if name.endswith('.rlib'):
                        crate = row['target']['name']
                        check(crate not in libs and row['profile']['opt_level'] == '3', f'wrong pilot library: {crate}')
                        libs[crate] = Path(name).resolve(strict=True)
        check(set(libs) == set(LIBS) and len({p.parent for p in libs.values()}) == 1, 'missing pilot libraries')
        deps = libs['hu_postflop'].parent
        check(deps.parts[-3:] == ('target', 'release', 'deps'), 'pilot is not an archived release build')
        source = deps.parents[2]
        with tarfile.open(archive) as archived:
            for member in archived:
                if member.isfile() and (member.name in ('Cargo.toml', 'Cargo.lock') or
                   member.name.startswith(('crates/', '.cargo/', 'third_party/'))):
                    with archived.extractfile(member) as f:
                        check((source / member.name).read_bytes() == f.read(), f'pilot source differs: {member.name}')
        example = out / (NAME + '.rs')
        example.write_bytes(combined)
        binary = out / (NAME + suffix)
        command = ['rustc', '--edition=2024', '-C', 'opt-level=3', '-C', 'lto=thin', '-C', 'codegen-units=1',
                   '-C', 'target-cpu=native', '--crate-name', NAME, '-L', f'dependency={deps}']
        for crate in LIBS:
            command.extend(('--extern', f'{crate}={libs[crate]}'))
        run([*command, example, '-o', binary], cwd=source, env=env, timeout=300)
        provenance = {'mode': 'linked pilot release libraries; original pilot build not timed',
                      'rustc_flags': command[1:13], 'cargo_pilot_log_sha256': prior.digest(log),
                      'rlib_sha256': {k: prior.digest(v) for k, v in libs.items()}}
    provenance.update({'baseline': BASELINE, 'tree': run(['git', 'rev-parse', BASELINE + '^{tree}']).decode().strip(),
        'cargo_lock_sha256': prior.digest(source / 'Cargo.lock'), 'cargo_config_sha256': prior.digest(source / '.cargo/config.toml'),
        'source_archive_sha256': prior.digest(archive), 'assembled_source_sha256': sha(combined),
        'binary': binary.relative_to(out).as_posix(), 'binary_sha256': prior.digest(binary),
        'rustc': run(['rustc', '-Vv']).decode().strip(), 'cargo': run(['cargo', '-V']).decode().strip(),
        'build_setup_wall_seconds': perf_counter() - tick})
    emit(out / 'build.json', provenance)
    print(binary, flush=True)


def child(bridge, *args):
    start = perf_counter()
    raw = run([bridge, *args])
    end = perf_counter()
    value = json.loads(raw)
    wall = end - start
    value['process_wall_seconds'] = wall
    value['response_parse_seconds'] = perf_counter() - end
    value['outside_internal_seconds'] = wall - value['internal_seconds']
    return value


def score(bridge, config, path, profile, original, seq):
    start = perf_counter()
    emit(path, profile)
    policy_write = perf_counter() - start
    start = perf_counter()
    direct = original.score(profile)
    direct_seconds = perf_counter() - start
    replay = child(bridge, 'score', config, path)
    check(replay['cfr_iterations'] == 0, 'replay did not remain at iteration zero')
    start = perf_counter()
    readback = hull.normalize_raw(seq, replay.pop('policy'))
    readback_f64 = original.score(readback)
    audit_seconds = perf_counter() - start
    drift = hull.metric_error(direct, readback_f64)
    stock_drift = hull.metric_error(readback_f64, replay['metrics'])
    check(max(drift, stock_drift, hull.metric_error(direct, replay['metrics'])) <= STOCK_TOL,
          f'independent vs stock replay disagrees: source/readback={drift}, readback/stock={stock_drift}')
    return {'f64': direct, 'stock_replay': replay, 'stock_readback_f64': readback_f64,
            'max_readback_change_bb': drift, 'max_stock_vs_readback_bb': stock_drift,
            'policy_write_seconds': policy_write, 'f64_br_seconds': direct_seconds, 'readback_audit_seconds': audit_seconds,
            'policy_sha256': prior.digest(path)}


def comparisons(trace, phases, hull_result):
    latest = [r for r in trace if r['seconds'] <= phases]
    cap = trace[-1]['at']
    stock_at_budget = latest[-1] if latest else None
    pct = hull_result['f64']['half_nashconv_pct_pot']
    native = hull_result['stock_replay']['metrics']['half_nashconv_pct_pot']
    crossing = {}
    for t in TARGETS:
        first = next((r for r in trace if r['pct_pot'] <= t), None)
        crossing[str(t)] = {'stock': first, 'hull_hit': max(pct, native) <= t}
    return {'stock_at_phase_budget': stock_at_budget, 'stock_cap_reached_in_budget': bool(latest and latest[-1]['at'] == cap),
            'first_checked_targets_pct_pot': crossing}


def trial(bridge, config, out, numeric, import_seconds, capture_first):
    np, _, sp, *_ = numeric
    began = perf_counter()
    if capture_first:
        capture = child(bridge, 'capture', config, out)
        clean = child(bridge, 'stock', config)
    else:
        clean = child(bridge, 'stock', config)
        capture = child(bridge, 'capture', config, out)
    analysis_start = perf_counter()
    start = perf_counter()
    game = load(out / 'game.json')
    export_read = perf_counter() - start
    start = perf_counter()
    seq = prior.SequenceForm(game, np, sp)
    original = hull.Original(game, np)
    geometry_seconds = perf_counter() - start
    check([x['at'] for x in capture['checkpoints']] == CHECKPOINTS, 'unexpected snapshots')
    native = {x['at']: x['metrics'] for x in clean['trace'] if 'metrics' in x}
    profiles, capture_details = {}, {}
    for row in capture['checkpoints']:
        at = row['at']
        path = out / f'sum-{at}.json'
        start = perf_counter()
        profiles[at] = hull.normalize_raw(seq, load(path))
        normalize = perf_counter() - start
        reference = original.score(profiles[at])
        error = hull.metric_error(reference, native[at])
        check(error <= STOCK_TOL, f'captured raw average disagrees with clean stock at {at}: {error}')
        capture_details[at] = {**row, 'sha256': prior.digest(path), 'read_and_normalize_seconds': normalize,
                               'original_f64': reference, 'clean_stock': native[at], 'max_clean_stock_error_bb': error}
    trace = [{'at': row['at'], 'seconds': row['since_child_start_seconds'] + clean['outside_internal_seconds'],
              'child_elapsed_seconds': row['since_child_start_seconds'], 'pct_pot': row['pct_pot']}
             for row in clean.pop('trace')]
    measured = {}
    for label, checkpoints in BUDGETS.items():
        start = perf_counter()
        cp = [profiles[at] for at in checkpoints]
        basis = hull.matrix(seq, cp)
        realize_seconds = perf_counter() - start
        eye = np.eye(len(cp))
        start = perf_counter()
        endpoints = [[hull.sequence_endpoint(seq, seat, vec) for vec in b.T] for seat, b in enumerate(basis)]
        best = [eye[int(np.argmax(endpoints[0]))], eye[int(np.argmin(endpoints[1]))]]
        vertices_seconds = perf_counter() - start
        start = perf_counter()
        weights, lp = zip(*(hull.hull_lp(seq, p, b, numeric) for p, b in enumerate(basis)), strict=True)
        lp_seconds = perf_counter() - start
        opt = [d['raw_p0_endpoint_bb'] + original.offset[0] for d in lp]
        for p, d in enumerate(lp):
            d['reported_p0_endpoint_bb'] = opt[p]
            d['own_worst_case_payoff_bb'] = opt[p] if p == 0 else original.pot - opt[p]
        # Preserve actual columns and decoded policies for independent replay without CFR.
        plan_path = out / f'{label}-realization.npz'
        np.savez(plan_path, p0=basis[0], p1=basis[1], iterations=checkpoints)
        uniform = np.full(len(cp), 1 / len(cp))
        candidates = {}
        for key, w in (('hull', weights), ('latest', [eye[-1], eye[-1]]), ('best_seats', best), ('uniform', [uniform, uniform])):
            start = perf_counter()
            profile, plans, zeros = hull.decode(seq, basis, w, cp)
            error = hull.realization_error(seq, plans, profile)
            decode_seconds = perf_counter() - start
            check(error <= CERT_TOL, f'{key}: original decode changed the realization')
            result = score(bridge, config, out / f'{label}-{key}.json', profile, original, seq)
            expected = [hull.sequence_endpoint(seq, p, x) + original.offset[0] for p, x in enumerate(plans)]
            observed = [result['f64'][k] for k in ('p0_lower_bb', 'p0_upper_bb')]
            check(max(abs(a - b) for a, b in zip(expected, observed, strict=True)) <= CERT_TOL,
                  f'{key}: sequence BR disagrees with direct f64 traversal')
            if key == 'hull':
                check(max(abs(a - b) for a, b in zip(opt, observed, strict=True)) <= CERT_TOL,
                      'hull LP objective disagrees with original BR')
            candidates[key] = {**result, 'weights_by_seat': [x.tolist() for x in w],
                               'zero_own_reach_columns': zeros, 'realization_roundtrip_error': error,
                               'decode_seconds': decode_seconds}
        h, b = (candidates[k]['f64'] for k in ('hull', 'best_seats'))
        check(h['p0_lower_bb'] + CERT_TOL >= b['p0_lower_bb'] and h['p0_upper_bb'] <= b['p0_upper_bb'] + CERT_TOL,
              'hull underperformed a best original-game vertex')
        check(hull.metric_error(candidates['latest']['f64'], capture_details[checkpoints[-1]]['original_f64']) <= CERT_TOL,
              'latest decode does not preserve original average')
        pick = candidates['hull']
        last = capture_details[checkpoints[-1]]
        slot_io = sum(capture_details[i]['write_seconds'] + capture_details[i]['read_and_normalize_seconds'] for i in checkpoints)
        slot_copy = sum(capture_details[i]['copy_seconds'] for i in checkpoints)
        timings = {'trainer_setup_seconds': sum(capture['seconds'].values()) + capture['arena_seconds'],
                   'capture_launch_and_response_seconds': capture['outside_internal_seconds'] + capture['response_parse_seconds'],
                   'numeric_driver_import_seconds': import_seconds, 'cfr_seconds': last['cfr_seconds'],
                   'snapshot_copy_seconds': slot_copy, 'snapshot_transfer_and_normalize_seconds': slot_io,
                   'terminal_basis_export_seconds': capture['terminal_basis_seconds'],
                   'export_file_transfer_seconds': capture['export_write_seconds'] + export_read,
                   'original_geometry_preparation_seconds': geometry_seconds, 'basis_realization_seconds': realize_seconds,
                   'lp_total_seconds': lp_seconds, 'decode_seconds': pick['decode_seconds'],
                   'policy_write_seconds': pick['policy_write_seconds'], 'independent_f64_br_seconds': pick['f64_br_seconds'],
                   'stock_replay_process_seconds': pick['stock_replay']['process_wall_seconds'] + pick['stock_replay']['response_parse_seconds']}
        budget_seconds = sum(timings.values())
        measured[label] = {'checkpoints': checkpoints, 'vertex_p0_raw_endpoints_bb': endpoints, 'lp': lp,
                           'candidates': candidates, 'basis_file_sha256': prior.digest(plan_path),
                           'phase_seconds': timings, 'hull_phase_budget_seconds': budget_seconds,
                           'stock_vertex_selection_seconds': vertices_seconds,
                           **comparisons(trace, budget_seconds, pick)}
    geo = {'board': game['board'], 'pot_bb': game['pot_bb'], 'raw_payoff_sum_chips': game['raw_payoff_sum_chips'],
           'ev_offsets_bb': game['ev_offset_bb'], 'root_hands': seq.hands, 'nodes': len(seq.nodes),
           'raw_cells': seq.raw_cells, 'a_shape': seq.a.shape, 'a_nnz': seq.a.nnz,
           'stock_arenas_bytes': game['stock_arenas_bytes'], 'weighted_classes': [len(set(s)) for s in game['root_ranges']],
           'game_sha256': prior.digest(out / 'game.json')}
    return {'geometry': geo, 'capture': capture, 'clean_stock': clean, 'capture_details': capture_details,
            'trace': trace, 'budgets': measured, 'capture_first': capture_first,
            'analysis_wall_seconds_all_budgets_and_audits': perf_counter() - analysis_start,
            'trial_wall_seconds_including_clean_and_audits': perf_counter() - began}


def summary(reps):
    result = {}
    for r in reps[1:]:
        check(r['geometry'] == reps[0]['geometry'] and
              [d['sha256'] for d in r['capture_details'].values()] ==
              [d['sha256'] for d in reps[0]['capture_details'].values()], 'capture bytes changed across repeats')
    for label in BUDGETS:
        budgets = [r['budgets'][label] for r in reps]
        reference = budgets[0]['candidates']
        for r in budgets[1:]:
            for mode, v in r['candidates'].items():
                before = reference[mode]
                check(hull.metric_error(v['f64'], before['f64']) <= CERT_TOL and
                      v['weights_by_seat'] == before['weights_by_seat'], f'{label}/{mode} changed on deterministic replay')
        costs = {k: median(r['phase_seconds'][k] for r in budgets) for k in budgets[0]['phase_seconds']}
        threshold_summary = {}
        for target in map(str, TARGETS):
            hits = [r['first_checked_targets_pct_pot'][target] for r in budgets]
            check(len({h['hull_hit'] for h in hits}) == 1 and len({h['stock']['at'] if h['stock'] else None for h in hits}) == 1,
                  f'first target hit varied: {label}/{target}')
            stock = [h['stock'] for h in hits if h['stock']]
            threshold_summary[target] = {'hull_hit': hits[0]['hull_hit'], 'stock_hit_iteration': stock[0]['at'] if stock else None,
                'stock_median_seconds': median(s['seconds'] for s in stock) if stock else None}
        quality = {k: c['f64']['half_nashconv_pct_pot'] for k, c in reference.items()}
        improvement = quality['best_seats'] - quality['hull']
        result[label] = {'median_phase_budget_seconds': median(r['hull_phase_budget_seconds'] for r in budgets),
            'median_phases_seconds': costs, 'matched_stock': [r['stock_at_phase_budget'] for r in budgets],
            'cap_reached_in_budget': [r['stock_cap_reached_in_budget'] for r in budgets], 'targets': threshold_summary,
            'quality_pct_pot': quality, 'gain_over_best_seats_percentage_points': improvement,
            'meaningful_gain': improvement >= 0.001}
    return result


def bench(out, result, cpu):
    startup_seconds = perf_counter() - START
    check(not result.exists(), f'evidence already exists: {result}')
    check(normalized(PRIOR / 'solve.py') == committed(PRIOR / 'solve.py') and normalized(CASES[0]) == committed(CASES[0]),
          'prior original geometry or first fixture differs from baseline')
    provenance = load(out / 'build.json')
    bridge = out / provenance['binary']
    check(prior.digest(bridge) == provenance['binary_sha256'], 'bridge binary changed')
    audit_seconds = perf_counter() - START - startup_seconds
    tick = perf_counter()
    limits = setup_limits(cpu)
    numeric = prior.numeric()
    import_seconds = startup_seconds + perf_counter() - tick
    constructed = hull.control(prior, numeric)
    print('Constructed control passed', flush=True)
    trials = {case.stem: [] for case in CASES}
    for repeat in range(3):
        for index, config in enumerate(CASES):
            scratch = out / f'{config.stem}-{repeat + 1}'
            scratch.mkdir(exist_ok=False)
            measured = trial(bridge, config, scratch, numeric, import_seconds, (repeat + index) % 2 == 0)
            trials[config.stem].append(measured)
            qualities = [b['candidates']['hull']['f64']['half_nashconv_pct_pot'] for b in measured['budgets'].values()]
            print(f'{config.stem} repeat {repeat + 1}: hull NashConv/2 % pot {qualities}', flush=True)
    versions = {'platform': platform.platform(), 'processor': platform.processor(), 'python': sys.version,
                'numpy': numeric[0].__version__, 'scipy': numeric[1].__version__}
    sources = (*CASES, PRIOR / 'solve.py', PRIOR / 'river_lp_bridge.rs', DUAL / 'run.py', DUAL / 'experiment.py',
               *(HERE / name for name in ('bridge.rs', 'hull.py', 'run.py', 'protocol.md')))
    emit(result, {'build': provenance, 'versions': versions, 'limits': limits, 'analysis_import_and_setup_seconds': import_seconds,
                  'provenance_audit_seconds': audit_seconds,
                  'command': sys.argv, 'stock_trajectory_cap': 1500, 'stock_trajectory_cadence': 10, 'scratch': str(out),
                  'source_sha256_lf': {p.relative_to(ROOT).as_posix(): sha(normalized(p)) for p in sources},
                  'control': constructed, 'fixtures': trials, 'summary': {k: summary(v) for k, v in trials.items()}})
    print(f'{result} sha256={prior.digest(result)}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    b = sub.add_parser('build')
    b.add_argument('out', type=Path)
    b.add_argument('--pilot-log', type=Path)
    b.add_argument('--pilot-archive', type=Path)
    b.add_argument('--vcvars', type=Path)
    r = sub.add_parser('bench')
    r.add_argument('out', type=Path)
    r.add_argument('result', type=Path)
    r.add_argument('--cpu', type=int)
    args = parser.parse_args()
    if args.action == 'build':
        build(args.out.resolve(), args.pilot_log, args.pilot_archive, args.vcvars)
    else:
        bench(args.out.resolve(), args.result.resolve(), args.cpu)


if __name__ == '__main__':
    main()
