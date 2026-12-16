"""Compare full responses with conservative response spans on the frozen paired river."""
import argparse
from collections import Counter
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
from statistics import median
import struct
import subprocess
import sys
from time import perf_counter

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
STOP = ROOT / 'runs/p1-continuation/stop'
CPU = 2
LIMIT = 512 * 1024**2
TARGET = 0.05
TOL_BB = 1e-10
NEAR_TIE_BB = 1e-12  # Diagnostic only; never used to certify agreement.
DONOR = 750
DONOR_REF = '1a1ea8de11ff58341e2ace225f1266aae75eb9c0e5090dc53b54d3dce13000b7'
CAPS = {'family': list(range(700, 801)), 'one': [DONOR]}
CELLS = {'family': [(700, 750), (750, 800), (701, 749), (751, 799)], 'one': [(750, 750)]}
BASE = HERE.parent.relative_to(ROOT).as_posix()
PROTOCOL = f'{BASE}/cap-vector-sweep-20261122/protocol.md'
HOLDOUT = f'{BASE}/cap-response-spans-20261122/README.md'
PRIOR = f'{BASE}/paired-cap-cost-20261122/results-windows.json'
FIXTURE = f'{BASE}/river-sequence-lp-20261122/paired.toml'
CERTIFICATE = f'{BASE}/river-rake-certificate-20261122/certificate.py'
STOCK = f'{BASE}/river-rake-certificate-20261122/results-windows.json'
BRIDGE = 'runs/p1-river-rake-certificate-win/river_rake_certificate.exe'
FROZEN = {
    PROTOCOL: '408e9ebac331ba8758d197c3e379337fd05664015b2d1e7a1a093cdfcefd00a1',
    HOLDOUT: '8c7d7594be2c4ee1ffcdca36ace16f98d2eb10914194d1dc23fa092ae6b5c3c3',
    PRIOR: 'b953a55e248a7a0288f57531501480b09df411ab182452e9eec638c474e17b7e',
    FIXTURE: '8c6bda4c1e9e7297afa7e3967eef4935a1e8567e1bbd8b2a7fe01a9fe61b4b86',
    CERTIFICATE: 'ae900bd575ea027a44571b1daa61b3cac03db8091f4c50ab673e8f89ae8d81ca',
    STOCK: '0408e5460b340c10b0fae7ef3b030bfc504bdd9dee76fdd26af3b13938542fc2',
    BRIDGE: 'c3513b64ffc0caffbe8ae90c6d0064ebdd503159e9baefb7030c0802351d3a31',
}
SCORE_FIELDS = ('ev_bb', 'br_bb', 'gain_bb')
THREADS = dict.fromkeys(('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'RAYON_NUM_THREADS'), '1')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def stop():
    if STOP.exists():
        raise InterruptedError(f'continuation stopped by {STOP}')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encoded(value):
    return json.dumps(value, separators=(',', ':'), allow_nan=False).encode()


def read(path):
    stop()
    return json.loads(path.read_bytes())


def write(path, value):
    stop()
    with path.open('xb') as f:
        f.write(encoded(value) + b'\n')


def relative(path):
    return Path(path).relative_to(ROOT).as_posix()


def artifact(path, raw=None):
    stop()
    data = path.read_bytes() if raw is None else raw
    return {'path': relative(path), 'bytes': len(data), 'sha256': sha(data)}


def profile_ref(rows):
    h = hashlib.sha256()
    for row in rows:
        probs = row['probabilities']
        h.update(struct.pack('<II', row['node'], len(probs)))
        h.update(struct.pack(f'<{len(probs)}f', *probs))
    return h.hexdigest()


def prepare_config(fixture, cap):
    menu = 'replace bet [50%, 125%] replace raise [a]'
    cash = 'kind = "cash"\n'
    require(fixture.count(menu) == fixture.count(cash) == 1, 'unexpected base menu or economics')
    rake = (f'\n[economics.rake]\nrate = 0.05\ncap = "{cap}c"\nwhen = "flop_dealt"\n'
            'rounding = "down"\nrounding_unit = "1c"\n')
    return fixture.replace(menu, 'replace bet [75%] replace raise [a]').replace(cash, cash + rake).encode()


def policy_arrays(np, game, policy):
    sizes = list(map(len, game['combos']))
    probs = {}
    for row in policy:
        i = row['node']
        require(0 <= i < len(game['nodes']) and i not in probs, 'invalid or repeated policy node')
        node = game['nodes'][i]
        p = np.asarray(row['probabilities'], dtype=np.float64).reshape(len(node['children']), sizes[node['actor']])
        sums = p.sum(axis=0)
        require(np.all(np.isfinite(p) & (p >= 0) & (p <= 1)) and np.all(abs(sums - 1) <= 2e-7),
                'invalid stock probability column')
        probs[i] = p / sums
    require(set(probs) == {i for i, n in enumerate(game['nodes']) if 'actor' in n}, 'incomplete supplied policy')
    return probs


class Profile:
    def __init__(self, np, game, policy):
        self.np = np
        self.nodes = game['nodes']
        self.probs = policy_arrays(np, game, policy)
        self.weights = tuple(np.asarray(w, dtype=np.float64) for w in game['root_ranges'])
        self.dimensions = tuple(map(len, self.weights))
        self.normalizer = game['normalizer']
        self.offsets = game['ev_offset_bb']

    def evaluate(self, payoff, *, witness=False, diagnostic=False):
        # One joint EV/BR traversal per seat. Opponent reach, not own reach,
        # follows the fixed policy even when a responder information set is off path.
        np = self.np
        ev, br, actions, ties, near = [], [], {}, [0, 0], {}
        for seat in (0, 1):
            def walk(i, reach):
                if i in payoff:
                    mat = payoff[i][seat]
                    value = (mat if seat == 0 else mat.T) @ reach
                    return value, value
                n = self.nodes[i]
                mine = n['actor'] == seat
                probs = self.probs[i]
                evs, brs = zip(*(walk(j, reach if mine else reach * p)
                                 for j, p in zip(n['children'], probs, strict=True)), strict=True)
                if not mine:
                    return sum(evs), sum(brs)
                alternatives = np.stack(brs)
                best = alternatives.max(axis=0)
                if witness:
                    actions[i] = alternatives.argmax(axis=0).tobytes()
                    ties[seat] += int(np.count_nonzero((alternatives == best).sum(axis=0) > 1))
                if diagnostic:
                    near[i] = ((best - alternatives <= NEAR_TIE_BB) *
                               (1 << np.arange(len(alternatives)))[:, None]).sum(axis=0)
                return (np.stack(evs) * probs).sum(axis=0), best

            e, b = walk(0, self.weights[1 - seat])
            ev.append(float(e @ self.weights[seat] / self.normalizer + self.offsets[seat]))
            br.append(float(b @ self.weights[seat] / self.normalizer + self.offsets[seat]))
        return ev + br, actions, ties, near


class Settlement:
    def __init__(self, np, game, dims):
        self.scale = game['chip_scale']
        self.leaves = {}
        base = game['nodes'][0]['contrib_chips']
        pot = game['pot_chips']
        nodes = game['nodes']
        hands = [[{c[:2], c[2:]} for c in side] for side in game['combos']]
        legal = np.asarray([[a.isdisjoint(b) for b in hands[1]] for a in hands[0]])
        for n in nodes:
            if 'actor' not in n:
                continue
            added = [a - b for a, b in zip(n['contrib_chips'], base, strict=True)]
            for child, action in zip(n['children'], n['actions'], strict=True):
                if 'raw_chips' not in nodes[child]:
                    continue
                matched = max(added) if action == 'call' else min(added)
                gross = pot + 2 * matched
                uncapped = gross * 5 // 100
                net = gross - min(uncapped, DONOR)
                raw = np.asarray(nodes[child]['raw_chips'], dtype=np.int64).reshape(2, *dims)
                oop = raw[0] + base[0] + matched
                win, lose = (oop == net) & legal, (oop == 0) & legal
                ties = legal & ~(win | lose)
                require(net > 2 and np.all(oop[ties] == (net + 1) // 2), 'unknown source terminal awards')
                self.leaves[child] = (raw, gross, uncapped, net, win, lose, ties)
        require(len(self.leaves) == 9 and sorted({l[2] for l in self.leaves.values()}) == [300, 750, 1900],
                'unexpected cap breakpoints')

    def chips(self, cap):
        for i, (raw, gross, uncapped, old, win, lose, ties) in self.leaves.items():
            net = gross - min(uncapped, cap)
            delta = net - old
            yield i, (raw[0] + delta * win + ((net + 1) // 2 - (old + 1) // 2) * ties,
                      raw[1] + delta * lose + (net // 2 - old // 2) * ties)

    def payoff(self, cap):
        return {i: (a / self.scale, b / self.scale) for i, (a, b) in self.chips(cap)}


def answer(cap, values, pot):
    ev, br = values[:2], values[2:]
    gains = [b - e for b, e in zip(br, ev, strict=True)]
    return {'cap_chips': cap, 'ev_bb': ev, 'br_bb': br, 'gain_bb': gains,
            'qualifies': sum(gains) * 50 / pot <= TARGET}


def deliver(np, scope, arm, source, expected_sha, output):
    begin = perf_counter()
    stop()
    raw = source.read_bytes()
    require(sha(raw) == expected_sha, 'changed supplied cap-750 artifact')
    supplied = json.loads(raw)
    game, policy = supplied['game'], supplied['policy']
    require(profile_ref(policy) == DONOR_REF, 'changed supplied cap-750 policy')
    profile = Profile(np, game, policy)
    settle = Settlement(np, game, profile.dimensions)
    prepared = perf_counter()
    memo, values, admitted, splits, adjacent = {}, {}, [], [], []
    ties = {}
    witness = arm == 'span' and scope == 'family'

    def sample(cap):
        if cap not in memo:
            stop()
            v, signature, counts, _ = profile.evaluate(settle.payoff(cap), witness=witness)
            memo[cap] = v, signature
            values[cap] = v
            if witness:
                ties[cap] = counts
        return memo[cap]

    def fill(lo, hi):
        low, left = sample(lo)
        high, right = sample(hi)
        if hi - lo <= 2:
            if left != right:
                adjacent.append([lo, hi])
            return
        if left == right:
            admitted.append([lo, hi])
            for cap in range(lo + 2, hi, 2):
                mix = (cap - lo) / (hi - lo)
                values[cap] = [(1 - mix) * a + mix * b for a, b in zip(low, high, strict=True)]
        else:
            mid = lo + 2 * ((hi - lo) // 4)
            splits.append([lo, hi, mid])
            fill(lo, mid)
            fill(mid, hi)

    if arm == 'span':
        for lo, hi in CELLS[scope]:
            fill(lo, hi)
    else:
        for cap in CAPS[scope]:
            sample(cap)
    evaluated = perf_counter()
    require(set(values) == set(CAPS[scope]), 'missing or unexpected target')
    pack = {'source_sha256': expected_sha, 'source_identity': supplied['compatibility_hash'],
            'policy': policy, 'threshold_pct_gross_pot': TARGET,
            'answers': [answer(c, values[c], game['pot_bb']) for c in CAPS[scope]]}
    write(output, pack)
    require(read(output) == pack, 'full decoded answer differs from materialized answer')
    done = perf_counter()
    return {'full_response_caps': sorted(memo), 'interpolated_caps': sorted(values.keys() - memo.keys()),
            'accepted_spans': admitted, 'midpoint_fallbacks': splits, 'adjacent_disagreements': adjacent,
            'tied_hand_infosets_by_sampled_cap': ties, 'stages_s': {'input_settlement': prepared - begin,
            'evaluate': evaluated - prepared, 'materialize_decode': done - evaluated}}


def process(argv, stdout, stderr):
    stop()
    with stdout.open('xb') as out, stderr.open('xb') as err:
        started = perf_counter()
        with subprocess.Popen(argv, cwd=ROOT, stdout=out, stderr=err) as proc:
            try:
                while True:
                    stop()
                    if perf_counter() - started > 60:
                        raise TimeoutError(argv)
                    try:
                        code = proc.wait(timeout=.05)
                    except subprocess.TimeoutExpired:
                        continue
                    elapsed = perf_counter() - started
                    break
                require(code == 0, f'{argv} failed ({code}): {stderr.read_text(errors="replace")}')
                peak_bytes = process_peak(int(proc._handle))
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
    stop()
    return elapsed, peak_bytes


def process_peak(handle):
    import ctypes as c
    from ctypes import wintypes as w

    class Counters(c.Structure):
        _fields_ = [('cb', w.DWORD), ('faults', w.DWORD), ('peak_wset', c.c_size_t),
                    ('other', c.c_size_t * 7)]

    counters = Counters(cb=c.sizeof(Counters))
    query = c.WinDLL('kernel32', use_last_error=True).K32GetProcessMemoryInfo
    query.argtypes = [w.HANDLE, c.POINTER(Counters), w.DWORD]
    query.restype = w.BOOL
    require(query(handle, c.byref(counters), counters.cb) and 0 < counters.peak_wset <= LIMIT,
            'Windows process high-water counter unavailable or above 512 MiB')
    return counters.peak_wset


def stage(scratch):
    stop()
    hashes = {}
    for rel, expected in FROZEN.items():
        info = artifact(ROOT / rel)
        require(info['sha256'] == expected, f'changed frozen input {rel}')
        hashes[rel] = info
    prior, stock = read(ROOT / PRIOR), read(ROOT / STOCK)
    archive = prior['compact_policy_archive']
    archive_path = ROOT / archive['path']
    info = artifact(archive_path)
    require(info['sha256'] == archive['sha256'] and info['bytes'] == archive['bytes'], 'changed archived policy file')
    hashes[archive['path']] = info
    stop()
    with gzip.open(archive_path) as f:
        saved = json.load(f)
    refs = {r['proof_panel']['donor']['policy_ref'] for r in prior['timing']['trials'] if r['mode'] == 'certificate'}
    require(refs == {DONOR_REF} and profile_ref(saved['policies'][DONOR_REF]) == DONOR_REF, 'ambiguous or changed archived donor')
    require(stock['source']['bridge_sha256'] == hashes[BRIDGE]['sha256'], 'archived stock bridge hash mismatch')
    stop()
    (scratch / 'stock').mkdir()
    fixture = (ROOT / FIXTURE).read_text(encoding='utf-8')
    by_cap = prior['independent_audit']['by_cap']
    evidence, games = {}, {}
    for c in CAPS['family']:
        stop()
        config, output, stderr = (scratch / 'stock' / f'{c}.{suffix}' for suffix in ('toml', 'json', 'stderr'))
        data = prepare_config(fixture, c)
        frozen = by_cap[str(c)]
        require(sha(data) == frozen['input']['config_sha256'], f'changed cap-{c} configuration')
        with config.open('xb') as f:
            f.write(data)
        argv = [BRIDGE, 'export', relative(config)]
        _, _ = process(argv, output, stderr)
        exported = read(output)
        g = exported['game']
        digest = sha(encoded(g))
        require(exported['compatibility_hash'] == frozen['input']['compatibility_hash'] and
                digest == frozen['export_content_sha256'], f'changed stock export at cap {c}')
        geometry = {**g, 'nodes': [{'terminal': True} if 'raw_chips' in n else n for n in g['nodes']]}
        require(all(geometry[k] == v for k, v in saved['geometry'].items()), f'changed stock geometry at cap {c}')
        games[c] = g
        evidence[c] = {'config': artifact(config, data), 'stock_export': artifact(output),
                       'stock_export_content_sha256': digest, 'compatibility_hash': exported['compatibility_hash']}
    source = scratch / 'supplied.json'
    write(source, {'game': games[DONOR], 'policy': saved['policies'][DONOR_REF],
                   'compatibility_hash': evidence[DONOR]['compatibility_hash']})
    return source, games, {'frozen_inputs': hashes, 'stock_source': stock['source'], 'by_cap': evidence,
                           'supplied': artifact(source), 'policy_sha256_f32_layout': DONOR_REF,
                           'policy_sha256_canonical_json': sha(encoded(saved['policies'][DONOR_REF]))}


def audit(np, source, games, provenance):
    sys.path.insert(0, str((ROOT / CERTIFICATE).parent))
    from certificate import Original

    record = read(source)
    game, policy = record['game'], record['policy']
    profile = Profile(np, game, policy)
    settle = Settlement(np, game, profile.dimensions)
    expected, raw, choices, near, ties = {}, {}, {}, {}, {}
    clip, cells = {}, 0
    for c, g in games.items():
        stop()
        model = Original(g, {'percent': 5, 'when': 'flop_dealt', 'cap_chips': c}, np)
        for t, reconstructed in settle.chips(c):
            require(np.array_equal(reconstructed, model.raw[t]), f'wrong donor-based original payoff at {c}/{t}')
            cells += model.raw[t].size
        provenance['by_cap'][c]['stock_utility_sha256_by_seat'] = model.report['raw_utility_sha256_by_seat']
        clip[c] = {t: (action, gross, rake) for t, action, gross, rake in
                   model.report['rake_oracle_terminals_node_action_matched_chips_rake_chips']}
        raw[c] = model.raw
        score = model.score(policy)
        expected[c] = {'cap_chips': c, **{k: score[k] for k in SCORE_FIELDS},
                       'qualifies': score['half_nashconv_pct_pot'] <= TARGET}
        _, choices[c], ties[c], near[c] = profile.evaluate(model.bb, witness=True, diagnostic=True)
    require(model.dims == (25, 27) and model.report['board'] == ['Qd', 'Qs', '9c', '9h', '4d'] and
            model.report['pair_counts_block_oop_tie_ip'][2] == 44 and len(model.nodes) == 15 and model.pot == 6,
            'changed weighted river')
    for t in (6, 11):
        require([clip[c][t] for c in (749, 750, 751)] == [('call', 15000, r) for r in (749, 750, 750)],
                f'missing 75% bet-call kink at node {t}')
    affine, changes = 0, []
    for lo, hi in CELLS['family']:
        stop()
        for c in range(lo + 2, hi + 1, 2):
            stop()
            if c < hi:
                for t, val in raw[c].items():
                    require(np.array_equal((hi - lo) * val, (hi - c) * raw[lo][t] + (c - lo) * raw[hi][t]),
                            f'non-affine original stock payoff at {c}/{t}')
                    affine += val.size
            if choices[c - 2] != choices[c]:
                by_seat, distinct_by_seat = [0, 0], [0, 0]
                for node, first in choices[c - 2].items():
                    p = game['nodes'][node]['actor']
                    by_seat[p] += int(np.count_nonzero(np.frombuffer(first, dtype=np.intp) !=
                                                      np.frombuffer(choices[c][node], dtype=np.intp)))
                    distinct_by_seat[p] += int(np.count_nonzero((near[c - 2][node] & near[c][node]) == 0))
                changes.append({'caps': [c - 2, c], 'argmax_changes_oop_ip': by_seat,
                                'disjoint_near_optimal_actions_oop_ip': distinct_by_seat})
    return expected, {'stock_integer_scalar_cells_checked': cells, 'affine_integer_interior_cells_checked': affine,
                      'stock_fold_showdown_summary': model.report,
                      'kink_terminals_at_749_750_751': {c: {t: clip[c][t] for t in (6, 11)} for c in (749, 750, 751)},
                      'f64_tied_hand_infosets_oop_ip_by_cap': ties, 'near_tie_diagnostic_band_bb': NEAR_TIE_BB,
                      'adjacent_same_cell_action_changes': changes}


def bench(scratch, source, provenance, reference):
    policy = read(source)['policy']
    result = {}
    for scope in CAPS:
        trials = []
        for idx in range(4):
            stop()
            order = ('direct', 'span') if idx % 2 == 0 else ('span', 'direct')
            pairs = {}
            for arm in order:
                stop()
                name = scratch / f'{scope}-{idx}-{arm}'
                out, log, err = (name.with_suffix(f'.{suffix}') for suffix in ('json', 'receipt', 'stderr'))
                argv = [sys.executable, '-B', relative(Path(__file__).resolve()), '--child', scope, arm,
                        relative(source), provenance['supplied']['sha256'], relative(out)]
                wall, peak = process(argv, log, err)
                pack = read(out)
                require(pack['policy'] == policy and pack['source_sha256'] == provenance['supplied']['sha256'] and
                        pack['source_identity'] == provenance['by_cap'][DONOR]['compatibility_hash'] and
                        pack['threshold_pct_gross_pot'] == TARGET, 'wrong serialized donor or threshold')
                require([row['cap_chips'] for row in pack['answers']] == CAPS[scope], 'wrong target order')
                errors = Counter()
                for row in pack['answers']:
                    c = row['cap_chips']
                    ref = reference[c]
                    for field in SCORE_FIELDS:
                        for seat, (a, b) in enumerate(zip(row[field], ref[field], strict=True)):
                            delta = abs(a - b)
                            require(delta <= TOL_BB, f'{scope}/{idx}/{arm}/{c}/{field}/{seat}: {delta} BB')
                            key = f'{field}_{seat}'
                            errors[key] = max(delta, errors[key])
                    require(row['qualifies'] == ref['qualifies'], f'wrong classification at cap {c}')
                pairs[arm] = {**read(log), 'argv': argv, 'wall_s': wall, 'peak_working_set_bytes': peak,
                              'max_absolute_stock_error_bb': errors, 'answer': artifact(out), 'receipt': artifact(log)}
            trials.append({'warmup': idx == 0, 'order': order, **pairs})
        measured = trials[1:]
        walls = [r['span']['wall_s'] / r['direct']['wall_s'] for r in measured]
        peaks = [r['span']['peak_working_set_bytes'] / r['direct']['peak_working_set_bytes'] for r in measured]
        ratio_of_peaks = (max(r['span']['peak_working_set_bytes'] for r in measured) /
                          max(r['direct']['peak_working_set_bytes'] for r in measured))
        result[scope] = {'trials': trials, 'paired_median_wall_ratio': median(walls), 'paired_wall_ratios': walls,
                         'max_paired_peak_ratio': max(peaks), 'paired_peak_ratios': peaks,
                         'ratio_of_measured_peak_maxima': ratio_of_peaks,
                         'passed': median(walls) <= .90 and max(peaks) <= 1.10}
    return result


def main():
    stop()
    os.environ.update(THREADS)
    import psutil

    if len(sys.argv) > 1 and sys.argv[1] == '--child':
        _, _, scope, arm, source, expected, output = sys.argv
        require(psutil.Process().cpu_affinity() == [CPU], 'child did not inherit CPU 2')
        require(scope in CAPS and arm in ('direct', 'span'), 'unknown scope or arm')
        stop()
        import numpy as np
        print(encoded(deliver(np, scope, arm, Path(source), expected, Path(output))).decode())
        return

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scratch', type=Path)
    parser.add_argument('result', type=Path)
    args = parser.parse_args()
    scratch, result = args.scratch.resolve(), args.result.resolve()
    require(scratch.parent == ROOT / 'runs' and scratch.name.startswith('p1-wave8-sol') and
            result.parent == HERE and not result.exists(), 'use new owned scratch and evidence paths')
    stop()
    psutil.Process().cpu_affinity([CPU])
    require(psutil.Process().cpu_affinity() == [CPU], 'parent not pinned to CPU 2')
    stop()
    import numpy as np

    source_paths = [relative(HERE / 'spans.py'), *(p for p in FROZEN if not p.startswith('runs/'))]
    stop()
    head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    stop()
    source_status = subprocess.check_output(['git', 'status', '--porcelain', '--', *source_paths], cwd=ROOT, text=True)
    stop()
    before = perf_counter()
    scratch.mkdir(exist_ok=False)
    source, games, provenance = stage(scratch)
    staged = perf_counter()
    reference, checked = audit(np, source, games, provenance)
    audited = perf_counter()
    print(f'Archived stock exports and independent scoring checked at all {len(reference)} caps', flush=True)
    results = bench(scratch, source, provenance, reference)
    stop()
    details = {
        'protocol_start': '90e79271', 'checkout_head_at_launch': head, 'scoped_source_status_at_launch': source_status,
        'driver': artifact(HERE / 'spans.py'), 'invocation': [sys.executable, '-B', *sys.argv],
        'stock_export_command_template': [BRIDGE, 'export', f'{relative(scratch)}/stock/{{cap}}.toml'],
        'environment': {'os': platform.platform(), 'cpu': platform.processor(), 'logical_cpus': psutil.cpu_count(),
                        'affinity': [CPU], 'physical_ram_bytes': psutil.virtual_memory().total,
                        'python': sys.version, 'python_binary': {'path': sys.executable, 'sha256': sha(Path(sys.executable).read_bytes())},
                        'numpy': np.__version__, 'psutil': psutil.__version__, 'thread_environment': THREADS},
        'gross_pot_bb': games[DONOR]['pot_bb'], 'threshold_pct_gross_pot': TARGET, 'stock_tolerance_bb': TOL_BB,
        'parity_intervals': CELLS, 'stage_s_outside_both_arms': staged - before,
        'audit_s_outside_both_arms': audited - staged,
        'timing_start': 'before Popen; stop after child exits following complete child serialization and structured readback',
        'peak': 'K32GetProcessMemoryInfo.PeakWorkingSetSize on retained child process handle after exit',
        'provenance': provenance, 'stock_audit': checked, 'independent_full_answers': reference, 'scopes': results,
    }
    write(result, details)
    for scope, r in results.items():
        print(scope, {k: r[k] for k in ('passed', 'paired_median_wall_ratio', 'max_paired_peak_ratio')})


if __name__ == '__main__':
    main()
