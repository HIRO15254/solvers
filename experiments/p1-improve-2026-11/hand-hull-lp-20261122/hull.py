"""One handwise-realization box, with the opposite seat held fixed (river only)."""
from fractions import Fraction
from itertools import chain
from warnings import catch_warnings, filterwarnings

import numpy as np
from scipy.optimize import OptimizeWarning, linprog
from scipy.sparse import coo_matrix


ZERO, ONE = Fraction(0), Fraction(1)
FIT_TOL = 1e-9  # Checks the numerical fit, never used as a dual feasibility assumption.


def require(condition, message):
    if not condition:
        raise ValueError(message)


def dot(a, b):
    return sum((x * y for x, y in zip(a, b, strict=True) if x and y), ZERO)


def normalize(values, fallback=None):
    total = sum(values)
    return tuple(x / total for x in values) if total else fallback


def ratios(values):
    return [values.numerator, values.denominator]


def policy_rows(policy):
    return [{'node': i, 'probabilities': [float(p) for p in chain.from_iterable(rows)]}
            for i, rows in sorted(policy.items())]


class Hull:
    def __init__(self, game, early_rows, late_rows, hero):
        self.game = game
        self.hero, self.opp = hero, 1 - hero
        self.hands = game.dims[hero]
        self.weights = tuple(tuple(Fraction(float(v)) for v in seat) for seat in game.weights)
        self.runs = {}
        def visit(i):
            require(i not in self.runs, 'not a rooted public tree')
            n = game.nodes[i]
            require((i in game.raw) != ('actor' in n), 'not an action or terminal node')
            self.runs[i] = n
            for child in n.get('children', ()):
                visit(child)
        visit(0)
        require(len(self.runs) == len(game.nodes), 'unreachable public tree nodes')
        cards = [tuple({c[:2], c[2:]} for c in seat) for seat in game.game['combos']]
        mass = sum(x * y for a, x in zip(cards[0], self.weights[0], strict=True)
                   for b, y in zip(cards[1], self.weights[1], strict=True) if a.isdisjoint(b))
        self.mass_error = abs(float(mass) / game.normalizer - 1)
        require(self.mass_error < 1e-10 and mass > 0, 'exact compatible chance mass differs')
        self.mass = mass
        self.divisor = mass * game.scale
        # Build the exact benchmark from the stored stock floats, normalizing each column.
        self.early, self.late = [self.exact_policy(rows) for rows in (early_rows, late_rows)]
        self.e = self.realize(self.early, hero)
        self.l = self.realize(self.late, hero)
        self.other = self.realize(self.late, self.opp)
        self.leaves = {}
        for i, a in game.raw.items():
            # For each original utility, rows are original hero hands, columns are original opponent hands.
            raw = tuple((v if hero == 0 else v.T) for v in a)
            self.leaves[i] = (raw[hero].tolist(), raw[self.opp].tolist(), (raw[0] + raw[1]).tolist())
        self.total_l, self.total_e = [self.hand_values(reach, self.other, 2) for reach in (self.l, self.e)]
        self.hero_br = self.br(hero, self.other)
        self.latest = self.objective(self.l, list(self.total_l))
        require(self.latest > 0, 'nonpositive latest gain sum')

    def exact_policy(self, rows):
        self.game.columns(rows)  # Full shape, support and probability check before exact normalization.
        policy = {}
        for row in rows:
            i = row['node']
            d = self.game.dims[self.runs[i]['actor']]
            v = tuple(Fraction(p) for p in row['probabilities'])
            cols = [normalize(v[h::d]) for h in range(d)]
            require(all(col is not None for col in cols), 'zero policy column')
            policy[i] = tuple(zip(*cols, strict=True))
        return policy

    def realize(self, policy, seat, *, normalized=False):
        result = {}
        def walk(i, own):
            result[i] = own
            node = self.runs[i]
            for a, child in enumerate(node.get('children', ())):
                nxt = (tuple(p * r for p, r in zip(policy[i][a], own, strict=True))
                       if node['actor'] == seat else own)
                walk(child, nxt)
        walk(0, tuple(ONE for _ in self.weights[seat]) if normalized else self.weights[seat])
        return result

    def hand_values(self, hero_reach, other_reach, utility):
        total = [ZERO] * self.hands
        for i, pair in self.leaves.items():
            for h, row in enumerate(pair[utility]):
                total[h] += hero_reach[i][h] * dot(row, other_reach[i])
        return total

    def br(self, seat, reach):
        def value(i):
            if i in self.leaves:
                a = self.leaves[i][seat != self.hero]  # Hero utility or other utility, not a complement.
                return tuple(dot(row, reach[i]) for row in (a if seat == self.hero else zip(*a, strict=True)))
            n = self.runs[i]
            aggregate = max if n['actor'] == seat else sum
            return tuple(map(aggregate, zip(*(value(c) for c in n['children']), strict=True)))
        return dot(self.weights[seat], value(0))

    def objective(self, hero_reach, total):
        return (self.hero_br + self.br(self.opp, hero_reach) - sum(total)) / self.divisor

    def fit(self):
        nodes = tuple(self.runs)
        opp_hands = self.game.dims[self.opp]
        off = {i: self.hands + index * opp_hands for index, i in enumerate(nodes)}
        rows, columns, vals, rhs, by_node = [], [], [], [], {}
        scale = self.game.scale
        objective = np.zeros(self.hands + len(nodes) * opp_hands)
        objective[:self.hands] = [(l - e) / self.divisor for e, l in zip(self.total_e, self.total_l, strict=True)]
        objective[off[0]:off[0] + opp_hands] = [w / self.mass for w in self.weights[self.opp]]
        for i, n in self.runs.items():
            groups = ([(c,) for c in n['children']] if n.get('actor') == self.opp
                      else [n.get('children', ())])
            by_node[i] = []
            for group in groups:
                by_node[i].append(len(rhs))
                leaf = zip(*self.leaves[i][1], strict=True) if i in self.leaves else None
                for h in range(opp_hands):
                    r = len(rhs)
                    rows.append(r)
                    columns.append(off[i] + h)
                    vals.append(-1.)
                    if leaf is not None:
                        utilities = next(leaf)
                        d = [a * (e - l) / scale for a, e, l in zip(utilities, self.e[i], self.l[i], strict=True)]
                        for j, v in enumerate(d):
                            if v:
                                rows.append(r)
                                columns.append(j)
                                vals.append(float(v))
                        rhs.append(float(-dot(utilities, self.l[i]) / scale))
                    else:
                        rows.extend([r] * len(group))
                        columns.extend(off[child] + h for child in group)
                        vals.extend([1.] * len(group))
                        rhs.append(0.)
            by_node[i] = np.asarray(by_node[i])[:, None] + np.arange(opp_hands)
        a = coo_matrix((vals, (rows, columns)), shape=(len(rhs), len(objective))).tocsc()
        with catch_warnings():
            filterwarnings('ignore', category=OptimizeWarning, message=r'Unrecognized options detected: .*threads.*')
            sol = linprog(objective, A_ub=a, b_ub=rhs, method='highs-ds',
                          bounds=[(0., 1.)] * self.hands + [(None, None)] * (len(objective) - self.hands),
                          options={'threads': 1, 'time_limit': 30., 'primal_feasibility_tolerance': 1e-10,
                                   'dual_feasibility_tolerance': 1e-10})
        require(sol.success and np.all(np.isfinite(sol.x)), f'HiGHS did not return a usable fit: {sol.message}')
        multipliers = -sol.ineqlin.marginals
        worst_sign = min(0., float(multipliers.min()))
        primal_violation = max(0., float(np.max(a @ sol.x - rhs)))
        x = sol.x[:self.hands]
        x_clipped = x.clip(0., 1.)
        clip = float(np.max(np.abs(x_clipped - x)))
        require(np.all(np.isfinite(multipliers)) and max(-worst_sign, primal_violation, clip) < FIT_TOL,
                'unexpected primal box, Bellman row, or dual sign residual')
        flow_errors = []
        def check_flow(i, incoming):
            v = multipliers[by_node[i]]
            flow_errors.append(float(np.max(np.abs(v.sum(axis=0) - incoming))))
            node = self.runs[i]
            for k, child in enumerate(node.get('children', ())):
                check_flow(child, v[k if node['actor'] == self.opp else 0])
        check_flow(0, objective[off[0]:off[0] + opp_hands])
        require(max(flow_errors) < FIT_TOL, 'free Bellman dual variables fail flow')
        raw_response = {i: multipliers[by_node[i]].tolist() for i, n in self.runs.items()
                        if n.get('actor') == self.opp}
        info = {'variables': len(objective), 'inequalities': len(rhs), 'nonzeros': a.nnz,
                'simplex_iterations': sol.nit, 'worst_dual_sign': worst_sign, 'worst_primal_violation': primal_violation,
                'max_box_clip': clip, 'max_bellman_flow_error': max(flow_errors),
                'uncertified_solver_objective_bb': sol.fun + float((self.hero_br - sum(self.total_l)) / self.divisor)}
        return x_clipped.tolist(), raw_response, info

    def certificate(self, alpha, raw_response):
        require(len(alpha) == self.hands and all(0 <= x <= 1 for x in alpha), 'invalid box point')
        x = tuple(map(Fraction, alpha))
        witness = {}
        zero_dual = 0
        for i, n in self.runs.items():
            if n.get('actor') != self.opp:
                continue
            mass = raw_response[i]
            require(len(mass) == len(n['children']) and all(len(a) == self.game.dims[self.opp] for a in mass),
                    'incomplete dual response at an original-game infoset')
            fallback = zip(*self.late[i], strict=True)
            columns = [normalize(tuple(Fraction(max(0., v)) for v in values)) for values in zip(*mass, strict=True)]
            zero_dual += sum(col is None for col in columns)
            witness[i] = tuple(zip(*(a if a is not None else b for a, b in zip(columns, fallback, strict=True)), strict=True))
        other_reach = self.realize(witness, self.opp)
        planes = []
        for reach, total in ((self.l, self.total_l), (self.e, self.total_e)):
            planes.append(tuple(a - b for a, b in zip(self.hand_values(reach, other_reach, 1), total, strict=True)))
        line_l, line_e = planes
        lower = (self.hero_br + sum(map(min, zip(*planes, strict=True)))) / self.divisor
        lower = max(ZERO, lower)
        mix = lambda early, late: tuple(f * a + (ONE - f) * b for f, a, b in zip(x, early, late, strict=True))
        mixed_paths = {i: mix(self.e[i], self.l[i]) for i in self.runs}
        upper = self.objective(mixed_paths, mix(self.total_e, self.total_l))
        require(lower <= upper and lower <= self.latest, 'checked lower bound exceeds feasible objective')
        touch = (self.hero_br + sum(mix(line_e, line_l))) / self.divisor
        require(touch <= upper, 'realized dual response exceeds unrestricted BR')
        # Decode using own incoming mass only, never the other hand or public conditioning.
        decoded = dict(self.late)
        zero_own = 0
        for i, n in self.runs.items():
            if n.get('actor') == self.hero:
                cols = []
                for h, parent in enumerate(mixed_paths[i]):
                    children = tuple(mixed_paths[c][h] for c in n['children'])
                    require(parent == sum(children), 'exact own realization flow failed')
                    if parent:
                        cols.append(tuple(v / parent for v in children))
                    else:
                        zero_own += 1
                        cols.append(tuple(a[h] for a in self.late[i]))
                decoded[i] = tuple(zip(*cols, strict=True))
        require(self.realize(decoded, self.hero) == mixed_paths, 'decode changed a positive own sequence')
        require(self.realize(decoded, self.opp) == self.other, 'decode changed fixed seat')
        return policy_rows(decoded), {
            'latest_sum_gain_bb': float(self.latest), 'target_sum_gain_bb': float(self.latest / 2),
            'lower_sum_gain_bb': float(lower), 'upper_sum_gain_bb': float(upper), 'gap_bb': float(upper - lower),
            'fraction_exact_latest': ratios(self.latest), 'fraction_exact_lower': ratios(lower),
            'fraction_exact_upper': ratios(upper), 'positive_dual_to_br_slack_bb': float(upper - touch),
            'early_fractions_by_hand': dict(zip(self.game.game['combos'][self.hero], alpha, strict=True)),
            'opposite_response_action_masses': raw_response, 'zero_mass_dual_columns': zero_dual,
            'zero_own_reach_decoded_columns': zero_own,
            'status': 'qualifies' if upper <= self.latest / 2 else 'reject' if lower > self.latest / 2 else 'unresolved',
        }
