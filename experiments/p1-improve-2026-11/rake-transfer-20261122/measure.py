"""Windows diagnostic: apply archived river certificates to specified different rakes."""
import argparse
import os
from pathlib import Path
import sys
from time import perf_counter

START = perf_counter()
HERE = Path(__file__).resolve().parent
SUPPORT = HERE.with_name('river-rake-support-20261122')
sys.path.insert(0, str(SUPPORT))
import trial
from support import build, original_witness, require, solve_support

old = trial.previous
DONORS = ('capped', 'strong', 'showdown-cap')


def coordinates(game):
    # Only terminal utilities may change. Terminal provenance comes from its parent's
    # action and child index. Ordering of actions and of private hands is significant.
    return {**game, 'nodes': [None if set(n) == {'raw_chips'} else n for n in game['nodes']]}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('frozen', type=Path)
    p.add_argument('scratch', type=Path, help='new directory for target-bound trial inputs')
    p.add_argument('result', type=Path, help='new JSON file')
    p.add_argument('--cpu', type=int, default=4)
    a = p.parse_args()
    import psutil
    a.scratch.mkdir(parents=True, exist_ok=False)
    os.environ['RAYON_NUM_THREADS'] = '1'
    limits = old.set_limits(a.cpu)
    numeric = old.prior.numeric()
    np, _, sp, *_ = numeric
    archive = trial.read(SUPPORT / 'results-windows.json')
    certs = SUPPORT / 'certificates-windows.json'
    require(old.sha(certs) == archive['certificates_file_sha256'], 'changed donor certificates')
    donors = trial.read(certs)['first_certificate_by_case']
    bridge = (a.frozen / 'river_rake_certificate.exe').resolve(strict=True)
    require(old.sha(bridge) == archive['stock_source']['bridge_sha256'], 'wrong native bridge')
    rows, target_data = [], {}
    geometry = None
    for name in (*DONORS, 'near-cap', 'thin-call'):
        if (trial.ROOT / 'runs/p1-continuation/stop').exists():
            raise SystemExit('stop')
        folder = (a.frozen / name).resolve()
        record = archive['cases'][name]
        cfg, export = folder / 'stock.toml', folder / 'stock-export.json'
        require(old.sha(cfg) == record['inputs']['config_sha256'] and old.sha(export) == record['inputs']['stock_export_file_sha256'], 'changed frozen target')
        game = trial.read(export)
        coord = coordinates(game)
        if name == 'thin-call':
            require(coord != geometry, 'incompatible control unexpectedly eligible')
            continue
        if geometry is None:
            geometry = coord
        require(coord == geometry, f'incompatible coordinates: {name}')
        model = old.Original(game, old.CASES[name][1], np)
        seq, pays = build(model, np, sp, old.prior.SequenceForm)
        target_data[name] = cfg, model, seq, pays, record
    ready = perf_counter()
    for source in DONORS:
        donor = donors[source]
        ids = donor['allowed_sequences_by_seat']
        require(old.digest(ids) == donor['support_sha256'] and old.digest(donor['policy']) == donor['policy_rows_sha256'] and donor['compatibility_hash'] == archive['cases'][source]['inputs']['compatibility_hash'], 'changed donor rows or support')
        for target in ('near-cap', *DONORS):
            if target == source:
                continue
            if (trial.ROOT / 'runs/p1-continuation/stop').exists():
                raise SystemExit('stop')
            started = perf_counter()
            cfg, model, seq, pays, record = target_data[target]
            identity = record['inputs']['compatibility_hash']
            require(identity != donor['compatibility_hash'], 'not a different game')
            prefix = f'{source}-to-{target}'
            direct, native = old.replay(bridge, cfg, a.scratch / (prefix + '.json'), donor['policy'], model, identity)
            end_direct = perf_counter()
            known = next((r for r in record['attempts'] if r['allowed_sequences_by_seat'] == ids), None)
            if known is not None:
                refit = {'status': known['outcome'], 'historical_ordinal': known['ordinal']}
            else:
                masks = [np.zeros(n, dtype=bool) for n in seq.nseq]
                for mask, allowed in zip(masks, ids, strict=True):
                    mask[allowed] = True
                status, lps, witness = solve_support(seq.flow, seq.rhs, pays, masks, numeric)
                refit = {'status': status, 'split_lps': lps}
                if status == 'feasible':
                    policy, _, residuals = original_witness(seq, pays, masks, witness, model)
                    metrics, stock = old.replay(bridge, cfg, a.scratch / (prefix + '-refit.json'), policy, model, identity)
                    refit.update(status='certified', residuals=residuals, metrics=metrics, native=stock,
                                 witness={'target_identity': identity, 'policy': policy, 'realizations': [x.tolist() for x in witness[0]], 'duals': [x.tolist() for x in witness[1]]})
            rows.append({'source': source, 'target': target, 'source_identity': donor['compatibility_hash'], 'source_support_sha256': donor['support_sha256'], 'target_identity': identity, 'direct': direct, 'native': native, 'direct_seconds': end_direct - started, 'refit': refit, 'refit_seconds': perf_counter() - end_direct})
            print(prefix, direct['original_f64']['half_nashconv_pct_pot'], refit['status'], flush=True)
    old.emit(a.result, {'parent_support_manifest_sha256': old.sha(SUPPORT / 'results-windows.json'), 'donors_sha256': old.sha(certs), 'bridge_sha256': old.sha(bridge), 'geometry_sha256': old.digest(geometry), 'thin_call_rejected': True, 'limits': limits, 'setup_seconds': ready - START, 'seconds_through_panel_before_json_write': perf_counter() - START, 'parent_peak_working_set_bytes_excluding_children': psutil.Process().memory_info().peak_wset, 'pairs': rows})


if __name__ == '__main__':
    main()
