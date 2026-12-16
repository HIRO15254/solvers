"""Fit or verify one free seat in the two frozen original raked river games."""
import argparse
from fractions import Fraction as F
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from time import perf_counter
from warnings import catch_warnings, filterwarnings

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
ROOT = BASE.parents[1]
FROZEN = BASE / 'continuous-hull-20261122/inputs'
CAPS = {'near-cap': 330, 'strong': 1500}
SOURCE = BASE / 'raked-cross-time-20261122/results-windows.json'
SOURCE_SHA = 'c5dd2941ab46342186618ccc10057bc5a957c535779f84e4320f75c28000c781'
STOP = ROOT / 'runs/p1-continuation/stop'
sys.path.insert(0, str(BASE / 'river-rake-certificate-20261122'))
from certificate import Original, check, digest


def stop():
    if STOP.exists():
        raise InterruptedError(f'stopped by {STOP}')


def read(path):
    return json.loads(path.read_bytes())


def emit(path, value):
    with path.open('x', encoding='utf8', newline='\n') as out:
        json.dump(value, out, separators=(',', ':'), allow_nan=False)
        out.write('\n')


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def ratio(value):
    return [value.numerator, value.denominator]


def dot(a, b):
    return sum((x * y for x, y in zip(a, b, strict=True) if x and y), F(0))


def to_rows(policy):
    return [{'node': i, 'probabilities': [float(p) for row in actions for p in row]}
            for i, actions in sorted(policy.items())]


def by_node(rows):
    return {row['node']: row for row in rows}


class Game:
    def __init__(self, case, inputs):
        stop()
        import numpy as np
        check(sha256(SOURCE.read_bytes().replace(b'\r\n', b'\n')).hexdigest() == SOURCE_SHA,
              'frozen DCFR ledger changed')
        self.source = source = read(SOURCE)[case]
        game = read(inputs / 'stock-export.json')
        acquisition = read(inputs / 'acquire.stdout.json')
        self.game_hash = digest(game)
        self.identity = self.source['acquisition']['compatibility_hash']
        check(self.game_hash == source['source_game_sha256'] and acquisition['compatibility_hash'] == self.identity,
              'wrong frozen game or checkpoint identity')
        self.model = m = Original(game, {'cap_chips': CAPS[case], 'percent': 5, 'when': 'flop_dealt'}, np)
        check(m.cells == acquisition['raw_scalar_cells'] == source['acquisition']['raw_scalar_cells']
              and len(m.totals) > 1, 'not the frozen variable-total game')
        for expected, actual in zip(source['stages'], acquisition['targets'], strict=True):
            check(actual['hit_native_stop'] and all(expected[k] == actual[k] for k in ('iterations', 'target_pct_pot', 'metrics'))
                  and digest(actual['policy']) == expected['policy_sha256'], 'changed frozen DCFR trajectory')
        self.latest_rows = acquisition['targets'][-1]['policy']
        self.nodes, self.dims = m.nodes, m.dims
        self.weights = tuple(tuple(map(F, w)) for w in game['root_ranges'])
        cards = [[{c[:2], c[2:]} for c in handlist] for handlist in game['combos']]
        self.mass = sum(self.weights[0][h] * self.weights[1][k] for h, a in enumerate(cards[0])
                        for k, b in enumerate(cards[1]) if a.isdisjoint(b))
        check(self.mass > 0 and abs(float(self.mass) / m.normalizer - 1) < 1e-10, 'compatible mass mismatch')
        self.unit = self.mass * m.scale
        self.offset = [F(c, m.scale) for c in self.nodes[0]['contrib_chips']]
        self.raw = {i: (a[0].tolist(), a[1].T.tolist()) for i, a in m.raw.items()}
        m.columns(self.latest_rows)
        self.latest, _ = self.behavior(self.latest_rows)

    def behavior(self, rows, seat=None, fallback=None):
        """Interpret finite positive sibling masses as exact binary rationals, then normalize."""
        inds = [i for i, n in enumerate(self.nodes) if 'actor' in n and (seat is None or n['actor'] == seat)]
        entries = by_node(rows)
        check(len(rows) == len(entries) and entries.keys() == set(inds), 'incomplete or duplicate infosets')
        policy, zeros = {}, 0
        for i in inds:
            n = self.nodes[i]
            width, count = self.dims[n['actor']], len(n['children'])
            data = tuple(map(F, entries[i]['probabilities']))
            check(len(data) == width * count and min(data) >= 0, 'invalid action masses')
            columns = []
            for hand in range(width):
                weights = data[hand::width]
                total = sum(weights)
                if total:
                    columns.append(tuple(p / total for p in weights))
                else:
                    check(fallback is not None, 'missing zero-mass fallback')
                    zeros += 1
                    columns.append(tuple(action[hand] for action in fallback[i]))
            policy[i] = tuple(zip(*columns, strict=True))
        return policy, zeros

    def flows(self, policy, seat, weighted=True):
        paths = {}
        def walk(i, parent):
            n = self.nodes[i]
            paths[i] = parent
            if 'actor' not in n:
                return
            if n['actor'] == seat:
                child = [tuple(a * r for a, r in zip(p, parent, strict=True)) for p in policy[i]]
                check(tuple(map(sum, zip(*child, strict=True))) == parent and all(min(v) >= 0 for v in child),
                      'infeasible exact own flow')
            else:
                child = [parent] * len(n['children'])
            for j, v in zip(n['children'], child, strict=True):
                walk(j, v)
        walk(0, self.weights[seat] if weighted else (F(1),) * self.dims[seat])
        check(len(paths) == len(self.nodes), 'incomplete public traversal')
        return paths

    def response(self, leaves, seat, optimize):
        def walk(i):
            if i in leaves:
                return leaves[i]
            n = self.nodes[i]
            cols = zip(*(walk(j) for j in n['children']), strict=True)
            return tuple(map(optimize if n['actor'] == seat else sum, cols))
        return dot(self.weights[seat], walk(0))

    def scores(self, policy):
        reaches = [self.flows(policy, p) for p in (0, 1)]
        values = {k: [] for k in ('ev_bb', 'br_bb', 'gain_bb')}
        for p in (0, 1):
            leaves = {i: tuple(dot(row, reaches[1-p][i]) for row in a[p]) for i, a in self.raw.items()}
            ev = sum(dot(v, reaches[p][i]) for i, v in leaves.items())
            br = self.response(leaves, p, max)
            check(br >= ev, 'exact unrestricted BR below profile EV')
            values['ev_bb'].append(ev / self.unit + self.offset[p])
            values['br_bb'].append(br / self.unit + self.offset[p])
            values['gain_bb'].append((br - ev) / self.unit)
        values['half_nashconv_pct_pot'] = sum(values['gain_bb']) * 50 / F(self.model.game['pot_bb'])
        return values

    def lower(self, hero, witness, hero_br):
        """Minimize the feasible response's affine plane without LP columns, rows, or marginals."""
        opp = 1-hero
        fixed = self.flows(self.latest, opp)
        replied = self.flows(witness, opp)
        leaves = {}
        for i, a in self.raw.items():
            # Orient both utilities by the minimizing seat's own hand.
            b = zip(*a[opp], strict=True)
            leaves[i] = tuple(dot(v, replied[i]) - dot(tuple(x + y for x, y in zip(u, v, strict=True)), fixed[i])
                              for u, v in zip(a[hero], b, strict=True))
        # A deterministic minimizing plan realizes the dynamic-programming answer exactly.
        actions = {}
        def walk(i):
            if i in leaves:
                return leaves[i]
            n = self.nodes[i]
            cols = tuple(zip(*(walk(j) for j in n['children']), strict=True))
            if n['actor'] == opp:
                return tuple(map(sum, cols))
            choices = [min(range(len(c)), key=c.__getitem__) for c in cols]
            actions[i] = tuple(tuple(F(a == c) for c in choices) for a in range(len(n['children'])))
            return tuple(c[k] for c, k in zip(cols, choices, strict=True))
        minimum = dot(self.weights[hero], walk(0))
        reaches = self.flows(actions, hero)
        check(minimum == sum(dot(v, reaches[i]) for i, v in leaves.items()), 'exact minimum plan value mismatch')
        return (hero_br + minimum) / self.unit, leaves


def fit_lp(g, hero):
    import numpy as np
    import scipy
    from scipy.optimize import OptimizeWarning, linprog
    from scipy.sparse import coo_matrix

    at = perf_counter()
    opp = 1-hero
    h, k = g.dims[hero], g.dims[opp]
    blocks, last = {}, {}
    count = 0
    def visit(i, parent):
        nonlocal count
        last[i] = parent
        n = g.nodes[i]
        if n.get('actor') == hero:
            ids = list(range(count, count + h * len(n['children']), h))
            count += h * len(ids)
            blocks[i] = ids
        else:
            ids = [parent] * len(n.get('children', ()))
        for j, seq in zip(n.get('children', ()), ids, strict=True):
            visit(j, seq)
    visit(0, None)

    width = count + len(g.nodes) * k
    objective = np.zeros(width)
    objective[count:count + k] = [w / g.mass for w in g.weights[opp]]
    x_weight = np.array(g.weights[hero], dtype=float) / g.model.scale
    fixed = g.flows(g.latest, opp)
    eq, ub, rhs, branches = [], [], [], {}
    for i, ids in blocks.items():
        parent = last[i]
        for hand in range(h):
            r = len(rhs)
            eq.extend((r, s + hand, 1.) for s in ids)
            if parent is not None:
                eq.append((r, parent + hand, -1.))
            rhs.append(float(parent is None))

    for i, n in enumerate(g.nodes):
        row = len(ub)
        slot = count + i * k
        if i in g.raw:
            seq = last[i]
            check(seq is not None, 'terminal without a free-seat action')
            raw = g.model.raw[i]
            totals = raw[0] + raw[1]
            if hero == 1:
                totals = totals.T
            objective[seq:seq+h] -= (totals @ np.array(fixed[i], dtype=float)) * x_weight / float(g.mass)
            a = raw[opp] if opp == 0 else raw[opp].T
            for hand in range(k):
                r = row + hand
                ub.append([(r, slot + hand, -1.), *[(r, seq + j, v * x_weight[j])
                           for j, v in enumerate(a[hand]) if v]])
        else:
            children = n['children']
            groups = [(j,) for j in children] if n['actor'] == opp else [children]
            if n['actor'] == opp:
                branches[i] = list(range(row, row + len(children) * k, k))
            for group in groups:
                for hand in range(k):
                    r = len(ub)
                    ub.append([(r, slot + hand, -1.), *[(r, count + j*k + hand, 1.) for j in group]])

    def sparse(entries, rows):
        r, c, values = zip(*entries, strict=True)
        return coo_matrix((values, (r, c)), shape=(rows, width)).tocsc()
    ae = sparse(eq, len(rhs))
    au = sparse((e for row in ub for e in row), len(ub))
    setup = perf_counter() - at
    stop()
    at = perf_counter()
    with catch_warnings():
        filterwarnings('ignore', category=OptimizeWarning, message=r'Unrecognized options detected: .*threads.*')
        sol = linprog(objective, A_ub=au, b_ub=np.zeros(len(ub)), A_eq=ae, b_eq=rhs,
                      bounds=[(0, None)] * count + [(None, None)] * (width - count), method='highs-ds',
                      options={'threads': 1, 'time_limit': 30., 'primal_feasibility_tolerance': 1e-10,
                               'dual_feasibility_tolerance': 1e-10})
    elapsed = perf_counter() - at
    stop()
    check(sol.success and np.all(np.isfinite(sol.x)), f'LP did not return a usable proposal: {sol.message}')
    dual = -sol.ineqlin.marginals
    check(np.all(np.isfinite(dual)), 'nonfinite dual action masses')
    dual_errors = []
    def visit_dual(i, incoming):
        n = g.nodes[i]
        if n.get('actor') == opp:
            groups = [dual[j:j+k] for j in branches[i]]
            dual_errors.append(float(np.max(np.abs(sum(groups) - incoming))))
            for j, mass in zip(n['children'], groups, strict=True):
                visit_dual(j, mass)
        else:
            for j in n.get('children', ()):
                visit_dual(j, incoming)
    visit_dual(0, objective[count:count+k])
    def masses(indices, source, size):
        return [{'node': i, 'probabilities': [max(0., float(v)) for j in js for v in source[j:j+size]]}
                for i, js in sorted(indices.items())]
    return {'primal_action_masses': masses(blocks, sol.x, h), 'dual_action_masses': masses(branches, dual, k)}, {
        'variables': width, 'free_realization_variables': count, 'flow_equalities': len(rhs),
        'bellman_inequalities': len(ub), 'nonzeros': ae.nnz + au.nnz, 'simplex_iterations': sol.nit,
        'max_flow_residual': float(np.max(np.abs(ae @ sol.x - rhs))),
        'max_epigraph_violation': max(0., float(np.max(au @ sol.x))),
        'max_negative_own_mass': max(0., float(-min(sol.x[:count]))),
        'max_negative_dual_mass': max(0., float(-min(dual))),
        'max_dual_action_flow_residual': max(dual_errors),
        'objective_without_constant_bb': float(sol.fun), 'scipy': scipy.__version__,
        'setup_seconds': setup, 'solve_seconds': elapsed,
    }


def decode(g, hero, proposal):
    own, zeros = g.behavior(proposal['primal_action_masses'], hero, g.latest)
    own_reach = g.flows(own, hero, weighted=False)
    mass_rows = by_node(proposal['primal_action_masses'])
    drift = 0.
    for i, raw in mass_rows.items():
        reach = [v for j in g.nodes[i]['children'] for v in own_reach[j]]
        drift = max(drift, *(abs(float(v) - r) for v, r in zip(reach, raw['probabilities'], strict=True)))
    own_rows = by_node(to_rows(own))
    return {'compatibility_hash': g.identity,
            'policy': [own_rows.get(row['node'], row) for row in g.latest_rows]}, own, zeros, drift


def numeric(scores):
    return {k: list(map(float, v)) if isinstance(v, list) else float(v) for k, v in scores.items()}


def exact_scores(scores):
    return {k: list(map(ratio, v)) if isinstance(v, list) else ratio(v) for k, v in scores.items()}


def max_error(a, b):
    return max(abs(x - y) for k in ('ev_bb', 'br_bb', 'gain_bb') for x, y in zip(a[k], b[k], strict=True))


def certify(g, hero, proposal, saved):
    stop()
    generated, own, zero_own, projection = decode(g, hero, proposal)
    check(saved == generated, 'candidate does not equal the reproducible decoded proposal')
    g.model.columns(saved['policy'])
    profile, _ = g.behavior(saved['policy'])
    before = g.flows(own, hero, weighted=False)
    after = g.flows(profile, hero, weighted=False)
    decode_drift = max(float(abs(v - r)) for j in before for v, r in zip(before[j], after[j], strict=True))
    check(g.flows(g.latest, 1-hero) == g.flows(profile, 1-hero), 'decoded candidate changed fixed-seat flow')
    witness, zero_dual = g.behavior(proposal['dual_action_masses'], 1-hero, g.latest)
    latest, actual = g.scores(g.latest), g.scores(profile)
    projected = g.scores(g.latest | own)
    latest_sum = sum(latest['gain_bb'])
    target, upper = latest_sum / 2, sum(actual['gain_bb'])
    hero_br = (latest['br_bb'][hero] - g.offset[hero]) * g.unit
    check(actual['br_bb'][hero] == latest['br_bb'][hero], 'fixed-seat behavior changed the free-seat BR')
    plane, leaves = g.lower(hero, witness, hero_br)
    candidate_reach = g.flows(profile, hero)
    touch = (hero_br + sum(dot(v, candidate_reach[i]) for i, v in leaves.items())) / g.unit
    lower = max(F(0), plane)
    check(plane <= touch <= upper and lower <= min(upper, latest_sum), 'invalid rational interval or witness')
    check(latest_sum > 0, 'nonpositive latest comparator')
    f64_errors = {name: max_error(numeric(score), g.model.score(rows)) for name, score, rows in (
        ('latest', latest, g.latest_rows), ('decoded', actual, saved['policy']))}
    check(max(f64_errors.values()) < 1e-10, 'independent f64 original-game evaluation disagrees')
    bounds = {'lower': lower, 'upper': upper, 'plane': plane, 'latest': latest_sum, 'half_latest': target,
              'upper_minus_lower': upper-lower, 'lower_minus_half_latest': lower-target,
              'upper_minus_half_latest': upper-target, 'candidate_plane': touch,
              'projected_before_write_gain_sum': sum(projected['gain_bb'])}
    verdict = 'excluded' if lower > target else 'qualifies' if upper <= target else 'unresolved'
    return {'verdict': verdict, 'bounds_bb': {k: float(v) for k, v in bounds.items()},
            'exact_bounds_bb': {k: ratio(v) for k, v in bounds.items()},
            'metrics': {k: numeric(v) for k, v in [('latest', latest), ('decoded', actual), ('projected', projected)]},
            'exact_metrics': {k: exact_scores(v) for k, v in [('latest', latest), ('decoded', actual), ('projected', projected)]},
            'independent_f64_max_error_bb': f64_errors, 'max_primal_projection_move': projection,
            'max_decode_realization_move': decode_drift, 'zero_raw_primal_columns': zero_own, 'zero_raw_dual_columns': zero_dual}


def stock_api():
    sys.path.insert(0, str(BASE / 'river-support-repair-20261122'))
    from repair_trial import Native
    return Native


def run_replay(g, case, folder, target):
    stop()
    old = ROOT / 'runs/p1-river-rake-certificate-win'
    bridge, config = old / 'river_rake_certificate.exe', old / case / 'stock.toml'
    check(sha(bridge) == g.source['bridge_sha256'] and sha(config) == g.source['config_sha256'], 'changed stock replay inputs')
    native = stock_api()(bridge, folder).run('stock-replay', 'score', config, folder / 'candidate.json')
    return verify_replay(g, folder, target, native)


def verify_replay(g, folder, target, native):
    check(native['iterations'] == 0 and native['compatibility_hash'] == g.identity
          and native['raw_scalar_cells'] == g.model.cells, 'not an unlocked iteration-zero original-game replay')
    rows = native['policy']
    g.model.columns(rows)
    policy, _ = g.behavior(rows)
    exact = g.scores(policy)
    delivered = read(folder / 'candidate.json')['policy']
    drift = max(abs(p - q) for a, b in zip(delivered, rows, strict=True)
                for p, q in zip(a['probabilities'], b['probabilities'], strict=True))
    check([v['node'] for v in delivered] == [v['node'] for v in rows] and drift <= 2e-7,
          'stock changed infoset order or probabilities')
    checks = g.model.crosscheck(numeric(exact), native['metrics'])
    total = sum(exact['gain_bb'])
    return {'verified_half_latest': total <= target and sum(map(F, native['metrics']['gain_bb'])) <= target,
            'native': {k: v for k, v in native.items() if k != 'policy'}, 'readback_policy_sha256': digest(rows),
            'max_probability_change': drift, 'exact_vs_native_abs_errors_bb': checks,
            'readback_metrics': numeric(exact), 'readback_exact_metrics': exact_scores(exact),
            'readback_exact_gain_sum_bb': ratio(total), 'readback_gain_sum_bb': float(total)}


def child(case, hero, inputs, folder, replay=False, verify=False):
    start = perf_counter()
    g = Game(case, inputs)
    provenance = {'case': case, 'free_seat': hero, 'cap_chips': CAPS[case], 'stock_source': g.source['stock_source'],
                  'game_sha256': g.game_hash, 'original_integer_settlement': g.model.report,
                  'fixed_policy_sha256': digest(g.latest_rows), 'iterations': g.source['stages'][-1]['iterations'],
                  'compatibility_hash': g.identity, 'stock_export_file_sha256': sha(inputs / 'stock-export.json'),
                  'acquire_stdout_file_sha256': sha(inputs / 'acquire.stdout.json')}
    key = {k: provenance[k] for k in ('case', 'free_seat', 'game_sha256', 'fixed_policy_sha256', 'compatibility_hash')}
    candidate, witness = folder / 'candidate.json', folder / 'witness.json'
    if verify:
        proposal, stats = read(witness), None
    else:
        stop()
        folder.mkdir(parents=True, exist_ok=False)
        proposal, stats = fit_lp(g, hero)
        proposal = key | proposal
        emit(witness, proposal)
        emit(candidate, decode(g, hero, proposal)[0])
    at = perf_counter()
    proposal = read(witness)
    check(all(proposal[k] == v for k, v in key.items()), 'witness game, seat, or donor identity changed')
    proof = certify(g, hero, proposal, read(candidate))
    proof_seconds = perf_counter() - at
    if stats is not None:
        free_br_raw_bb = proof['metrics']['latest']['br_bb'][hero] - float(g.offset[hero])
        estimate = free_br_raw_bb + stats['objective_without_constant_bb']
        stats['solver_objective_bb_not_a_certificate'] = estimate
        check(proof['bounds_bb']['lower'] - 1e-9 <= estimate <= proof['bounds_bb']['upper'] + 1e-9,
              'numerical objective inconsistent with exact certificates')
    target = F(*proof['exact_bounds_bb']['half_latest'])
    stock = None
    if proof['verdict'] == 'qualifies':
        if replay:
            stock = run_replay(g, case, folder, target)
        elif verify and (folder / 'stock-replay.stdout.json').exists():
            stock = verify_replay(g, folder, target, read(folder / 'stock-replay.stdout.json'))
    stop()
    return provenance | {'lp': stats, 'certificate': proof, 'stock_replay': stock, 'candidate_sha256': sha(candidate),
                         'candidate_policy_sha256': digest(read(candidate)['policy']), 'witness_sha256': sha(witness),
                         'proof_after_write_seconds': proof_seconds, 'worker_start_through_full_answer_seconds': perf_counter()-start}


def bench(scratch, evidence, cpu):
    import psutil
    stop()
    check(sys.platform == 'win32', 'benchmark requires Windows actual lifetime working-set counters')
    scratch.mkdir(parents=True, exist_ok=False)
    evidence.mkdir(parents=True, exist_ok=False)
    psutil.Process().cpu_affinity([cpu])
    native = stock_api()(None, scratch)
    hull = read(BASE / 'hand-hull-lp-20261122/results-windows.json')
    screen = {(row['case'], row['free_seat']): row for row in read(BASE / 'unrestricted-seat-20261122/results-windows.json')}
    rows = []
    at = perf_counter()
    for case in CAPS:
        for hero in (0, 1):
            stop()
            name = f'{case}-{hero}'
            folder = scratch / name
            stdout, stderr = scratch / f'{name}.stdout.json', scratch / f'{name}.stderr'
            began = perf_counter()
            with stdout.open('xb') as out, stderr.open('xb') as err, subprocess.Popen(
                [sys.executable, '-B', __file__, 'fit', case, str(hero), str(FROZEN / case), str(folder), '--stock-replay'],
                stdout=out, stderr=err, env=os.environ,
            ) as proc:
                try:
                    while True:
                        stop()
                        if perf_counter() - began > 120.:
                            raise TimeoutError(f'{name} worker exceeded deadline')
                        try:
                            proc.wait(timeout=.01)
                            break
                        except subprocess.TimeoutExpired:
                            continue
                    peak = native.peak(int(proc._handle))
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()
            stop()
            check(proc.returncode == 0 and peak, stderr.read_text(errors='replace'))
            result = read(stdout)
            result['full_answer_process_wall_s'] = perf_counter() - began
            result['python_process_peak_working_set_bytes'] = peak
            prev = hull[case][str(hero)]['certificate']
            old = screen[case, hero]
            proof = result['certificate']
            check(proof['exact_bounds_bb']['latest'] == prev['fraction_exact_latest']
                  and result['game_sha256'] == old['game'] and result['fixed_policy_sha256'] == old['latest_policy']
                  and proof['bounds_bb']['half_latest'] == old['target_bb'], 'prior exact hull or last screen is a different game/target')
            result['references'] = {'hull_lower_exact_bb': prev['fraction_exact_lower'], 'hull_upper_exact_bb': prev['fraction_exact_upper'],
                                    'old_full_domain_witness_plane_bb': old['witness_plane_bb'],
                                    'old_full_domain_lower_exact_bb': old['lower_exact'], 'old_full_domain_upper_bb': old['upper_bb']}
            target = evidence / name
            target.mkdir()
            for file in ('candidate.json', 'witness.json', 'stock-replay.stdout.json'):
                if (folder / file).is_file():
                    shutil.copyfile(folder / file, target / file)
            rows.append(result)
            print(name, proof['verdict'], proof['bounds_bb']['lower'], proof['bounds_bb']['upper'],
                  result['stock_replay'] and result['stock_replay']['verified_half_latest'], flush=True)
    stop()
    import numpy as np
    emit(evidence / 'results-windows.json', {'source_protocol_revision': '83954413853bafd829b9143262ac3af2d2f2104d',
         'driver_lf_sha256': sha256(Path(__file__).read_bytes().replace(b'\r\n', b'\n')).hexdigest(),
         'donor_cost': 'supplied frozen export and DCFR; no export basis computation or DCFR acquisition in wall',
         'serial_four_through_artifact_copy_seconds': perf_counter()-at, 'cpu_affinity': cpu,
         'runtime': {'platform': platform.platform(), 'python': platform.python_version(), 'numpy': np.__version__, 'psutil': psutil.__version__},
         'rows': rows})


if __name__ == '__main__':
    for name in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'RAYON_NUM_THREADS'):
        os.environ[name] = '1'
    stop()
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='mode', required=True)
    for mode in ('fit', 'verify'):
        p = modes.add_parser(mode)
        p.add_argument('case', choices=CAPS)
        p.add_argument('seat', type=int, choices=(0, 1))
        p.add_argument('inputs', type=Path)
        p.add_argument('output', type=Path)
        if mode == 'fit':
            p.add_argument('--stock-replay', action='store_true')
    p = modes.add_parser('bench')
    p.add_argument('scratch', type=Path)
    p.add_argument('evidence', type=Path)
    p.add_argument('--cpu', type=int, default=4)
    args = parser.parse_args()
    if args.mode == 'bench':
        bench(args.scratch.resolve(), args.evidence.resolve(), args.cpu)
    else:
        v = child(args.case, args.seat, args.inputs.resolve(), args.output.resolve(),
                  replay=getattr(args, 'stock_replay', False), verify=args.mode == 'verify')
        print(json.dumps(v, separators=(',', ':'), allow_nan=False), flush=True)
