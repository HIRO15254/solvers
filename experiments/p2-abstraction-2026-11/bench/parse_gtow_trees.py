#!/usr/bin/env python3
"""Tabulate decision nodes from locally captured GTO Wizard history JSON.

Usage: python experiments/p2-abstraction-2026-11/bench/parse_gtow_trees.py HISTORY_DIRECTORY OUTPUT.json

Output contains metadata and nodes. Each node records its selected-action path,
state, available actions and every capture location from which it was observed.
Sizes are street-total commitments, not incremental chips. Pot percentages for
raises use the increment over a call divided by the pot after calling; the raw
provider betsize_by_pot is retained separately. Effective remaining stack is the
smaller of the actor's remaining stack and the largest remaining stack among
unfolded opponents; it is not an effective starting stack or an all-in cap.

History entries before the last have one selected action. The last history
entry is the captured node. Future entries follow preset_action_code from the
preceding entry; they are a single preset continuation, not a full subtree.
Nodes with identical solution directory, action path, and normalized node data
are deduplicated; all source section/index locations are retained. Differences
in node data remain separate observations, including differing action menus.
"""

import argparse
import json
from decimal import Decimal
from pathlib import Path


def number(value):
    return None if value is None else Decimal(str(value))


def ratio(numerator, denominator, scale=1):
    if numerator is None or denominator is None or not denominator:
        return None
    return float(numerator / denominator * scale)


def selected_code(entry):
    selected = [a['action']['code'] for a in entry['available_actions'] if a.get('selected')]
    if len(selected) != 1:
        raise ValueError(f'expected one selected history action, got {selected}')
    return selected[0]


def action_for(entry, code):
    matches = [a['action'] for a in entry['available_actions'] if a['action']['code'] == code]
    if len(matches) != 1:
        raise ValueError(f'action {code!r} not uniquely available')
    return matches[0]


def tabulate(entry, path):
    game = entry['game']
    players = game['players']
    actor = game['active_position']
    acting = next(p for p in players if p['position'] == actor)
    live = [p for p in players if not p['is_folded']]
    opponents = [p for p in live if p['position'] != actor]
    committed = number(acting['chips_on_table'])
    facing = max(number(p['chips_on_table']) for p in live)
    to_call = max(Decimal(0), facing - committed)
    pot = number(game['pot'])
    remaining = number(acting['current_stack'])
    effective = min(remaining, max(number(p['current_stack']) for p in opponents)) if opponents else None
    street = game['current_street']['type']
    sizes = []
    for option in entry['available_actions']:
        action = option['action']
        total = number(action.get('betsize'))
        aggressive = action['type'] in ('BET', 'RAISE')
        increment = max(Decimal(0), total - committed - to_call) if aggressive and total is not None else None
        sizes.append({
            'code': action['code'], 'type': action['type'], 'all_in': action.get('allin'),
            'size_street_total': float(total) if total is not None else None,
            'additional_chips': float(max(Decimal(0), total - committed)) if action['type'] in ('BET', 'RAISE', 'CALL') and total is not None else None,
            'size_over_facing_bet': ratio(total, facing) if aggressive else None,
            'size_percent_current_pot': ratio(total, pot, 100) if aggressive else None,
            'raise_increment_percent_pot_after_call': ratio(increment, pot + to_call, 100),
            'provider_betsize_by_pot': float(number(action['betsize_by_pot'])) if action.get('betsize_by_pot') is not None else None,
            'frequency': option.get('frequency'),
            'is_solution_end': option.get('is_solution_end'),
            'next_street': action.get('next_street'),
        })
    aggressions = [step for step in path if step['type'] in ('BET', 'RAISE')]
    preflop_aggressors = [step for step in aggressions if step['street'] == 'PREFLOP']
    last_aggressor = preflop_aggressors[-1]['actor'] if preflop_aggressors else None
    # Postflop order starts immediately left of BTN, regardless of live players.
    positions = [p['position'] for p in players]
    button = next((i for i, p in enumerate(players) if p.get('is_dealer')), None)
    ordered = positions[button + 1:] + positions[:button + 1] if button is not None else []
    relative = None
    if last_aggressor and actor != last_aggressor and actor in ordered and last_aggressor in ordered:
        relative = 'IP' if ordered.index(actor) > ordered.index(last_aggressor) else 'OOP'
    return {
        'path': path.copy(), 'street': street, 'board': game.get('board'),
        'actor': actor, 'actor_ip_oop': acting.get('relative_postflop_position'),
        'last_preflop_aggressor': last_aggressor, 'actor_vs_last_preflop_aggressor': relative,
        'players_in_pot': len(live),
        'live_players': [{'position': p['position'], 'ip_oop': p.get('relative_postflop_position'),
                          'remaining_stack': float(number(p['current_stack'])),
                          'street_commitment': float(number(p['chips_on_table']))} for p in live],
        'aggressions_total': len(aggressions),
        'aggressions_street': sum(step['street'] == street for step in aggressions),
        'effective_remaining_stack': float(effective) if effective is not None else None,
        'pot': float(pot), 'actor_street_commitment': float(committed),
        'facing_street_total': float(facing), 'to_call': float(to_call),
        'to_call_percent_pot': ratio(to_call, pot, 100),
        'available_actions': sizes,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('history_directory', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    files = sorted(args.history_directory.rglob('*.json'))
    if not files:
        parser.error('history directory contains no JSON captures')
    nodes = {}
    for file in files:
        capture = json.loads(file.read_text(encoding='utf-8'))
        history, future = capture['history_actions'], capture['future_actions']
        if not history:
            raise ValueError(f'{file}: empty history_actions')
        path = []
        solution = file.parent.relative_to(args.history_directory).as_posix()
        for section, entries in (('history_actions', history), ('future_actions', future)):
            for index, entry in enumerate(entries):
                node = tabulate(entry, path)
                node['solution'] = solution
                key = json.dumps(node, sort_keys=True, separators=(',', ':'))
                if key not in nodes:
                    nodes[key] = dict(node, provenance=[])
                nodes[key]['provenance'].append({'file': file.relative_to(args.history_directory).as_posix(),
                                                 'section': section, 'index': index})
                has_next = index + 1 < len(entries) or (section == 'history_actions' and bool(future))
                if has_next:
                    code = selected_code(entry) if section == 'history_actions' and index + 1 < len(history) else entry['preset_action_code']
                    action = action_for(entry, code)
                    path.append({'street': entry['game']['current_street']['type'],
                                 'actor': entry['game']['active_position'], 'code': code, 'type': action['type']})
    result = {'schema_version': 1, 'capture_count': len(files), 'node_count': len(nodes),
              'notes': ['Amounts use capture units; size_street_total is the total committed on the street.',
                        'Effective remaining stack is min(actor remaining, largest live opponent remaining).',
                        'Future actions follow preset codes and are one continuation, not an exhaustive subtree.',
                        'Deduplication includes solution, path, and normalized node data; provenance lists every occurrence.'],
              'nodes': list(nodes.values())}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(f'{len(files)} captures, {len(nodes)} distinct node observations -> {args.output}')


if __name__ == '__main__':
    main()
