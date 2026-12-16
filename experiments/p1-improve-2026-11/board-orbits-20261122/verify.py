"""Full-deck orbit census, fail-closed cases, and independent stock CLI controls."""
import argparse
from collections import Counter
import itertools
import json
import subprocess
from pathlib import Path

from build import BASELINE
from workload import digest, machine, make_plan, validate_run, write_json

SUITS = 'cdhs'
IDENTITY = list(range(4))
HERE = Path(__file__).resolve().parent
METRICS = ('ev_oop', 'ev_ip', 'expl_oop', 'expl_ip', 'nash_conv')


def replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f'expected exactly one source fragment: {old}')
    return text.replace(old, new, 1)


def append_range(text, seat, override):
    line, = (line for line in text.splitlines() if line.startswith(seat + ' = "'))
    return replace(text, line, line[:-1] + ',' + override + '"')


def variants(text, ip_override):
    s = append_range(text, 'BTN', 'AsKs:0.4')
    c = append_range(s, 'BB', ip_override)
    return {24: text, 6: s, 2: c, 1: append_range(c, 'BTN', 'AdKd:0.3')}


def write_text(directory, name, text):
    path = directory / name
    with path.open('x', encoding='utf-8') as out:
        out.write(text)
    return path


def apply_card(card, p):
    return card[0] + SUITS[p[SUITS.index(card[1])]]


def board_key(board, p=IDENTITY):
    cards = [apply_card(card, p) for card in board.split()]
    return tuple(sorted(cards[:3]) + cards[3:])


def burnside_flops(group):
    total = 0
    for p in group:
        visited = set()
        ways = [1, 0, 0, 0]
        for suit in range(4):
            cycle = 0
            while suit not in visited:
                visited.add(suit)
                suit = p[suit]
                cycle += 1
            if cycle:
                # Each suit cycle repeats on 13 ranks; invariant flops are unions of such cycles.
                for _ in range(13):
                    for n in range(3, cycle - 1, -1):
                        ways[n] += ways[n - cycle]
        total += ways[3]
    count, rem = divmod(total, len(group))
    assert rem == 0
    return count


def assert_witnesses(plan, full=False):
    group, original, reps = (plan[k] for k in ('group', 'original', 'representatives'))
    perms = {tuple(p) for p in group}
    assert len(perms) == len(group) and tuple(IDENTITY) in perms
    assert all(tuple(a[s] for s in b) in perms for a, b in itertools.product(perms, repeat=2))
    counts = Counter()
    for idx, row in enumerate(original):
        r = row['representative']
        f, inv = row['forward'], row['inverse']
        assert tuple(f) in perms and tuple(inv) in perms
        assert [inv[i] for i in f] == IDENTITY
        rep_index = reps[r]['input_index']
        rep = original[rep_index]['board']
        assert rep_index <= idx
        assert board_key(row['board'], f) == board_key(rep)
        assert board_key(rep, inv) == board_key(row['board'])
        if rep_index == idx:
            assert f == inv == IDENTITY
        counts[r] += 1
    assert list(counts) == list(range(len(reps)))
    seen = set()
    for i, rep in enumerate(reps):
        assert counts[i] == rep['multiplicity']
        orbit = {board_key(original[rep['input_index']]['board'], p) for p in perms}
        assert not seen.intersection(orbit)
        seen.update(orbit)
        if full:
            assert len(orbit) == counts[i]
    return dict(sorted(Counter(counts.values()).items()))


def census(a, directory):
    text = a.public_config.read_text(encoding='utf-8')
    text = replace(text, '[solver.stop]\ntarget = "0.1%pot"',
                   '[solver]\nstorage = "f32"\n[solver.stop]\nmax_iterations = 12\ncheck_every = 12\n[run]\nthreads = 1')
    out = []
    for size, config in variants(text, 'AhQh:0.25').items():
        path = write_text(directory, f'public-{size}.toml', config)
        plan = make_plan(a.planner, 'plan', path, 'all-flops')
        assert len(plan['group']) == size
        expected_group = {tuple(p) for p in itertools.permutations(range(4))
                          if all(p[i] == i for i in {24: (), 6: (3,), 2: (2, 3), 1: (1, 2, 3)}[size])}
        assert {tuple(p) for p in plan['group']} == expected_group
        assert len(plan['original']) == 22_100
        assert len({board_key(r['board']) for r in plan['original']}) == 22_100
        histogram = assert_witnesses(plan, full=True)
        predicted = burnside_flops(plan['group'])
        assert len(plan['representatives']) == predicted
        if size in (24, 1):
            assert predicted == {24: 1755, 1: 22_100}[size]
        out.append({'group_size': size, 'group': plan['group'], 'labeled_flops': len(plan['original']),
                    'representatives': predicted, 'multiplicity_histogram': histogram,
                    'multiplicity_sum': sum(r['multiplicity'] for r in plan['representatives']),
                    'generated_config_sha256': digest(path)})
    return out


def ordered_and_rejection(a, directory, text):
    def rejected(label, config, boards, expected):
        cfg = write_text(directory, label + '.toml', config)
        rows = write_text(directory, label + '.txt', boards)
        p = subprocess.run([a.planner, 'plan', cfg, rows], capture_output=True, text=True)
        assert p.returncode and expected in p.stderr, (label, p.returncode, p.stderr)
        return {'case': label, 'diagnostic': p.stderr.strip()}

    turn = replace(text, 'line = "BTN r2.5, BB c"', 'line = "BTN r2.5, BB c / BB x, BTN x / BB x, BTN x"')
    river = replace(turn, 'board = "Ks 7h 2d"', 'board = "Ks 7h 2d Ac Qh"')
    cfg = write_text(directory, 'river.toml', river)
    boards = write_text(directory, 'ordered.txt',
                        'Ks 7h 2d Ac Qh\n7s 2h Kc Ad Qs\nKs 7h 2d Qh Ac\nKs 7h 2d Ac Qh\n')
    plan = make_plan(a.planner, 'plan', cfg, boards)
    assert assert_witnesses(plan) == {1: 1, 3: 1}
    assert [r['representative'] for r in plan['original']] == [0, 0, 1, 0]
    example = 'Ks 7h 2d\n'
    rejects = [
        rejected('profile_freeze', text + '\n[profile.freeze_upstream]\nsolution = "not-local.sol"\n', example, 'profiles and freeze'),
        rejected('max_time', text + 'max_time = "1s"\n', example, 'time limits are unsupported'),
        rejected('target', replace(text, 'check_every = 12', 'check_every = 12\ntarget = "1bb"'), example, 'no target'),
        rejected('guard', replace(text, 'flop {', 'flop when monotone {'), example, 'unsupported tree guard'),
        rejected('array_board', replace(text, 'board = "Ks 7h 2d"', 'board = ["Ks 7h 2d"]'), example, 'singleton'),
        rejected('dead_cards', replace(text, 'board = "Ks 7h 2d"', 'board = "Ks 7h 2d"\ndead_cards = "Ah"'), example, 'dead_cards'),
        rejected('external_combo_constraints', text + '\n[meta.derived_from]\nboard = "Ks 7h 2d"\n', example, 'board-specific'),
        rejected('duplicate', text, 'Ks 7h Ks\n', 'duplicate card'),
        rejected('wrong_street', text, 'Ks 7h 2d Ac\n', 'too many cards'),
        rejected('board_blocked_range', replace(text, 'AA,KK,QQ,AKs:0.8,AQs,KQs,76s', 'AsAc'), 'As 7h 2d\n', 'no pair of non-overlapping'),
    ]
    return plan, rejects


def export(solver, dest, view):
    return json.loads(subprocess.check_output([solver, 'export', dest / 'solution.sol', view]))


def control_run(a, directory, config, boards):
    raw = make_plan(a.planner, 'raw', config, boards, directory / 'config')
    results = []
    for i, row in enumerate(raw['original']):
        name = f'{i:05}'
        dest = directory / name
        with (directory / f'{name}.log').open('wb') as log:
            subprocess.run([a.solver, 'solve', directory / 'config' / f'{name}.toml', '--out', dest],
                           stdout=log, stderr=subprocess.STDOUT, check=True)
        validate_run(dest, raw['iterations'])
        actual = export(a.solver, dest, 'summary')
        assert actual['board'] == row['board'] and actual['iterations'] == raw['iterations'], actual
        metrics = {key: actual[key] for key in METRICS}
        # Product outputs EV and unilateral BR gains, in the same BB utility basis.
        metrics['br_oop'] = actual['ev_oop'] + actual['expl_oop']
        metrics['br_ip'] = actual['ev_ip'] + actual['expl_ip']
        actions = export(a.solver, dest, 'actions')
        action_names = [r['action'] for r in actions]
        results.append({'board': actual['board'], 'metrics': metrics,
                        'action_names': action_names, 'frequencies': dict(zip(action_names, (r['frequency'] for r in actions))),
                        'strategy': export(a.solver, dest, 'strategy')})
    return results


def compare(member, rep, forward, inverse, positive):
    assert member['action_names'] == rep['action_names']
    roots = {k: abs(v - rep['metrics'][k]) for k, v in member['metrics'].items()}
    frequencies = {k: abs(v - rep['frequencies'][k]) for k, v in member['frequencies'].items()}
    out = {'member': member['board'], 'representative': rep['board'],
           'member_metrics_bb': member['metrics'], 'representative_metrics_bb': rep['metrics'],
           'absolute_delta_bb': roots, 'member_root_frequencies': member['frequencies'],
           'representative_root_frequencies': rep['frequencies'], 'root_frequency_absolute_delta': frequencies}
    if not positive:
        assert max(roots.values()) > 0.001 or max(frequencies.values()) > 0.001
        return out

    def strategies(profile, p):
        def combo(cards):
            return tuple(sorted((apply_card(cards[:2], p), apply_card(cards[2:], p))))
        return {(r['history'], r['actor'], combo(r['combo'])): (r['weight'], r['probabilities'])
                for r in profile['strategy']}

    left, right = strategies(member, forward), strategies(rep, IDENTITY)
    assert left.keys() == right.keys() and left
    assert strategies(member, IDENTITY).keys() == strategies(rep, inverse).keys()
    weights = [abs(l[0] - right[k][0]) for k, l in left.items()]
    per_hand = [abs(p - q) for k, (_, probs) in left.items()
                for p, q in zip(probs, right[k][1], strict=True)]
    out.update({'forward': forward, 'inverse': inverse, 'strategy_root_combos': len(left),
                'strategy_values_compared': len(per_hand), 'strategy_values_unequal': sum(x != 0 for x in per_hand),
                'max_root_combo_weight_delta': max(weights), 'max_root_combo_action_probability_delta': max(per_hand)})
    assert max(weights) == 0
    assert max(roots.values()) < 0.001 and max(frequencies.values()) < 0.001
    assert max(per_hand) < 0.005
    return out


def cli_controls(a, directory, text):
    cases = {
        24: ('Ks 7h 2d', '2h Kc 7d', 'Kh 7d 2c', 'Qh 9h 4s'),
        6: ('Kc 7d 2h', 'Kd 7h 2c', 'Kh 7c 2d'),
        2: ('Kc 7h 2d', 'Kd 7h 2c', 'Kh 7d 2c', 'Ks 7h 2d'),
        1: ('Kc 7h 2d', 'Kd 7h 2c'),
    }
    out = []
    for size, config_text in variants(text, 'Th9h:0.25').items():
        dest = directory / f'group-{size}'
        dest.mkdir()
        config = write_text(dest, 'base.toml', config_text)
        boards = write_text(dest, 'boards.txt', '\n'.join(cases[size]) + '\n')
        plan = make_plan(a.planner, 'plan', config, boards)
        assert len(plan['group']) == size
        hist = assert_witnesses(plan)
        profiles = control_run(a, dest, config, boards)
        positive = []
        for i, row in enumerate(plan['original']):
            j = plan['representatives'][row['representative']]['input_index']
            if i != j:
                positive.append(compare(profiles[i], profiles[j], row['forward'], row['inverse'], True))
        assert len(positive) == {24: 2, 6: 2, 2: 1, 1: 0}[size]
        # Last input deliberately falls outside the first orbit except in S3.
        # Disjoint same-rank controls for S2 and identity; distinct ranks for S4.
        negative = None
        if size != 6:
            assert plan['original'][-1]['representative'] != 0
            negative = compare(profiles[-1], profiles[0], None, None, False)
        out.append({'group_size': size, 'partial_multiplicity_histogram': hist,
                    'independent_positive_pairs': positive, 'non_orbit_error_if_merged': negative})
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--planner', type=Path, required=True)
    p.add_argument('--solver', type=Path, required=True)
    p.add_argument('--public-config', type=Path, default=HERE.parents[2] / 'examples/hu-postflop/flop_4bp.toml')
    p.add_argument('--scratch', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    for field in ('planner', 'solver', 'public_config'):
        setattr(a, field, getattr(a, field).resolve(strict=True))
    a.scratch.mkdir(parents=True)
    text = (HERE / 'symmetric.toml').read_text(encoding='utf-8')
    public = census(a, a.scratch)
    print([(r['group_size'], r['representatives']) for r in public], flush=True)
    ordered, rejections = ordered_and_rejection(a, a.scratch, text)
    controls = cli_controls(a, a.scratch, text)
    result = {'baseline': BASELINE, 'machine': machine(), 'solver_sha256': digest(a.solver),
              'planner_sha256': digest(a.planner), 'public_flop_fixture_sha256': digest(a.public_config),
              'symmetric_fixture_sha256': digest(HERE / 'symmetric.toml'), 'public_flop_census': public,
              'ordered_partial_plan': ordered, 'rejections': rejections, 'cli_controls': controls}
    write_json(a.out, result)
    print('Validated fixed-iteration independent stock CLI controls and action-by-hand remapping.')


if __name__ == '__main__':
    main()
