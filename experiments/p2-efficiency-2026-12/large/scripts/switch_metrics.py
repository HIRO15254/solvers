"""Publish actual Study232 continuation ranges and common-bank metrics.

Run with Python + NumPy: switch_metrics.py --root ROOT [--seed ORIGINAL].
Inputs: ROOT/{A,B,C}/{tree.json,range-T.bin,values-T.bin,eval-T.json} and
ORIGINAL's archived t7500 files, fixed ID CSVs, and bundled companion page.
Writes switch-summary.csv, switch-hands-T.csv, switch-status.json, and the
existing companion GUI under ROOT. Serve ROOT over HTTP to view index.html.

ID gaps are action a minus b in bb. Fixed membership AND weights come from
published t7500 ID; dynamic membership requires both native average actions
in [10%,90%], positive approximate reach, with weight = combos × own reach ×
product of opponents' mean reaches × p(a) × p(b). Opponent reach here ignores
inter-seat blockers, as in the archived forward-ID diagnostics. Dynamic
comparisons have their own distinct common rows, weighted by the reference
snapshot; native-snapshot statistics use that snapshot's own weights.
RFI bias is the weighted mean of the absolute seat-level signed gaps. Full
range TV is combo-weighted (each decision node counts equally, including
unreached nodes); ID TV also weights class TV but may count a hand at a node
once per qualifying action pair. TV normalizes the rounded u16 rows to sum
one; displayed probabilities and dynamic ID use the public u16/65535 codes.
The 1024-board formal EVs are compared to the archived 1024-board formal EV,
never the archived eight-seed means. Missing/unpaired values stay blank.
"""

import argparse
from collections import defaultdict
from contextlib import contextmanager
import csv
from dataclasses import dataclass
from itertools import combinations
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from path_curves import CLASS, COMBOS, HANDS, Q, SEATS, compact, label, np, read_csv

SEED = Path(__file__).resolve().parents[4] / 'runs/large/public/six-232'
ARMS = ('A', 'B', 'C')
MILESTONES = (7625, 7750, 8000)
FIRST, LAST, STEP = 7500, 8000, 25
N = len(HANDS)
PROB_LOW, PROB_HIGH = (Q + 9) // 10, 9 * Q // 10
SEED_LABEL = 'seed'


class Pending(Exception):
    """An artifact cannot yet be advertised."""


def diagnostic(exc):
    if isinstance(exc, OSError) and exc.filename:
        return f'{Path(exc.filename).name}: {exc.strerror}'
    return str(exc)


@contextmanager
def atomic(path, *, binary=False):
    with NamedTemporaryFile(dir=path.parent, prefix='.' + path.name + '.', delete=False,
                            mode='wb' if binary else 'w',
                            encoding=None if binary else 'utf-8-sig',
                            newline=None if binary else '') as stream:
        temp = Path(stream.name)
        try:
            yield stream
            stream.close()
            temp.replace(path)
        finally:
            stream.close()
            temp.unlink(missing_ok=True)


def write_bytes(path, data):
    if path.is_file() and path.read_bytes() == data:
        return
    with atomic(path, binary=True) as out:
        out.write(data)


def write_json(path, data):
    write_bytes(path, (json.dumps(data, separators=(',', ':'), allow_nan=False) + '\n').encode())


def write_csv(path, columns, rows):
    with atomic(path) as out:
        writer = csv.writer(out)
        writer.writerow(columns)
        writer.writerows(rows)


@dataclass(frozen=True)
class Node:
    history: str
    actor: int
    actions: tuple
    labels: tuple
    offset: int
    spot: str

    def slots(self, action):
        return self.offset + action + np.arange(N) * len(self.actions)


@dataclass(frozen=True)
class Pair:
    node: Node
    a: str
    b: str
    spot: str
    name: str

    def fields(self):
        return self.spot, self.name, self.node.history, SEATS[self.node.actor], self.a, self.b


class Layout:
    def __init__(self, seed):
        self.tree = (seed / 'tree.json').read_bytes()
        self.nodes, self.paths, self.links, self.pairs = [], {}, [], []
        self.width, self.blocks = 0, {}
        ia, ib, row_width, pair_groups, node_groups = [], [], [], defaultdict(list), defaultdict(list)
        for i, (history, actor, actions) in enumerate(json.loads(self.tree)):
            path = tuple(history)
            name = compact(path).replace('j', '')
            labels = tuple(map(label, actions))
            raises = tuple(a for a in path if a.startswith('raise-to:'))
            if raises:
                spot = f'vs {len(raises) + 1}bet' + (' jam' if raises[-1].endswith(':all-in') else '')
            else:
                spot = 'RFI' if 'fold' in labels and all(a == 'fold' for a in path) else f'{SEATS[actor]} unopened'
            node = Node(name, actor, tuple(actions), labels, self.width, spot)
            if i:
                parent = self.nodes[self.paths[path[:-1]]]
                self.links.append((self.paths[path[:-1]], parent.actor, parent.slots(parent.actions.index(path[-1]))))
            self.paths[path] = i
            self.nodes.append(node)
            self.width += N * len(labels)
            row_width.append(len(labels))
            node_groups[spot].append(i)

            def describe(j):
                action = labels[j]
                if not action.startswith('raise to '):
                    return action
                if not raises:
                    return 'open'
                return f'{len(raises) + 2}bet' + (' jam' if actions[j].endswith(':all-in') else '')

            # Match the published convention: raise > call > fold/check;
            # multiple raises are in menu order, smaller before larger.
            ordered = sorted(range(len(labels)), key=lambda j: (labels[j].startswith('raise to '), labels[j] == 'call', j))
            for b, a in combinations(ordered, 2):
                pair = Pair(node, labels[a], labels[b], spot, f'{describe(a)} - {describe(b)}')
                key = name, pair.a, pair.b
                if key in self.blocks:
                    raise ValueError(f'ambiguous Study232 ID pair: {key}')
                self.blocks[key] = len(self.pairs)
                self.pairs.append(pair)
                ia.append(node.slots(a))
                ib.append(node.slots(b))
                for group in (('spot', spot, '', ''), ('pair', '', pair.name, ''), ('spot_pair', spot, pair.name, '')):
                    pair_groups[group].append(len(self.pairs) - 1)
                focus = 'Jam' if 'jam' in spot or 'jam' in pair.name else describe(a)
                if focus in ('3bet', '4bet', 'Jam'):
                    pair_groups['focus', '', focus, ''].append(len(self.pairs) - 1)
                if spot == 'RFI':
                    pair_groups['rfi_seat', spot, pair.name, SEATS[actor]].append(len(self.pairs) - 1)
        if (len(self.nodes), self.width) != (2576, 966342):
            raise ValueError('expected archived Study232 tree (2576 decisions, 966342 slots)')
        self.ia, self.ib = np.concatenate(ia), np.concatenate(ib)
        self.length = np.repeat(row_width, N)
        self.starts = np.r_[0, np.cumsum(self.length[:-1])]
        self.row = np.repeat(np.arange(self.length.size), self.length)
        self.pair_class = self.row[self.ia]
        self.actors = np.array([p.node.actor for p in self.pairs])
        self.node_actors = np.array([n.actor for n in self.nodes])
        self.node_ids = np.arange(len(self.nodes))
        self.node_groups = [('overall', '', slice(None)),
                            *(('spot', k, np.asarray(v)) for k, v in sorted(node_groups.items()))]
        self.pair_groups = [(('overall', '', '', ''), np.ones(len(self.pairs), dtype=bool)),
                            *((k, np.isin(np.arange(len(self.pairs)), v)) for k, v in sorted(pair_groups.items()))]

    def fixed(self, seed):
        data = {}
        for entry in read_csv(seed / 'id-all-7500-pairs.csv'):
            i = self.blocks[entry['history'], entry['a'], entry['b']]
            if self.pairs[i].fields() != tuple(entry[k] for k in ('spot', 'pair', 'history', 'actor', 'a', 'b')):
                raise ValueError(f'fixed ID metadata disagrees with Study232 tree: {entry}')
            j = i * N + CLASS[entry['hand']]
            if j in data:
                raise ValueError('duplicated fixed ID pair')
            data[j] = entry
        if len(data) != 8880:
            raise ValueError(f'expected 8880 fixed ID pairs, got {len(data)}')
        idx = np.array(sorted(data))
        weights = np.array([float(data[j]['weight']) for j in idx])
        if not (np.isfinite(weights) & (weights > 0)).all():
            raise ValueError('invalid fixed ID weight')
        return idx, weights, [data[j] for j in idx]

    def normalized(self, code):
        return code / np.add.reduceat(code, self.starts)[self.row]

    def dynamic(self, code):
        a, b = code[self.ia], code[self.ib]
        idx = np.flatnonzero((a >= PROB_LOW) & (a <= PROB_HIGH) & (b >= PROB_LOW) & (b <= PROB_HIGH))
        # Keep path-dependent own reach exact for each class, using the
        # quantized probabilities. Only the product across seats is approximate.
        reach = np.empty((len(self.nodes), len(SEATS), N))
        reach[0] = 1
        for i, (parent, actor, slots) in enumerate(self.links, 1):
            reach[i] = reach[parent]
            reach[i, actor] *= code[slots] / Q
        opponent = reach @ (COMBOS / 1326)
        opponent[self.node_ids, self.node_actors] = 1
        exposure = (COMBOS * reach[self.node_ids, self.node_actors] * np.prod(opponent, axis=1)[:, None]).ravel()
        weights = exposure[self.pair_class[idx]] * (a[idx] / Q) * (b[idx] / Q)
        keep = weights > 0
        return idx[keep], weights[keep]


@dataclass
class Point:
    arm: str
    t: int
    code: np.ndarray
    policy: np.ndarray
    dynamic: tuple
    meta: dict | None
    ev: np.ndarray | None

    @property
    def bank(self):
        return (self.meta['formal'], self.meta['boards']) if self.meta else None


def evaluation(path, t, layout):
    meta = json.loads((path / f'eval-{t}.json').read_bytes())
    if (not isinstance(meta, dict) or type(meta.get('t')) is not int or meta['t'] != t
            or type(meta.get('formal')) is not bool or type(meta.get('boards')) is not int or meta['boards'] <= 0
            or any(type(meta.get(k)) not in (float, int) or not np.isfinite(meta[k]) for k in ('nash', 'held', 'seconds'))
            or meta['nash'] < 0 or meta['seconds'] < 0):
        raise Pending('invalid eval metadata')
    raw = (path / f'values-{t}.bin').read_bytes()
    if len(raw) != layout.width * 4:
        raise Pending('incomplete value plane')
    values = np.frombuffer(raw, '<f4')
    if np.isinf(values).any() or not np.isfinite(values).any():
        raise Pending('invalid value plane')
    return meta, values


def point(layout, path, arm, t, issues):
    raw = (path / f'range-{t}.bin').read_bytes()
    if len(raw) != layout.width * 4:
        raise Pending('incomplete range planes')
    current, average = np.frombuffer(raw, '<u2').reshape(2, layout.width)
    for plane in (current, average):
        total = np.add.reduceat(plane, layout.starts).astype(np.int64)
        if (2 * np.abs(total - Q) > layout.length).any():
            raise Pending('invalid probabilities: row sum outside u16 rounding bound')
    meta, values = None, None
    if t == FIRST or any((path / f'{prefix}-{t}.{ext}').exists() for prefix, ext in (('eval', 'json'), ('values', 'bin'))):
        try:
            meta, values = evaluation(path, t, layout)
            if t in (FIRST, *MILESTONES) and (not meta['formal'] or meta['boards'] != 1024):
                raise Pending('expected formal 1024-board eval')
        except (OSError, ValueError, Pending) as exc:
            if t == FIRST:
                raise
            meta, values = None, None
            issues.append(f'{arm}/{t} eval: {diagnostic(exc)}')
    return Point(arm, t, average, layout.normalized(average), layout.dynamic(average), meta, values)


def verify_seed(layout, seed, fixed, baseline):
    idx, weights, entries = fixed
    a, b = layout.ia[idx], layout.ib[idx]
    gap = baseline.ev[a].astype(float) - baseline.ev[b]
    np.testing.assert_allclose(gap, [float(r['formal_delta']) for r in entries], rtol=0, atol=1e-13)
    for slots, col in ((a, 'p_a'), (b, 'p_b')):
        np.testing.assert_allclose(baseline.code[slots] / Q, [float(r[col]) for r in entries],
                                   rtol=0, atol=.500000001 / Q)
    groups = defaultdict(list)
    for i, r in enumerate(entries):
        groups[r['spot'], r['pair']].append(i)
    archived = {(r['spot'], r['pair']): r for r in read_csv(seed / 'id-all-7500-summary.csv')}
    if groups.keys() != archived.keys():
        raise ValueError('archived spot/pair groups differ')
    for k, members in groups.items():
        r = archived[k]
        w, g = weights[members], gap[members]
        if len(w) != int(r['n']):
            raise ValueError(f'archived ID count differs for {k}')
        np.testing.assert_allclose([w.sum(), np.average(g, weights=w), np.average(abs(g), weights=w)],
                                   [float(r[c]) for c in ('mass', 'formal', 'formal_mae')], rtol=0, atol=2e-12)
    return dict(fixed_pairs=len(idx), formal_spot_pair_groups=len(groups),
                dynamic_pairs=len(baseline.dynamic[0]),
                fixed_dynamic_overlap=int(np.intersect1d(idx, baseline.dynamic[0], assume_unique=True).size))


def average(values, weights):
    return float(np.average(values, weights=weights)) if weights.size else None


def ev_scores(a, b, weights, actors):
    good = np.isfinite(a) & np.isfinite(b)
    if not good.any():
        return dict(ev_pairs=0, ev_weight=0.0)
    gap, w = a[good] - b[good], weights[good]
    by_seat = np.bincount(actors[good], weights=gap * w, minlength=len(SEATS))
    return dict(ev_pairs=int(good.sum()), ev_weight=float(w.sum()), gap_signed_bb=average(gap, w),
                gap_mae_bb=average(abs(gap), w), positive_weight_fraction=average(gap > 0, w),
                seat_bias_bb=float(abs(by_seat).sum() / w.sum()))


def compatible(x, y):
    # These runs use the archived formal seed/configuration. A light result
    # may be displayed, but can't be subtracted from the formal seed.
    return x.bank == y.bank == (True, 1024)


def comparison(layout, subject, ref, fixed):
    identity = dict(t=subject.t, arm=subject.arm, ref=ref.arm, ref_t=ref.t)
    same = subject is ref
    linked = compatible(subject, ref)
    if subject.meta is not None:
        m = subject.meta
        row = dict(identity, cohort='evaluation', level='overall', boards=m['boards'], formal=m['formal'],
                   nash_conv_bb=m['nash'], held_bb=m['held'], nash_conv_bb_per_seat=m['nash'] / len(SEATS),
                   held_bb_per_seat=m['held'] / len(SEATS), eval_seconds=m['seconds'])
        if linked:
            row['nash_conv_shift_bb'] = m['nash'] - ref.meta['nash']
            row['held_shift_bb'] = m['held'] - ref.meta['held']
            row['nash_conv_shift_bb_per_seat'] = row['nash_conv_shift_bb'] / len(SEATS)
            row['held_shift_bb_per_seat'] = row['held_shift_bb'] / len(SEATS)
        yield row
    tv = (np.add.reduceat(abs(subject.policy - ref.policy), layout.starts) * .5 if not same
          else np.zeros(layout.starts.size))
    tv_matrix = tv.reshape(-1, N)
    for level, spot, node_ids in layout.node_groups:
        subset = tv_matrix[node_ids]
        yield dict(identity, cohort='all_ranges', level=level, spot=spot,
                   hands=subset.size, nodes=len(subset), range_tv=float(np.mean(subset @ COMBOS / COMBOS.sum())),
                   max_range_tv=float(subset.max()))

    dyn, dyn_w = subject.dynamic
    ref_dyn, ref_w = ref.dynamic
    common, _, ref_j = np.intersect1d(dyn, ref_dyn, assume_unique=True, return_indices=True)
    union = [('fixed_7500', fixed[0], fixed[1]), ('dynamic_10_90', dyn, dyn_w)]
    if not same:
        union.append(('dynamic_common_10_90', common, ref_w[ref_j]))
    for cohort, idx, w in union:
        blocks = idx // N
        actor = layout.actors[blocks]
        a, b = layout.ia[idx], layout.ib[idx]
        ra, rb = ref.code[a] / Q, ref.code[b] / Q
        pa, pb = subject.code[a] / Q, subject.code[b] / Q
        da, db = pa - ra, pb - rb
        tv_id = tv[layout.pair_class[idx]]
        if subject.ev is not None:
            va, vb = subject.ev[a].astype(float), subject.ev[b].astype(float)
        if linked:
            ea, eb = ref.ev[a].astype(float), ref.ev[b].astype(float)
        for (level, spot, pair, seat), keep in layout.pair_groups:
            use = keep[blocks]
            if not use.any():
                continue
            weight = w[use]
            row = dict(identity, cohort=cohort, level=level, spot=spot, pair=pair, seat=seat,
                       pairs=int(use.sum()), weight=float(weight.sum()), p_a=average(pa[use], weight),
                       p_b=average(pb[use], weight), p_a_shift=average(da[use], weight), p_b_shift=average(db[use], weight),
                       p_a_mae=average(abs(da[use]), weight), p_b_mae=average(abs(db[use]), weight),
                       range_tv=average(tv_id[use], weight), max_range_tv=float(tv_id[use].max()))
            if cohort == 'dynamic_10_90':
                row.update(ref_dynamic_pairs=int(keep[ref_dyn // N].sum()), common_dynamic_pairs=int(keep[common // N].sum()))
            if subject.ev is not None:
                row.update(boards=subject.meta['boards'], formal=subject.meta['formal'])
                row.update(ev_scores(va[use], vb[use], weight, actor[use]))
            if linked:
                matched = use & np.isfinite(va) & np.isfinite(vb) & np.isfinite(ea) & np.isfinite(eb)
                ww = w[matched]
                lhs, rhs = va[matched] - vb[matched], ea[matched] - eb[matched]
                row.update(paired_ev_pairs=ww.size, paired_ev_weight=float(ww.sum()))
                if ww.size:
                    diff = lhs - rhs
                    before = ev_scores(ea[matched], eb[matched], ww, actor[matched])
                    after = ev_scores(va[matched], vb[matched], ww, actor[matched])
                    row.update(ref_gap_signed_bb=before['gap_signed_bb'], ref_gap_mae_bb=before['gap_mae_bb'],
                               ref_seat_bias_bb=before['seat_bias_bb'],
                               gap_signed_shift_bb=average(diff, ww), gap_shift_mae_bb=average(abs(diff), ww),
                               gap_mae_shift_bb=after['gap_mae_bb'] - before['gap_mae_bb'],
                               seat_bias_shift_bb=after['seat_bias_bb'] - before['seat_bias_bb'],
                               ev_a_shift_mae_bb=average(abs(va[matched] - ea[matched]), ww),
                               ev_b_shift_mae_bb=average(abs(vb[matched] - eb[matched]), ww))
            yield row


SUMMARY = '''t arm ref ref_t cohort level spot pair seat hands nodes pairs weight ref_dynamic_pairs
common_dynamic_pairs boards formal nash_conv_bb held_bb nash_conv_bb_per_seat held_bb_per_seat
nash_conv_shift_bb held_shift_bb nash_conv_shift_bb_per_seat held_shift_bb_per_seat eval_seconds
p_a p_b p_a_shift p_b_shift p_a_mae p_b_mae range_tv max_range_tv ev_pairs ev_weight gap_signed_bb
 gap_mae_bb positive_weight_fraction seat_bias_bb paired_ev_pairs paired_ev_weight ref_gap_signed_bb
ref_gap_mae_bb ref_seat_bias_bb gap_signed_shift_bb gap_shift_mae_bb gap_mae_shift_bb
seat_bias_shift_bb ev_a_shift_mae_bb ev_b_shift_mae_bb'''.split()
HAND_KEYS = ('t', 'spot', 'pair', 'history', 'seat', 'a', 'b', 'hand', 'fixed_weight')
ARM_KEYS = ('p_a', 'p_b', 'dynamic_weight', 'eval_boards', 'eval_formal', 'ev_a_bb', 'ev_b_bb', 'ev_gap_bb')
HAND_COLUMNS = (*HAND_KEYS, *(f'{arm}_{key}' for arm in (SEED_LABEL, *ARMS) for key in ARM_KEYS))


def hand_rows(layout, fixed, points, t):
    idx = np.unique(np.concatenate([fixed[0], *(p.dynamic[0] for p in points.values())]))
    a, b = layout.ia[idx], layout.ib[idx]
    weights = dict(zip(*fixed[:2], strict=True))
    columns = {}
    for arm, p in points.items():
        pa, pb = p.code[a] / Q, p.code[b] / Q
        dynamic = dict(zip(*p.dynamic, strict=True))
        va, vb = (p.ev[a].astype(float), p.ev[b].astype(float)) if p.ev is not None else (None, None)
        bank = (p.meta['boards'], p.meta['formal']) if p.meta is not None else (None, None)
        columns[arm] = pa, pb, dynamic, bank, va, vb
    for i, j in enumerate(idx):
        fields = [t, *layout.pairs[j // N].fields(), HANDS[j % N], weights.get(j)]
        for arm in (SEED_LABEL, *ARMS):
            if arm not in columns:
                fields.extend((None,) * len(ARM_KEYS))
                continue
            pa, pb, dynamic, bank, va, vb = columns[arm]
            ea = va[i] if va is not None and np.isfinite(va[i]) else None
            eb = vb[i] if vb is not None and np.isfinite(vb[i]) else None
            fields.extend((pa[i], pb[i], dynamic.get(j), *bank, ea, eb, ea - eb if ea is not None and eb is not None else None))
        yield fields


def dates(path):
    return {t for t in range(FIRST + STEP, LAST + 1, STEP) if (path / f'range-{t}.bin').is_file()}


def stamp(path):
    try:
        s = path.stat()
        return [s.st_size, s.st_mtime_ns, s.st_ino]
    except FileNotFoundError:
        return None


def assets(path, t):
    return [stamp(path / name) for name in (f'range-{t}.bin', f'values-{t}.bin', f'eval-{t}.json')]


def load_cache(root, seed):
    inputs = [stamp(Path(__file__)), stamp(seed / 'tree.json'), stamp(seed / 'id-all-7500-pairs.csv'),
              *assets(seed, FIRST), *[stamp(root / arm / 'tree.json') for arm in ARMS]]
    try:
        cache = json.loads((root / '.switch-metrics-cache.json').read_bytes())
        if cache['inputs'] == inputs:
            return cache
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        pass
    return dict(inputs=inputs, points={})


def install_gui(root, seed, ready):
    archive = root / 'seed'
    archive.mkdir(exist_ok=True)
    for name in ('tree.json', f'range-{FIRST}.bin', f'values-{FIRST}.bin', f'eval-{FIRST}.json'):
        write_bytes(archive / name, (seed / name).read_bytes())
    if (seed / 'roots.json').exists():
        roots = json.loads((seed / 'roots.json').read_bytes())
        write_json(archive / 'roots.json', {str(FIRST): roots[str(FIRST)]})
    for arm, state in ready.items():
        folder = root / arm
        folder.mkdir(exist_ok=True)
        write_json(folder / 'status.json', state)
    page = (seed / 'index.html').read_text(encoding='utf-8')
    marker = '<script type="module">'
    if page.count(marker) != 1:
        raise ValueError('expected bundled SIX_MONITOR companion HTML')
    router = '''<script>
const arm = ['A','B','C'].find(a => a === new URLSearchParams(location.search).get('arm')) ?? 'A';
const originalFetch = window.fetch.bind(window);
window.fetch = (path, ...options) => {
  if (typeof path !== 'string') return originalFetch(path, ...options);
  if (path === 'tree.json' || path === 'roots.json' || /^(range|values|eval)-7500\\./.test(path))
    return originalFetch('seed/' + path, ...options);
  if (path === 'status.json' || /^(range|values|eval)-[0-9]+\\./.test(path))
    return originalFetch(arm + '/' + path, ...options);
  return originalFetch(path, ...options);
};
document.getElementById('switch-arm').textContent = arm;
</script>
'''
    nav = '''<nav aria-label="Study232 fork" style="padding:12px 20px;display:flex;gap:16px;align-items:center;flex-wrap:wrap">
<strong>Study232 · <span id="switch-arm"></span></strong>
<a href="?arm=A">A · Native</a><a href="?arm=B">B · Mass</a><a href="?arm=C">C · Mass + Ordered 48</a>
<a href="switch-summary.csv">CSV summary</a><a href="physical.csv">独立配札</a>
<a href="live.json">稼働状況</a><a href="switch-status.json">公開時点</a></nav>'''
    if '<body>' not in page:
        raise ValueError('expected companion page body')
    page = page.replace('<body>', '<body>' + nav, 1).replace(marker, router + marker, 1)
    write_bytes(root / 'index.html', page.encode())


def run(root, seed):
    root, seed = root.resolve(), seed.resolve()
    if root == seed or root in seed.parents:
        raise ValueError('publication root must not overwrite the seed archive')
    root.mkdir(parents=True, exist_ok=True)
    layout = Layout(seed)
    fixed = layout.fixed(seed)
    baseline = point(layout, seed, SEED_LABEL, FIRST, [])
    verified = verify_seed(layout, seed, fixed, baseline)
    folders, tree_issues = {}, []
    for arm in ARMS:
        path = root / arm
        try:
            tree = (path / 'tree.json').read_bytes()
        except FileNotFoundError:
            if dates(path):
                tree_issues.append(f'{arm}: tree.json pending')
            continue
        if tree != layout.tree:
            tree_issues.append(f'{arm}: tree.json does not match the original Study232 tree')
            continue
        folders[arm] = path
    all_dates = sorted({FIRST}.union(*(dates(path) for path in folders.values())))
    cache = load_cache(root, seed)
    updated, summary, issues = {}, [], list(tree_issues)
    ready = {arm: dict(phase=2, t=FIRST, target=LAST, saved=FIRST, saved_phase=2, state='公開待ち',
                       ranges=[FIRST], evals=[FIRST]) for arm in ARMS}
    details = {}
    for t in all_dates:
        # Validate every changed point. Unchanged slots and details are reused
        # together; a newly arrived EV or arm invalidates that date's joins.
        files = {arm: assets(path, t) for arm, path in folders.items()} if t != FIRST else {}
        key = str(t)
        filename = f'switch-hands-{t}.csv'
        previous = cache['points'].get(key)
        if previous is not None and previous['files'] == files and (not previous['arms'] or (root / filename).is_file()):
            report = previous
        else:
            points, date_issues = {}, []
            if t == FIRST:
                points[SEED_LABEL] = baseline
            for arm, marks in files.items():
                if marks[0] is None:
                    continue
                try:
                    p = point(layout, folders[arm], arm, t, date_issues)
                    if assets(folders[arm], t) != marks:
                        raise Pending('input changed while reading')
                except (OSError, ValueError, Pending) as exc:
                    date_issues.append(f'{arm}/{t} range: {diagnostic(exc)}')
                    continue
                points[arm] = p
            rows = []
            if points:
                for p in points.values():
                    rows.extend(comparison(layout, p, baseline, fixed))
                for ref, arm in combinations(points, 2):
                    rows.extend(comparison(layout, points[arm], points[ref], fixed))
                write_csv(root / filename, HAND_COLUMNS, hand_rows(layout, fixed, {SEED_LABEL: baseline, **points}, t))
            report = dict(files=files, arms={arm: p.meta is not None for arm, p in points.items()},
                          issues=date_issues, rows=rows)
        updated[key] = report
        summary.extend(report['rows'])
        issues.extend(report['issues'])
        if report['arms']:
            details[key] = filename
        for arm, has_eval in report['arms'].items():
            if arm == SEED_LABEL:
                continue
            ready[arm]['ranges'].append(t)
            if has_eval:
                ready[arm]['evals'].append(t)
    live = root / 'live.json'
    if not live.exists():
        write_json(live, dict(state='準備中', arms={}))
    progress = json.loads(live.read_bytes())['arms']
    for arm, state in ready.items():
        status = progress.get(arm, {})
        state['t'] = max(state['ranges'][-1], status.get('t', FIRST))
        state['saved'] = status.get('saved', FIRST)
        if status.get('done') and all(t in state['evals'] for t in MILESTONES):
            state['state'] = 'done'
        elif state['t'] > FIRST:
            state['state'] = '一部公開済み'
    write_csv(root / 'switch-summary.csv', SUMMARY, ([row.get(k) for k in SUMMARY] for row in summary))
    install_gui(root, seed, ready)
    write_json(root / 'switch-status.json', dict(seed_t=FIRST, verification=verified, arms=ready,
                                                summary='switch-summary.csv', details=details, issues=issues))
    write_json(root / '.switch-metrics-cache.json', dict(inputs=cache['inputs'], points=updated))
    for issue in issues:
        print(issue)
    print('Verified', verified, '; published', len(summary), 'summary rows and', len(details), 'detail dates')


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n', 1)[0])
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--seed', type=Path, default=SEED)
    args = parser.parse_args()
    run(args.root, args.seed)


if __name__ == '__main__':
    main()
