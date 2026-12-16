"""Preflop betting of a 6-max or 8-max NLH hand, replayed the way the solver's tree builder does it.

Tokens: "F", "X", "C" and "R<raise-to in bb>". A state knows the actor, the features the tree script can test,
and the solver's raising rules (minimum full raise, reopening after a short all-in, another active opponent).
The generated tree is checked against the solver's own dump.
"""
import copy

POSITIONS = {6: ["UTG", "HJ", "CO", "BTN", "SB", "BB"], 8: ["UTG", "UTG1", "LJ", "HJ", "CO", "BTN", "SB", "BB"]}
ORDER = []  # the acting order of the table size in use (6 unless set_players says otherwise)
SEAT_INDEX = {}  # seat numbers of the solver's profiles: the button is 0, then the blinds and the rest in order


def set_players(players):
    """Switch the table size in place, so the names other modules imported see it."""
    ORDER[:] = POSITIONS[players]
    SEAT_INDEX.clear()
    SEAT_INDEX.update({p: (i - ORDER.index("BTN")) % len(ORDER) for i, p in enumerate(ORDER)})


set_players(6)
EPS = 1e-9


def raise_token(amount):
    return f"R{amount:g}"


def token_of_label(label):
    """A solver action label (fold, check, call:<chips>[:all-in], raise-to:<chips>[:all-in]; 1 bb = 1000 chips)."""
    part = label.split(":")
    if part[0] == "fold":
        return "F"
    if part[0] == "check":
        return "X"
    if part[0] == "call":
        return "C"
    assert part[0] == "raise-to", label
    return raise_token(int(part[1]) / 1000)


class Preflop:
    def __init__(self, stacks, ante, small_blind=0.5, big_blind=1.0):
        self.max = {p: stacks[p] - ante for p in ORDER}  # the largest street wager of a seat
        self.dead = ante * len(ORDER)
        self.wager = dict.fromkeys(ORDER, 0.0)
        self.wager["SB"], self.wager["BB"] = min(small_blind, self.max["SB"]), min(big_blind, self.max["BB"])
        self.folded = set()
        self.pending = set(self.active())
        self.aggressions = 0
        self.last = ""
        self.limpers = 0
        self.flats = 0
        self.open_cold_calls = 0
        self.participants = set()
        self.bet = big_blind
        self.last_full = big_blind
        self.reopen = {}
        self.facing_all_in = False  # the bet to match was made by an all-in raise
        self.any_all_in = False  # an all-in raise or call has happened
        self.to_act = ORDER[0]

    def active(self):
        return [p for p in ORDER if p not in self.folded and self.wager[p] < self.max[p] - EPS]

    def live(self):
        return [p for p in ORDER if p not in self.folded]

    def to_call(self):
        return self.bet - self.wager[self.to_act]

    def pot(self):
        return self.dead + sum(self.wager.values())

    def cap(self):
        """The all-in amount: the actor's stack, stopped at the largest stack of a live opponent."""
        a = self.to_act
        return min(self.max[a], max(self.max[o] for o in self.live() if o != a))

    def can_raise(self):
        a = self.to_act
        return (self.max[a] > self.bet + EPS and (a not in self.reopen or self.bet >= self.reopen[a] - EPS)
                and any(o != a for o in self.active()))

    def legal_raise(self, to):
        a = self.to_act
        return (self.can_raise() and self.bet + EPS < to <= self.max[a] + EPS
                and (to >= self.bet + self.last_full - EPS or abs(to - self.max[a]) < EPS))

    def can_jam(self):
        """A legal all-in that raises the amount at least one live opponent can match."""
        return self.cap() > self.bet + EPS and self.can_raise()

    def resolve_raises(self, sizes):
        """Resolve script raise sizes (BB targets or 'a') as the solver does."""
        if not sizes or not self.can_raise():
            return []
        stack = self.max[self.to_act]
        minimum = self.bet + self.last_full
        targets = {stack if size == "a" else min(stack, max(minimum, size)) for size in sizes}
        return [raise_token(to) for to in sorted(targets)]

    def features(self):
        a = self.to_act
        remaining = {p: self.max[p] - self.wager[p] for p in self.live()}
        # The solver evaluates these conditions using integer chips (1 BB = 1000 chips).
        pot = round(self.pot() * 1000)
        effective = min(remaining[a], max(v for p, v in remaining.items() if p != a))
        return {"position": a, "aggressions": self.aggressions, "players": len(self.live()), "last": self.last,
                "pot": pot / 1000, "to_call": round(self.to_call() * 1000) / 1000,
                "flats": self.flats, "limpers": self.limpers, "open_cold_calls": self.open_cold_calls,
                "participant": a in self.participants, "bet": self.bet, "spr": round(effective * 1000) / pot}

    def apply(self, token):
        s = copy.deepcopy(self)
        a = s.to_act
        if token == "F":
            s.folded.add(a)
        elif token == "X":
            assert s.to_call() < EPS, "check facing a bet"
            s.reopen.pop(a, None)
        elif token == "C":
            assert s.to_call() > EPS, "call without a bet"
            if s.aggressions == 0:
                s.limpers += 1
            else:
                s.flats += 1
            if s.aggressions == 1 and a != "BB" and a not in s.participants:
                s.open_cold_calls += 1
            s.participants.add(a)
            s.wager[a] = min(s.bet, s.max[a])
            s.reopen[a] = s.bet + s.last_full
            if s.wager[a] >= s.max[a] - EPS:
                s.any_all_in = True
        else:
            to = float(token[1:])
            assert s.bet + EPS < to <= s.max[a] + EPS, (token, a)
            s.facing_all_in = to >= s.cap() - EPS
            s.any_all_in = s.any_all_in or s.facing_all_in
            previous = s.bet
            s.wager[a] = to
            s.bet = to
            if to >= previous + s.last_full - EPS:
                s.last_full = to - previous
            s.participants.add(a)
            s.last = a
            s.flats = 0
            s.aggressions += 1
            s.reopen[a] = to + s.last_full
            s.pending = set(s.active())
        s.pending.discard(a)
        s.pending &= set(s.active())
        s.to_act = None
        if len(s.live()) > 1:
            at = ORDER.index(a)
            s.to_act = next((ORDER[(at + k) % len(ORDER)] for k in range(1, len(ORDER))
                             if ORDER[(at + k) % len(ORDER)] in s.pending), None)
        return s
