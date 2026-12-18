"""Bound gains for a single donor on a fixed integer-cap domain; Windows stock bridge."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter

from measure import SUPPORT, coordinates, old, require, trial

ENDS = ((300, 400), (301, 399))
CHECKS = (317, 378)
MARGIN = 2e-8


def worker(frozen, scratch):
    import psutil
    limits = old.set_limits(4)
    import numpy as np
    archive = trial.read(SUPPORT / 'results-windows.json')
    cfg = frozen / 'capped/stock.toml'
    certs = SUPPORT / 'certificates-windows.json'
    bridge = frozen / 'river_rake_certificate.exe'
    inputs = archive['cases']['capped']['inputs']
    require(old.sha(bridge) == archive['stock_source']['bridge_sha256'] and old.sha(cfg) == inputs['config_sha256'] and old.sha(certs) == archive['certificates_file_sha256'], 'wrong certificate, source config or native bridge')
    donor = trial.read(certs)['first_certificate_by_case']['capped']
    require(old.digest(donor['policy']) == donor['policy_rows_sha256'] and donor['compatibility_hash'] == inputs['compatibility_hash'], 'wrong source policy')
    original_export = frozen / 'capped/stock-export.json'
    require(old.sha(original_export) == inputs['stock_export_file_sha256'], 'wrong donor geometry')
    coord = coordinates(trial.read(original_export))
    scores, raw, audit = {}, {}, {}
    text = cfg.read_text(encoding='utf-8')
    marker = 'cap = "299c"'
    require(text.count(marker) == 1, 'wrong source cap')
    for c in (300, 400, 301, 399, *CHECKS):
        if (trial.ROOT / 'runs/p1-continuation/stop').exists():
            raise SystemExit('stop')
        conf = scratch / f'cap-{c}.toml'
        with conf.open('x', encoding='utf-8', newline='\n') as f:
            f.write(text.replace(marker, f'cap = "{c}c"'))
        exported = old.native(bridge, 'export', conf)
        game = exported.pop('game')
        require(coordinates(game) == coord, 'geometry changed')
        model = old.Original(game, {**old.CASES['capped'][1], 'cap_chips': c}, np)
        a, b = ENDS[c % 2]
        terminals = model.report['rake_oracle_terminals_node_action_matched_chips_rake_chips']
        thresholds = sorted({gross * 5 // 100 for _, _, gross, _ in terminals})
        require(not any(a < t < b for t in thresholds), 'non-affine withholding in this interval')
        if c in CHECKS:
            for t, chips in model.raw.items():
                require(np.array_equal((b-a)*chips, (b-c)*raw[a][t] + (c-a)*raw[b][t]), 'non-affine original utility cell')
        else:
            raw[c] = model.raw
        metrics, native = old.replay(bridge, conf, scratch / f'policy-{c}.json', donor['policy'], model, exported['compatibility_hash'])
        scores[c] = np.array(metrics['original_f64']['gain_bb'])
        audit[c] = {'export': exported, 'game': model.report, 'config_sha256': old.sha(conf), 'uncapped_withholding_chips': thresholds, 'metrics': metrics, 'native': native}
    bounds = []
    for c in range(300, 401):
        a, b = ENDS[c % 2]
        bound = ((b-c)*scores[a] + (c-a)*scores[b]) / (b-a) + MARGIN
        if c in CHECKS:
            require(np.all(scores[c] <= bound), 'original BR above parity envelope')
        bounds.append({'cap_chips': c, 'upper_gain_bb': bound.tolist(), 'upper_half_nashconv_pct_pot': float(bound.mean()*100 / coord['pot_bb'])})
    old.emit(scratch / 'panel.json', {'domain': [300, 400], 'limits': limits, 'policy_sha256': donor['policy_rows_sha256'], 'native_bridge_sha256': old.sha(bridge), 'geometry_sha256': old.digest(coord), 'checks': audit, 'numerical_gain_margin_bb': MARGIN, 'bounds': bounds, 'worker_peak_working_set_bytes_excluding_native': psutil.Process().memory_info().peak_wset})


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('frozen', type=Path)
    p.add_argument('scratch', type=Path)
    p.add_argument('result', type=Path)
    p.add_argument('--worker', action='store_true', help=argparse.SUPPRESS)
    args = p.parse_args()
    if args.worker:
        worker(args.frozen.resolve(strict=True), args.scratch.resolve(strict=True))
        return
    require(not args.result.exists(), 'result already exists')
    args.scratch.mkdir(parents=True, exist_ok=False)
    env = {**os.environ, **dict.fromkeys(('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS','RAYON_NUM_THREADS'), '1')}
    t = perf_counter()
    subprocess.run([sys.executable, '-B', *sys.argv, '--worker'], env=env, check=True, timeout=90)
    result = trial.read(args.scratch / 'panel.json')
    result['wall_through_worker_exit_and_readback_seconds'] = perf_counter() - t
    old.emit(args.result, result)
    for target in (0.1, 0.001):
        passed = [r['cap_chips'] for r in result['bounds'] if r['upper_half_nashconv_pct_pot'] <= target]
        print(target, len(passed), (min(passed), max(passed)) if passed else None)


if __name__ == '__main__':
    main()
