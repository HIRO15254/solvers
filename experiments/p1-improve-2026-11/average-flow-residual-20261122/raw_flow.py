"""Fixed-topology raw f32 payload, recursive decode and full bit census."""
from dataclasses import dataclass

import numpy as np

F32 = np.dtype('<f4')
U32 = np.dtype('<u4')
TINY = 1e-6
CANCEL_RATIO = 2. ** -20


def check(ok, message):
    if not ok:
        raise ValueError(message)


@dataclass(frozen=True)
class Row:
    node: int
    seat: int
    menu: tuple
    hands: int
    pred: tuple | None
    depth: int

    @property
    def shape(self):
        return len(self.menu), self.hands

    @property
    def retained(self):
        return len(self.menu) - (self.pred is not None)


class Layout:
    def __init__(self, game):
        self.combos = game['combos']
        self.nodes = nodes = game['nodes']
        self.topology = []
        seen = set()

        def walk(i, previous, depth):
            check(0 <= i < len(nodes) and i not in seen, 'expected a connected original public tree')
            seen.add(i)
            n = nodes[i]
            if 'actor' not in n:
                check('p0_raw_chips' in n, 'not an action or terminal node')
                return
            seat, actions, children = n['actor'], tuple(n['actions']), n['children']
            check(seat in (0, 1) and len(actions) == len(children) > 0 and len(set(actions)) == len(actions),
                  'invalid original stock menu')
            self.topology.append(Row(i, seat, actions, len(self.combos[seat]), previous[seat], depth[seat]))
            for k, child in enumerate(children):
                pred = list(previous)
                next_depth = list(depth)
                pred[seat], next_depth[seat] = (i, k), depth[seat] + 1
                walk(child, pred, next_depth)

        walk(0, [None, None], [0, 0])
        check(len(seen) == len(nodes) <= 128 and all(self.combos), 'wrong fixed-river geometry')
        self.rows = sorted(self.topology, key=lambda r: r.node)
        self.by_node = {r.node: r for r in self.rows}
        self.eligible = [r for r in self.rows if r.pred is not None]
        check(bool(self.eligible), 'fixture has no eligible rows')

    def arrays(self, entries):
        check([e['node'] for e in entries] == [r.node for r in self.rows], 'native row order, duplication or count changed')
        result = {r.node: np.asarray(e['probabilities'], dtype=F32).reshape(r.shape)
                  for r, e in zip(self.rows, entries, strict=True)}
        check(all(np.isfinite(v).all() and (v >= 0).all() for v in result.values()), 'invalid original snapshot')
        return result

    def pack(self, raw):
        return b''.join(raw[r.node][:r.retained].tobytes() for r in self.rows)

    def decode(self, packed, raw):
        stored = np.frombuffer(packed, dtype=F32)
        retained = {}
        p = 0
        for row in self.rows:
            k = row.retained * row.hands
            retained[row.node] = stored[p:p+k].reshape(row.retained, row.hands)
            p += k
        check(p == len(stored), 'packed length differs from fixed topology')
        recursive, details = {}, {}
        for row in self.topology:
            siblings = retained[row.node]
            if row.pred is None:
                recursive[row.node] = siblings
                continue
            prev, action = row.pred
            original_parent = raw[prev][action]
            decoded_parent = recursive[prev][action]
            sibling_sum = np.zeros(row.hands, dtype=np.float64)
            for sibling in siblings:
                sibling_sum += sibling  # Explicit left-to-right binary64 additions.
            original_last = raw[row.node][-1]
            parent_omitted = action >= self.by_node[prev].retained
            one_exact = original_parent.astype(np.float64) - sibling_sum
            rec_exact = decoded_parent.astype(np.float64) - sibling_sum
            with np.errstate(over='ignore', invalid='ignore'):
                one, rec = one_exact.astype(F32), rec_exact.astype(F32)
            recursive[row.node] = np.vstack((siblings, rec))
            details[row.node] = {'original': original_last, 'one_level': one, 'recursive': rec,
                                 'original_parent': original_parent, 'recursive_parent': decoded_parent,
                                 'parent_was_omitted': np.full(row.hands, parent_omitted),
                                 'sibling_sum_f64': sibling_sum, 'one_exact_f64': one_exact, 'recursive_exact_f64': rec_exact}
        check(all(np.array_equal(recursive[r.node][:r.retained].view(U32), raw[r.node][:r.retained].view(U32))
                  for r in self.rows), 'stored bits changed')
        keys = next(iter(details.values())).keys()
        bits = {k: np.concatenate([details[r.node][k] for r in self.eligible]) for k in keys}
        for name, vals in (('node', [r.node for r in self.eligible]), ('seat', [r.seat for r in self.eligible]),
                           ('own_depth', [r.depth for r in self.eligible])):
            bits[name] = np.repeat(vals, [r.hands for r in self.eligible])
        bits['hand'] = np.concatenate([np.arange(r.hands) for r in self.eligible])
        return recursive, bits


def raw_stats(layout, raw, packed, bits):
    actual, parent, rec_parent = (bits[k] for k in ('original', 'original_parent', 'recursive_parent'))
    n = actual.size
    one, rec = (bits[k] for k in ('one_level', 'recursive'))
    differs = {key: bits[key].view(U32) != actual.view(U32) for key in ('one_level', 'recursive')}
    om = bits['parent_was_omitted']
    same_parent = parent.view(U32) == rec_parent.view(U32)
    propagation = one.view(U32) != rec.view(U32)
    check(not np.any((~same_parent & ~om) | (propagation & same_parent)), 'propagation without a changed parent')

    def example(i):
        i = int(i)
        node, hand = (int(bits[key][i]) for key in ('node', 'hand'))
        r = layout.by_node[node]
        keys = ('original', 'one_level', 'recursive', 'original_parent', 'recursive_parent')
        values = {key: (float(bits[key][i]) if np.isfinite(bits[key][i]) else None) for key in keys}
        return {'node': node, 'seat': r.seat, 'hand_index': hand, 'hand': layout.combos[r.seat][hand],
                'omitted_action': r.menu[-1], 'parent_node': r.pred[0], 'parent_action_index': r.pred[1],
                'sibling_sum_f64': float(bits['sibling_sum_f64'][i]), 'raw_values': values,
                'raw_bits_hex': {key: f'{bits[key].view(U32)[i]:08x}' for key in keys}}

    def samples(mask):
        return [example(idx[0])] if (idx := np.flatnonzero(mask)).size else []

    def count(mask):
        return int(np.count_nonzero(mask))

    error = {}
    cancelled = {}
    for key, p in (('one_level', parent), ('recursive', rec_parent)):
        z = bits[key]
        error[key] = np.abs(z.astype(np.float64) - actual)
        scale = np.maximum(np.abs(p.astype(np.float64)), np.abs(bits['sibling_sum_f64']))
        exact = bits['one_exact_f64' if key == 'one_level' else 'recursive_exact_f64']
        cancelled[key] = (scale > 0) & np.isfinite(scale) & (np.abs(exact) <= CANCEL_RATIO * scale)

    def selected(mask):
        result = {'cells': count(mask)}
        for key in differs:
            vals = bits[key]
            mismatch = differs[key]
            negative, nonfinite = vals < 0, ~np.isfinite(vals)
            valid_error = mask & np.isfinite(error[key])
            result[key] = {'bit_mismatches': count(mask & mismatch), 'negative': count(mask & negative),
                           'nonfinite': count(mask & nonfinite), 'invalid': count(mask & (negative | nonfinite)),
                           'negative_zero': count(mask & (vals == 0) & np.signbit(vals)),
                           'cancellation': count(mask & cancelled[key]),
                           'cancelled_mismatches': count(mask & cancelled[key] & mismatch),
                           'positive_to_zero': count(mask & (actual > 0) & (vals == 0)),
                           'zero_to_nonzero_finite': count(mask & (actual == 0) & (vals != 0) & ~nonfinite),
                           'max_abs_f32_error': float(error[key][valid_error].max(initial=0.))}
        result['one_vs_recursive_bit_differences'] = count(mask & propagation)
        return result

    all_cells = np.ones(n, dtype=bool)
    full_bytes = sum(x.nbytes for x in raw.values())
    check(full_bytes == len(packed) + 4 * n, 'logical bytes do not match removed slots')
    residual = bits['one_exact_f64'] - actual.astype(np.float64)
    valid = np.isfinite(rec) & (rec >= 0)
    return {'omitted_values': n, 'full_payload_bytes': full_bytes, 'packed_payload_bytes': len(packed),
            'logical_saved_bytes': full_bytes - len(packed), 'eligible_nodes': len(layout.eligible),
            'first_own_nodes': len(layout.rows) - len(layout.eligible),
            'strict_lossless': not bool(differs['recursive'].any()), 'recursive_decodable': bool(valid.all()),
            'overall': selected(all_cells),
            'by_seat': {str(s): selected(bits['seat'] == s) for s in (0, 1)},
            'by_own_depth': {str(d): selected(bits['own_depth'] == d) for d in np.unique(bits['own_depth']).tolist()},
            'by_original_parent': {'zero': selected(parent == 0), 'positive_tiny': selected((parent > 0) & (parent <= TINY)),
                                   'other_positive': selected(parent > TINY)},
            'min_positive_original_parent': float(parent[parent > 0].min()) if (parent > 0).any() else None,
            'one_level_signed_f64_residual': {'min': float(residual.min()), 'max': float(residual.max()),
                                             'max_abs': float(np.abs(residual).max())},
            'propagation': {'omitted_predecessor': count(om), 'changed_predecessor': count(~same_parent),
                            'one_level_exact_rec_wrong': count(~differs['one_level'] & differs['recursive']),
                            'one_level_wrong_rec_exact': count(differs['one_level'] & ~differs['recursive']),
                            'first_changed_by_propagation': samples(propagation)},
            'counterexamples': {'one_level_mismatch': samples(differs['one_level']), 'recursive_mismatch': samples(differs['recursive']),
                                'recursive_invalid': samples(~valid), 'recursive_cancellation_mismatch': samples(cancelled['recursive'] & differs['recursive']),
                                'recursive_mismatch_at_tiny_or_zero_parent': samples(differs['recursive'] & (parent <= TINY))}}


def policy(layout, raw):
    out = []
    for r in layout.rows:
        p = raw[r.node].astype(np.float64)
        check(np.isfinite(p).all() and (p >= 0).all(), 'refuse to normalize an invalid candidate')
        total = np.zeros(r.hands)
        for action in p:
            total += action
        np.divide(p, total, out=p, where=total > 0)
        p[:, total == 0] = 1. / len(r.menu)
        out.append({'node': r.node, 'probabilities': p.ravel().tolist()})
    return out


def policy_delta(layout, base, candidate):
    out = [{'changed_entries': 0, 'changed_hand_infosets': 0, 'max_abs': 0., 'max_column_tv': 0.} for _ in (0, 1)]
    for r, x, y in zip(layout.rows, base, candidate, strict=True):
        difference = np.abs(np.asarray(x['probabilities']) - y['probabilities']).reshape(r.shape)
        o = out[r.seat]
        o['changed_entries'] += int(np.count_nonzero(difference))
        o['changed_hand_infosets'] += int(np.count_nonzero(difference.any(axis=0)))
        o['max_abs'] = max(o['max_abs'], float(difference.max()))
        o['max_column_tv'] = max(o['max_column_tv'], float(difference.sum(axis=0).max() / 2.))
    return out


def control():
    terminal = {'p0_raw_chips': [0, 0, 0]}

    def n(seat, *children):
        return {'actor': seat, 'children': children, 'actions': [f'action-{i}' for i in range(len(children))]}

    nodes = [n(0, 1, 2), terminal, n(1, 3, 4), n(0, 5, 6), n(0, 10, 11), terminal,
             n(1, 7), n(0, 8, 9), terminal, terminal, terminal, terminal]
    shape = Layout({'nodes': nodes, 'combos': [['one', 'tiny', 'zero'], ['other']]})
    # At node 3 the omitted parent on the node-7 branch changes .625 -> .75.
    entries = {0: [.5, 0., 0., 1., 2.**-30, 0.], 2: [1., 1.], 3: [.25, 2.**-30, 0., .625, 0., 0.],
               4: [2.**-25, 0., 0., 1., 2.**-30, 0.], 6: [1.], 7: [.6875, 0., 0., 0., 0., 0.]}
    raw = shape.arrays([{'node': key, 'probabilities': value} for key, value in entries.items()])
    packed = shape.pack(raw)
    rec, bits = shape.decode(packed, raw)
    stats = raw_stats(shape, raw, packed, bits)
    at = (bits['node'] == 7) & (bits['hand'] == 0)
    check(shape.by_node[3].pred == shape.by_node[4].pred == (0, 1) and shape.by_node[6].retained == 0,
          'bad repeated opponent history or forced-menu predecessor')
    check(rec[4][-1, 0] == 1. and rec[3][-1, 1] == rec[3][-1, 2] == 0.
          and rec[7][-1, 0] == .0625 and bits['one_level'][at].tolist() == [-.0625],
          'round ties/zero or propagation control failed')
    check(stats['recursive_decodable'] and not stats['strict_lossless']
          and stats['by_original_parent']['positive_tiny']['recursive']['cancellation'] > 0,
          'valid-but-not-lossless tiny control failed')
    check(policy_delta(shape, policy(shape, raw), policy(shape, rec))[0]['changed_entries'] > 0, 'policy comparison failed')
    raw[7][0, 0] = 1.
    packed = shape.pack(raw)
    rec, bits = shape.decode(packed, raw)
    bad = raw_stats(shape, raw, packed, bits)
    check(rec[7][-1, 0] == -.25 and not bad['recursive_decodable'], 'negative control was silently clipped')
    return {'valid_recursive_with_one_level_negative': stats, 'invalid_recursive': bad['counterexamples']['recursive_invalid']}
