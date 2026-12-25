"""Independent heads-up preflop oracle: hand evaluator, class-pair counts, game model, LP.

No product code is imported. The product's T2 cache file is read only as data; every
entry used by a comparison can be recomputed here with `exact_counts`.
"""
from itertools import chain, combinations
from math import comb
import os
from pathlib import Path
import struct

for _var in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_var, "1")  # one CPU; BLAS thread buffers also cost memory

import numpy as np

NUM_CLASSES = 169
NUM_COMBOS = 1326
DEALS = NUM_COMBOS * 1225  # ordered (BTN combo, BB combo) disjoint deals
BOARDS_48 = comb(48, 5)
GRID = "AKQJT98765432"


# ---------------------------------------------------------------- hand classes
def class_label(i):
    row, col = divmod(i, 13)
    suffix = "" if row == col else ("s" if row < col else "o")
    return GRID[min(row, col)] + GRID[max(row, col)] + suffix


LABELS = [class_label(i) for i in range(NUM_CLASSES)]
INDEX = {label: i for i, label in enumerate(LABELS)}


def card(rank, suit):
    """rank 0 (deuce) .. 12 (ace), suit 0..3."""
    return rank * 4 + suit


def combo_class(a, b):
    ra, rb = a >> 2, b >> 2
    hi, lo = max(ra, rb), min(ra, rb)
    row, col = 12 - hi, 12 - lo
    if hi == lo:
        return row * 13 + row
    return row * 13 + col if (a & 3) == (b & 3) else col * 13 + row


COMBOS = np.array(list(combinations(range(52), 2)), dtype=np.uint8)
COMBO_CLASS = np.array([combo_class(int(a), int(b)) for a, b in COMBOS])
COMBO_MASK = (np.uint64(1) << COMBOS[:, 0].astype(np.uint64)) | (np.uint64(1) << COMBOS[:, 1].astype(np.uint64))
CLASS_COMBOS = [np.flatnonzero(COMBO_CLASS == c) for c in range(NUM_CLASSES)]
CLASS_SIZE = np.array([len(x) for x in CLASS_COMBOS])


def pair_counts():
    """P[c, d] = disjoint (combo of c, combo of d) pairs; sums to 1326 * 1225."""
    out = np.zeros((NUM_CLASSES, NUM_CLASSES), dtype=np.int64)
    for v in range(NUM_COMBOS):
        disjoint = (COMBO_MASK & COMBO_MASK[v]) == 0
        out[COMBO_CLASS[v]] += np.bincount(COMBO_CLASS[disjoint], minlength=NUM_CLASSES)
    return out


# ---------------------------------------------------------------- evaluator
def _tables():
    m = range(1 << 13)
    pop = np.array([bin(v).count("1") for v in m], dtype=np.int64)
    hb = np.array([v.bit_length() - 1 for v in m], dtype=np.int64)

    def top(k):
        out = np.zeros(1 << 13, dtype=np.int64)
        for v in range(1 << 13):
            bits = [i for i in range(12, -1, -1) if v >> i & 1][:k]
            out[v] = sum(1 << i for i in bits)
        return out

    straight = np.full(1 << 13, -1, dtype=np.int64)
    for v in range(1 << 13):
        ext = (v << 1) | (v >> 12 & 1)  # bit 0 is a low ace
        run = ext & ext >> 1 & ext >> 2 & ext >> 3 & ext >> 4
        if run:
            straight[v] = run.bit_length() - 1 + 3  # rank index of the top card
    return pop, hb, top(2), top(3), top(5), straight


POP, HB, TOP2, TOP3, TOP5, STRAIGHT = _tables()
CATEGORIES = ["high", "pair", "two_pair", "trips", "straight", "flush", "full_house", "quads", "straight_flush"]


def evaluate(columns, chunk=1 << 16):
    """Score of the best five-card hand. `columns` holds 5..7 cards, each an array of
    card indices (rank * 4 + suit) or a scalar shared by every row."""
    n = max(len(c) for c in columns if np.ndim(c))
    out = np.empty(n, dtype=np.int64)
    for lo in range(0, n, chunk):
        part = [c if np.ndim(c) == 0 else c[lo:lo + chunk] for c in columns]
        out[lo:lo + chunk] = _evaluate(part, min(chunk, n - lo))
    return out


def _evaluate(columns, n):
    m1 = np.zeros(n, dtype=np.int64)
    m2, m3, m4 = m1.copy(), m1.copy(), m1.copy()
    suit_masks = [m1.copy() for _ in range(4)]
    for col in columns:
        col = np.asarray(col, dtype=np.int64)
        b = np.left_shift(1, col >> 2)
        s = col & 3
        m4 |= m3 & b
        m3 |= m2 & b
        m2 |= m1 & b
        m1 |= b
        for k in range(4):
            suit_masks[k] |= np.where(s == k, b, 0)
    fm = sum(np.where(POP[sm] >= 5, sm, 0) for sm in suit_masks)  # at most one suit has 5+
    has_flush = fm != 0

    def score(cat, primary, secondary=0):
        return (np.int64(cat) << 30) | (primary << 14) | secondary

    out = score(0, TOP5[m1])
    p = HB[m2]
    pbit = np.left_shift(1, np.maximum(p, 0))
    out = np.where(m2 != 0, score(1, p, TOP3[m1 & ~pbit]), out)
    two = TOP2[m2]
    out = np.where(POP[m2] >= 2, score(2, two, HB[m1 & ~two]), out)
    t = HB[m3]
    tbit = np.left_shift(1, np.maximum(t, 0))
    out = np.where(m3 != 0, score(3, t, TOP2[m1 & ~tbit]), out)
    st = STRAIGHT[m1]
    out = np.where(st >= 0, score(4, st), out)
    out = np.where(has_flush, score(5, TOP5[fm]), out)
    rest = m2 & ~tbit
    out = np.where((m3 != 0) & (rest != 0), score(6, t, HB[rest]), out)
    q = HB[m4]
    out = np.where(m4 != 0, score(7, q, HB[m1 & ~np.left_shift(1, np.maximum(q, 0))]), out)
    sf = STRAIGHT[fm]
    return np.where(has_flush & (sf >= 0), score(8, sf), out)


def combination_index(n, k):
    total = comb(n, k)
    flat = np.fromiter(chain.from_iterable(combinations(range(n), k)), dtype=np.uint8, count=total * k)
    return flat.reshape(total, k)


def exact_counts(c, d, boards50=None):
    """Independent [win, tie, lose] counts of class c against class d over all 48C5
    boards, summed over every combo of c and every disjoint combo of d (product T2 layout)."""
    if boards50 is None:
        boards50 = combination_index(50, 5)
    hero = [int(x) for x in COMBOS[CLASS_COMBOS[c][0]]]
    hero_mask = COMBO_MASK[CLASS_COMBOS[c][0]]
    villains = [v for v in CLASS_COMBOS[d] if not COMBO_MASK[v] & hero_mask]
    live = np.array([x for x in range(52) if x not in hero], dtype=np.uint8)
    w = np.zeros(3, dtype=np.int64)
    step = 1 << 16  # stream boards: a few MiB live at a time
    for lo in range(0, len(boards50), step):
        boards = live[boards50[lo:lo + step]]
        mask = np.zeros(len(boards), dtype=np.uint64)
        for j in range(5):
            mask |= np.left_shift(np.uint64(1), boards[:, j].astype(np.uint64))
        hero_score = evaluate([boards[:, j] for j in range(5)] + hero)
        for v in villains:
            keep = (mask & COMBO_MASK[v]) == 0
            b = boards[keep]
            vs = evaluate([b[:, j] for j in range(5)] + [int(x) for x in COMBOS[v]])
            hs = hero_score[keep]
            w += [(hs > vs).sum(), (hs == vs).sum(), (hs < vs).sum()]
    return w * CLASS_SIZE[c]


# ---------------------------------------------------------------- product T2 cache (data only)
def load_t2(path):
    raw = Path(path).read_bytes()
    if raw[:8] != b"P2TRUNK\0":
        raise ValueError("bad magic")
    version, kind = struct.unpack_from("<II", raw, 8)
    samples, seed, length = struct.unpack_from("<QQQ", raw, 16)
    members = raw[72:241]
    if (version, kind, samples, seed) != (1, 2, 0, 0) or set(members) != {1} or raw[241] != 1:
        raise ValueError("not a complete heads-up T2 table")
    if length != NUM_CLASSES * NUM_CLASSES * 24 or len(raw) != 242 + length:
        raise ValueError("bad payload length")
    return np.frombuffer(raw, dtype="<u8", offset=242).reshape(NUM_CLASSES, NUM_CLASSES, 3).astype(np.int64)


# ---------------------------------------------------------------- game model
class Game:
    """Two-seat preflop tree with class-level strategies and chip-EV payoffs for BTN.

    nodes: history -> (actor, [(label, child)]); child is a history or a terminal key.
    terminals: key -> ("fixed", btn_payoff) or ("showdown", stake per seat).
    """

    SEATS = ("BTN", "BB")

    def __init__(self, nodes, terminals, equity, pairs):
        self.nodes = nodes
        self.terminals = terminals
        self.pairs = pairs.astype(float)
        self.u = {}
        for key, (kind, amount) in terminals.items():
            self.u[key] = np.full_like(self.pairs, amount) if kind == "fixed" else amount * (2 * equity - 1)
        # payoff weighted by deal frequency, BTN perspective, BTN class on rows
        self.wu = {k: self.pairs * v for k, v in self.u.items()}

    def seat_payoff(self, key, seat):
        """Weighted payoff matrix oriented (own class, opponent class)."""
        return self.wu[key] if seat == 0 else -self.wu[key].T

    def reach(self, profile, seat):
        """Own reach per class at each history and terminal (product of own probabilities)."""
        out = {}

        def walk(h, r):
            out[h] = r
            if h in self.terminals:
                return
            actor, edges = self.nodes[h]
            for i, (_, child) in enumerate(edges):
                walk(child, r * profile[h][:, i] if actor == seat else r)

        walk("", np.ones(NUM_CLASSES))
        return out

    def values(self, profile, seat, best=False):
        """Counterfactual values per own class at every history for `seat`.

        Opponent reach is fixed by `profile`; own play follows `profile` or, with
        best=True, a best response. Returns (cfv per history, cfv per (history, action)).
        """
        opp = self.reach(profile, 1 - seat)
        node_value, action_value = {}, {}

        def walk(h):
            if h in self.terminals:
                v = self.seat_payoff(h, seat) @ opp[h]
                node_value[h] = v
                return v
            actor, edges = self.nodes[h]
            children = np.stack([walk(child) for _, child in edges], axis=1)
            if actor == seat:
                action_value[h] = children
                v = children.max(1) if best else (children * profile[h]).sum(1)
            else:
                v = children.sum(1)
            node_value[h] = v
            return v

        walk("")
        return node_value, action_value, opp

    def action_ev(self, profile, seat):
        """Per own node: action EV per class (bb per hand of that class reaching the node)."""
        _, action_value, opp = self.values(profile, seat)
        out = {}
        for h, cf in action_value.items():
            weight = (self.pairs if seat == 0 else self.pairs.T) @ opp[h]
            with np.errstate(invalid="ignore", divide="ignore"):
                out[h] = np.where(weight[:, None] > 0, cf / weight[:, None], np.nan)
        return out

    def evaluation(self, profile):
        seats = []
        for seat in (0, 1):
            cur = self.values(profile, seat)[0][""].sum() / DEALS
            br = self.values(profile, seat, best=True)[0][""].sum() / DEALS
            seats.append({"seat": self.SEATS[seat], "value": cur, "best_response": br, "gain": br - cur})
        return {"seats": seats, "nash_conv": sum(s["gain"] for s in seats)}

    # ------------------------------------------------------------ sequence form
    def sequences(self, seat):
        """Own sequences (history, action) with parent sequence, and infosets per history."""
        seqs, parents, infosets = [None], {}, []

        def walk(h, last):
            if h in self.terminals:
                return
            actor, edges = self.nodes[h]
            if actor == seat:
                infosets.append((h, last))
            for i, (_, child) in enumerate(edges):
                if actor == seat:
                    seqs.append((h, i))
                    parents[(h, i)] = last
                    walk(child, (h, i))
                else:
                    walk(child, last)

        walk("", None)
        return seqs, parents, infosets

    def terminal_sequences(self):
        out = {}

        def walk(h, last):
            if h in self.terminals:
                out[h] = tuple(last)
                return
            actor, edges = self.nodes[h]
            for i, (_, child) in enumerate(edges):
                nxt = list(last)
                nxt[actor] = (h, i)
                walk(child, nxt)

        walk("", [None, None])
        return out

    def sequence_form(self, seat):
        """Constraint matrix rows for `seat`: empty sequence = 1, children sum = parent."""
        from scipy.sparse import coo_matrix, csr_matrix
        seqs, _, infosets = self.sequences(seat)
        pos = {s: i for i, s in enumerate(seqs)}
        n = NUM_CLASSES
        cols = 1 + (len(seqs) - 1) * n

        def col(s, c):
            return 0 if s is None else 1 + (pos[s] - 1) * n + c

        rows, cc, vals = [0], [0], [1.0]
        r = 1
        for h, parent in infosets:
            k = len(self.nodes[h][1])
            for c in range(n):
                for i in range(k):
                    rows.append(r), cc.append(col((h, i), c)), vals.append(1.0)
                rows.append(r), cc.append(col(parent, c)), vals.append(-1.0)
                r += 1
        rhs = np.zeros(r)
        rhs[0] = 1
        return csr_matrix(coo_matrix((vals, (rows, cc)), shape=(r, cols))), rhs, col, seqs

    def payoff_matrix(self):
        from scipy.sparse import coo_matrix
        e1, f1, col1, _ = self.sequence_form(0)
        e2, f2, col2, _ = self.sequence_form(1)
        rows, cols, vals = [], [], []
        cs = np.arange(NUM_CLASSES)
        for key, (s1, s2) in self.terminal_sequences().items():
            wu = self.wu[key]
            r = np.array([col1(s1, c) for c in cs])
            k = np.array([col2(s2, d) for d in cs])
            rows.append(np.repeat(r, NUM_CLASSES)), cols.append(np.tile(k, NUM_CLASSES)), vals.append(wu.ravel())
        a = coo_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
                       shape=(e1.shape[1], e2.shape[1])).tocsr()
        a.sum_duplicates()
        return a, (e1, f1, col1), (e2, f2, col2)

    def equilibrium(self):
        """Exact (LP, HiGHS) equilibrium. Returns BTN value per deal and both profiles."""
        a, (e1, f1, col1), (e2, f2, col2) = self.payoff_matrix()
        x, v1 = _maximin(a, e1, f1, e2, f2)
        y, v2 = _maximin(-a.T.tocsr(), e2, f2, e1, f1)
        profile = {}
        for seat, plan, col in ((0, x, col1), (1, y, col2)):
            _, parents, infosets = self.sequences(seat)
            for h, parent in infosets:
                k = len(self.nodes[h][1])
                rows = np.zeros((NUM_CLASSES, k))
                for c in range(NUM_CLASSES):
                    base = 1.0 if parent is None else plan[col(parent, c)]
                    p = np.array([max(plan[col((h, i), c)], 0.0) for i in range(k)])
                    rows[c] = p / p.sum() if base > 1e-12 and p.sum() > 0 else np.full(k, 1 / k)
                profile[h] = rows
        return {"btn_value": v1 / DEALS, "bb_value": v2 / DEALS}, profile


def _maximin(a, e, f, e_opp, f_opp):
    """max_x min_y x'Ay with Ex=f, x>=0 and E_opp y = f_opp, y>=0 (dual of the inner min)."""
    from scipy.optimize import linprog
    from scipy.sparse import csr_matrix, hstack
    nx, nq = a.shape[0], e_opp.shape[0]
    # variables [x, q]; maximize f_opp'q  s.t. E_opp'q - A'x <= 0, E x = f
    c = np.concatenate([np.zeros(nx), -f_opp])
    a_ub = hstack([-a.T, e_opp.T]).tocsr()
    a_eq = hstack([e, csr_matrix((e.shape[0], nq))]).tocsr()
    bounds = [(0, None)] * nx + [(None, None)] * nq
    res = linprog(c, A_ub=a_ub, b_ub=np.zeros(a_ub.shape[0]), A_eq=a_eq, b_eq=f, bounds=bounds,
                  method="highs", options={"primal_feasibility_tolerance": 1e-10,
                                           "dual_feasibility_tolerance": 1e-10})
    if res.status != 0:
        raise RuntimeError(res.message)
    return res.x[:nx], -res.fun


def build_game(kind, stack, equity, pairs, sb=0.5, bb=1.0):
    jam = f"r{stack:g}"
    if kind == "pushfold":
        nodes = {"": (0, [("fold", "f"), ("raise", jam)]),
                 jam: (1, [("fold", jam + "f"), ("call", jam + "c")])}
        terminals = {"f": ("fixed", -sb), jam + "f": ("fixed", bb), jam + "c": ("showdown", stack)}
    elif kind == "limpjam":
        nodes = {"": (0, [("fold", "f"), ("call", "c"), ("raise", jam)]),
                 "c": (1, [("check", "cx"), ("raise", "c" + jam)]),
                 "c" + jam: (0, [("fold", "c" + jam + "f"), ("call", "c" + jam + "c")]),
                 jam: (1, [("fold", jam + "f"), ("call", jam + "c")])}
        terminals = {"f": ("fixed", -sb), "cx": ("showdown", bb), "c" + jam + "f": ("fixed", -bb),
                     "c" + jam + "c": ("showdown", stack), jam + "f": ("fixed", bb), jam + "c": ("showdown", stack)}
    else:
        raise ValueError(kind)
    return Game(nodes, terminals, equity, pairs)


def equity_from_counts(w):
    total = w.sum(2)
    return (w[:, :, 0] + 0.5 * w[:, :, 1]) / total
