"""Read the ten frozen raw strategy sums; never launch capture, stock or CFR."""
import argparse
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import platform
import os
import subprocess
import sys
from time import perf_counter

START = perf_counter()
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
HULL = HERE.with_name('realization-hull-20261122')
sys.path.insert(0, str(HULL))
import run as previous

FROZEN = '03e1a107212db621968311d137641bda52df8bad1d293ea58958a0d603104f9f'
PROTOCOL = '7dba47729ad66787b04181205ad5874e1d3d62709b4506ed652fe13830092664'
PANELS = {'flush-1': previous.CASES[0], 'medium-1': previous.CASES[1]}
CHECKPOINTS = (50, 100, 150, 200, 300)
STOP = ROOT / 'runs/p1-continuation/stop'
check = previous.check


def stop():
    if STOP.exists():
        raise InterruptedError(f'continuation stop flag exists: {STOP}')


def authenticated(path, sha):
    import json
    actual = path.read_bytes()
    check(previous.sha(actual) == sha, f'frozen input bytes changed: {path}')
    return json.loads(actual)


def provenance():
    stop()
    check(previous.sha(previous.normalized(HERE / 'protocol.md')) == PROTOCOL, 'preregistered calculation changed')
    manifest = HULL / 'results-windows.json'
    check(previous.sha(previous.normalized(manifest)) == FROZEN, 'frozen hull ledger changed')
    evidence = previous.load(manifest)
    for file, sha in evidence['source_sha256_lf'].items():
        check(previous.sha(previous.normalized(ROOT / file)) == sha, f'archived hull source/input changed: {file}')
    old = ROOT / 'runs/p1-realization-hull-20261122-win'
    binmeta = evidence['build']
    bridge = old / binmeta['binary']
    check(previous.load(old / 'build.json') == binmeta and previous.prior.digest(bridge) == binmeta['binary_sha256'],
          'native bridge does not match frozen capture')
    check(binmeta['baseline'] == previous.BASELINE, 'not the archived stock revision')
    return evidence, old, bridge


class WorkingSet(c.Structure):
    _fields_ = [('cb', w.DWORD), ('page_faults', w.DWORD), ('peak_working_set', c.c_size_t),
                ('working_set', c.c_size_t), ('remaining_size_fields', c.c_size_t * 6)]


def self_peak():
    k = c.WinDLL('kernel32', use_last_error=True)
    k.GetCurrentProcess.argtypes, k.GetCurrentProcess.restype = [], w.HANDLE
    k.K32GetProcessMemoryInfo.argtypes = [w.HANDLE, c.POINTER(WorkingSet), w.DWORD]
    k.K32GetProcessMemoryInfo.restype = w.BOOL
    out = WorkingSet()
    out.cb = c.sizeof(out)
    if not k.K32GetProcessMemoryInfo(k.GetCurrentProcess(), c.byref(out), out.cb):
        raise c.WinError(c.get_last_error())
    return out.peak_working_set


def score(flow, layout, original, bridge, config, save, policy):
    stop()
    start = perf_counter()
    direct = original.score(policy)
    f64_seconds = perf_counter() - start
    write_started = perf_counter()
    previous.emit(save, policy)
    write_seconds = perf_counter() - write_started
    stock = previous.child(bridge, 'score', config, save)
    stop()
    check(stock['cfr_iterations'] == 0, 'stock restore advanced iterations')
    read_started = perf_counter()
    raw_readback = stock.pop('policy')
    readback = flow.policy(layout, layout.arrays(raw_readback))
    f64_readback = original.score(readback)
    delta = previous.hull.metric_error
    vs_readback = delta(f64_readback, stock['metrics'])
    vs_input = delta(direct, stock['metrics'])
    readback_change = delta(direct, f64_readback)
    check(max(vs_input, vs_readback, readback_change) <= previous.STOCK_TOL, 'stock and independent full BR disagree')
    return {'f64': direct, 'stock': stock, 'stock_readback_f64': f64_readback, 'policy_sha256': previous.prior.digest(save),
            'stock_readback_rows_sha256': previous.sha(previous.encode(raw_readback)), 'stock_vs_saved_f64_linf_bb': vs_input,
            'stock_vs_readback_f64_linf_bb': vs_readback, 'saved_vs_readback_f64_linf_bb': readback_change,
            'wall_seconds': {'f64': f64_seconds, 'policy_write': write_seconds,
                             'readback_and_crosscheck': perf_counter() - read_started, 'total_score': perf_counter() - start}}


def metric_delta(before, after):
    return {k: [y - x for x, y in zip(before[k], after[k], strict=True)]
            for k in ('ev_bb', 'br_by_seat_bb', 'gain_bb')} | {
                'half_nashconv_percentage_point_change': after['half_nashconv_pct_pot'] - before['half_nashconv_pct_pot']}


def worker(case, folder):
    evidence, old, bridge = provenance()
    before_import = perf_counter()
    import raw_flow as flow
    np = flow.np
    imports = perf_counter() - before_import
    reference = evidence['fixtures'][case.removesuffix('-1')][0]
    config = PANELS[case]
    game_sha = reference['geometry']['game_sha256']
    game_start = perf_counter()
    game = authenticated(old / case / 'game.json', game_sha)
    layout = flow.Layout(game)
    original = previous.hull.Original(game, np)
    geometry_wall = perf_counter() - game_start
    check(tuple(map(int, reference['capture_details'])) == CHECKPOINTS, 'frozen checkpoint axis changed')
    rows = []
    for at in CHECKPOINTS:
        stop()
        expect = reference['capture_details'][str(at)]
        folder_at = folder / str(at)
        folder_at.mkdir()
        audit_start = perf_counter()
        raw = layout.arrays(authenticated(old / case / f'sum-{at}.json', expect['sha256']))
        after_read = perf_counter()
        packed = layout.pack(raw)
        rec, bits = layout.decode(packed, raw)
        report = flow.raw_stats(layout, raw, packed, bits)
        diagnostic_end = perf_counter()
        report.update(checkpoint=at, source_raw_sha256=expect['sha256'], diagnostic_seconds={
            'read_authenticate_shape_f32': after_read - audit_start, 'pack_decode_and_compare': diagnostic_end - after_read,
            'read_to_bitwise_answer': diagnostic_end - audit_start}, process_peak_working_set_bytes_through_diagnostic=self_peak())
        packfile = folder_at / 'packed-f32.bin'
        with packfile.open('xb') as f:
            f.write(packed)
        witness = folder_at / 'omitted-values.npz'
        with witness.open('xb') as f:
            np.savez(f, **bits)
        report['packed_sha256'] = previous.prior.digest(packfile)
        report['omitted_values_npz_sha256'] = previous.prior.digest(witness)
        baseline = flow.policy(layout, raw)
        report['baseline'] = score(flow, layout, original, bridge, config, folder_at / 'baseline-policy.json', baseline)
        check(previous.hull.metric_error(report['baseline']['f64'], expect['original_f64']) <= previous.CERT_TOL,
              'raw baseline disagrees with authenticated prior capture score')
        if report['recursive_decodable']:
            decoded = flow.policy(layout, rec)
            report['candidate'] = score(flow, layout, original, bridge, config, folder_at / 'recursive-policy.json', decoded)
            report['vs_baseline'] = {'conditional_policy_oop_ip': flow.policy_delta(layout, baseline, decoded),
                                     'f64': metric_delta(report['baseline']['f64'], report['candidate']['f64']),
                                     'stock': metric_delta(report['baseline']['stock']['metrics'], report['candidate']['stock']['metrics'])}
        else:
            report['candidate'] = None
            report['scoring_ineligible_reason'] = 'recursive reconstruction contained a negative or nonfinite raw slot'
        rows.append(report)
        print(f"{case}/{at}: one-level/recursive mismatches "
              f"{report['overall']['one_level']['bit_mismatches']}/{report['overall']['recursive']['bit_mismatches']}, "
              f"recursive invalid {report['overall']['recursive']['invalid']}, scored {report['candidate'] is not None}", flush=True)
    stop()
    previous.emit(folder / 'fixture.json', {'game_sha256': game_sha, 'board': game['board'], 'config': config.relative_to(ROOT).as_posix(),
                  'hands_oop_ip': list(map(len, game['combos'])), 'stock_payload_bytes_per_strategy_sum': rows[0]['full_payload_bytes'],
                  'game_prepare_wall_seconds': geometry_wall, 'numpy_import_wall_seconds': imports, 'numpy': np.__version__,
                  'worker_elapsed_seconds_before_report_write': perf_counter() - START, 'worker_peak_working_set_bytes': self_peak(),
                  'checkpoints': rows})


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--scratch', required=True, type=Path)
    p.add_argument('--results', required=True, type=Path)
    p.add_argument('--worker', choices=PANELS, help=argparse.SUPPRESS)
    args = p.parse_args()
    stop()
    check(os.name == 'nt', 'Windows high-water working set required for this capture')
    for name in ('OPENBLAS', 'OMP', 'MKL', 'RAYON', 'BLIS', 'NUMEXPR'):
        os.environ[f'{name}_NUM_THREADS'] = '1'
    scratch = args.scratch.resolve()
    if args.worker:
        worker(args.worker, scratch)
        return
    evidence, _, _ = provenance()
    limits = previous.setup_limits(15)
    check(not args.results.exists(), 'results path already exists')
    scratch.mkdir(parents=True, exist_ok=False)
    import raw_flow
    controls = raw_flow.control()
    cases = {}
    for case in PANELS:
        stop()
        folder = scratch / case
        folder.mkdir()
        import_start = perf_counter()
        subprocess.run([sys.executable, '-B', __file__, '--scratch', folder, '--results', args.results, '--worker', case],
                       check=True, cwd=ROOT, timeout=120)
        total = perf_counter() - import_start
        stop()
        cases[case] = previous.load(folder / 'fixture.json')
        cases[case]['fresh_worker_wall_through_exit_seconds'] = total
    sources = {f.relative_to(ROOT).as_posix(): previous.sha(previous.normalized(f))
               for f in (HERE / 'protocol.md', HERE / 'raw_flow.py', HERE / 'flow_trial.py')}
    previous.emit(args.results, {'protocol_lf_sha256': PROTOCOL, 'prior_manifest_lf_sha256': FROZEN,
        'input_lf_sha256': sources | evidence['source_sha256_lf'], 'stock_build': evidence['build'], 'limits': limits,
        'platform': platform.platform(), 'python': sys.version, 'command': sys.argv,
        'gate_strict_lossless': all(v['strict_lossless'] for case in cases.values() for v in case['checkpoints']),
        'elapsed_before_results_write_seconds': perf_counter() - START, 'constructed_control': controls, 'fixtures': cases})


if __name__ == '__main__':
    main()
