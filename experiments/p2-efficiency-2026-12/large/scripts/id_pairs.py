"""Summarize preflop action-pair indifference in bb from class EV and reach rows."""
from dataclasses import dataclass, field

from compare import COMBOS, kind, ratio, seat_names


NOISE = 0.005
RAISE = ("raise", "all_in_raise")
SPOTS = (
    "rfi",
    "3bet_vs_fold", "call_vs_fold_vs_open", "3bet_vs_call",
    "4bet_vs_fold", "call_vs_fold_vs_3bet", "4bet_vs_call",
    "sb_raise_vs_check", "bb_raise_vs_check",
)
EMPTY = (None,) * len(COMBOS)


def _pairs(path_kinds, actions, seat, raises):
    passive = {action: i for i, action in enumerate(actions) if action not in RAISE}
    aggressive = [i for i, action in enumerate(actions) if action in RAISE]
    fold, call, check = (passive.get(action) for action in ("fold", "call", "check"))
    if not raises:
        if fold is not None and all(action == "fold" for action in path_kinds):
            for raise_ in aggressive:
                yield "rfi", raise_, fold
        if check is not None and seat in ("SB", "BB") and all(
            action in ("check", "fold") for action in path_kinds
        ):
            for raise_ in aggressive:
                yield f"{seat.lower()}_raise_vs_check", raise_, check
    elif raises <= 2:
        if fold is not None and call is not None:
            yield ("call_vs_fold_vs_open" if raises == 1 else "call_vs_fold_vs_3bet"), call, fold
        for raise_ in aggressive:
            if fold is not None:
                yield ("3bet_vs_fold" if raises == 1 else "4bet_vs_fold"), raise_, fold
            if call is not None:
                yield ("3bet_vs_call" if raises == 1 else "4bet_vs_call"), raise_, call


@dataclass(slots=True)
class _Totals:
    signed: float = 0.0
    absolute: float = 0.0
    weight: float = 0.0
    mixed: int = 0
    positive: int = 0
    noise: int = 0
    missing: int = 0
    off_path: int = 0
    pure: int = 0
    pure_reversals: int = 0
    pure_reversal_weight: float = 0.0
    pure_loss: float = 0.0
    pure_max_gap: float | None = None

    def add(self, other):
        self.signed += other.signed
        self.absolute += other.absolute
        self.weight += other.weight
        self.mixed += other.mixed
        self.positive += other.positive
        self.noise += other.noise
        self.missing += other.missing
        self.off_path += other.off_path
        self.pure += other.pure
        self.pure_reversals += other.pure_reversals
        self.pure_reversal_weight += other.pure_reversal_weight
        self.pure_loss += other.pure_loss
        if other.pure_max_gap is not None and (
            self.pure_max_gap is None or other.pure_max_gap > self.pure_max_gap
        ):
            self.pure_max_gap = other.pure_max_gap

    def report(self):
        return {
            "signed": ratio(self.signed, self.weight),
            "absolute": ratio(self.absolute, self.weight),
            "weight": self.weight,
            "mixed": self.mixed,
            "positive": self.positive,
            "noise": self.noise,
            "missing": self.missing,
            "off_path": self.off_path,
            "pure": self.pure,
            "pure_reversals": self.pure_reversals,
            "pure_reversal_weight": self.pure_reversal_weight,
            "pure_gap": ratio(self.pure_loss, self.pure_reversal_weight),
            "pure_max_gap": self.pure_max_gap,
        }


@dataclass(slots=True)
class _Spot:
    totals: _Totals = field(default_factory=_Totals)
    sizes: dict = field(default_factory=dict)

    def add(self, key, observed):
        self.totals.add(observed)
        size = self.sizes.get(key)
        if size is None:
            self.sizes[key] = size = _Totals()
        size.add(observed)

    def report(self):
        return {
            **self.totals.report(),
            "by_size": [
                {"prior_raises": list(prior), "actions": [a, b], **totals.report()}
                for (prior, a, b), totals in sorted(self.sizes.items())
            ],
        }


def _measure(probabilities, evs, reach, a, b, rfi):
    out = _Totals()
    for combos, probabilities_row, ev, reached in zip(COMBOS, probabilities, evs, reach, strict=True):
        if reached == 0:
            out.off_path += 1
            continue
        if reached is None or probabilities_row is None or ev is None:
            out.missing += 1
            continue
        pa, pb = probabilities_row[a], probabilities_row[b]
        va, vb = ev[a], ev[b]
        if pa is None or pb is None or va is None or vb is None:
            out.missing += 1
            continue
        delta = va - vb
        gap = abs(delta)
        base = combos if rfi else combos * reached
        weight = base * pa * ((1 - pa) if rfi else pb)
        out.weight += weight
        out.signed += weight * delta
        out.absolute += weight * gap
        if 0.1 <= pa <= 0.9 and 0.1 <= pb <= 0.9:
            out.mixed += 1
            out.positive += delta > 0
            out.noise += gap < NOISE
        elif pa == 1 or pb == 1:
            out.pure += 1
            if gap >= NOISE and ((pa == 1 and delta < 0) or (pb == 1 and delta > 0)):
                out.pure_reversals += 1
                out.pure_reversal_weight += base
                out.pure_loss += base * gap
                if out.pure_max_gap is None or gap > out.pure_max_gap:
                    out.pure_max_gap = gap
    return out


def summarize(rows, seats):
    """Return spot summaries and the same summaries by actor seat.

    Seats is a count in P2 seat order or the seat labels in actor-index order.
    Each input row is a unique preflop judgment. A missing row can be omitted
    or supplied as None (counted in missing_judgments). Missing hand rows or
    cells are counted per pair; zero reach is counted separately first and
    excludes a class from both the means and counts. Missing whole matrices
    count as missing hand rows. Unrelated actions need not have EVs.

    Signed EV is the first action minus the second. Signed and absolute are
    weighted means; weight is combos * p_raise * (1-p_raise) for RFI and
    combos * reach * p_first * p_second otherwise. Mixed counts are class
    comparisons with each action at 10–90% inclusive; positive (delta > 0)
    can overlap noise (absolute delta < 0.005 bb). A pure reversal selects a
    pair action at 100% whose alternative is better by at least 0.005 bb.
    Pure gap is the mean loss among reversals (combos * reach, without reach
    for RFI); pure max gap is the largest loss. Undefined means are null.

    by_size keeps exact candidate action labels and the ordered raise labels
    in the history, so a pooled value never requires an averaged raise EV.
    """
    names = seat_names(seats) if isinstance(seats, int) else tuple(seats)
    spots = {name: _Spot() for name in SPOTS}
    by_seat = {seat: {name: _Spot() for name in SPOTS} for seat in names}
    missing_judgments = 0
    for row in rows:
        if row is None:
            missing_judgments += 1
            continue
        seat = names[row["actor"]]
        path = row["path"]
        path_kinds = tuple(map(kind, path))
        prior = tuple(action for action, k in zip(path, path_kinds) if k in RAISE)
        if len(prior) > 2:
            continue
        actions = row["actions"]
        probabilities, evs, reach = row["probabilities"], row["ev"], row["reach"]
        if probabilities is None:
            probabilities = EMPTY
        if evs is None:
            evs = EMPTY
        if reach is None:
            reach = EMPTY
        for spot, a, b in _pairs(path_kinds, tuple(map(kind, actions)), seat, len(prior)):
            measured = _measure(probabilities, evs, reach, a, b, spot == "rfi")
            key = (prior, actions[a], actions[b])
            spots[spot].add(key, measured)
            by_seat[seat][spot].add(key, measured)
    return {
        **{name: spot.report() for name, spot in spots.items()},
        "by_seat": {seat: {name: spot.report() for name, spot in group.items()}
                    for seat, group in by_seat.items()},
        "missing_judgments": missing_judgments,
    }
