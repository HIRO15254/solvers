"""Compare fixed-artifact direct, physical-oracle, and pre-change literal lookups."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
from statistics import median
import subprocess
import sys
from time import perf_counter
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
SIBLING = HERE.with_name('orbit-profile-transfer-20261122')
sys.path.insert(0, str(SIBLING))
from run import BASE, ROOT, build, digest, stock

PREVIOUS = '62e0cbb4c7252a7f2daf7571f3b75bdfbf1d39b8'
PREVIOUS_BLOB = 'ecaa5a914a70ef6aa4042bb5389c7ca38ec896a3'


def previous_bytes(path):
    transfer = (SIBLING / 'transfer.rs').relative_to(ROOT).as_posix()
    raw = (path.read_bytes() if path is not None else
           subprocess.check_output(['git', 'show', f'{PREVIOUS}:{transfer}'], cwd=ROOT))
    header = f'blob {len(raw)}\0'.encode('ascii')
    blob = hashlib.sha1(header + raw).hexdigest()
    if blob != PREVIOUS_BLOB:
        raise ValueError(f'previous helper Git blob mismatch: expected {PREVIOUS_BLOB}, got {blob}')
    return raw


def dump(path, data):
    with path.open('x', encoding='utf-8') as f:
        json.dump(data, f, indent=2, allow_nan=False)
        f.write('\n')


def call(*args):
    started = perf_counter()
    data = subprocess.check_output(args, timeout=120)
    return json.loads(data), perf_counter() - started


def reject(helper, *args, error):
    r = subprocess.run([helper, *args], capture_output=True, text=True, timeout=120)
    if r.returncode == 0 or r.stdout or error not in r.stderr:
        raise AssertionError((args, r.returncode, r.stdout, r.stderr))
    return r.stderr.strip()


def fixture(solver, dest, raw, member_board):
    dest.mkdir()
    source, member = (dest / f'{i}.toml' for i in (0, 1))
    source.write_text(raw, encoding='utf-8')
    member.write_text(raw.replace('board = "Jc 6c 3c"', f'board = "{member_board}"'), encoding='utf-8')
    with (dest / 'solve.log').open('wb') as f:
        subprocess.run([solver, 'solve', source, '--out', dest / '0'], stdout=f, stderr=subprocess.STDOUT,
                       check=True, timeout=120)
    return fixture_paths(dest)


def fixture_paths(directory):
    paths = (directory / '0.toml', directory / '1.toml', directory / '0/solution.sol')
    return tuple(p.resolve(strict=True) for p in paths)


def provenance(paths):
    return {key: {'path': str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p), 'sha256': digest(p)}
            for key, p in zip(('source_config', 'member_config', 'source_sol'), paths, strict=True)}


def compare(old, new, paths, questions, scratch, rounds):
    source, member, sol = paths
    inputs = provenance(paths)
    query_file = scratch / 'queries.json'
    dump(query_file, [dict(history=h, combo=c, seat=s) for h, c, s in questions])
    expected = {}
    old_first = {}
    direct_first = {}
    for h, c, s in dict.fromkeys(questions):
        before, old_elapsed = call(old, 'query-sol', member, sol, h, c)
        after, new_elapsed = call(new, 'query-sol', member, sol, h, c, str(s))
        assert after == before, (h, c, before, after)
        assert after['seat'] == s and after['member_training_iterations'] == 0
        assert after['source_representation'] == 'full-sol-u16'
        expected[h, c, s] = before
        old_first[h, c, s] = old_elapsed
        direct_first[h, c, s] = new_elapsed
    sequence = [expected[q] for q in questions]

    def isolated():
        for h, c, s in questions:
            assert call(new, 'query-sol', member, sol, h, c, str(s))[0] == expected[h, c, s]

    def batch(query_path, want):
        ans = call(new, 'query-sol-batch', member, sol, query_path)[0]
        assert Path(ans['member_config']) == member and Path(ans['source_artifact']) == sol
        assert ans['answers'] == want

    # The same literal request follows unrelated paths (including different
    # gauges/streets) and appears at opposite ends of two orderings.
    batch(query_file, sequence)
    reverse_file = scratch / 'reversed.json'
    dump(reverse_file, list(reversed(json.loads(query_file.read_text(encoding='utf-8')))))
    batch(reverse_file, list(reversed(sequence)))
    timings = {'current_isolated_processes': [], 'current_same_open_sol_batch': []}
    arms = [(name, run) for name, run in zip(timings, (isolated, lambda: batch(query_file, sequence)), strict=True)]
    for k in range(rounds):
        for name, run in (arms if k % 2 == 0 else reversed(arms)):
            start = perf_counter()
            run()
            timings[name].append(perf_counter() - start)
    assert provenance(paths) == inputs, 'query changed its input files'
    return {'inputs': inputs, 'ordered_answers_bit_equal_to_previous_json': sequence,
            'first_single_process_seconds': [
                {'history': h, 'combo': c, 'seat': s, 'old': old_first[h, c, s], 'direct': direct_first[h, c, s]}
                for h, c, s in expected], 'warm_batch_and_isolated_wall_seconds': timings,
            'warm_wall_median_seconds': {k: median(v) for k, v in timings.items()},
            'reverse_order_matches': True}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--cargo-log', type=Path, required=True)
    p.add_argument('--previous-source', type=Path, help='verified pre-change transfer.rs (for archives without Git)')
    p.add_argument('--training-runs', type=Path, required=True, help='existing mono-150-f32, rainbow-150-f32, unmerged-12-f32')
    p.add_argument('--scratch', type=Path, required=True, help='fresh directory under runs/')
    p.add_argument('--out', type=Path, required=True, help='new JSON file')
    p.add_argument('--rounds', type=int, default=3)
    a = p.parse_args()
    assert a.rounds > 0 and not a.out.exists()
    previous = previous_bytes(a.previous_source)
    os.environ['RAYON_NUM_THREADS'] = '1'
    scratch = a.scratch.resolve()
    scratch.mkdir(parents=True)
    solver, deps = stock(a)
    prev_dir, new_dir = (scratch / name for name in ('previous', 'current'))
    prev_dir.mkdir()
    new_dir.mkdir()
    old_source = prev_dir / 'transfer.rs'
    transfer = SIBLING / 'transfer.rs'
    old_source.write_bytes(previous)
    old = build(SimpleNamespace(scratch=prev_dir), solver, deps, old_source)
    new = build(SimpleNamespace(scratch=new_dir), solver, deps)
    print('Linked previous and current helpers.', flush=True)
    raw = (HERE / 'mono-small.toml').read_text(encoding='utf-8')
    small = fixture(solver, scratch / 'mono-small', raw, 'Jh 6h 3h')
    mono = fixture_paths(a.training_runs / 'mono-150-f32')
    rainbow = fixture_paths(a.training_runs / 'rainbow-150-f32')
    unmerged = fixture_paths(a.training_runs / 'unmerged-12-f32')
    audits = {}
    for kind, paths in [('small_monotone', small), ('small_stock_iso_off', unmerged)]:
        data, seconds = call(new, 'query-sol-path-audit', *paths[1:])
        audits[kind] = {'inputs': provenance(paths), 'audit': data, 'wall_seconds': seconds}
        print(kind, data['probabilities_bit_exact_by_deal_count'], data['max_ev_br_or_gain_abs_delta_bb'], flush=True)

    saved_partial = a.training_runs / 'query-partial-run/solution.sol'
    if saved_partial.is_file():
        partial_sol = saved_partial.resolve()
        partial_member = mono[1]
    else:
        _, partial_member, partial_sol = fixture(solver, scratch / 'partial', raw + '\n[output]\nsolution_streets = "no-rivers"\n', 'Jh 6h 3h')
    asymmetric = fixture(solver, scratch / 'asymmetric', raw.replace('AKs,76s', 'AKs,AcKc:0.4,76s'), 'Jh 6h 3h')
    profile = scratch / 'profile.toml'
    profile.write_text(small[1].read_text(encoding='utf-8') + '\n[profile.freeze_upstream]\nsolution = "missing.sol"\n', encoding='utf-8')
    external = scratch / 'external.toml'
    text = small[1].read_text(encoding='utf-8')
    first = text.index('[tree]\n')
    external.write_text(text[:first] + '[tree]\nfile = "missing.tree"\n' + text[text.index('[solver]', first):], encoding='utf-8')
    negatives = {}
    for name, member, sol, history, combo, seat, error in (
        ('turn_on_flop', *small[1:], 'xx[Jh]', 'AdAh', '0', 'invalid literal action history'),
        ('same_turn_and_river', *small[1:], 'xx[2s]xx[2s]', 'AdAh', '0', 'invalid literal action history'),
        ('unknown_card', *small[1:], 'xx[2s]xx[4z]', 'AdAh', '0', 'invalid literal action history'),
        ('unclosed_token', *small[1:], 'xx[2s]xx[4c', 'AdAh', '0', 'invalid literal action history'),
        ('opaque_deal_index', *small[1:], 'xx[deal0]', 'AdAh', '0', 'invalid literal action history'),
        ('unreached_chance', *small[1:], 'x[2s]', 'AdAh', '0', 'invalid literal action history'),
        ('chance_not_decision', *small[1:], 'xx', 'AdAh', '0', 'invalid literal action history'),
        ('terminal_not_decision', *small[1:], 'xx[2s]r1f', 'AdAh', '0', 'invalid literal action history'),
        ('blocked_on_turn', *small[1:], 'xx[As]', 'AsAh', '0', 'requested combo blocked by member board'),
        ('blocked_on_river', *small[1:], 'xx[2s]xx[Ad]', 'AdAh', '0', 'requested combo blocked by member board'),
        ('duplicate_private', *small[1:], 'xx[2s]', 'AdAd', '0', 'duplicate card in concrete combo'),
        ('off_support', *small[1:], 'xx[2s]xx[4c]', '8c8d', '0', "combo outside acting player's range"),
        ('other_actors_support', *small[1:], 'xx[2s]xx[4c]', 'AdKd', '0', "combo outside acting player's range"),
        ('wrong_actor_shared_combo', *small[1:], 'xx[2s]xx[4c]', 'AdAh', '1', 'wrong actor'),
        ('wrong_board', small[1], rainbow[2], 'xx[2s]', 'AdAh', '0', 'different source config'),
        ('full_range_breaks_witness', *asymmetric[1:], 'xx[2s]xx[4c]', 'AdAh', '0', 'no full weighted-range-preserving suit witness'),
        ('freeze_profile', profile, small[2], 'xx[2s]', 'AdAh', '0', 'external tree or profile'),
        ('external_tree', external, small[2], 'xx[2s]', 'AdAh', '0', 'external tree or profile'),
        ('no_rivers', partial_member, partial_sol, 'xx[2s]xx[4c]', 'AdAh', '0', 'full representative .sol required'),
    ):
        negatives[name] = reject(new, 'query-sol', member, sol, history, combo, seat, error=error)
    invalid = scratch / 'invalid-batch.json'
    dump(invalid, [dict(history='xx[2s]', combo='AdAh', seat=0), dict(history='xx[2s]', combo='AdAh', seat=1)])
    negatives['batch_atomic_wrong_actor'] = reject(new, 'query-sol-batch', *small[1:], invalid, error='wrong actor')
    assert 'batch query 2' in negatives['batch_atomic_wrong_actor']

    # Repeat after other deals so a leaked prefix, actor, or permutation fails.
    a1 = ('xx[2s]xx[4d]', 'AdAh', 0)  # Nonidentity gauge on both deals.
    b1 = ('xx[2c]xx[5s]x', 'AdAh', 1)
    small_questions = [a1, ('xx[2s]', 'AdAh', 0), b1, ('xx[2c]', 'AdAh', 0),
                       ('xx[2s]r1bbr2bb', 'AdAh', 0), ('xx[2s]r1r2', 'AdAh', 0),
                       ('xx[2s]r1bbr2bbc[4c]', 'AdAh', 0), a1]
    m1 = ('xx[2s]xx[4d]', 'QcQd', 0)
    r1 = ('xx[2s]xx[4c]', 'QcQd', 0)
    selections = {
        'small_monotone': (small, small_questions),
        'mono_150_f32': (mono, [m1, ('xx[5s]x', 'AdAh', 1), ('xx[2c]xx[5d]', 'QcQd', 0), m1]),
        'rainbow_150_f32': (rainbow, [r1, ('xx[5s]x', 'AdAh', 1), ('xx[4d]xx[2c]', 'QcQd', 0), r1]),
        'stock_iso_off': (unmerged, [('xx[2s]', 'JcJd', 0), ('xx[2s]xx[4h]x', 'AdAh', 1), ('xx[3s]xx[5c]', 'JcJd', 0)]),
    }
    cases = {}
    for kind, (paths, questions) in selections.items():
        sample_dir = scratch / f'kernel-{kind}'
        sample_dir.mkdir()
        cases[kind] = compare(old, new, paths, questions, sample_dir, a.rounds)
        print(kind, cases[kind]['warm_wall_median_seconds'], flush=True)
        if kind.endswith('_150_f32'):
            assert all(x['source_iterations'] == 150 for x in cases[kind]['ordered_answers_bit_equal_to_previous_json'])
    answers = cases['small_monotone']['ordered_answers_bit_equal_to_previous_json']
    gauges = [answers[i]['source_to_member_at_node_cdhs'] for i in range(4)]
    assert len({tuple(x) for x in gauges}) == 4 and gauges[3] == answers[0]['source_to_member_root_cdhs']
    assert answers[1]['source_history'] == answers[3]['source_history'] == 'xx[2d]'
    assert answers[4]['literal_member_history'] == answers[5]['literal_member_history'] == 'xx[2s]r1r2'
    assert answers[4]['probabilities'] == answers[5]['probabilities']
    assert answers[6]['literal_member_history'] == 'xx[2s]r1r2c[4c]'

    result = {'stock_baseline': BASE, 'previous_helper_revision': PREVIOUS, 'os': platform.platform(),
              'previous_helper_git_blob_sha1': PREVIOUS_BLOB,
              'cpu': platform.processor(), 'rustc': subprocess.check_output(['rustc', '-Vv'], text=True),
              'cargo_log_sha256': digest(a.cargo_log), 'stock_solver_sha256': digest(solver),
              'previous_helper_source_sha256': digest(old_source), 'current_helper_source_sha256': digest(transfer),
              'previous_binary_sha256': digest(old), 'current_binary_sha256': digest(new),
              'audit_source_sha256': digest(HERE / 'audit.rs'), 'driver_sha256': digest(Path(__file__)),
              'query_threads': 1, 'physical_audits': audits, 'literal_cases': cases, 'rejections': negatives,
              'rejection_inputs': {'asymmetric': provenance(asymmetric), 'partial_sol_sha256': digest(partial_sol)}}
    dump(a.out, result)
    print(a.out, flush=True)


if __name__ == '__main__':
    main()
