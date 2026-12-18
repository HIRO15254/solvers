"""Run the four certified one-seat LP cases, or recheck saved certificates without HiGHS."""
import argparse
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
STOP = ROOT / 'runs/p1-continuation/stop'
WAVE6 = HERE.with_name('raked-cross-time-20261122')
LEDGER = WAVE6 / 'results-windows.json'
WAVE6_SHA = 'c5dd2941ab46342186618ccc10057bc5a957c535779f84e4320f75c28000c781'
CAPS = {'near-cap': 330, 'strong': 1500}
THREADS = ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'RAYON_NUM_THREADS')

for key in THREADS:
    os.environ[key] = '1'
sys.path.insert(0, str(WAVE6))
from mixtures import Native, authenticate, previous, read, require, stop


def score_matches_margin(m, f64, native):
    errors = m.crosscheck(f64, native)
    inferred = sum(native['gain_bb']) * 50 / m.pot
    require(abs(inferred - native['half_nashconv_pct_pot']) < 2e-12, 'native combined metric does not match seat gains')
    return errors


def authenticate_inputs(case, capture):
    stop()
    frozen, old, bridge = authenticate()
    require(previous.source_hash(LEDGER) == WAVE6_SHA, 'wave-six checkpoint ledger changed')
    expected = read(LEDGER)[case]
    source = frozen['cases'][case]['game']
    cfg = old / case / 'stock.toml'
    game = read(old / case / 'stock-export.json')
    require(expected['config_sha256'] == source['config_sha256'] == previous.sha(cfg)
            and expected['source_game_sha256'] == source['export_sha256'] == previous.digest(game)
            and source['configured_rake']['cap_chips'] == CAPS[case]
            and expected['stock_source'] == frozen['source']['source_revision']
            and expected['bridge_sha256'] == frozen['source']['bridge_sha256'], 'wrong frozen game/source')
    path = capture / case / 'acquire.stdout.json'
    cap = read(path)
    capture_sha = previous.sha(path)
    # Fresh reproduction may change native clock bytes; deterministic policy and metrics must still match.
    check_acquisition(cap, expected, source['compatibility_hash'])
    return bridge, cfg, game, source, expected, capture_sha


def check_acquisition(acquisition, expected, identity):
    require(acquisition['compatibility_hash'] == identity
            and acquisition['raw_scalar_cells'] == expected['acquisition']['raw_scalar_cells'],
            'checkpoint game/shape differs')
    policies = []
    for got, want, goal in zip(acquisition['targets'], expected['stages'], (.1, .001), strict=True):
        require(got['hit_native_stop'] and got['target_pct_pot'] == want['target_pct_pot'] == goal
                and got['iterations'] == want['iterations'] and got['metrics'] == want['metrics']
                and previous.digest(got['policy']) == want['policy_sha256'], 'not the frozen checkpoint trajectory')
        policies.append(got['policy'])
    return policies


def checked_delivery(m, native, config, identity, folder, policy):
    path = folder / 'candidate.json'
    payload = {'compatibility_hash': identity, 'policy': policy}
    previous.emit(path, payload)
    saved = read(path)
    require(saved == payload, 'candidate did not round-trip on disk')
    scored = m.score(saved['policy'])
    replay = native.run('stock-replay', 'score', config, path)
    require(replay['iterations'] == 0 and replay['compatibility_hash'] == identity
            and replay['raw_scalar_cells'] == m.cells, 'not stock original-game replay at iteration zero')
    loaded = replay.pop('policy')
    drift = 0.
    for a, b in zip(policy, loaded, strict=True):
        require(a['node'] == b['node'], 'stock reordered/changed policy infosets')
        drift = max(drift, max(abs(p - q) for p, q in zip(a['probabilities'], b['probabilities'], strict=True)))
    require(drift <= 2e-7, 'stock changed decoded action probabilities')
    readback = m.score(loaded)
    return {'saved_f64': scored, 'readback_f64': readback, 'stock': replay,
            'saved_vs_native_abs_bb': score_matches_margin(m, scored, replay['metrics']),
            'readback_vs_native_abs_bb': score_matches_margin(m, readback, replay['metrics']),
            'probability_drift': drift, 'policy_bytes': path.stat().st_size, 'policy_sha256': previous.sha(path),
            'policy_rows_sha256': previous.digest(policy), 'readback_rows_sha256': previous.digest(loaded)}


def trial(case, hero, capture, folder):
    stop()
    limits = previous.set_limits(4)
    from hull import Hull, FIT_TOL
    import numpy as np
    import psutil
    import scipy

    require(psutil.Process().cpu_affinity() == [4], 'not pinned to logical CPU 4')
    loaded = perf_counter()
    bridge, cfg, old_game, source, expected, capture_sha = authenticate_inputs(case, capture)
    verified = perf_counter()
    native = Native(bridge, folder)
    cfg_identity = source['compatibility_hash']
    exported = native.run('export', 'export', cfg)
    game = exported.pop('game')
    require(game == old_game and exported['compatibility_hash'] == cfg_identity, 'fresh stock export changed')
    acquisition = native.run('acquire', 'cfr', cfg)
    early, late = check_acquisition(acquisition, expected, cfg_identity)
    stages = acquisition.pop('targets')
    for stage, recorded in zip(stages, expected['stages'], strict=True):
        del stage['policy']
        stage['policy_sha256'] = recorded['policy_sha256']
    acquired = perf_counter()
    m = previous.Original(game, source['configured_rake'], np)
    require(len(m.totals) > 1 and m.cells == exported['raw_scalar_cells'], 'not the variable-total original game')
    late_score, early_score = m.score(late), m.score(early)
    for native_stage, f64 in zip(stages, (early_score, late_score), strict=True):
        score_matches_margin(m, f64, native_stage['metrics'])
    stop()
    hull = Hull(m, early, late, hero)
    geometry_ready = perf_counter()
    x, response, info = hull.fit()
    fitted = perf_counter()
    stop()
    policy, proof = hull.certificate(x, response)
    require(abs(proof['latest_sum_gain_bb'] - sum(late_score['gain_bb'])) < 2e-12,
            'exact original latest total differed from independent f64 traversal')
    require(abs(info['uncertified_solver_objective_bb'] - proof['upper_sum_gain_bb']) < FIT_TOL,
            'fitted Bellman epigraph differs from the decoded exact gains')
    checked = perf_counter()
    delivery = checked_delivery(m, native, cfg, cfg_identity, folder, policy)
    require(abs(sum(delivery['saved_f64']['gain_bb']) - proof['upper_sum_gain_bb']) < 2e-12,
            'decoded complete original-game replay differs from checked upper bound')
    stop()
    end = perf_counter()
    return {'cap_chips': CAPS[case], 'mixed_seat': hero, 'limits': limits, 'platform': platform.platform(),
            'versions': {'python': platform.python_version(), 'numpy': np.__version__, 'scipy': scipy.__version__},
            'sources': {'stock_revision': expected['stock_source'], 'bridge_sha256': previous.sha(bridge),
                        'config_sha256': previous.sha(cfg), 'game_json_sha256': previous.digest(game),
                        'compatibility_hash': cfg_identity, 'wave6_ledger_lf_sha256': WAVE6_SHA,
                        'wave6_capture_sha256': capture_sha,
                        'observed_original_wave6_bytes': capture_sha == expected['acquisition']['raw_stdout_sha256'],
                        'driver_lf_sha256': previous.source_hash(Path(__file__)),
                        'hull_lf_sha256': previous.source_hash(HERE / 'hull.py')},
            'geometry': {'nodes': len(m.nodes), 'hands_oop_ip': m.dims, 'payoff_totals_chips': m.totals,
                         'exact_normalizer_to_stock_relative_error': hull.mass_error},
            'fresh_stock_export': exported, 'fresh_paid_checkpoints': acquisition, 'stages': stages,
            'latest_f64': late_score, 'early_f64': early_score, 'lp_diagnostics_not_certificate': info,
            'certificate': proof, 'delivery': delivery,
            'timing_s': {'load_and_limits': loaded - START, 'auth': verified - loaded,
                         'fresh_export_and_acquisition': acquired - verified,
                         'exact_payoff_geometry': geometry_ready - acquired, 'lp_construct_and_fit': fitted - geometry_ready,
                         'exact_certificate_and_decode': checked - fitted, 'complete_native_delivery_and_crosscheck': end - checked,
                         'worker_to_checked_delivery': end - START}, 'python_peak_working_set_bytes': native.python_peak(),
            'max_native_peak_working_set_bytes': max(r['memory']['peak_working_set_bytes']
                                                     for r in (exported, acquisition, delivery['stock']))}


def recheck(capture, evidence, scratch):
    stop()
    previous.set_limits(4)
    from hull import Hull
    import numpy as np

    for case, seats in read(evidence).items():
        for seat, saved in seats.items():
            stop()
            _, _, game, source, _, _ = authenticate_inputs(case, capture)
            early, late = [entry['policy'] for entry in read(capture / case / 'acquire.stdout.json')['targets']]
            m = previous.Original(game, source['configured_rake'], np)
            h = Hull(m, early, late, int(seat))
            proof = saved['certificate']
            x = [proof['early_fractions_by_hand'][combo] for combo in m.game['combos'][int(seat)]]
            response = {int(i): v for i, v in proof['opposite_response_action_masses'].items()}
            policy, checked = h.certificate(x, response)
            require(read(scratch / case / seat / 'candidate.json')['policy'] == policy
                    and previous.digest(policy) == saved['delivery']['policy_rows_sha256']
                    and json.loads(json.dumps(checked, allow_nan=False)) == proof, 'stored certificate or decoded policy changed')
            print(case, seat, checked['status'], checked['lower_sum_gain_bb'], checked['upper_sum_gain_bb'], flush=True)


def supervise(case, hero, capture, folder):
    stop()
    folder.mkdir(parents=True)
    out, err = folder / 'worker.stdout.json', folder / 'worker.stderr'
    start = perf_counter()
    with out.open('xb') as stdout, err.open('xb') as stderr, subprocess.Popen(
        [sys.executable, '-B', __file__, '--worker', case, str(hero), str(capture), str(folder)], stdout=stdout, stderr=stderr,
    ) as child:
        try:
            while True:
                stop()
                require(perf_counter() - start < 120., 'seat job deadline')
                try:
                    child.wait(timeout=.004)
                    break
                except subprocess.TimeoutExpired:
                    continue
        except BaseException:
            if child.poll() is None:
                child.kill()  # Its noninherited Job Object handle closes, also killing any native descendants.
                child.wait()
            raise
    stop()
    require(child.returncode == 0, err.read_text(errors='replace'))
    value = read(out)
    value['timing_s']['paid_process_launch_through_receipt_after_exit'] = perf_counter() - start
    p = value['certificate']
    print(case, hero, p['status'], p['lower_sum_gain_bb'], p['upper_sum_gain_bb'], flush=True)
    return value


if __name__ == '__main__':
    stop()
    if sys.argv[1:2] == ['--worker']:
        case, hero, capture, folder = sys.argv[2:]
        print(json.dumps(trial(case, int(hero), Path(capture), Path(folder)), allow_nan=False))
    else:
        cli = argparse.ArgumentParser(description=__doc__)
        cli.add_argument('capture', type=Path)
        cli.add_argument('scratch', type=Path)
        cli.add_argument('evidence', type=Path)
        cli.add_argument('--recheck', action='store_true')
        args = cli.parse_args()
        if args.recheck:
            recheck(args.capture, args.evidence, args.scratch)
        else:
            import psutil
            psutil.Process().cpu_affinity([4])
            args.scratch.mkdir(parents=True, exist_ok=False)
            require(not args.evidence.exists(), 'evidence output already exists')
            report = {case: {hero: supervise(case, hero, args.capture, args.scratch / case / str(hero))
                             for hero in (0, 1)} for case in CAPS}
            stop()
            previous.emit(args.evidence, report)
