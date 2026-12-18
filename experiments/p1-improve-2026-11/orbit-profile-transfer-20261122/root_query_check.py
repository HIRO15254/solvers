"""Audit every root-street hand row and compare warm local process queries."""
import argparse
import json
from pathlib import Path
import platform
from statistics import median
import subprocess
from time import perf_counter

from run import BASE, HERE, digest

BENCHMARK = {
    'rainbow-x': ('rainbow-150-f32', 'x', 'AdAh'),
    'mono-x': ('mono-150-f32', 'x', 'AdAh'),
    'mono-post-deal': ('mono-150-f32', 'xx[2s]xx[4d]', 'QcQd'),
}


def response(args):
    return subprocess.check_output(args)


def compare_times(old, new, args):
    expected = response([old, *args])
    assert json.loads(response([new, *args])) == json.loads(expected)
    samples = {'previous': [], 'current': []}
    for i in range(5):
        arms = [('previous', old), ('current', new)]
        for label, binary in arms if i % 2 == 0 else reversed(arms):
            start = perf_counter()
            out = response([binary, *args])
            samples[label].append(perf_counter() - start)
            assert json.loads(out) == json.loads(expected)
    return {'seconds': samples, 'median_seconds': {k: median(v) for k, v in samples.items()}}


def river(a, single):
    base = (HERE.parent / 'board-orbits-20261122' / 'river.toml').read_text(encoding='utf-8')
    if single:
        base = base.replace('replace bet [1bb] replace raise [a]', 'remove bet remove raise')
    kind = 'river-check' if single else 'river-bet'
    src, member = [a.scratch / f'{kind}-{i}.toml' for i in (0, 1)]
    src.write_text(base, encoding='utf-8')
    member.write_text(base.replace('9s 7h 2d 3c Kh', '7d 2c 9s 3h Kd'), encoding='utf-8')
    dest = a.scratch / kind
    subprocess.run([a.solver, 'solve', src, '--out', dest], stdout=subprocess.DEVNULL, check=True)
    return member, dest / 'solution.sol'


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('current', 'previous', 'solver', 'training-runs', 'scratch', 'out'):
        p.add_argument('--' + name, type=Path, required=True)
    a = p.parse_args()
    a.scratch.mkdir(parents=True, exist_ok=True)
    a.current, a.previous, a.solver = [x.resolve(strict=True) for x in (a.current, a.previous, a.solver)]

    def saved(label):
        base = a.training_runs / label
        return base / '1.toml', base / '0/solution.sol'

    def check(member, sol, history, hand, exhaustive=False):
        args = [member, sol, history, hand]
        fast = json.loads(response([a.current, 'query-sol', *args]))
        slow = json.loads(response([a.current, 'query-sol-audit', *args]))
        assert fast['member_training_iterations'] == 0
        assert slow.pop('reference_literal_expanded_probabilities') == fast['probabilities']
        assert fast.pop('reference_literal_expanded_probabilities') is None and fast == slow
        if exhaustive:
            all_rows = json.loads(response([a.current, 'query-sol-root-audit', *args]))
            return fast, all_rows
        return fast

    covered = {}
    for kind in ('rainbow-150-f32', 'mono-150-f32'):
        covered[kind] = check(*saved(kind), 'x', 'AdAh', exhaustive=True)
        assert covered[kind][1]['root_street_decisions'] == 16
    mono, mono_sol = saved('mono-150-f32')
    cases = {
        'flop_root': check(mono, mono_sol, 'root', 'QcQd'),
        'flop_after_bet_alias': check(mono, mono_sol, 'r6.305bb', 'AdAh'),
        'flop_post_deal_fallback': check(mono, mono_sol, 'xx[2s]xx[4d]', 'QcQd'),
        'river_root_single_action': check(*river(a, True), 'root', 'JcJh'),
    }
    assert cases['river_root_single_action']['actions'] == ['check']
    assert cases['river_root_single_action']['probabilities'] == [1.0]
    rb, rb_sol = river(a, False)
    cases['river_after_bet'] = check(rb, rb_sol, 'r1', 'AdAh')
    cases['river_after_check'] = check(rb, rb_sol, 'x', 'AdAh')
    assert len(cases['river_after_check']['actions']) > 1
    assert cases['flop_post_deal_fallback']['source_to_member_at_node_cdhs'] != cases['flop_post_deal_fallback']['source_to_member_root_cdhs']

    # Config variants retain real boards and valid stock syntax, but violate the guard.
    unsupported = a.scratch / 'guard-member.toml'
    text = mono.read_text(encoding='utf-8')
    assert 'when donk' in text
    unsupported.write_text(text.replace('when donk', 'when monotone'), encoding='utf-8')
    changed = a.scratch / 'range-member.toml'
    assert 'KK+,AKs' in text
    changed.write_text(text.replace('KK+,AKs', 'KK+,AKs:0.99'), encoding='utf-8')
    rejected = {}
    for label, config, sol, history, hand, diagnostic in (
        ('malformed_history', mono, mono_sol, 'r6..5', 'AdAh', 'invalid literal action history'),
        ('root_street_closed_is_not_action', mono, mono_sol, 'xx', 'AdAh', 'invalid literal action history'),
        ('wrong_actor', mono, mono_sol, 'root', 'AdAh', "outside acting player's range"),
        ('board_blocked', mono, mono_sol, 'x', 'JhAd', 'blocked by member board'),
        ('off_support', mono, mono_sol, 'x', '2c2s', "outside acting player's range"),
        ('wrong_game', mono, saved('rainbow-150-f32')[1], 'x', 'AdAh', 'no full weighted-range-preserving suit witness'),
        ('different_range', changed, mono_sol, 'x', 'AdAh', 'different source config'),
        ('different_guard', unsupported, mono_sol, 'x', 'AdAh', 'different source config'),
        ('no_rivers', mono, a.training_runs / 'query-partial-run/solution.sol', 'x', 'AdAh', 'no-rivers is incomplete'),
        ('profile', a.training_runs / 'negative-profile.toml', mono_sol, 'x', 'AdAh', 'external tree or profile'),
    ):
        r = subprocess.run([a.current, 'query-sol', config, sol, history, hand], capture_output=True, text=True)
        assert r.returncode and not r.stdout and diagnostic in r.stderr, (label, r.stderr, r.stdout)
        rejected[label] = r.stderr.strip()

    times = {label: compare_times(a.previous, a.current, ['query-sol', *saved(kind), history, hand])
             for label, (kind, history, hand) in BENCHMARK.items()}
    data = {'baseline': BASE, 'previous_helper_source_revision': '9857b07a', 'machine': platform.platform(),
            'stock_sha256': digest(a.solver), 'previous_sha256': digest(a.previous), 'current_sha256': digest(a.current),
            'cases': cases, 'all_root_street_rows': covered, 'rejected': rejected, 'process_timings': times}
    with a.out.open('x', encoding='utf-8') as f:
        json.dump(data, f, indent=2, allow_nan=False)
        f.write('\n')
    print(json.dumps({k: v['median_seconds'] for k, v in times.items()}))


if __name__ == '__main__':
    main()
