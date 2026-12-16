"""Replay the frozen 330-chip donor after reweighting an actual private hand."""
import argparse
import os
from pathlib import Path
import sys
from time import perf_counter

HERE = Path(__file__).resolve().parent
REPAIR = HERE.with_name('river-support-repair-20261122')
sys.path.insert(0, str(REPAIR))
from repair_trial import Native, authenticate, previous, read, require, stop


def panel(folder):
    start = perf_counter()
    frozen, old, bridge = authenticate()
    cfg = old / 'near-cap/stock.toml'
    original = old / 'near-cap/stock-export.json'
    record = read(REPAIR / 'results-windows.json')
    cert = REPAIR / 'certificates-windows.json'
    source = record['cases']['near-cap']['game']
    require(all(previous.sha(p) == h for p, h in [(cert, record['certificates_file_sha256']),
        (cfg, source['config_sha256']), (original, source['stock_export_file_sha256'])]), 'wrong donor inputs')
    donor = read(cert)['first_certificate_by_case']['near-cap']
    require(donor['compatibility_hash'] == source['compatibility_hash'] and
            previous.digest(donor['policy']) == donor['policy_rows_sha256'], 'wrong donor')
    game = read(original)
    combo = game['combos'][0][0]
    require(combo == '4h4d' and game['root_ranges'][0][0] == 0.5, 'fixture or combo order changed')
    template = cfg.read_bytes()
    token = b'4h4d:0.5,'
    require(template.count(token) == 1, 'expected one exact input weight')
    native = Native(bridge, folder)
    import numpy as np
    trials = []
    for q in (0.5, 0.75, 1.):
        stop()
        conf = folder / f'weight-{q}.toml'
        conf.write_bytes(template.replace(token, f'4h4d:{q * 0.5},'.encode()))
        exported = native.run(f'export-{q}', 'export', conf)
        g = exported.pop('game')
        expected = [row.copy() for row in game['root_ranges']]
        expected[0][0] *= q
        require(g['root_ranges'] == expected and all(g[k] == v for k, v in game.items()
                if k not in ('root_ranges', 'normalizer')), 'unexpected geometry or utility change')
        at = perf_counter()
        model = previous.Original(g, source['rake'], np)
        constructed = perf_counter()
        f64 = model.score(donor['policy'])
        scored = perf_counter()
        policy = folder / f'policy-{q}.json'
        previous.emit(policy, {'policy': donor['policy'], 'compatibility_hash': exported['compatibility_hash']})
        replay = native.run(f'score-{q}', 'score', conf, policy)
        require(replay['iterations'] == 0 and replay['compatibility_hash'] == exported['compatibility_hash'], 'wrong replay')
        model.crosscheck(model.score(replay.pop('policy')), replay['metrics'])
        model.crosscheck(f64, replay['metrics'])
        trials.append({'factor': q, 'weight': expected[0][0], 'mass': model.normalizer, 'f64': f64,
            'construct_seconds': constructed-at, 'score_seconds': scored-constructed, 'stock_export': exported,
            'stock_score': replay, 'config_sha256': previous.sha(conf)})
    lo, mid, hi = trials
    require(abs(mid['mass'] - (lo['mass'] + hi['mass'])/2) < 1e-10, 'nonaffine chance mass')
    def gains(t): return np.array(t['f64']['gain_bb'])
    chord = (lo['mass']*gains(lo) + hi['mass']*gains(hi))/(2*mid['mass'])
    require(np.all(gains(mid) <= chord + 1e-9), 'interior BR exceeds envelope')
    # The normalized chord is a convex combination of normalized endpoint gains.
    envelope = max(t['f64']['half_nashconv_pct_pot'] for t in (lo, hi)) + 100e-9/game['pot_bb']
    return {'method_protocol_lf_sha256': previous.source_hash(HERE/'protocol.md'),
            'driver_lf_sha256': previous.source_hash(Path(__file__)), 'stock_source': frozen['source']['source_revision'],
            'bridge_sha256': previous.sha(bridge), 'policy_sha256': donor['policy_rows_sha256'],
            'original_export_sha256': previous.sha(original), 'combo': combo, 'trials': trials,
            'interior_chord_bb': chord.tolist(), 'family_upper_pct_pot': envelope, 'family_passes': envelope <= 0.1,
            'elapsed_from_auth_to_checked_replay_seconds': perf_counter()-start, 'python_peak_bytes': native.python_peak()}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scratch', type=Path)
    parser.add_argument('output', type=Path)
    a = parser.parse_args()
    stop()
    for var in ('RAYON_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS'):
        os.environ[var] = '1'
    previous.set_limits(4)
    a.scratch.mkdir(parents=True, exist_ok=False)
    result = panel(a.scratch.resolve())
    previous.emit(a.output, result)
    print(result['combo'], result['interior_chord_bb'], result['family_upper_pct_pot'])
