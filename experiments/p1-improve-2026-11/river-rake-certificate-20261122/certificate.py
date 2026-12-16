"""Integer cash-settlement checks and independent full-tree f64 policy scoring."""
from collections import Counter
from itertools import combinations
import hashlib
import json

STOCK_TOL_BB = 5e-6
LP_TOL_BB = 2e-8
RAW_CAP = 500_000
NODE_CAP = 128


def check(condition, message):
    if not condition:
        raise ValueError(message)


def digest(value):
    return hashlib.sha256(json.dumps(value, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def rank5(cards):
    ranks = ['23456789TJQKA'.index(c[0]) + 2 for c in cards]
    groups = sorted(((count, rank) for rank, count in Counter(ranks).items()), reverse=True)
    high = sorted(ranks, reverse=True)
    flush = len({c[1] for c in cards}) == 1
    straight = 0
    if len(groups) == 5:
        straight = high[0] if high[0] - high[-1] == 4 else 5 if high == [14, 5, 4, 3, 2] else 0
    pattern = [count for count, _ in groups]
    values = tuple(rank for _, rank in groups)
    if flush and straight:
        return (8, straight)
    if pattern[0] == 4:
        return (7, *values)
    if pattern == [3, 2]:
        return (6, *values)
    if flush:
        return (5, *high)
    if straight:
        return (4, straight)
    if pattern[0] == 3:
        return (3, *values)
    if pattern[:2] == [2, 2]:
        return (2, *values)
    if pattern[0] == 2:
        return (1, *values)
    return (0, *high)


class VariableTotal(ValueError):
    pass


class Original:
    def __init__(self, game, rake, np):
        self.np = np
        self.game = game
        self.nodes = nodes = game['nodes']
        self.pot = game['pot_bb']
        self.scale = game['chip_scale']
        self.offset = np.asarray(game['ev_offset_bb'], dtype=np.float64)
        self.dims = dims = tuple(map(len, game['combos']))
        board = game['board']
        terms = [i for i, n in enumerate(nodes) if 'raw_chips' in n]
        check(len(board) == len(set(board)) == 5 and all(dims) and terms, 'fixed playable river required')
        self.cells = 2 * len(terms) * dims[0] * dims[1]
        check(len(nodes) <= NODE_CAP and self.cells <= RAW_CAP, 'raw scalar cell or public node cap exceeded')
        check(abs(self.pot * self.scale - game['pot_chips']) < 1e-9, 'gross pot unit disagreement')
        chips = self.offset * self.scale
        check(np.max(np.abs(chips - np.rint(chips))) < 1e-8, 'offset is not on the stock chip grid')
        offset_chips = np.rint(chips).astype(np.int64)
        # All fixed fixtures start with check-through and equal pre-river contributions.
        check(offset_chips.tolist() == [game['pot_chips'] // 2, (game['pot_chips'] + 1) // 2],
              'unexpected pre-river cash offsets for a fixed fixture')
        shares = nodes[0]['contrib_chips']
        check(shares == offset_chips.tolist(), 'this oracle requires no outstanding wager at the river root')

        hands = [[{c[:2], c[2:]} for c in seat] for seat in game['combos']]
        check(all(len(h) == 2 and h.isdisjoint(board) for seat in hands for h in seat), 'invalid board/hand overlap')
        compat = np.asarray([[a.isdisjoint(b) for b in hands[1]] for a in hands[0]])
        ranks = [[max(map(rank5, combinations([*board, *h], 5))) for h in seat] for seat in hands]
        wins = np.asarray([[(a > b) - (a < b) for b in ranks[1]] for a in ranks[0]])
        self.weights = np.asarray(game['root_ranges'][0]), np.asarray(game['root_ranges'][1])
        for w, d in zip(self.weights, dims, strict=True):
            check(w.shape == (d,) and np.all(np.isfinite(w) & (w > 0)), 'unexpected stock root support')
        mass = float(np.sum((self.weights[0][:, None] * self.weights[1])[compat]))
        self.normalizer = game['normalizer']
        check(mass > 0.0 and abs(mass / self.normalizer - 1) < 1e-10, 'stock compatible mass mismatch')

        incoming = {}
        for i, node in enumerate(nodes):
            if 'actor' not in node:
                continue
            for action, child in zip(node['actions'], node['children'], strict=True):
                check(0 < child < len(nodes) and child not in incoming, 'invalid river public tree')
                incoming[child] = (i, action)
        check(len(incoming) == len(nodes) - 1, 'incomplete river public tree')

        self.raw = {}
        self.bb = {}
        self.proxy = {}
        totals = set()
        terminals = []
        odd_tie_cells = 0
        for t in terms:
            raw = np.asarray(nodes[t]['raw_chips'], dtype=np.int64).reshape(2, *dims)
            check(not np.any(raw[:, ~compat]), f'nonzero incompatible entry at terminal {t}')
            self.raw[t] = raw
            self.bb[t] = raw / self.scale
            q = (self.bb[t][0] - self.bb[t][1]) / 2
            self.proxy[t] = (q, -q)
            total = (raw[0] + raw[1])[compat] + int(offset_chips.sum())
            totals.update(np.unique(total).tolist())

            # Independent terminal settlement using only immediate parent action, integer
            # contribution metadata and preregistered rates; not a stock rake call.
            parent, action = incoming[t]
            actor = nodes[parent]['actor']
            added = [c - s for c, s in zip(nodes[parent]['contrib_chips'], shares, strict=True)]
            if action == 'fold':
                check(added[actor] < added[1 - actor], 'fold without an outstanding wager')
                matched = added[actor]
            elif action == 'call':
                check(added[actor] < added[1 - actor], 'call without an outstanding wager')
                matched = added[1 - actor]
            else:
                check(action == 'check' and added[0] == added[1], 'unrecognized terminal action')
                matched = added[actor]
            gross = game['pot_chips'] + 2 * matched
            # All selected rakes use floor to one chip, then the fixed cap.
            withheld = 0 if rake is None or (rake['when'] == 'showdown' and action == 'fold') else min(
                gross * rake['percent'] // 100, rake['cap_chips'])
            net = gross - withheld
            if action == 'fold':
                award0 = np.full(dims, net if actor == 1 else 0)
            else:
                award0 = np.where(wins > 0, net, np.where(wins == 0, (net + 1) // 2, 0))
                odd_tie_cells += (net % 2) * int(np.count_nonzero((wins == 0) & compat))
            awards = np.stack([award0, net - award0])
            reported = raw + offset_chips[:, None, None]
            check(np.array_equal(reported[:, compat], (awards - matched)[:, compat]),
                  f'independent payoff mismatch at {t} ({action}, {gross=} {withheld=})')
            terminals.append([t, action, gross, withheld])
        self.totals = sorted(totals)
        pair_class_counts = [int(np.count_nonzero(~compat)), *(
            int(np.count_nonzero(compat & (wins == v))) for v in (1, 0, -1))]
        self.report = {
            'export_sha256': digest(game), 'raw_utility_sha256_by_seat': [digest([a[p].ravel().tolist() for a in self.raw.values()]) for p in (0, 1)],
            'board': board, 'hands_oop_ip': list(dims), 'pair_counts_block_oop_tie_ip': pair_class_counts,
            'distinct_weights_by_seat': [len(np.unique(w)) for w in self.weights], 'compatible_weight_mass': mass,
            'public_nodes': len(nodes), 'raw_scalar_cells_both_seats': self.cells, 'compatible_scalar_cells_checked': 2 * len(terms) * int(compat.sum()),
            'rake_oracle_terminals_node_action_matched_chips_rake_chips': terminals,
            'odd_net_tie_cells_oop_awarded_odd_chip': odd_tie_cells,
            'chip_scale': self.scale, 'gross_pot_bb': self.pot, 'offset_bb': self.offset.tolist(),
            'all_reported_totals_chips': self.totals, 'engine_zero_sum': game['engine_zero_sum'],
            'stock_f32_arena_bytes': game['stock_f32_arena_bytes'],
        }
        check(self.report['raw_utility_sha256_by_seat'][0] != self.report['raw_utility_sha256_by_seat'][1],
              'actual stock utilities must not be duplicate or synthesized as one matrix')

    def require_constant(self):
        if len(self.totals) != 1:
            raise VariableTotal(f'constant-total certificate rejected: S in {self.totals} chips')
        return self.totals[0] / self.scale

    def lp_game(self, mode):
        if mode == 'constant_actual_p0':
            self.require_constant()
        else:
            check(mode == 'difference_proxy', 'unknown LP objective')
        proxy = mode == 'difference_proxy'
        # Integer difference with doubled chip divisor preserves half-chip values.
        nodes = [node if 'actor' in node else {'p0_raw_chips': (
            self.raw[i][0] - self.raw[i][1] if proxy else self.raw[i][0]).ravel().tolist()}
            for i, node in enumerate(self.nodes)]
        offset0 = float((self.offset[0] - self.offset[1]) / 2 if proxy else self.offset[0])
        return {**self.game, 'nodes': nodes, 'chip_scale': self.scale * (2 if proxy else 1), 'ev_offset_bb': [offset0, 0.0]}

    def columns(self, rows):
        np = self.np
        profile = {}
        for row in rows:
            i = row['node']
            check(i not in profile and 0 <= i < len(self.nodes) and 'actor' in self.nodes[i], 'invalid policy node')
            node = self.nodes[i]
            p = np.asarray(row['probabilities'], dtype=np.float64).reshape(len(node['children']), self.dims[node['actor']])
            sums = p.sum(axis=0)
            check(np.all(np.isfinite(p) & (p >= 0) & (p <= 1)) and np.max(np.abs(sums - 1)) <= 2e-7,
                  'invalid policy probability')
            profile[i] = p / sums
        check(len(profile) == len(self.nodes) - len(self.raw), 'incomplete policy')
        return profile

    def score(self, rows, *, proxy=False):
        np = self.np
        policy = self.columns(rows)
        u = self.proxy if proxy else self.bb
        offs = [(self.offset[0] - self.offset[1]) / 2, (self.offset[1] - self.offset[0]) / 2] if proxy else self.offset

        def seat_value(seat, best_response):
            def walk(id_, reach):
                if id_ in u:
                    mat = u[id_][seat]
                    return (mat if seat == 0 else mat.T) @ reach
                node = self.nodes[id_]
                children = node['children']
                if node['actor'] != seat:
                    # Carry only opponent reach. Compatibility is in the leaf matrix.
                    return sum(walk(child, reach * probs) for child, probs in zip(children, policy[id_], strict=True))
                values = np.stack([walk(child, reach) for child in children])
                return values.max(axis=0) if best_response else (values * policy[id_]).sum(axis=0)

            values = walk(0, self.weights[1 - seat])
            return float(values @ self.weights[seat] / self.normalizer + offs[seat])

        # Independent f64 response for each seat; no complement, other-seat optimum,
        # or utility matrix is used to compute either original-game BR.
        ev = [seat_value(seat, False) for seat in (0, 1)]
        br = [seat_value(seat, True) for seat in (0, 1)]
        gains = [b - e for b, e in zip(br, ev, strict=True)]
        check(min(gains) >= -LP_TOL_BB, 'f64 BR below profile EV')
        result = {'ev_bb': ev, 'br_bb': br, 'gain_bb': gains, 'half_nashconv_pct_pot': sum(gains) * 50 / self.pot}
        if not proxy and len(self.totals) == 1:
            k = self.require_constant()
            check(abs(sum(ev) - k) <= LP_TOL_BB, 'f64 constant-total accounting error')
            result['oop_interval_bb'] = [k - br[1], br[0]]
        return result

    def bound(self, original, proxy):
        lo, hi = self.totals[0] / self.scale, self.totals[-1] / self.scale
        mean = sum(original['ev_bb'])
        half_span = (hi - lo) / 2
        tighter = (hi - mean) / 2
        check(lo - LP_TOL_BB <= mean <= hi + LP_TOL_BB, 'EV total outside support of S')
        proxy_gain = [max(0.0, g) for g in proxy['gain_bb']]
        finite_bound = [half_span + g for g in proxy_gain]
        tighter_bound = [tighter + g for g in proxy_gain]
        check(all(g <= b + LP_TOL_BB for g, b in zip(original['gain_bb'], tighter_bound, strict=True)),
              'original deviation exceeded bound')
        return {'s_range_bb': [lo, hi], 'profile_expected_s_bb': mean, 'half_range_bb': half_span,
                'any_unilateral_gain_bound_bb': finite_bound, 'any_unilateral_gain_bound_pct_gross_pot': [b * 100 / self.pot for b in finite_bound],
                'candidate_specific_gain_bound_bb': tighter_bound}

    def uniform(self):
        return [{'node': i, 'probabilities': [1 / len(n['children'])] * (len(n['children']) * self.dims[n['actor']])}
                for i, n in enumerate(self.nodes) if 'actor' in n]

    def crosscheck(self, f64, native):
        errors = {key: [abs(a - b) for a, b in zip(f64[key], native[key], strict=True)]
                  for key in ('ev_bb', 'br_bb', 'gain_bb')}
        check(max(err for pair in errors.values() for err in pair) <= STOCK_TOL_BB, f'native/f64 disagreement: {errors}')
        return errors
