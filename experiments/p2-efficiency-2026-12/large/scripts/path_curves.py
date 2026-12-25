"""Extract the saved Study232 trajectories, without a solve or network access.

Run from any directory with Python and NumPy. --check validates the generated
CSV cache and rechecks representative source slices, not all 7,500 files.

Training EV is conditional bb from immediately before the actor's alternating
update; regret and current are post-update. The average includes the actor's
pre-update policy, weighted by t² times its own pre-update reach. Evaluator EV
uses the published average, on separate fixed 256/1024-board banks. Missing
training action masses remain blank, never zero or interpolated.

Regret diagnostics are counterfactual values, not conditional EV or NashConv:
we divide the clipped row maximum by the plain six-seat root opponent-combo
scale (1225**5) and the positive DCFR effective age D_t=d_t*(D_{t-1}+1),
d_t=t**1.5/(1+t**1.5). The same units rescale signed action regrets. Actual
weights depend on each action's sign history and blocker-conditioned reach;
this reference scaling is not an undiscounted regret or a bound. Dense
one-step innovations undo the action's *actual* sign-based discount before
subtracting the previous regret and use only the root mass as denominator.

Policy movement is class total variation (half L1; 0..1), combo-weighted,
with an additional fixed approximate 7500 exposure weighting on the wide
snapshots. ID weights and membership are always the published 7500 pairs;
because some training actions have zero mass the learning aggregate reports
observed support and is conditional on that support, while eval must be complete.
"""
import argparse
from collections import defaultdict
from contextlib import ExitStack
import csv
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path

for variable in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS'):
    os.environ[variable] = '1'
import numpy as np

ROOT = Path(__file__).resolve().parents[4] / 'runs/large'
MONITOR = Path('E:/Solvers/large-6max/study232/monitor')
PUBLIC = ROOT / 'public/six-232'
OUT = ROOT / 'study232/convergence/paths'
T = 7500
Q = 65535
MASS = 1225.**5
RANKS = 'AKQJT98765432'
HANDS = tuple(a+b+'s' if i < j else b+a+'o' if i > j else a+b
              for i, a in enumerate(RANKS) for j, b in enumerate(RANKS))
CLASS = {h: i for i, h in enumerate(HANDS)}
COMBOS = np.array([4 if h.endswith('s') else 12 if h.endswith('o') else 6 for h in HANDS])
SEATS = ('BTN', 'SB', 'BB', 'UTG', 'HJ', 'CO')
HISTORY = ('r3ffr12ff', 'fr3fr12ff')
HERO = (1402, 672)
FOCUS_HANDS = ('66', '77', '88')
DENSE = (0, 1, 2, 3, HERO[0])
ANCHORS = (25, 100, 500, 5000, 7400, 7500)
CACHE = 'path-cache.json'
TABLES = ('snapshot', 'dense', 'hands', 'id', 'eval', 'validation')


def digest(raw):
    return sha256(raw).hexdigest()


def file_digest(path):
    with path.open('rb') as f:
        h = sha256()
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def read_csv(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        yield from csv.DictReader(f)


def compact(history):
    return ''.join('r'+a.split(':')[1]+('j' if a.endswith(':all-in') else '')
                   if a.startswith('raise-to:') else 'x' if a == 'check' else a[0]
                   for a in history) or 'root'


def label(action):
    return 'raise to '+action.split(':')[1] if action.startswith('raise-to:') else action.split(':')[0]


def category(path, actor):
    raises = [a for a in path if a.startswith('raise-to:')]
    if not raises:
        return f'{actor} unopened' if actor in ('SB', 'BB') else 'RFI'
    return f'vs {len(raises)+1}bet'+(' jam' if raises[-1].endswith(':all-in') else '')


@dataclass(frozen=True)
class Node:
    path: tuple
    actor: str
    menu: tuple
    offset: int

    @property
    def span(self):
        return slice(self.offset, self.offset+169*len(self.menu))

    def row(self, slab):
        return slab[..., self.span].reshape(*slab.shape[:-1], 169, len(self.menu))

    def slots(self, hand):
        base = self.offset + CLASS[hand]*len(self.menu)
        return range(base, base+len(self.menu))


class Archive:
    def __init__(self, monitor, public):
        self.monitor, self.public = monitor, public
        tree = (monitor/'tree.json').read_bytes()
        assert tree == (public/'tree.json').read_bytes(), 'public/local tree differs'
        self.nodes, self.focus, self.groups, self.count = [], {}, defaultdict(list), 0
        self.tree_digest = digest(tree)
        for i, (path, seat, menu) in enumerate(json.loads(tree)):
            n = Node(tuple(path), SEATS[seat], tuple(menu), self.count)
            self.nodes.append(n)
            self.groups[category(n.path, n.actor)].append(i)
            self.count = n.span.stop
        assert len(self.nodes) == 2576 and self.count == 966342
        self.by_path = {n.path: i for i, n in enumerate(self.nodes)}
        # Include jam identity: the public pair labels omit it, but a history
        # cannot contain both jam and non-jam with the same raise-to size here.
        self.by_name = {compact(n.path).replace('j', ''): i for i, n in enumerate(self.nodes)}
        assert len(self.by_name) == len(self.nodes)
        assert tuple(self.by_name[h] for h in HISTORY) == HERO
        for i, hist, seat in zip(HERO, HISTORY, ('UTG', 'HJ'), strict=True):
            n = self.nodes[i]
            assert compact(n.path) == hist and n.actor == seat
            assert n.menu == ('fold', 'call:9', 'raise-to:36')
        self.focus_count = 0
        for i in json.loads((monitor/'focus.json').read_bytes()):
            n = self.nodes[i]
            self.focus[i] = Node(n.path, n.actor, n.menu, self.focus_count)
            self.focus_count = self.focus[i].span.stop
        assert list(self.focus)[:4] == list(DENSE[:4]) and HERO[1] not in self.focus
        for i, seat in enumerate(('UTG', 'HJ', 'CO', 'BTN')):
            assert self.nodes[i].path == ('fold',)*i and self.nodes[i].actor == seat
            assert self.nodes[i].menu == ('fold', 'raise-to:3')

    def focus_slices(self, t, proof=None):
        path = self.monitor/f'focus-{t}.bin'
        assert path.stat().st_size == self.focus_count*16, path
        if proof is not None:
            dense = decode(path, '<f8', (2, self.focus_count), proof[path.name])
            return {i: self.focus[i].row(dense) for i in DENSE}
        # Read only two contiguous ranges in each slab, not the other 19 nodes.
        first_count = self.focus[3].span.stop
        utg = self.focus[HERO[0]]
        with path.open('rb', buffering=0) as f:
            def read(start, count):
                f.seek(start*8)
                return np.frombuffer(f.read(count*8), '<f8')
            rfi = np.stack([read(start, first_count) for start in (0, self.focus_count)])
            utg_values = np.stack([read(start+utg.offset, utg.span.stop-utg.offset)
                                   for start in (0, self.focus_count)])
        return {**{i: self.focus[i].row(rfi) for i in DENSE[:4]}, HERO[0]: utg_values.reshape(2, 169, 3)}

    def proof(self, t):
        return json.loads((self.monitor/f'sha256-{t}.json').read_bytes())

    def feedback(self, t, proof):
        path = self.monitor/f'feedback-{t}.bin'
        return decode(path, '<f8', (2, self.count), proof[path.name])

    def strategy(self, t, crosscheck=False):
        path = self.monitor/f'range-{t}.bin'
        data = decode(path, '<u2', (2, self.count))
        if crosscheck:
            np.testing.assert_array_equal(data, decode(self.public/path.name, '<u2', data.shape))
        return data

    def evaluation(self, t, crosscheck=False):
        meta = self.public/f'eval-{t}.json'
        values = self.public/f'values-{t}.bin'
        raw = meta.read_bytes()
        d = json.loads(raw)
        formal = t % 500 == 0
        assert d['t'] == t and d['formal'] is formal and d['boards'] == (1024 if formal else 256), meta
        data = decode(values, '<f4', (self.count,))
        if crosscheck:
            assert raw == (self.monitor/meta.name).read_bytes()
            np.testing.assert_array_equal(data, decode(self.monitor/values.name, '<f4', data.shape))
        return d, data

    def exposure(self, policy):
        prefix = {(): np.ones((6, 169))}
        exposure = np.empty((len(self.nodes), 169))
        for i, node in enumerate(self.nodes):
            if node.path:
                parent = self.nodes[self.by_path[node.path[:-1]]]
                p = prefix[node.path[:-1]].copy()
                p[SEATS.index(parent.actor)] *= parent.row(policy)[:, parent.menu.index(node.path[-1])]
                prefix[node.path] = p
            else:
                p = prefix[()]
            seat = SEATS.index(node.actor)
            others = np.arange(6) != seat
            exposure[i] = COMBOS * p[seat] * np.prod((p[others]*COMBOS).sum(1)/1326)
        return exposure.ravel()


def decode(path, dtype, shape, expected_digest=None):
    raw = path.read_bytes()
    if expected_digest is not None:
        assert digest(raw) == expected_digest, f'archive checksum mismatch: {path}'
    return np.frombuffer(raw, dtype).reshape(shape)


def partitions(starts, slab):
    total = np.add.reduceat(slab, starts)
    assert np.all(total > 0), 'empty encoded policy row'
    return total


def row_p(code):
    return code/code.sum(-1, keepdims=True)


def rm(regret):
    positive = np.maximum(regret, 0.)
    total = positive.sum(-1, keepdims=True)
    return np.divide(positive, total, out=np.full_like(positive, 1/regret.shape[-1]), where=total > 0)


def mean(x, w):
    return np.sum(x*w)/w.sum()


def finite(value):
    return value if np.isfinite(value) else None


def matching_codes(policy, code):
    return float(np.max(np.abs(policy*Q-code)))


class IdPairs:
    def __init__(self, archive):
        self.rows = [r for r in read_csv(archive.public/'gauge-pairs.csv') if r['in_id'] == '1']
        assert len(self.rows) == 8880
        groups = defaultdict(list)
        ia, ib = [], []
        for j, r in enumerate(self.rows):
            n = archive.nodes[archive.by_name[r['history']]]
            assert r['actor'] == n.actor
            slots = n.slots(r['hand'])
            menu = tuple(map(label, n.menu))
            ia.append(slots[menu.index(r['a'])])
            ib.append(slots[menu.index(r['b'])])
            groups['family', r['family']].append(j)
            groups['spot', r['spot']].append(j)
            groups['spot_pair', r['spot']+' | '+r['pair']].append(j)
        assert len(set(zip(ia, ib))) == len(ia)
        self.ia, self.ib = np.asarray(ia), np.asarray(ib)
        self.weight = np.array([float(r['weight']) for r in self.rows])
        assert (self.weight > 0).all() and np.isfinite(self.weight).all()
        self.groups = [(('overall', 'all'), np.arange(len(ia))),
                       *((key, np.asarray(idx)) for key, idx in sorted(groups.items()))]

    def emit(self, out, t, series, boards, values):
        delta = values[self.ia].astype(float)-values[self.ib]
        valid = np.isfinite(delta)
        assert series == 'training' or valid.all(), (t, series, np.count_nonzero(valid))
        for (level, group), idx in self.groups:
            observed = idx[valid[idx]]
            w, ev = self.weight[observed], delta[observed]
            out(dict(iteration=t, series=series, boards=boards, level=level, group=group,
                     fixed_pairs=len(idx), observed_pairs=len(observed), fixed_weight=self.weight[idx].sum(),
                     observed_weight=w.sum(), weight_coverage=w.sum()/self.weight[idx].sum(),
                     mae_bb=mean(abs(ev), w) if len(ev) else None,
                     signed_bb=mean(ev, w) if len(ev) else None,
                     positive_pairs=np.count_nonzero(ev > 0),
                     positive_weight_pct=100*mean(ev > 0, w) if len(ev) else None))

    def verify_7500(self, archive, evaluation, code):
        a, b = evaluation[self.ia], evaluation[self.ib]
        for actual, key in ((a, 'ev_a_formal'), (b, 'ev_b_formal'), (a.astype(float)-b, 'formal_display')):
            np.testing.assert_allclose(actual, [float(r[key]) for r in self.rows], rtol=0, atol=1e-12)
        for slots, key in ((self.ia, 'p_a'), (self.ib, 'p_b')):
            np.testing.assert_allclose(code[slots]/Q, [float(r[key]) for r in self.rows], rtol=0, atol=.500000001/Q)
        by_group = dict(self.groups)
        for r in read_csv(archive.public/'id-all-7500-summary.csv'):
            idx = by_group['spot_pair', r['spot']+' | '+r['pair']]
            ev = a[idx].astype(float)-b[idx]
            w = self.weight[idx]
            assert len(idx) == int(r['n'])
            np.testing.assert_allclose([w.sum(), mean(ev, w), mean(abs(ev), w)],
                                       [float(r[k]) for k in ('mass', 'formal', 'formal_mae')], rtol=0, atol=2e-12)


def verify_paired(archive, t, values, strategy):
    for r in read_csv(archive.public/'id-5000-7500-paired.csv'):
        i = ('UTG', 'HJ', 'CO', 'BTN').index(r['seat'])
        fold, raise_ = archive.nodes[i].slots(r['hand'])
        assert abs(float(values[raise_])-float(values[fold])-float(r[f'formal{t}_bb'])) <= 1.1e-6
        assert abs(strategy[raise_]/Q*100-float(r[f'open_{t}_pct'])) <= .500000001*100/Q+1e-6


class Wide:
    def __init__(self, archive, end):
        lengths = np.repeat([len(n.menu) for n in archive.nodes], 169)
        self.starts = np.r_[0, np.cumsum(lengths[:-1])]
        self.rows = np.repeat(np.arange(len(lengths)), lengths)
        self.weight = np.tile(COMBOS, len(archive.nodes))
        self.groups = {'all': slice(None), **{g: (np.asarray(idx)[:, None]*169+np.arange(169)).ravel()
                                             for g, idx in archive.groups.items()}}
        self.end = self.policy(end)
        self.exposure = archive.exposure(self.end)
        self.previous = None

    def policy(self, code):
        return code/partitions(self.starts, code)[self.rows]

    def emit(self, out, t, age, regret, code):
        curr, avg = map(self.policy, code)
        per_row = {'current_vs_average_tv': (curr, avg), 'current_to_final_average_tv': (curr, self.end),
                   'average_to_final_average_tv': (avg, self.end)}
        if self.previous is not None:
            per_row.update(current_step_tv=(curr, self.previous[0]), average_step_tv=(avg, self.previous[1]))
        tv = {k: np.add.reduceat(abs(a-b), self.starts)*.5 for k, (a, b) in per_row.items()}
        peak = np.maximum(np.maximum.reduceat(regret, self.starts), 0)/(MASS*age)
        for group, idx in self.groups.items():
            w, exposure = self.weight[idx], self.exposure[idx]
            result = dict(iteration=t, category=group, nodes=len(w)//169, infosets=len(w),
                          positive_discount_age=age, positive_regret_root_bb_per_eff_iter=mean(peak[idx], w),
                          active_regret_combo_share=mean(peak[idx] > 0, w), fixed_7500_exposure=exposure.sum())
            for key in ('current_step_tv', 'average_step_tv', 'current_vs_average_tv',
                        'current_to_final_average_tv', 'average_to_final_average_tv'):
                data = tv[key][idx] if key in tv else None
                result[key] = mean(data, w) if data is not None else None
                result[key+'_exposure'] = mean(data, exposure) if data is not None and exposure.sum() else None
            out(result)
        self.previous = curr, avg


def dense_emit(out, t, node, age, ev, regret, previous, before, current, avg, avg_before, end, own):
    delta = ev[:, -1]-ev[:, 0]
    valid = np.isfinite(delta)
    w = COMBOS[valid]
    def tv(a, b):
        return mean(abs(a-b).sum(1)*.5, COMBOS)
    out(dict(iteration=t, history=compact(node.path), actor=node.actor, category=category(node.path, node.actor),
             positive_discount_age=age, positive_regret_root_bb_per_eff_iter=mean(np.maximum(regret.max(1), 0), COMBOS)/(MASS*age),
             active_regret_combo_share=mean(regret.max(1) > 0, COMBOS),
             current_step_tv=tv(current, before), average_step_tv=tv(avg, avg_before) if t > 1 else None,
             current_vs_average_tv=tv(current, avg), current_to_final_average_tv=tv(current, end),
             average_to_final_average_tv=tv(avg, end), combo_mean_current_last_action=mean(current[:, -1], COMBOS),
             combo_mean_average_last_action=mean(avg[:, -1], COMBOS), own_reach_combo_mean=mean(own, COMBOS),
             learning_last_minus_first_valid_classes=valid.sum(),
             learning_last_minus_first_signed_bb=mean(delta[valid], w) if len(w) else None,
             learning_last_minus_first_mae_bb=mean(abs(delta[valid]), w) if len(w) else None,
             max_abs_regret_step_root_bb=np.max(abs(regret-previous))/MASS))


def hands_emit(out, t, node, cadence, age, ev, regret, before, curr, avg, innovation, evaluated, meta):
    for hand in FOCUS_HANDS:
        c = CLASS[hand]
        row = dict(iteration=t, actor=node.actor, history=compact(node.path), hand=hand, cadence=cadence,
                   eval_series=('formal' if meta['formal'] else 'light') if meta else None,
                   boards=meta['boards'] if meta else None, positive_discount_age=age)
        for j, a in enumerate(('fold', 'call', 'raise4')):
            row['pre_'+a] = before[c, j] if before is not None else None
            row['current_'+a] = curr[c, j]
            row['average_'+a] = avg[c, j]
            row['regret_'+a+'_raw'] = regret[c, j]
            row['regret_'+a+'_root_bb_per_eff_iter'] = regret[c, j]/(MASS*age)
            row['instant_regret_'+a+'_root_bb'] = innovation[c, j]/MASS if innovation is not None else None
            row['learning_ev_'+a+'_bb'] = finite(ev[c, j])
            row['eval_ev_'+a+'_bb'] = finite(evaluated[c, j]) if evaluated is not None else None
        for name, a, b in (('call_minus_fold', 1, 0), ('raise4_minus_fold', 2, 0), ('raise4_minus_call', 2, 1)):
            learning = finite(ev[c, a]-ev[c, b])
            evaluation = finite(float(evaluated[c, a])-float(evaluated[c, b])) if evaluated is not None else None
            row['learning_'+name+'_bb'] = learning
            row['eval_'+name+'_bb'] = evaluation
            row['learning_minus_eval_'+name+'_bb'] = learning-evaluation if learning is not None and evaluation is not None else None
            row['regret_'+name+'_root_bb_per_eff_iter'] = (regret[c, a]-regret[c, b])/(MASS*age)
        out(row)


def make_writer(stack, path):
    file = stack.enter_context(path.open('w', encoding='utf-8', newline=''))
    writer = None
    def emit(row):
        nonlocal writer
        if writer is None:
            writer = csv.DictWriter(file, fieldnames=list(row))
            writer.writeheader()
        writer.writerow(row)
    return emit


def compute(archive, out):
    fixed_id = IdPairs(archive)
    final = archive.strategy(T, crosscheck=True)[1]
    wide = Wide(archive, final)
    dense_end = {i: row_p(archive.nodes[i].row(final)) for i in DENSE}
    sums = {i: np.zeros_like(dense_end[i]) for i in DENSE}
    previous = {i: np.zeros_like(dense_end[i]) for i in DENSE}
    current = {i: np.full_like(dense_end[i], 1/dense_end[i].shape[1]) for i in DENSE}
    average = dict(current)
    eval_before = {}
    age = 0.
    out.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        output = {name: make_writer(stack, out/f'path-{name}.csv.tmp') for name in TABLES}
        for t in range(1, T+1):
            due, anchor = t % 25 == 0, t in ANCHORS
            proof = archive.proof(t) if due else None
            data = archive.focus_slices(t, proof if anchor else None)
            x = t**1.5
            dpos, dneg = x/(x+1), t/(t+1)
            age = dpos*(age+1)
            meta, values = archive.evaluation(t, crosscheck=anchor) if t % 100 == 0 else (None, None)
            if due:
                feedback = archive.feedback(t, proof)
                strategy = archive.strategy(t, crosscheck=anchor)
                current_error = average_error = 0.
                for i, sample in data.items():
                    np.testing.assert_array_equal(archive.nodes[i].row(feedback), sample)
            # The opener's own reach is its pre-update RFI raise at this turn.
            # Preserve it before replacing RFI current with post-update regret matching.
            opener_before = current[0][:, 1]
            for i, (ev, regret) in data.items():
                node = archive.nodes[i]
                before, avg_before = current[i], average[i]
                own = opener_before if i == HERO[0] else np.ones(169)
                sums[i] += (t*t*own[:, None])*before
                s = sums[i].sum(-1, keepdims=True)
                average[i] = np.divide(sums[i], s, out=np.full_like(sums[i], 1/len(node.menu)), where=s>0)
                current[i] = rm(regret)
                dense_emit(output['dense'], t, node, age, ev, regret, previous[i], before, current[i],
                           average[i], avg_before, dense_end[i], own)
                if i == HERO[0]:
                    increment = regret/np.where(regret > 0, dpos, dneg)-previous[i]
                    hands_emit(output['hands'], t, node, 1, age, ev, regret, before, current[i], average[i],
                               increment, node.row(values) if meta else None, meta)
                previous[i] = regret
                if due:
                    saved = node.row(strategy)
                    current_error = max(current_error, matching_codes(current[i], saved[0]))
                    average_error = max(average_error, matching_codes(average[i], saved[1]))
            if due:
                assert current_error <= .50000001 and average_error <= .50000001, (t, current_error, average_error)
                output['validation'](dict(iteration=t, feedback_sha256=proof[f'feedback-{t}.bin'],
                                          focus_matches_feedback=True, dense_current_max_u16_error=current_error,
                                          dense_average_max_u16_error=average_error, public_crosscheck=anchor))
                wide.emit(output['snapshot'], t, age, feedback[1], strategy)
                fixed_id.emit(output['id'], t, 'training', None, feedback[0])
                node = archive.nodes[HERO[1]]
                ev, regret = node.row(feedback)
                cur, avg = node.row(strategy)
                np.testing.assert_allclose(cur/Q, rm(regret), rtol=0, atol=.50000001/Q)
                hands_emit(output['hands'], t, node, 25, age, ev, regret, None, row_p(cur), row_p(avg), None,
                           node.row(values) if meta else None, meta)
            if meta is not None:
                series = 'formal' if meta['formal'] else 'light'
                old = eval_before.get(series)
                output['eval'](dict(iteration=t, series=series, boards=meta['boards'], nash_conv_bb=meta['nash'],
                                    held_bb=meta['held'], evaluator_seconds=meta['seconds'],
                                    previous_same_series_iteration=old['t'] if old else None,
                                    nash_step_bb=meta['nash']-old['nash'] if old else None,
                                    held_step_bb=meta['held']-old['held'] if old else None))
                eval_before[series] = meta
                fixed_id.emit(output['id'], t, series, meta['boards'], values)
                if t in (5000, 7500):
                    verify_paired(archive, t, values, strategy[1])
                if t == T:
                    fixed_id.verify_7500(archive, values, strategy[1])
            if t % 500 == 0:
                print(f'{t}/{T}', flush=True)
    for name in TABLES:
        (out/f'path-{name}.csv.tmp').replace(out/f'path-{name}.csv')
    cache = {
        'script_sha256': file_digest(Path(__file__)), 'tree_sha256': archive.tree_digest,
        'gauge_pairs_sha256': file_digest(archive.public/'gauge-pairs.csv'),
        'focus_layout_sha256': file_digest(archive.monitor/'focus.json'),
        'csv_sha256': {name: file_digest(out/f'path-{name}.csv') for name in TABLES},
    }
    (out/CACHE).write_text(json.dumps(cache, indent=2)+'\n', encoding='utf-8')


def check(archive, out):
    cache = json.loads((out/CACHE).read_bytes())
    assert cache['script_sha256'] == file_digest(Path(__file__)), 'regenerate after script changes'
    assert cache['tree_sha256'] == archive.tree_digest
    assert cache['gauge_pairs_sha256'] == file_digest(archive.public/'gauge-pairs.csv')
    assert cache['focus_layout_sha256'] == file_digest(archive.monitor/'focus.json')
    for name in TABLES:
        assert cache['csv_sha256'][name] == file_digest(out/f'path-{name}.csv'), name
    # Independently verify published EV, exact cadences and selected cached hand
    # rows, including unmatched/missing fields. Do not read whole histories.
    eval_rows = list(read_csv(out/'path-eval.csv'))
    assert [int(r['iteration']) for r in eval_rows] == list(range(100, T+1, 100))
    assert all((r['series'], int(r['boards'])) == (('formal', 1024) if int(r['iteration']) % 500 == 0
                                                  else ('light', 256)) for r in eval_rows)
    fixed = IdPairs(archive)
    id_summary = {(int(r['iteration']), r['series'], r['group']): r for r in read_csv(out/'path-id.csv')
                  if r['level'] == 'overall' or (r['iteration'] == str(T) and r['level'] == 'family')}
    assert {t for t, series, group in id_summary if series == 'training' and group == 'all'} == set(range(25, T+1, 25))
    assert {t for t, series, group in id_summary if series != 'training' and group == 'all'} == set(range(100, T+1, 100))
    needed = {(int(r['iteration']), r['history'], r['hand']): r for r in read_csv(out/'path-hands.csv')
              if int(r['iteration']) in ANCHORS or (int(r['iteration']) == 1 and r['history'] == HISTORY[0])}
    assert len(needed) == 6*len(ANCHORS)+3
    _, regret = archive.focus_slices(1)[HERO[0]]
    actions = ('fold', 'call', 'raise4')
    for hand in FOCUS_HANDS:
        r = needed[1, HISTORY[0], hand]
        c = CLASS[hand]
        for prefix in ('pre_', 'average_'):
            np.testing.assert_allclose([float(r[prefix+a]) for a in actions], np.full(3, 1/3))
        np.testing.assert_array_equal([float(r['regret_'+a+'_raw']) for a in actions], regret[c])
    for t in ANCHORS:
        proof = archive.proof(t)
        feedback = archive.feedback(t, proof)
        policy = archive.strategy(t, crosscheck=True)
        samples = archive.focus_slices(t, proof)
        if t % 100 == 0:
            meta, values = archive.evaluation(t, crosscheck=True)
            r = eval_rows[t//100-1]
            assert float(r['nash_conv_bb']) == meta['nash'] and float(r['held_bb']) == meta['held']
            assert (r['series'] == 'formal') is meta['formal'] and int(r['boards']) == meta['boards']
            if t in (5000, 7500):
                verify_paired(archive, t, values, policy[1])
            if t == T:
                fixed.verify_7500(archive, values, policy[1])
                for (level, group), idx in fixed.groups:
                    if level not in ('overall', 'family'):
                        continue
                    rows = [fixed.rows[j] for j in idx]
                    gap = np.array([float(r['formal_display']) for r in rows])
                    weight = np.array([float(r['weight']) for r in rows])
                    saved = id_summary[t, 'formal', group]
                    assert int(saved['fixed_pairs']) == int(saved['observed_pairs']) == len(idx)
                    np.testing.assert_allclose(
                        [float(saved[k]) for k in ('mae_bb', 'signed_bb', 'positive_weight_pct')],
                        [mean(abs(gap), weight), mean(gap, weight), 100*mean(gap > 0, weight)],
                        rtol=0, atol=1e-12)
        for i in DENSE:
            np.testing.assert_array_equal(samples[i], archive.nodes[i].row(feedback))
        for hist, i in zip(HISTORY, HERO, strict=True):
            node = archive.nodes[i]
            for hand in FOCUS_HANDS:
                r = needed[t, hist, hand]
                for j, a in enumerate(actions):
                    k = node.slots(hand)[j]
                    assert float(r['regret_'+a+'_raw']) == feedback[1, k]
                    learning = r['learning_ev_'+a+'_bb']
                    assert (float(learning) == feedback[0, k]) if learning else np.isnan(feedback[0, k])
                    for idx, field in enumerate(('current_', 'average_')):
                        # HJ output row-normalizes quantized codes, not f64 reconstruction.
                        expected = row_p(policy[idx, node.slots(hand)])[j] if i == HERO[1] else policy[idx, k]/Q
                        tolerance = 1e-15 if i == HERO[1] else .50000001/Q
                        assert abs(float(r[field+a])-expected) <= tolerance
                    if t % 100 == 0:
                        assert np.float32(r['eval_ev_'+a+'_bb']) == values[k]
                    else:
                        assert r['eval_ev_'+a+'_bb'] == ''
    print(f'Validated {len(TABLES)} cached CSVs and {len(ANCHORS)} archived milestones; 8,880 fixed ID pairs.')


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--monitor', type=Path, default=MONITOR)
    cli.add_argument('--public', type=Path, default=PUBLIC)
    cli.add_argument('--out', type=Path, default=OUT)
    cli.add_argument('--check', action='store_true', help='check cached CSVs and sampled sources')
    args = cli.parse_args()
    (check if args.check else compute)(Archive(args.monitor, args.public), args.out)


if __name__ == '__main__':
    main()
