"""Full-sequence hull LPs and a separate dense public-tree evaluator."""
from time import perf_counter
from warnings import catch_warnings, filterwarnings

LP_TOL = 2e-9
CERT_TOL = 2e-8
STOCK_TOL = 2e-6


def check(ok, why):
    if not ok:
        raise ValueError(why)


def maxabs(np, values):
    return float(np.max(np.abs(values), initial=0.0))


def normalize_raw(seq, raw):
    np = seq.np
    rows = []
    by_node = {entry['node']: entry['probabilities'] for entry in raw}
    check(len(by_node) == len(raw) == sum(map(len, seq.groups)), 'invalid snapshot row count')
    for groups in seq.groups:
        for node, _, ids in groups:
            # Rust emits shortest round-trip f32 decimals; restore their exact bits first.
            a = np.asarray(by_node[node], dtype=np.float32).astype(np.float64).reshape(ids.shape)
            check(np.all(np.isfinite(a) & (a >= 0)), 'invalid original strategy sums')
            sums = a.sum(axis=0)
            np.divide(a, sums, out=a, where=sums > 0)
            a[:, sums == 0] = 1.0 / len(a)
            rows.append({'node': node, 'probabilities': a.ravel().tolist()})
    return sorted(rows, key=lambda row: row['node'])


def sequence_endpoint(seq, seat, plan):
    if seat == 0:
        return -seq.br(1, -(seq.a.T @ plan))
    return seq.br(0, seq.a @ plan)


def hull_lp(seq, seat, basis, numeric):
    np, _, sp, linprog, option_warning = numeric
    start = perf_counter()
    if seat == 0:
        payoff = -(seq.a.T @ basis)
        flows, rhs, sign = seq.flow[1].T, seq.rhs[1], -1
    else:
        payoff = seq.a @ basis
        flows, rhs, sign = -seq.flow[0].T, seq.rhs[0], 1
    k = basis.shape[1]
    lhs = sp.hstack((sp.csr_matrix(payoff), flows), format='csr')
    obj = np.r_[np.zeros(k), sign * rhs]
    eq = sp.csr_matrix((np.ones(k), (np.zeros(k, dtype=np.int32), np.arange(k))), shape=(1, len(obj)))
    zero = np.zeros(lhs.shape[0])
    prep = perf_counter() - start
    start = perf_counter()
    with catch_warnings():
        filterwarnings('ignore', message=r'Unrecognized options detected: .*threads.*', category=option_warning)
        result = linprog(obj, lhs, zero, eq, [1.0], bounds=[(0, None)] * k + [(None, None)] * len(rhs),
                         method='highs-ds', options={'threads': 1, 'time_limit': 10.0,
                             'primal_feasibility_tolerance': 1e-10, 'dual_feasibility_tolerance': 1e-10})
    elapsed = perf_counter() - start
    check(result.success, f'hull seat {seat}: {result.message}')
    check(np.all(np.isfinite(result.x)), 'nonfinite LP variables')
    eq_error = maxabs(np, eq @ result.x - 1)
    ineq_error = max(0.0, float((lhs @ result.x).max()))
    min_weight = float(result.x[:k].min())
    check(max(eq_error, ineq_error, -min_weight) <= LP_TOL, 'infeasible hull LP')
    weights = np.maximum(result.x[:k], 0)
    weights /= weights.sum()
    raw_bb = float(sign * result.fun)
    check(abs(sequence_endpoint(seq, seat, basis @ weights) - raw_bb) <= CERT_TOL,
          'hull objective disagrees with all-sequence best response')
    return weights, {'raw_p0_endpoint_bb': raw_bb, 'status': result.status, 'iterations': result.nit,
        'variables': len(obj), 'opponent_sequences': lhs.shape[0], 'inequality_nnz': lhs.nnz,
        'simplex_error': eq_error, 'inequality_error_bb': ineq_error, 'min_raw_weight': min_weight,
        'setup_seconds': prep, 'solve_seconds': elapsed}


def matrix(seq, profiles):
    plans = [seq.realize(p)[0] for p in profiles]
    columns = [seq.np.column_stack(seat) for seat in zip(*plans, strict=True)]
    for flow, rhs, basis in zip(seq.flow, seq.rhs, columns, strict=True):
        check(basis.min() >= 0 and maxabs(seq.np, flow @ basis - rhs[:, None]) <= 2e-12,
              'snapshot does not satisfy realization flow')
    return columns


def decode(seq, columns, weights, profiles):
    np = seq.np
    plans = [basis @ weight for basis, weight in zip(columns, weights, strict=True)]
    ready = [{p['node']: p['probabilities'] for p in rows} for rows in profiles]
    entries, zero_count = [], []
    for groups, plan, weight in zip(seq.groups, plans, weights, strict=True):
        fallback = ready[int(weight.argmax())]
        count = 0
        for node, pred, seqs in groups:
            live = plan[pred] > 0
            p = np.asarray(fallback[node], dtype=np.float64).reshape(seqs.shape)
            child = plan[seqs[:, live]]
            check(np.all(child.sum(axis=0) > 0), 'positive parent but empty actions')
            p[:, live] = child / plan[pred[live]]
            # The ratio is in [0,1] mathematically; correct only floating rounding.
            check(np.all(p >= 0) and np.all(p <= 1 + 2e-12), 'invalid realization decode')
            np.minimum(p, 1, out=p)
            count += int((~live).sum())
            entries.append({'node': node, 'probabilities': p.ravel().tolist()})
        zero_count.append(count)
    entries.sort(key=lambda r: r['node'])
    return entries, plans, zero_count


def realization_error(seq, plans, profile):
    return max(maxabs(seq.np, a - b) for a, b in zip(plans, seq.realize(profile)[0], strict=True))


class Original:
    """No sequence arrays or A. Follow original behavioral reach/BR at every node."""
    def __init__(self, game, np):
        self.np = np
        self.game = game
        self.nodes = game['nodes']
        self.weights = [np.asarray(row, dtype=np.float64) for row in game['root_ranges']]
        self.hands = tuple(map(len, self.weights))
        self.offset = game['ev_offset_bb']
        self.pot = game['pot_bb']
        cards = [[{c[:2], c[2:]} for c in hand] for hand in game['combos']]
        comp = np.array([[not a & b for b in cards[1]] for a in cards[0]])
        self.mass = float(self.weights[0] @ comp @ self.weights[1])
        check(abs(self.mass / game['normalizer'] - 1) <= 1e-10, 'direct BR chance mass mismatch')
        self.payoff = {}
        for i, node in enumerate(self.nodes):
            if 'p0_raw_chips' in node:
                raw = np.asarray(node['p0_raw_chips'], dtype=np.float64).reshape(self.hands)
                check(not raw[~comp].any(), 'blocked payoff in independent traversal')
                scale = game['chip_scale']
                self.payoff[i] = (raw / scale, (game['raw_payoff_sum_chips'] * comp - raw).T / scale)

    def score(self, rows):
        np = self.np
        policy = {}
        for row in rows:
            i = row['node']
            node = self.nodes[i]
            p = np.asarray(row['probabilities'], dtype=np.float64).reshape(len(node['children']), self.hands[node['actor']])
            sums = p.sum(axis=0)
            check(i not in policy and np.all(np.isfinite(p) & (0 <= p) & (p <= 1))
                  and maxabs(np, sums - 1) < 2e-7, f'invalid behavior at original node {i}')
            policy[i] = p / sums
        check(len(policy) == len(self.nodes) - len(self.payoff), 'incomplete original policy')

        def visit(i, seat, opp):
            if i in self.payoff:
                v = self.payoff[i][seat] @ opp
                return v, v
            node, p = self.nodes[i], policy[i]
            if node['actor'] == seat:
                ev, br = zip(*(visit(k, seat, opp) for k in node['children']), strict=True)
                return (p * ev).sum(axis=0), np.maximum.reduce(br)
            ev, br = zip(*(visit(k, seat, opp * move) for k, move in zip(node['children'], p, strict=True)), strict=True)
            return np.add.reduce(ev), np.add.reduce(br)

        ev, br = [], []
        for seat in (0, 1):
            e, b = visit(0, seat, self.weights[1 - seat])
            ev.append(float(self.weights[seat] @ e) / self.mass + self.offset[seat])
            br.append(float(self.weights[seat] @ b) / self.mass + self.offset[seat])
        gain = [b - e for e, b in zip(ev, br, strict=True)]
        check(abs(sum(ev) - self.pot) <= CERT_TOL and min(gain) >= -CERT_TOL, 'invalid full-game direct certificate')
        return {'ev_bb': ev, 'br_by_seat_bb': br, 'gain_bb': gain, 'p0_lower_bb': self.pot - br[1],
                'p0_upper_bb': br[0], 'half_nashconv_pct_pot': sum(gain) * 50 / self.pot}


def metric_error(a, b):
    return max(abs(x - y) for key in ('ev_bb', 'br_by_seat_bb', 'gain_bb')
               for x, y in zip(a[key], b[key], strict=True))


def control(prior, numeric):
    np, _, sp, *_ = numeric
    action = lambda p, *kids: {'actor': p, 'children': kids, 'actions': list(range(len(kids)))}
    term = lambda value: {'p0_raw_chips': [value]}
    game = {'board': ['2c', '3d', '4h', '5s', '6c'], 'combos': [['AcAd'], ['KcKd']],
            'root_ranges': [[0.5], [0.25]], 'normalizer': 0.125, 'chip_scale': 1,
            'pot_bb': 8, 'ev_offset_bb': [4, 4], 'raw_payoff_sum_chips': 0,
            'nodes': [action(0, 1, 2, 3), term(0), action(1, 4, 5), action(0, 6, 7),
                      action(0, 8, 9), action(0, 10, 11), term(-8), term(-8),
                      term(4), term(-4), term(4), term(-4)]}

    def profile(enter, p1, off, b, c):
        return [{'node': i, 'probabilities': probs} for i, probs in
                [(0, [1 - enter, enter, 0]), (2, [p1, 1 - p1]), (3, [off, 1 - off]),
                 (4, [b, 1 - b]), (5, [c, 1 - c])]]

    profiles = [profile(.25, .75, .1, 1, 0), profile(.75, .5, .3, 0, 1), profile(.5, .25, .7, 0, 0)]
    seq = prior.SequenceForm(game, np, sp)
    original = Original(game, np)
    columns = matrix(seq, profiles)
    weights, _ = zip(*(hull_lp(seq, p, col, numeric) for p, col in enumerate(columns)), strict=True)
    rows, plans, zeros = decode(seq, columns, weights, profiles)
    check(maxabs(np, weights[0] - [.75, .25, 0]) <= CERT_TOL and zeros == [1, 0], 'toy optimum or off-path count')
    check(rows[2] == profiles[0][2], 'zero-own-reach policy was not preserved')
    check(realization_error(seq, plans, rows) <= CERT_TOL, 'toy policy failed exact realization')
    proper = original.score(rows)
    check(abs(proper['p0_lower_bb'] - 4) <= CERT_TOL, 'toy hull lower bound')
    counter = [original.score(profile(.25, p, .1, 1, 0)) for p in (0, .75, .5, .25)]
    restricted = min(s['ev_bb'][0] for s in counter[1:])
    pure = counter[0]['ev_bb'][0]
    check(pure == counter[0]['p0_lower_bb'] == 3 and restricted == 3.5, 'toy full best response must be outside snapshots')
    wrong = [dict(row, probabilities=(weights[0] @ np.array([p[j]['probabilities'] for p in profiles])).tolist())
             if row['node'] in (0, 4, 5) else row for j, row in enumerate(rows)]
    wrong_error = realization_error(seq, plans, wrong)
    bad = original.score(wrong)
    check(wrong_error > CERT_TOL and abs(bad['p0_lower_bb'] - 3.25) <= CERT_TOL,
          'ordinary behavior mixing must fail the hull realization and objective checks')
    return {'weights_by_seat': [w.tolist() for w in weights], 'snapshot_enter_probabilities': [.25, .75, .5],
            'snapshot_p0_lower_bb': [original.score(p)['p0_lower_bb'] for p in profiles],
            'hull': proper, 'wrong_behavior_blend': bad, 'wrong_realization_error': wrong_error,
            'off_path_preserved': rows[2], 'pure_br_payoff_to_p0_bb': pure, 'restricted_min_payoff_to_p0_bb': restricted}
