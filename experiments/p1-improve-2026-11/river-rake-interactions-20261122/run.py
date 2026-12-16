"""Test positive-affine zero-sum equivalence with exact normal-form rectangles."""
import argparse
from collections import Counter
from fractions import Fraction
import hashlib
from itertools import combinations
import json
import math
import os
from pathlib import Path
import platform
import struct
import subprocess
import sys
import tempfile

for env_name in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS',
                 'BLIS_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS', 'NUMEXPR_NUM_THREADS', 'RAYON_NUM_THREADS'):
    os.environ[env_name] = '1'

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.with_name('river-rake-certificate-20261122')
CASES = ('prior-flush', 'capped', 'near-cap', 'strong', 'showdown-cap', 'thin-call')
MENUS = ('check-call', 'check-fold', 'first-aggression', 'last-aggression', 'ace-first', 'pair-last',
         'suited-first', 'broadway-last')
NATIVE_PAIR = ('ace-first', 'pair-last')
F64_TOL_BB = 1e-10
NATIVE_TOL_BB = 5e-6
MAX_NODES = 128
MAX_CELLS = 500_000
SOURCE_REV = '4d15a79a628056db579bec0f926b005070a9b4da'
sys.path.insert(0, str(PRIOR))
from certificate import Original, check, digest


def sha(path, *, lf=False):
    data = path.read_bytes()
    return hashlib.sha256(data.replace(b'\r\n', b'\n') if lf else data).hexdigest()


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def pin_one_cpu(cpu):
    if sys.platform == 'linux':
        allowed = os.sched_getaffinity(0)
        chosen = max(allowed) if cpu is None else cpu
        check(chosen in allowed, f'CPU {chosen} outside allowed affinity')
        os.sched_setaffinity(0, {chosen})
        check(os.sched_getaffinity(0) == {chosen}, 'failed to pin one CPU')
        return chosen
    check(os.name == 'nt', 'one-CPU binding currently implemented for Linux and Windows')
    import ctypes as ct
    from ctypes import wintypes as win
    k = ct.WinDLL('kernel32', use_last_error=True)
    size = ct.c_size_t
    k.GetCurrentProcess.argtypes = []
    k.GetCurrentProcess.restype = win.HANDLE
    k.GetProcessAffinityMask.argtypes = [win.HANDLE, ct.POINTER(size), ct.POINTER(size)]
    k.GetProcessAffinityMask.restype = win.BOOL
    k.SetProcessAffinityMask.argtypes = [win.HANDLE, size]
    k.SetProcessAffinityMask.restype = win.BOOL
    process = k.GetCurrentProcess()
    active, system = size(), size()
    if not k.GetProcessAffinityMask(process, ct.byref(active), ct.byref(system)):
        raise ct.WinError(ct.get_last_error())
    chosen = active.value.bit_length() - 1 if cpu is None else cpu
    check(chosen >= 0 and (1 << chosen) & active.value, f'CPU {chosen} outside allowed affinity')
    if not k.SetProcessAffinityMask(process, 1 << chosen):
        raise ct.WinError(ct.get_last_error())
    return chosen


def policies(game):
    """One integer action per (public node, own hand, policy), never per private pair."""
    compiled = {}
    for i, node in enumerate(game['nodes']):
        if 'actor' not in node:
            continue
        actions = node['actions']
        check(len(actions) == len(node['children']) > 0 and len(actions) == len(set(actions)), 'bad action menu')
        aggression = [j for j, label in enumerate(actions) if label.startswith(('bet ', 'raise to '))]
        check(len(aggression) + sum(label in ('check', 'call', 'fold') for label in actions) == len(actions),
              'unsupported stock action')

        def passive(preferred, other):
            return next((actions.index(a) for a in (preferred, 'check', other) if a in actions), 0)

        call, fold = passive('call', 'fold'), passive('fold', 'call')
        first, last = (aggression[0], aggression[-1]) if aggression else (call, fold)
        hands = game['combos'][node['actor']]
        compiled[i] = (
            [call for _ in hands], [fold for _ in hands], [first for _ in hands], [last for _ in hands],
            [first if 'A' in (h[0], h[2]) else call for h in hands],
            [last if h[0] == h[2] else fold for h in hands],
            [aggression[0] if aggression and h[1] == h[3] else fold for h in hands],
            [aggression[-1] if aggression and h[0] in 'TJQKA' and h[2] in 'TJQKA' else call for h in hands],
        )
    return compiled


def f32_integer_weights(seat):
    # JSON numbers are the exact f64 promotions used by the stock basis bridge.
    # A dyadic common denominator per seat makes both weighted sums integer.
    check(all(math.isfinite(x) and 0 < x <= 1 and struct.unpack('!f', struct.pack('!f', x))[0] == x for x in seat),
          'stock weights must be positive f32 values promoted losslessly')
    ratios = [x.as_integer_ratio() for x in seat]
    denom = max(q for _, q in ratios)
    check(denom & (denom - 1) == 0, 'expected dyadic denominator')
    return [p * (denom // q) for p, q in ratios], denom


def stock_matrix(game, choices):
    nodes = game['nodes']
    hands = game['combos']
    dims = [len(seat) for seat in hands]
    terminals = len(nodes) - len(choices)
    check(len(nodes) <= MAX_NODES and terminals * math.prod(dims) * 2 <= MAX_CELLS, 'stock size cap exceeded')
    check(len(game['board']) == 5 and terminals > 0 and nodes[0]['actor'] == 0, 'invalid fixed river root')
    ((a, da), (b, db)) = map(f32_integer_weights, game['root_ranges'])
    sets = [[frozenset((h[:2], h[2:])) for h in seat] for seat in hands]
    pairs = [(i, j, i * dims[1] + j, w0 * w1) for i, (h0, w0) in enumerate(zip(sets[0], a, strict=True))
             for j, (h1, w1) in enumerate(zip(sets[1], b, strict=True)) if h0.isdisjoint(h1)]
    mass = sum(w for _, _, _, w in pairs)
    check(mass > 0, 'no compatible deal')
    exact_mass = Fraction(mass, da * db)
    stock_mass_error = abs(float(exact_mass) - game['normalizer'])
    check(stock_mass_error <= 1e-10 * float(exact_mass), 'wrong compatible deal mass')

    def expectation(row, col):
        total0, total1 = 0, 0
        for i, j, cell, w in pairs:
            k = 0
            while k in choices:
                node = nodes[k]
                action = choices[k][row][i] if node['actor'] == 0 else choices[k][col][j]
                k = node['children'][action]
            u0, u1 = nodes[k]['raw_chips']
            total0 += w * u0[cell]
            total1 += w * u1[cell]
        return [Fraction(total0, mass), Fraction(total1, mass)]

    crossed = [[expectation(row, col) for col in range(len(MENUS))] for row in range(len(MENUS))]
    return [[[profile[p] for profile in row] for row in crossed] for p in (0, 1)], {
        'compatible_private_pairs': len(pairs), 'total_private_pairs': math.prod(dims),
        'common_weight_denominators': [da, db], 'compatible_mass_integer_numerator_before_reducing': mass,
        'compatible_mass_exact': str(exact_mass), 'abs_compatible_mass_vs_stock_f64': stock_mass_error,
    }


def interaction(matrices, names):
    rows, cols = len(matrices[0]), len(matrices[0][0])
    check(len(matrices) == 2 and rows >= 2 and cols >= 2, 'expected two rectangular payoff matrices')
    counts = Counter()
    scales = {}
    first_impossible = None
    first_scale_conflict = None

    def delta(u, i, j, k, l):
        return u[i][k] - u[i][l] - u[j][k] + u[j][l]

    def witness(i, j, k, l, d0, d1, scale):
        return {'oop_policy_indices': [i, j], 'ip_policy_indices': [k, l],
                'oop_policies': [names[i], names[j]], 'ip_policies': [names[k], names[l]],
                'raw_payoff_matrix_by_seat': [[[str(u[r][c]) for c in (k, l)] for r in (i, j)] for u in matrices],
                'mixed_interaction_by_seat': [str(d0), str(d1)],
                'required_lambda_ip_over_oop': None if scale is None else str(scale)}

    for (i, j) in combinations(range(rows), 2):
        for (k, l) in combinations(range(cols), 2):
            d0, d1 = (delta(u, i, j, k, l) for u in matrices)
            if d0 == d1 == 0:
                counts['zero'] += 1
                continue
            scale = Fraction(-d0, d1) if d1 else None
            if scale is None or scale <= 0:
                counts['impossible'] += 1
                if first_impossible is None:
                    first_impossible = witness(i, j, k, l, d0, d1, scale)
                continue
            counts['positive'] += 1
            if scale not in scales:
                scales[scale] = witness(i, j, k, l, d0, d1, scale) if len(scales) < 2 else None
                if len(scales) == 2:
                    first_scale_conflict = list(scales.values())
    rejected = first_impossible is not None or first_scale_conflict is not None
    common = next(iter(scales)) if len(scales) == 1 and not rejected else None
    return {'status': 'refuted' if rejected else 'panel_consistent',
            'rectangles': math.comb(rows, 2) * math.comb(cols, 2),
            'counts': {key: counts[key] for key in ('zero', 'impossible', 'positive')},
            'distinct_positive_scales': len(scales), 'common_admissible_scale': None if common is None else str(common),
            'all_scales_admissible': not rejected and not scales,
            'first_impossible': first_impossible, 'first_incompatible_positive_scales': first_scale_conflict,
            'first_informative_if_consistent': scales.get(common)}


def profile_rows(game, choices, row, col):
    rows = []
    for i, menu_by_policy in choices.items():
        node = game['nodes'][i]
        selected = menu_by_policy[row if node['actor'] == 0 else col]
        p = [float(a == chosen) for a in range(len(node['actions'])) for chosen in selected]
        rows.append({'node': i, 'probabilities': p})
    return rows


def math_controls():
    z = [[1, -1], [-1, 1]]
    col, row = (0, 3), (0, 8)
    a = [[z[i][j] + col[j] for j in range(2)] for i in range(2)]
    b = [[-2 * z[i][j] + row[i] for j in range(2)] for i in range(2)]
    names = ('Heads', 'Tails')
    good = interaction([a, b], names)
    bad = interaction([z, z], names)
    check(good['status'] == 'panel_consistent' and good['common_admissible_scale'] == '1/2', 'wrong positive control scale')
    check(bad['status'] == 'refuted' and bad['first_impossible']['required_lambda_ip_over_oop'] == '-1',
          'wrong negative control classification')
    total = sorted({a[i][j] + b[i][j] for i in range(2) for j in range(2)})
    check(len(total) > 1, 'positive control is not varying-total')
    shifted0 = [[a[i][j] - col[j] for j in range(2)] for i in range(2)]
    shifted1 = [[Fraction(b[i][j] - row[i], 2) for j in range(2)] for i in range(2)]
    check(shifted0 == z and all(shifted0[i][j] == -shifted1[i][j] for i in range(2) for j in range(2)),
          'failed to recover original zero-sum game after opponent-only shifts')
    proxy = [[Fraction(a[i][j] - b[i][j], 2) for j in range(2)] for i in range(2)]
    check(shifted0[0][1] < shifted0[1][1] and proxy[0][1] > proxy[1][1], 'missing strict proxy preference reversal')
    good.update({'all_pure_strategies_included': True, 'total_values': total,
                 'p0_opponent_column_term_removed': col, 'p1_opponent_row_term_removed_before_scaling': row,
                 'correctly_shifted_oop': shifted0, 'correctly_shifted_ip': [[str(v) for v in r] for r in shifted1],
                 'unshifted_difference_proxy_oop': [[str(v) for v in r] for r in proxy],
                 'oop_preference_reversed_at_ip_index': 1})
    bad['all_pure_strategies_included'] = True
    return {'varying_total_equivalent': good, 'nonequivalent_same_sign': bad}


def verify_payoffs(game, choices, matrices, rake, stock_evidence, bridge, cfg, np):
    original = Original(game, rake, np)
    for key in ('raw_utility_sha256_by_seat', 'all_reported_totals_chips', 'pair_counts_block_oop_tie_ip'):
        check(original.report[key] == stock_evidence[key], f'mismatching prior audited {key}')
    scale = game['chip_scale']

    def exact_bb(row, col):
        return [float(matrices[p][row][col] / scale) + game['ev_offset_bb'][p] for p in (0, 1)]

    error = [0.0, 0.0]
    for row in range(len(MENUS)):
        for col in range(len(MENUS)):
            f64 = original.score(profile_rows(game, choices, row, col))['ev_bb']
            for p, (v, f) in enumerate(zip(exact_bb(row, col), f64, strict=True)):
                error[p] = max(error[p], abs(v - f))
    check(max(error) <= F64_TOL_BB, f'independent f64 expected utility disagreement: {error}')
    result = {'f64_profiles_compared': len(MENUS) ** 2, 'max_abs_error_exact_vs_original_f64_bb_by_seat': error}
    if bridge is not None:
        i, j = map(MENUS.index, NATIVE_PAIR)
        identity = stock_evidence['compatibility_hash']
        rows = profile_rows(game, choices, i, j)
        saved = {'compatibility_hash': identity, 'policy': rows}
        with tempfile.TemporaryDirectory(prefix='river-interactions-') as scratch:
            path = Path(scratch) / 'fixed.json'
            path.write_text(json.dumps(saved), encoding='utf-8')
            replay = json.loads(subprocess.check_output([bridge, 'score', cfg, path], timeout=30))
        check(replay['iterations'] == 0 and replay['compatibility_hash'] == identity and replay['policy'] == rows,
              'native did not replay the same policy/game at iteration zero')
        expected = exact_bb(i, j)
        native = replay['metrics']['ev_bb']
        delta = [abs(a - b) for a, b in zip(expected, native, strict=True)]
        check(max(delta) <= NATIVE_TOL_BB, f'native expected utility disagreement: {delta}')
        result['native'] = {'policies_oop_ip': NATIVE_PAIR, 'raw_exact_ev_chips': [str(matrices[p][i][j]) for p in (0, 1)],
                            'reported_exact_ev_bb_as_f64': expected, 'reported_native_ev_bb': native,
                            'abs_error_bb_by_seat': delta, 'iterations': 0, 'policy_sha256': digest(saved)}
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--scratch', type=Path, required=True, help='previous certificate Windows scratch directory')
    p.add_argument('--stock-bridge', type=Path, help='optional existing, hash-matched Windows stock bridge (no build)')
    p.add_argument('--results', type=Path, required=True, help='new JSON output path')
    p.add_argument('--cpu', type=int, help='allowed logical CPU; default highest available')
    args = p.parse_args()
    check(not args.results.exists(), 'refusing to overwrite results')
    cpu = pin_one_cpu(args.cpu)
    import numpy as np
    control = math_controls()
    evidence_path = PRIOR / 'results-windows.json'
    evidence = load(evidence_path)
    source = evidence['source']
    check(source['source_revision'] == SOURCE_REV and set(evidence['cases']) == set(CASES), 'wrong prior stock evidence')
    check(evidence['input_lf_sha256'][(PRIOR / 'certificate.py').relative_to(ROOT).as_posix()]
          == sha(PRIOR / 'certificate.py', lf=True), 'independent f64 verifier source differs')
    bridge = args.stock_bridge.resolve(strict=True) if args.stock_bridge is not None else None
    if bridge is not None:
        check(sha(bridge) == source['bridge_sha256'], 'wrong native bridge binary')
    cases = {}
    for case in CASES:
        cfg = args.scratch / case / 'stock.toml'
        export = args.scratch / case / 'stock-export.json'
        game = load(export)
        known = evidence['cases'][case]['game']
        check(digest(game) == known['export_sha256'] and sha(cfg) == known['config_sha256'], f'{case}: stock identity mismatch')
        choices = policies(game)
        matrices, chance = stock_matrix(game, choices)
        stats = interaction(matrices, MENUS)
        totals = sorted({a + b for row0, row1 in zip(*matrices, strict=True) for a, b in zip(row0, row1, strict=True)})
        if case in CASES[:2]:
            check(stats['status'] == 'panel_consistent' and stats['common_admissible_scale'] == '1' and len(totals) == 1,
                  f'{case}: constant-total positive control failed')
        crosscheck = verify_payoffs(game, choices, matrices, known['configured_rake'], known, bridge, cfg, np)
        cases[case] = {'interaction': stats, 'expected_payoff_unit': 'raw chips before seat EV offsets',
                       'expected_raw_sum_chips_min_max_on_panel': [str(totals[0]), str(totals[-1])],
                       'distinct_expected_raw_sums_on_panel': len(totals), 'chip_scale': game['chip_scale'],
                       'stock_ev_offsets_bb': game['ev_offset_bb'], 'board': game['board'],
                       'raw_scalar_cells_both_seats': known['raw_scalar_cells_both_seats'],
                       'stock_export_sha256': known['export_sha256'], 'stock_config_sha256': known['config_sha256'],
                       'stock_compatibility_hash': known['compatibility_hash'],
                       'stock_raw_utility_sha256_by_seat': known['raw_utility_sha256_by_seat'],
                       'stock_reported_terminal_totals_chips': known['all_reported_totals_chips'],
                       'chance': chance, 'full_exact_payoff_panel_sha256': digest([[[str(v) for v in r] for r in u] for u in matrices]),
                       'compiled_action_panel_sha256': digest(choices), 'crosscheck': crosscheck}
        print(f"{case}: {stats['status']}; {stats['counts']}; {stats['distinct_positive_scales']} distinct positive scales")
    result = {'cases': cases, 'synthetic': control, 'policy_order_both_seats': MENUS,
              'source': {'stock_revision': SOURCE_REV, 'stock_tree': source['source_tree'],
                         'prior_results_lf_sha256': sha(evidence_path, lf=True),
                         'prior_stock_archive_sha256': source['archive_sha256'],
                         'actual_native_bridge_sha256': sha(bridge) if bridge else None,
                         'actual_old_f64_verifier_lf_sha256': sha(PRIOR / 'certificate.py', lf=True),
                         'script_lf_sha256': sha(HERE / 'run.py', lf=True), 'protocol_lf_sha256': sha(HERE / 'protocol.md', lf=True)},
              'environment': {'platform': platform.platform(), 'python': sys.version, 'numpy': np.__version__,
                              'logical_cpu': cpu, 'numpy_and_native_worker_threads': 1, 'argv': [str(a) for a in sys.argv]},
              'tolerances_bb': {'exact_vs_independent_f64': F64_TOL_BB, 'exact_vs_native': NATIVE_TOL_BB}}
    with args.results.open('x', encoding='utf-8', newline='\n') as f:
        json.dump(result, f, separators=(',', ':'), allow_nan=False)
        f.write('\n')


if __name__ == '__main__':
    main()
