#!/usr/bin/env python3
"""Combine a solvers.nlh/v1 condition with a generic, data-driven action menu."""

import argparse
from pathlib import Path
import re
import tomllib


POSITIONS = ("UTG", "HJ", "CO", "BTN", "SB")

def override_rule(street, rule):
    """Compile a data-driven rule using only generic, node-independent predicates."""
    keys = {'aggressions', 'position', 'ip', 'min_spr', 'max_spr',
            'min_limpers', 'max_limpers', 'players', 'sizes', 'action'}
    if set(rule) - keys:
        raise ValueError('unknown override field')
    predicates = []
    if 'aggressions' in rule:
        predicates.append(f'aggressions == {int(rule["aggressions"])}')
    if 'position' in rule:
        if rule['position'] not in (*POSITIONS, 'BB'):
            raise ValueError('unknown position')
        predicates.append(f'position == "{rule["position"]}"')
    if 'ip' in rule:
        if not isinstance(rule['ip'], bool) or street != 'preflop':
            raise ValueError('ip override requires a preflop boolean')
        predicates.append(('' if rule['ip'] else '!') + 'in_position_to_last_aggressor')
    for key, op, variable in (
        ('min_spr', '>', 'spr'), ('max_spr', '<=', 'spr'),
        ('min_limpers', '>=', 'limpers'), ('max_limpers', '<=', 'limpers'),
        ('players', '==', 'players'),
    ):
        if key in rule:
            value = rule[key]
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                raise ValueError('numeric override condition required')
            predicates.append(f'{variable} {op} {value}')
    action = rule.get('action', 'raise')
    if action not in ('bet', 'raise') or (street == 'preflop' and action != 'raise'):
        raise ValueError('invalid override action')
    sizes = rule['sizes']
    if not sizes or any(not re.fullmatch(r'(?:[0-9]+(?:\.[0-9]+)?(?:bb|x|%|%stack|%effective)?|a)', str(size)) for size in sizes):
        raise ValueError('invalid override size')
    condition = ' when ' + ' && '.join(predicates) if predicates else ''
    return f'{street}{condition} {{ replace {action} [{", ".join(map(str, sizes))}] }}'




def build_script(menu):
    pre = menu["preflop"]
    bands = menu["postflop"]["bands"]
    if not bands or any("max_spr" not in band for band in bands[:-1]) or "max_spr" in bands[-1]:
        raise ValueError("postflop bands need ascending max_spr values and an unbounded last band")
    bounds = [band["max_spr"] for band in bands[:-1]]
    if any(a >= b for a, b in zip(bounds, bounds[1:])):
        raise ValueError("postflop max_spr values must be strictly increasing")
    positions = pre["cold_call_positions"]
    if any(p not in (*POSITIONS, "BB") for p in positions):
        raise ValueError("unknown cold-call position")
    lines = [
        # Baseline also supplies the BB's response to an SB completion.
        f'preflop when unopened {{ replace raise [{pre["sb"]}, a] }}',
        'preflop when unopened && position != "SB" { remove call }',
    ]
    if not pre["sb_limp"]:
        lines.append('preflop when unopened && position == "SB" { remove call }')
    for pos in POSITIONS:
        lines.append(f'preflop when unopened && limpers == 0 && position == "{pos}" {{ replace raise [{pre[pos.lower()]}, a] }}')
        lines.append(f'preflop when unopened && limpers == 0 && position == "{pos}" && spr <= {pre["short_spr"]} {{ replace raise [{pre["short_open"]}, a] }}')
    lines += [
        f'preflop when aggressions == 1 && in_position_to_last_aggressor {{ replace raise [{pre["three_bet_ip"]}, a] }}',
        f'preflop when aggressions == 1 && !in_position_to_last_aggressor {{ replace raise [{pre["three_bet_oop"]}, a] }}',
        f'preflop when aggressions == 2 {{ replace raise [{pre["four_bet"]}, a] }}',
        'preflop when aggressions >= 3 { replace raise [a] }',
    ]
    lines.extend(override_rule('preflop', rule) for rule in pre.get('overrides', []))
    allowed = ", ".join(f'"{p}"' for p in positions)
    cold = f' && !(position in [{allowed}])' if positions else ''
    lines.append(f'preflop when !unopened && !preflop_participant{cold} {{ remove call }}')
    open_call_positions = pre.get('open_call_positions', [])
    if any(p not in (*POSITIONS, 'BB') for p in open_call_positions):
        raise ValueError('unknown open-call position')
    if open_call_positions:
        open_allowed = ', '.join(f'"{p}"' for p in open_call_positions)
        lines.append(f'preflop when aggressions == 1 && !preflop_participant && position in [{open_allowed}] {{ add call [] }}')
    lines.append(f'preflop when aggressions >= {pre["raise_cap"]} {{ remove raise }}')
    for street in ("flop", "turn", "river"):
        for index, band in enumerate(bands):
            lower = f'spr > {bounds[index - 1]}' if index else ''
            upper = f'spr <= {bounds[index]}' if index < len(bounds) else ''
            condition = ' && '.join(part for part in (lower, upper) if part)
            when = f' when {condition}' if condition else ''
            raises = ', '.join([*band['raises'], 'a'])
            lines.append(f'{street}{when} {{ replace bet [{band["bet"]}, a] replace raise [{raises}] }}')
        if street == 'flop':
            lines.extend(override_rule(street, rule) for rule in menu['postflop'].get('flop_overrides', []))
        lines.append(f'{street} when aggressions >= 2 {{ remove raise }}')
    return '\n'.join(lines) + '\n'


def build_config(condition, menu):
    parsed = tomllib.loads(condition)
    if parsed.get('schema') != 'solvers.nlh/v1' or 'tree' in parsed:
        raise ValueError('condition must be a solvers.nlh/v1 config without a tree')
    return condition.rstrip() + "\n\n[tree]\nscript = '''\n" + build_script(menu) + "'''\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--condition', type=Path, required=True)
    parser.add_argument('--menus', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    condition = args.condition.read_text(encoding='utf-8')
    with args.menus.open('rb') as source:
        menu = tomllib.load(source)
    output = build_config(condition, menu)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(output, encoding='utf-8', newline='\n')


if __name__ == '__main__':
    main()
