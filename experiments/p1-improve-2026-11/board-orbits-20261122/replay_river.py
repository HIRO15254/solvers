"""Map all river decision policies, then run stock EV and BR with zero CFR steps."""
import argparse
import json
import math
import subprocess
from pathlib import Path

from build import BASELINE
from verify import HERE, IDENTITY, apply_card, assert_witnesses
from workload import digest, make_plan, write_json


def bridge_run(bridge, *args):
    return json.loads(subprocess.check_output([bridge, *args]))


def combo_key(combo, p=IDENTITY):
    return tuple(sorted((apply_card(combo[:2], p), apply_card(combo[2:], p))))


def hand_maps(source, dest, p):
    maps = []
    for seat in range(2):
        indexes = {combo_key(combo, p): i for i, combo in enumerate(source['combos'][seat])}
        to_source = [indexes[combo_key(combo)] for combo in dest['combos'][seat]]
        assert sorted(to_source) == list(range(len(indexes)))
        assert [source['root_ranges'][seat][i] for i in to_source] == dest['root_ranges'][seat]
        maps.append(to_source)
    return maps


def map_game(source, dest, p):
    # No chance. Match nodes by full action history starting at the respective roots.
    # Compare the stock terminal payoff for EVERY labeled pair, not only reachable pairs.
    maps = hand_maps(source, dest, p)
    assert source['pot_bb'] == dest['pot_bb']
    assert source['ev_offset_bb'] == dest['ev_offset_bb']
    assert math.isclose(source['normalizer'], dest['normalizer'], rel_tol=1e-13)
    assert source['pair_counts_block_win_tie_loss'] == dest['pair_counts_block_win_tie_loss']
    action_nodes = {}
    visited_source, visited_dest = set(), set()
    terminal_cells = 0
    pending = [(0, 0)]
    while pending:
        i, j = pending.pop()
        assert i not in visited_source and j not in visited_dest
        visited_source.add(i)
        visited_dest.add(j)
        s, d = source['nodes'][i], dest['nodes'][j]
        if 'actor' in s:
            for name in ('actor', 'actions', 'history', 'contrib_chips'):
                assert s[name] == d[name], (i, j, name)
            pending.extend(zip(s['children'], d['children'], strict=True))
            action_nodes[j] = (i, maps[s['actor']], len(s['actions']))
        else:
            a, b = s['p0_raw_chips'], d['p0_raw_chips']
            n = len(maps[1])
            assert [a[x * n + y] for x in maps[0] for y in maps[1]] == b
            terminal_cells += len(b)
    assert len(visited_source) == len(source['nodes']) == len(dest['nodes']) == len(visited_dest)
    return action_nodes, terminal_cells


def transfer(rows, action_nodes):
    entries = {r['node']: r['probabilities'] for r in rows}
    result = []
    for node, (orig, to_source, actions) in sorted(action_nodes.items()):
        n = len(to_source)
        assert len(entries[orig]) == actions * n
        result.append({'node': node, 'probabilities': [entries[orig][ai * n + h]
                                                        for ai in range(actions) for h in to_source]})
    assert len(result) == len(entries) == len(rows)
    return result


def normalize(rows, game):
    for row in rows:
        actor = game['nodes'][row['node']]['actor']
        hands = len(game['combos'][actor])
        probs = row['probabilities']
        for h in range(hands):
            total = math.fsum(probs[h::hands])
            assert total > 0.0
            probs[h::hands] = [x / total for x in probs[h::hands]]
    return rows


def metric_deltas(a, b):
    return {key: [abs(x - y) for x, y in zip(a[key], b[key], strict=True)]
            for key in ('ev_bb', 'br_by_seat_bb', 'gain_bb')}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--bridge', type=Path, required=True)
    p.add_argument('--planner', type=Path, required=True)
    p.add_argument('--scratch', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    bridge, planner = (x.resolve(strict=True) for x in (a.bridge, a.planner))
    a.scratch.mkdir(parents=True)
    cfg, boards = HERE / 'river.toml', HERE / 'river-pair.txt'
    plan = make_plan(planner, 'plan', cfg, boards)
    assert assert_witnesses(plan) == {2: 1} and len(plan['group']) == 6
    original = plan['original']
    forward, inverse = original[1]['forward'], original[1]['inverse']
    assert forward != inverse  # non-involutory witness exercises directionality
    configs = a.scratch / 'configs'
    make_plan(planner, 'raw', cfg, boards, configs)
    rep, member = (configs / f'{i:05}.toml' for i in range(2))
    source = bridge_run(bridge, 'export', rep)['game']
    dest = bridge_run(bridge, 'export', member)['game']
    assert [source['board'], dest['board']] == [r['board'].split() for r in original]
    to_member, cells = map_game(source, dest, inverse)
    to_rep, rev_cells = map_game(dest, source, forward)
    assert cells == rev_cells and len(to_member) > 1
    trained = bridge_run(bridge, 'cfr', rep)['targets'][-1]
    source_policy = normalize(trained['policy'], source)
    mapped = transfer(source_policy, to_member)
    assert transfer(mapped, to_rep) == source_policy
    source_path, mapped_path = (a.scratch / name for name in ('rep-profile.json', 'member-profile.json'))
    write_json(source_path, source_policy)
    write_json(mapped_path, mapped)
    x = bridge_run(bridge, 'score', rep, source_path)
    y = bridge_run(bridge, 'score', member, mapped_path)
    assert x['cfr_iterations'] == y['cfr_iterations'] == 0
    replay_source_order = transfer(y['policy'], to_rep)
    only_numerics = metric_deltas(x['metrics'], y['metrics'])
    inject_drift = metric_deltas(x['metrics'], trained['metrics'])
    diff = [abs(p - q) for row, other in zip(x['policy'], replay_source_order, strict=True)
            for p, q in zip(row['probabilities'], other['probabilities'], strict=True)]
    assert max(diff) < 2e-7
    assert max(v for ds in only_numerics.values() for v in ds) < 1e-5
    write_json(a.out, {'baseline': BASELINE, 'bridge_sha256': digest(bridge),
                       'bridge_source_sha256': digest(HERE.parent / 'river-sequence-lp-20261122' / 'river_lp_bridge.rs'),
                       'planner_sha256': digest(planner), 'config_sha256': digest(cfg), 'input_board_list_sha256': digest(boards),
                       'plan': plan, 'source_hands_by_seat': list(map(len, source['combos'])),
                       'compatible_pair_mass': [source['normalizer'], dest['normalizer']],
                       'pair_counts_block_win_tie_loss': source['pair_counts_block_win_tie_loss'],
                       'mapped_action_nodes': len(to_member), 'mapped_terminal_payoff_cells': cells,
                       'source_training_iterations': trained['iterations'], 'replay_iterations': [x['cfr_iterations'], y['cfr_iterations']],
                       'source_profile_sha256': digest(source_path), 'mapped_profile_sha256': digest(mapped_path),
                       'installed_probabilities_compared': len(diff), 'installed_probabilities_unequal': sum(v != 0 for v in diff),
                       'max_installed_probability_abs_diff': max(diff), 'source_replay_vs_training_abs_delta_bb': inject_drift,
                       'source_replay': x['metrics'], 'member_replay': y['metrics'], 'replay_absolute_delta_bb': only_numerics})
    print(json.dumps({'mapped_action_nodes': len(to_member), 'mapped_terminal_payoff_cells': cells,
                      'max_installed_probability_abs_diff': max(diff), 'replay_absolute_delta_bb': only_numerics}))


if __name__ == '__main__':
    main()
