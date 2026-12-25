"""Cash settlement audit of the 8-seat Large input (150bb, SB 1/BB 1/BBA 1, 5% cap 4, ceil to 1).

The settlement below is written from the specification (docs/nlh-input-v1.jp.md sec. 5-6,
docs/mw-preflop.jp.md sec. 164), not from the Rust code. It is compared with
  * `solvers line` on the real Large run.toml (contributions, pot, terminal), and
  * forced single-line solves of the same [table]/[economics] with the release CLI.
A forced line has one terminal, so the seats' solver values must sum to -rake exactly, a seat
without showdown must get its exact chip result, and showdown seats with exchangeable random
ranges must get (net pot share - committed) up to odd chips of split pots.

    python -B audit_cash.py SOLVERS RUN_TOML SCRATCH OUT.json
"""
from argparse import ArgumentParser
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import time

import psutil

SEATS = ['BTN', 'SB', 'BB', 'UTG', 'UTG1', 'LJ', 'HJ', 'CO']   # SeatId order, button 0
ORDER = [3, 4, 5, 6, 7, 0, 1, 2]                               # preflop action order
STACK, SB, BB, BBA, CAP, RATE_PCT = 150, 1, 1, 1, 4, 5


def checksum(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def rake_of(gross, flop_dealt):
    """No flop no drop; 5% rounded up to whole chips, capped at 4 and at the pot."""
    if not flop_dealt or gross == 0:
        return 0
    return min(CAP, -(-gross * RATE_PCT // 100), gross)


POSTFLOP = [1, 2, 3, 4, 5, 6, 7, 0]                            # first live seat after the button


class Hand:
    """Betting from the spec: posts, raise-to targets, calls capped by the stack.

    Preflop only by default (a closed Preflop round is a trunk terminal). With `flop`, a
    closed Preflop round with two seats able to bet opens the flop; when the flop round
    closes, the remaining streets are checked down (the audit scripts force that).
    """

    def __init__(self, stacks=None, flop=False):
        self.start = [STACK] * 8
        for name, chips in (stacks or {}).items():
            self.start[SEATS.index(name)] = chips
        self.left = list(self.start)
        self.wager = [0] * 8          # individual (blind + bets), whole hand
        self.street = [0] * 8         # this street's wager
        self.common = [0] * 8         # BB ante: common main-pot money
        self.folded = [False] * 8
        self.flop = flop
        self.flopped = False
        self.flop_players = 0
        self.street_name = 'preflop'
        self.post(1, SB, False)
        self.post(2, BB, False)
        self.post(2, BBA, True)
        self.bet_to = BB
        self.pending = [s for s in ORDER if self.left[s] > 0]
        self.actor = self.pending[0]
        self.done = False
        self.aggressions = 0
        self.history = []

    def post(self, seat, chips, common):
        chips = min(chips, self.left[seat])
        self.left[seat] -= chips
        if common:
            self.common[seat] += chips
        else:
            self.wager[seat] += chips
            self.street[seat] += chips

    def live(self):
        return [s for s in range(8) if not self.folded[s]]

    def to_call(self, seat):
        return max(0, min(self.bet_to - self.street[seat], self.left[seat]))

    def act(self, move):
        s = self.actor
        assert not self.done, 'action after the round closed'
        self.history.append((SEATS[s], self.aggressions, move, self.street_name))
        if move == 'f':
            assert self.to_call(s) > 0, f'{SEATS[s]} may not fold without a bet'
            self.folded[s] = True
        elif move == 'x':
            assert self.to_call(s) == 0
        elif move == 'c':
            assert self.to_call(s) > 0
            self.post(s, self.to_call(s), False)
        else:
            target = self.street[s] + self.left[s] if move == 'a' else int(move[1:])
            assert self.bet_to < target <= self.street[s] + self.left[s], move
            self.post(s, target - self.street[s], False)
            self.bet_to = target
            self.aggressions += 1
            order = ORDER if self.street_name == 'preflop' else POSTFLOP
            self.pending = [t for t in order if not self.folded[t] and self.left[t] > 0 and t != s]
        if s in self.pending:
            self.pending.remove(s)
        live = self.live()
        if len(live) >= 2 and not self.pending and self.street_name == 'preflop':
            self.flopped = True
            self.flop_players = len(live)
            if self.flop and sum(1 for t in live if self.left[t] > 0) >= 2:
                self.street_name = 'flop'
                self.street = [0] * 8
                self.bet_to = 0
                self.aggressions = 0
                self.pending = [t for t in POSTFLOP if t in live and self.left[t] > 0]
                self.actor = self.pending[0]
                return
        if len(live) == 1 or not self.pending:
            self.done = True
            self.actor = None
            return
        order = ORDER if self.street_name == 'preflop' else POSTFLOP
        i = order.index(s)
        self.actor = next(order[(i + k) % 8] for k in range(1, 9) if order[(i + k) % 8] in self.pending)

    @property
    def flop_dealt(self):
        return self.flopped

    def pots(self):
        """Uncalled refund, layered pots with the BBA in the main pot, rake main-first."""
        put = list(self.wager)
        top = max(range(8), key=lambda s: put[s])
        second = max(put[s] for s in range(8) if s != top)
        refund = [0] * 8
        refund[top] = put[top] - second
        put[top] = second
        levels = sorted({put[s] for s in self.live()})
        pots, low = [], 0
        for level in levels:
            amount = sum(max(0, min(p, level) - low) for p in put)
            eligible = frozenset(s for s in self.live() if put[s] >= level)
            if pots and pots[-1][1] == eligible:      # same winners: one pot (spec sec. 5)
                pots[-1][0] += amount
            else:
                pots.append([amount, eligible])
            low = level
        pots[0][0] += sum(self.common)
        gross = sum(p[0] for p in pots)
        rake = rake_of(gross, self.flop_dealt)
        left = rake
        for p in pots:
            take = min(left, p[0])
            p.append(p[0] - take)
            left -= take
        return refund, pots, gross, rake

    def expected(self):
        """Per-seat BB result with exchangeable random hands (no odd-chip term)."""
        refund, pots, gross, rake = self.pots()
        out = []
        for s in range(8):
            share = sum(net / len(e) for _, e, net in pots if s in e)
            out.append(share + refund[s] - self.wager[s] - self.common[s])
        return out, refund, pots, gross, rake

    def settle(self, ranks):
        """Exact chips for given ranks (higher wins); odd chips clockwise after the button."""
        refund, pots, gross, rake = self.pots()
        final = [self.left[s] + refund[s] for s in range(8)]
        for _, e, net in pots:
            best = max(ranks[s] for s in e)
            winners = [s for s in range(1, 9) if s % 8 in e and ranks[s % 8] == best]
            q, r = divmod(net, len(winners))
            for k, s in enumerate(winners):
                final[s % 8] += q + (k < r)
        assert sum(final) + rake == sum(self.start)
        return [f - st for f, st in zip(final, self.start)], rake


def line(moves, stacks=None):
    """Replay moves; '|' marks the flop, which the spec engine then plays."""
    h = Hand(stacks, flop='|' in moves)
    for m in moves:
        if m != '|':
            h.act(m)
    return h


F6 = ['f'] * 6
SCENARIOS = [
    # name, moves (UTG first), stack overrides, note
    ('xx', F6 + ['x', 'x'], None, 'SB check, BB check: no walk exists, flop pot 3'),
    ('open_all_fold', ['r3'] + ['f'] * 7, None, 'single open wins blinds+BBA unraked'),
    ('open_bb_call', ['r3'] + F6 + ['c'], None, 'single raised HU pot 8'),
    ('open_btn_bb_call', ['r3', 'f', 'f', 'f', 'f', 'c', 'f', 'c'], None, 'three-way pot 11'),
    ('sb_open_bb_fold', F6 + ['r3', 'f'], None, 'SB raise, BB fold'),
    ('sb_check_bb_raise_sb_fold', F6 + ['x', 'r3', 'f'], None, 'BB iso after SB check'),
    ('sb_checkraise_call', F6 + ['x', 'r3', 'r16', 'c'], None, 'SB check-raise 16 called'),
    ('ip_3bet_call', ['r3', 'f', 'f', 'f', 'f', 'r12', 'f', 'f', 'c'], None, 'BTN 12 vs UTG 3'),
    ('ip_3bet_fold', ['r3', 'f', 'f', 'f', 'f', 'r12', 'f', 'f', 'f'], None, 'uncalled 3bet'),
    ('sb_3bet_call', ['r3'] + ['f'] * 5 + ['r16', 'f', 'c'], None, 'SB 16 vs UTG 3'),
    ('bb_3bet_call', ['r3'] + F6 + ['r17', 'c'], None, 'BB 17 vs UTG 3'),
    ('jam_4bet_call', ['r3', 'f', 'f', 'f', 'f', 'r12', 'f', 'f', 'a', 'c'], None, 'all-in 150 each'),
    ('jam_bb_call', ['a'] + F6 + ['c'], None, 'BB has 149 behind the BBA: UTG gets 1 back'),
    ('jam_three_way', ['a', 'f', 'f', 'f', 'f', 'c', 'f', 'c'], None, 'side pot of 2 above BB'),
    ('jam_all_fold', ['a'] + ['f'] * 7, None, 'uncalled 149 refunded, no rake'),
    # Pot-size boundaries with the same table and rake. Even pots: HU SB fold (2X+2).
    # Odd pots: four-way with SB in (4X+1).
    ('pot20', ['r9'] + F6 + ['c'], None, '2X+2'),
    ('pot21', ['r5', 'f', 'f', 'f', 'f', 'c', 'c', 'c'], None, '4X+1'),
    ('pot22', ['r10'] + F6 + ['c'], None, '2X+2'),
    ('pot40', ['r19'] + F6 + ['c'], None, '2X+2'),
    ('pot41', ['r10', 'f', 'f', 'f', 'f', 'c', 'c', 'c'], None, '4X+1'),
    ('pot60', ['r29'] + F6 + ['c'], None, '2X+2'),
    ('pot61', ['r15', 'f', 'f', 'f', 'f', 'c', 'c', 'c'], None, '4X+1'),
    ('pot80', ['r39'] + F6 + ['c'], None, '2X+2'),
    ('pot81', ['r20', 'f', 'f', 'f', 'f', 'c', 'c', 'c'], None, '4X+1, uncapped 5'),
    # Refund before rake: BB all-in for 9 (10 minus BBA) against 12.
    ('refund_pot20', ['r12'] + F6 + ['c'], {'BB': 10}, 'gross 23 before refund'),
    ('refund_pot22', ['r12'] + F6 + ['c'], {'BB': 11}, 'gross 23 before refund'),
    # Main-first allocation with a short SB: the main pot pays the whole rake.
    ('short_sb_side_pot', ['r20', 'f', 'f', 'f', 'f', 'c', 'c', 'c'], {'SB': 5}, 'main 21, side 45'),
    # Flop betting in the jointly learned HU subtree: rake is taken on the final pot,
    # and a flop fold is raked because the flop was dealt.
    ('xx_flop_bet8_call', F6 + ['x', 'x', '|', 'r8', 'c'], None, 'xx then 3+16=19'),
    ('xx_flop_bet9_call', F6 + ['x', 'x', '|', 'r9', 'c'], None, 'xx then 3+18=21'),
    ('xx_flop_bet_fold', F6 + ['x', 'x', '|', 'r2', 'f'], None, 'flop fold still raked: pot 3'),
    ('srp_flop_bet_fold', ['r3'] + F6 + ['c', '|', 'r4', 'f'], None, 'BB bet uncalled, pot 8'),
    ('srp_flop_jam_call', ['r3'] + F6 + ['c', '|', 'a', 'c'], None, 'flop all-in, pot 300'),
    ('three_way_flop_bet_calls', ['r3', 'f', 'f', 'f', 'f', 'c', 'f', 'c', '|', 'r8', 'c', 'c'], None,
     'pot 11 then 35 in the 3-seat solved flop'),
]


def model_rows():
    rows = {}
    for name, moves, stacks, note in SCENARIOS:
        h = line(moves, stacks)
        assert h.done
        ev, refund, pots, gross, rake = h.expected()
        # Exact chip results for every strict ordering class used below.
        live = h.live()
        orders = {}
        for w in live:
            ranks = [0] * 8
            ranks[w] = 2
            for s in live:
                ranks[s] = ranks[s] or 1
            orders[SEATS[w] + ' wins'] = h.settle(ranks)[0]
        if len(live) >= 2:
            ranks = [1 if s in live else 0 for s in range(8)]
            orders['all tie'] = h.settle(ranks)[0]
        rows[name] = dict(
            note=note, moves=moves, stacks=stacks, flop_dealt=h.flop_dealt, flop_players=h.flop_players,
            players=len(live), committed={SEATS[s]: h.wager[s] + h.common[s] for s in range(8)},
            refund={SEATS[s]: r for s, r in enumerate(refund) if r},
            pots=[dict(gross=g, net=n, eligible=sorted(SEATS[s] for s in e)) for g, e, n in pots],
            gross=gross, rake=rake, uncapped=-(-gross * RATE_PCT // 100) if h.flop_dealt else 0,
            expected={SEATS[s]: ev[s] for s in range(8)}, orders=orders,
        )
    return rows


def check_line(solvers, run_toml, rows):
    """`solvers line` on the real input: contributions, pot and terminal flag."""
    out = {}
    for name, row in rows.items():
        if row['stacks']:
            continue
        h, tokens = Hand(flop='|' in row['moves']), []
        for m in row['moves']:
            if m == '|':
                continue
            bet = h.street_name != 'preflop' and h.bet_to == 0 and m[0] == 'r'
            tokens.append('b' + m[1:] if bet else m)
            last_street = h.street_name
            h.act(m)
        # spot.line cannot hold a postflop fold (NLH004); a fold adds no chips, so the
        # line up to it carries the same contributions.
        dropped = tokens[-1] == 'f' and last_street != 'preflop'
        moves = ','.join(tokens[:-1] if dropped else tokens)
        proc = subprocess.run([solvers, 'line', str(run_toml), '--moves', moves, '--format', 'json'],
                              capture_output=True, text=True)
        if proc.returncode:
            out[name] = dict(error=proc.stderr.strip())
            continue
        doc = json.loads(proc.stdout)
        committed = {s['position']: s['committed'] for s in doc['seats']}
        same = committed == {k: float(v) for k, v in row['committed'].items()}
        out[name] = dict(pot=doc['pot'], street=doc['street'], terminal=doc['terminal'],
                         complete=doc['complete'], committed_match=same,
                         final_postflop_fold_omitted=dropped,
                         pot_match=doc['pot'] == sum(row['committed'].values()))
    return out


def script_for(moves):
    """Force every decision of the line. A seat acts at most once per street and aggression
    count; streets after the scripted ones are checked down."""
    h = Hand(flop='|' in moves)
    rules = {'preflop': [], 'flop': []}
    for m in moves:
        if m == '|':
            continue
        s = h.actor
        kind = 'bet' if h.street_name != 'preflop' and h.bet_to == 0 else 'raise'
        effect = {'f': 'force fold []', 'x': 'force check []', 'c': 'force call []',
                  'a': f'force {kind} [a]'}.get(m) or f'force {kind} [{m[1:]}]'
        rules[h.street_name].append(
            f'  when position == {SEATS[s]} && aggressions == {h.aggressions} {{ {effect} }}')
        h.act(m)
    text = 'preflop {\n' + '\n'.join(rules['preflop']) + '\n}\n'
    if rules['flop']:
        return text + 'flop {\n' + '\n'.join(rules['flop']) + '\n}\nturn, river { checkdown }'
    return text + 'flop, turn, river { checkdown }'


def micro_config(run_toml, moves, stacks, three_way='checkdown', seed=None, rake=True):
    """Large [table]/[economics] with a forced line. `three_way = "solve"` copies the Large
    [solver.values.solve] budget and refreshes the 3-seat table at iterations 1 and 2."""
    text = Path(run_toml).read_text(encoding='utf8')
    table = re.search(r'\[table\][\s\S]*?(?=\n\[economics\])', text).group(0)
    economics = re.search(r'\[economics\][\s\S]*?(?=\n\[spot\])', text).group(0)
    if not rake:
        economics = '[economics]\nkind = "cash"'
    solve_values = ''
    if three_way == 'solve':
        block = re.search(r'\[solver\.values\.solve\][\s\S]*?(?=\n\[solver\.stop\])', text).group(0)
        block = re.sub(r'refresh_every = \d+', 'refresh_every = 1', block)
        block = re.sub(r'refresh_until = \d+', 'refresh_until = 2', block)
        if seed is not None:
            block = re.sub(r'seed = \d+', f'seed = {seed}', block)
        solve_values = block.strip() + '\n'
    if stacks:
        table += '\n[table.stacks]\n' + '\n'.join(f'{k} = "{v}c"' for k, v in stacks.items())
    ranges = '\n'.join(f'{p} = "random"' for p in SEATS[3:] + SEATS[:3])
    return f'''schema = "solvers.nlh/v1"
[meta]
name = "cash audit forced line"
{table}

{economics}

[spot]
line = ""
[ranges]
{ranges}
[tree]
script = \'\'\'
{script_for(moves)}
\'\'\'
[solver]
kind = "trunk"
bunching = true
[solver.leaves]
boards = 8
eval_boards = 64
first_pass_iterations = 1
[solver.values]
two_way = "joint"
three_way = "{three_way}"
four_plus = "checkdown"
{solve_values}[solver.stop]
max_iterations = 2
check_every = 1
[run]
threads = 1
memory = "auto"
'''


def solve(solvers, config, out, limit_mib=950, limit_s=600):
    """One thread; killed above the task's RAM or time budget."""
    if out.exists():
        raise FileExistsError(out)
    proc = psutil.Popen([solvers, 'solve', '--threads', '1', '--out', str(out), str(config)],
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    peak, start = 0, time.time()
    while proc.poll() is None:
        try:
            info = proc.memory_info()
            peak = max(peak, getattr(info, 'peak_wset', info.rss))
        except psutil.NoSuchProcess:
            break
        if peak > limit_mib * 2**20 or time.time() - start > limit_s:
            proc.kill()
            proc.wait()
            raise RuntimeError(f'{config}: stopped at {peak / 2**20:.0f} MiB, {time.time() - start:.0f} s')
        time.sleep(.05)
    log = proc.stdout.read().decode(errors='replace')
    if proc.returncode:
        raise RuntimeError(f'{config}: exit {proc.returncode}\n{log[-2000:]}')
    run = json.loads((out / 'run.json').read_text(encoding='utf8'))
    return run, peak


def check_micro(solvers, run_toml, scratch, rows, joint_flop):
    """Forced lines. Lines with flop betting need a played postflop: a HU one loads the EHS2
    table (a probe peaked at 1030 MiB), so it runs only with --joint-flop; the 3-way one
    is `three_way_solve`."""
    out = {}
    for name, row in rows.items():
        if '|' in row['moves'] and (row['flop_players'] != 2 or not joint_flop):
            continue
        config = scratch / f'{name}.toml'
        config.write_text(micro_config(run_toml, row['moves'], row['stacks']), encoding='utf8')
        # Only the explicitly requested HU betting lines load the EHS2 tables.
        run, peak = solve(solvers, config, scratch / f'{name}-run',
                          limit_mib=1536 if '|' in row['moves'] else 950)
        values = {s['position']: s['value'] for s in run['evaluation']['seats']}
        total = math.fsum(values.values())
        showdown = set(row['pots'][0]['eligible']) if row['players'] >= 2 else set()
        exact = {p: values[p] - row['expected'][p] for p in SEATS if p not in showdown}
        approx = {p: values[p] - row['expected'][p] for p in showdown}
        out[name] = dict(
            config=checksum(config), solver_values=values, sum=total, minus_rake=-row['rake'],
            sum_error=total + row['rake'],
            exact_seat_max_error=max(map(abs, exact.values())),
            showdown_seat_error=approx, nash_conv=run['evaluation']['nash_conv'],
            peak_mib=round(peak / 2**20, 1),
        )
        print(name, 'rake', row['rake'], 'sum', f'{total:.12f}',
              'exact', f"{out[name]['exact_seat_max_error']:.1e}",
              'showdown', {k: round(v, 4) for k, v in approx.items()}, flush=True)
    return out


def three_way_solve(solvers, run_toml, scratch, rows, seeds):
    """Compare a forced three-seat flop with and without rake at a shared seed.
    Small differences in residuals are evidence against a large charge error, not proof."""
    name = 'three_way_flop_bet_calls'
    row = rows[name]
    nets = {p: row['expected'][p] for p in row['pots'][0]['eligible']}
    free = line(row['moves'])
    free_expected = {SEATS[s]: sum(g / len(e) for g, e, _ in free.pots()[1] if s in e)
                     + free.pots()[0][s] - free.wager[s] - free.common[s] for s in free.live()}
    out = {}
    for rake, seed in [(True, s) for s in seeds] + [(False, seeds[0])]:
        tag = f"{'rake' if rake else 'norake'}-seed{seed}"
        config = scratch / f'{name}-{tag}.toml'
        config.write_text(micro_config(run_toml, row['moves'], None, 'solve', seed, rake), encoding='utf8')
        run, peak = solve(solvers, config, scratch / f'{name}-{tag}-run')
        values = {s['position']: s['value'] for s in run['evaluation']['seats']}
        expected = nets if rake else free_expected
        dev = {p: values[p] - expected[p] for p in expected}
        out[tag] = dict(config=checksum(config), solver_values={p: values[p] for p in expected},
                        expected=expected, deviation=dev, deviation_sum=math.fsum(dev.values()),
                        sb_folded_value=values['SB'], peak_mib=round(peak / 2**20, 1))
        print(name, tag, {k: round(v, 4) for k, v in dev.items()}, flush=True)
    sums = [v['deviation_sum'] for k, v in out.items() if k.startswith('rake')]
    mean = math.fsum(sums) / len(sums)
    sd = math.sqrt(math.fsum((x - mean) ** 2 for x in sums) / (len(sums) - 1))
    first = out[f'rake-seed{seeds[0]}']['deviation']
    free = out[f'norake-seed{seeds[0]}']['deviation']
    return dict(runs=out, rake_deviation_sum=dict(mean=mean, sd=sd, se=sd / math.sqrt(len(sums))),
                same_seed_rake_minus_norake={p: first[p] - free[p] for p in first})


def two_way_odd_chips(rows, micro):
    """HU showdowns: an odd net pot gives its split chip to the seat first after the button.
    With exchangeable random ranges the deviation is +-P(tie)/2 for odd nets and 0 for even."""
    odd, even = [], []
    for name, row in rows.items():
        if row['players'] != 2 or name not in micro:
            continue
        net = sum(p['net'] for p in row['pots'])
        dev = micro[name]['showdown_seat_error']
        seats = sorted(dev, key=lambda p: (SEATS.index(p) - 1) % 8)   # clockwise from SB
        if net % 2:
            odd.append((name, dev[seats[0]], dev[seats[1]]))
        else:
            even.append(max(map(abs, dev.values())))
    first = [x for _, x, _ in odd]
    return dict(
        odd_scenarios=len(odd), even_scenarios=len(even),
        even_max_abs=max(even, default=0.0),
        odd_first_after_button=dict(min=min(first), max=max(first)),
        odd_antisymmetry_max=max(abs(x + y) for _, x, y in odd),
    )


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('solvers', type=Path)
    p.add_argument('run_toml', type=Path)
    p.add_argument('scratch', type=Path)
    p.add_argument('out', type=Path)
    p.add_argument('--joint-flop', action='store_true',
                   help='also solve HU lines with flop betting (EHS2 table, about 1 GiB)')
    p.add_argument('--seeds', type=int, nargs='+', default=[0, 1, 2, 3, 4, 5])
    a = p.parse_args()
    if len(set(a.seeds)) < 2 or len(set(a.seeds)) != len(a.seeds):
        p.error('use at least two distinct seeds without repeats')
    if a.out.exists():
        p.error('select a new output file')
    a.scratch.mkdir(parents=True, exist_ok=True)
    if any(a.scratch.iterdir()):
        p.error('use an empty scratch directory')
    rows = model_rows()
    lines = check_line(a.solvers, a.run_toml, rows)
    micro = check_micro(a.solvers, a.run_toml, a.scratch, rows, a.joint_flop)
    three = three_way_solve(a.solvers, a.run_toml, a.scratch, rows, a.seeds)
    doc = dict(
        inputs=dict(run_toml=checksum(a.run_toml), solvers=checksum(a.solvers)),
        model='independent settlement from the specification (this script)',
        scenarios=rows, line=lines, solver=micro, three_way_solve=three,
        summary=dict(
            scenarios=len(rows),
            line_mismatch=[k for k, v in lines.items()
                           if 'error' in v or not (v['committed_match'] and v['pot_match'])],
            solver_scenarios=len(micro),
            max_sum_error_two_or_one=max(abs(micro[k]['sum_error']) for k, r in rows.items()
                                         if r['players'] <= 2 and k in micro),
            sum_error_three_plus={k: micro[k]['sum_error'] for k, r in rows.items()
                                  if r['players'] >= 3 and k in micro},
            two_way_odd_chips=two_way_odd_chips(rows, micro),
            max_exact_seat_error=max(v['exact_seat_max_error'] for v in micro.values()),
            max_showdown_seat_error=max((abs(x) for v in micro.values()
                                         for x in v['showdown_seat_error'].values()), default=0),
            peak_mib=max(v['peak_mib'] for v in micro.values()),
        ),
    )
    with a.out.open('x', encoding='utf8') as f:
        json.dump(doc, f, indent=2, ensure_ascii=False)
        f.write('\n')
    print(json.dumps(doc['summary'], ensure_ascii=False))
