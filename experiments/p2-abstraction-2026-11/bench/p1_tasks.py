#!/usr/bin/env python3
"""Prepare P1 reference tasks from a condition tree, profile and selection.

Usage: python p1_tasks.py TREE PROFILE SELECTION --out-dir DIR
       [--max-time 3m] [--target TARGET] [--flops BAND=COUNT ...]
       [--menu raise|same|gtow|NAME] [--local-menus PATH] [--only BAND:I[,I...] ...]

The selection's bands.txt supplies shared per-band samples by default.
An explicit band count redraws that band's shared sample with the selection seed.
The same menu retains the -raise task suffix for the evaluator's truth lookup, as do the
other named menus of p1_leaf.MENUS; their evaluation tree uses that menu after the preflop.
Band-local --only indices restrict tasks, not the complete evaluation inputs.
The gtow menu requires a local menu file and omits limped leaves.
Outputs include legacy bands, lines and reach inputs and an evaluation tree.
"""
import argparse
import csv
import json
from pathlib import Path
import re
import tomllib

import p1_leaf

BANDS = ('limp', 'srp', '3bet', '4bet', '5bet')
MENU_CHOICES = ('same', 'gtow', *p1_leaf.MENUS)


def parse_flop_counts(values):
    counts = {}
    for value in values:
        band, separator, count = value.partition('=')
        if not separator or band not in BANDS or band in counts:
            raise ValueError(f'expected a unique BAND=COUNT, got {value!r}')
        try:
            count = int(count)
        except ValueError:
            raise ValueError(f'invalid flop count in {value!r}') from None
        if count <= 0:
            raise ValueError('flop counts must be positive')
        counts[band] = count
    return counts

def parse_only(values):
    result = {}
    for value in values:
        band, separator, indices = value.partition(':')
        if not separator or band not in BANDS or not re.fullmatch(r'[1-9]\d*(?:,[1-9]\d*)*', indices):
            raise ValueError(f'invalid band-local selection {value!r}')
        result.setdefault(band, set()).update(map(int, indices.split(',')))
    return result


def evaluation_tree(source, menu='raise'):
    script = source['tree']['script']
    # build_tree emits one complete rule per line; refuse to silently alter a
    # different script syntax rather than losing part of the preflop tree.
    preflop = []
    for line in script.splitlines():
        if not line.strip():
            continue
        if not re.fullmatch(r'\s*(?:preflop|flop|turn|river)(?:\s|,|\{).*', line):
            raise ValueError('evaluation tree requires one street rule per line')
        if line.lstrip().startswith('preflop'):
            if line.count('{') != 1 or line.count('}') != 1 or not line.rstrip().endswith('}'):
                raise ValueError('evaluation tree requires complete preflop rules')
            preflop.append(line)
    tree = dict(source['tree'], script='\n'.join(preflop + [p1_leaf.menu_script(menu, source)]))
    result = []
    for key, value in source.items():
        if not isinstance(value, dict):
            result.append(f'{key} = {p1_leaf.toml_value(value)}')
    for key, value in source.items():
        if isinstance(value, dict):
            result.append(p1_leaf.table_text(key, tree if key == 'tree' else value))
    return '\n\n'.join(result) + '\n'


def reach_document(source, profile, leaves):
    names = list(p1_leaf.class_names())
    combos = [6 if len(c) == 2 else 4 if c[2] == 's' else 12 for c in names]
    nodes = {tuple(node['path']): node for node in profile['nodes']}
    positions = p1_leaf.SEATS[source['table']['players']]
    result = []
    for index, leaf in enumerate(leaves, 1):
        labels = leaf['line'].split('/')
        steps = [(nodes[tuple(labels[:k])], label) for k, label in enumerate(labels)]
        folded = {node['actor'] for node, label in steps if label == 'fold'}
        active = [seat for seat in range(len(positions)) if seat not in folded]
        last_raise = next((node['actor'] for node, label in reversed(steps)
                           if label.startswith('raise-to:')), None)
        last_call = next((node['actor'] for node, label in reversed(steps)
                          if label.startswith('call:')), None)
        if last_raise is None:
            # Limped pots have no raiser: treat the final checker as that role.
            last_raise = steps[-1][0]['actor']
            last_call = next(seat for seat in active if seat != last_raise)
        if last_call not in active or last_raise not in active or last_call == last_raise:
            raise ValueError(f'cannot identify heads-up roles for {leaf["line"]}')
        seats = {}
        for hero, role in ((last_call, 'caller'), (last_raise, 'raiser')):
            reached = {seat: [1.0] * 169 for seat in range(len(positions))}
            last = max(k for k, (node, _) in enumerate(steps) if node['actor'] == hero)
            opponent_probability = 1.0
            before = None
            for k, (node, label) in enumerate(steps):
                seat = node['actor']
                action = node['actions'].index(label)
                r = reached[seat]
                if k == last:
                    before = list(r)
                probs = [row[action] for row in node['probabilities']]
                if seat != hero:
                    den = sum(n * x for n, x in zip(combos, r))
                    num = sum(n * x * p for n, x, p in zip(combos, r, probs))
                    opponent_probability *= num / den if den else 0.0
                reached[seat] = [x * p for x, p in zip(r, probs)]
            seats[str(hero)] = dict(position=positions[hero], role=role, n=combos,
                                    reach_before=before, reach_leaf=reached[hero],
                                    opponent_probability=opponent_probability,
                                    weight=[n * x * opponent_probability for n, x in zip(combos, before)])
        result.append(dict(leaf=leaf['id'], index=index, line=leaf['line'],
                           band=leaf['band'], pot=leaf['pot'], seats=seats))
    return dict(format='p2-bench-reach', version=1, classes=names, leaves=result)



def generate(tree_path, profile_path, selection_path, out_dir, *, max_time='3m',
             target=None, flop_counts=None, menu='raise', local_menus=None, only=None):
    tree_path, profile_path, selection_path, out_dir = map(
        Path, (tree_path, profile_path, selection_path, out_dir))
    source = tomllib.loads(tree_path.read_text(encoding='utf-8'))
    profile = json.loads(profile_path.read_text(encoding='utf-8'))
    selection = json.loads(selection_path.read_text(encoding='utf-8'))
    counts = flop_counts or {}
    if any(b not in BANDS or not isinstance(n, int) or isinstance(n, bool) or n <= 0
           for b, n in counts.items()):
        raise ValueError('flop counts must map known bands to positive integers')
    if not max_time or any(c in max_time for c in '\t\r\n'):
        raise ValueError('max_time must be a nonempty single field')
    if menu not in MENU_CHOICES:
        raise ValueError(f'unknown menu {menu!r}')
    if menu == 'gtow' and local_menus is None:
        raise ValueError('gtow requires --local-menus')
    if only is not None and any(
        band not in BANDS or not indices or any(
            not isinstance(i, int) or isinstance(i, bool) or i < 1 for i in indices)
        for band, indices in only.items()
    ):
        raise ValueError('only must map known bands to positive indices')
    leaves = selection['leaves']
    if not leaves:
        raise ValueError('selection has no leaves')
    band_files = {}
    for row in (selection_path.parent / 'bands.txt').read_text(encoding='utf-8').splitlines():
        if row.strip():
            band, _, flop_file = row.split()
            if band in band_files:
                raise ValueError(f'duplicate band {band}')
            band_files[band] = flop_file
    if counts:
        from select_lines import population, sample
        population_rows = population()
    prepared, names, lines, samples = [], set(), {}, {}
    for index, leaf in enumerate(leaves, 1):
        identifier, band, line = leaf['id'], leaf['band'], leaf['line']
        if not re.fullmatch(r'L[0-9]+', identifier) or band not in BANDS:
            raise ValueError(f'invalid selected leaf {identifier!r} or band {band!r}')
        name = f'{identifier}-raise'
        if name in names:
            raise ValueError(f'duplicate selected leaf {identifier}')
        if identifier != f'L{index:02d}':
            raise ValueError(f'leaf {identifier} does not match selection index {index}')
        names.add(name)
        if not line or any(c in line for c in '\t\r\n;'):
            raise ValueError('line must be a nonempty single field')
        lines.setdefault(band, []).append(line)
        if band not in samples:
            if band in counts:
                flops = sample(population_rows, counts[band], selection['seed'])
                samples[band] = ''.join(' '.join(flop) + '\n' for flop in flops)
            else:
                samples[band] = (selection_path.parent / band_files[band]).read_text(encoding='utf-8')
            if not samples[band].strip():
                raise ValueError(f'empty flop sample for {band}')
        band_index = len(lines[band])
        if only is not None and band_index not in only.get(band, ()):
            continue
        task_menu = menu
        if menu == 'gtow':
            raises = sum(label.startswith('raise-to:') for label in line.split('/'))
            if not raises:
                continue
            task_menu = 'gtsrp' if raises == 1 else 'gt3bet' if raises == 2 else 'gt4bet'
            name = f'{identifier}-{task_menu}'
        config = p1_leaf.generate(source, profile, line, menu=task_menu, target=target,
                                  max_time=max_time, local_menus=local_menus)
        prepared.append((name, task_menu, f'flops-{band}.txt', line, config))
    if only is not None:
        for band, indices in only.items():
            if any(i > len(lines.get(band, ())) for i in indices):
                raise ValueError(f'band-local index out of range for {band}')
    tree_text = None if menu == 'same' else evaluation_tree(source, 'raise' if menu == 'gtow' else menu)
    reach = reach_document(source, profile, leaves)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / 'configs').mkdir(exist_ok=True)
    (out_dir / 'profile.json').write_text(
        profile_path.read_text(encoding='utf-8'), encoding='utf-8', newline='\n')
    if tree_text is None:
        (out_dir / 'eval-tree.toml').write_bytes(tree_path.read_bytes())
    else:
        (out_dir / 'eval-tree.toml').write_text(tree_text, encoding='utf-8', newline='\n')
    (out_dir / 'reach.json').write_text(json.dumps(reach) + '\n', encoding='utf-8', newline='\n')
    (out_dir / 'all-lines.txt').write_text(';'.join(leaf['line'] for leaf in leaves) + '\n',
                                           encoding='utf-8', newline='\n')
    bands = []
    for band in BANDS:
        if band in lines:
            line_file, flop_file = f'lines-{band}.txt', f'flops-{band}.txt'
            (out_dir / line_file).write_text(';'.join(lines[band]) + '\n', encoding='utf-8', newline='\n')
            (out_dir / flop_file).write_text(samples[band], encoding='utf-8', newline='\n')
            bands.append(f'{band} {line_file} {flop_file}\n')
    (out_dir / 'bands.txt').write_text(''.join(bands), encoding='utf-8', newline='\n')
    for name, _, _, _, config in prepared:
        (out_dir / 'configs' / f'{name}.toml').write_text(config, encoding='utf-8', newline='\n')
    with (out_dir / 'tasks.tsv').open('w', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream, delimiter='\t', lineterminator='\n')
        writer.writerow(('NAME', 'MENU', 'MAXTIME', 'FLOPSFILE', 'LINE'))
        writer.writerows((name, task_menu, max_time, flop_name, line)
                         for name, task_menu, flop_name, line, _ in prepared)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tree', type=Path)
    parser.add_argument('profile', type=Path)
    parser.add_argument('selection', type=Path)
    parser.add_argument('--out-dir', type=Path, required=True)
    parser.add_argument('--max-time', default='3m')
    parser.add_argument('--target')
    parser.add_argument('--flops', action='append', default=[], metavar='BAND=COUNT')
    parser.add_argument('--menu', choices=MENU_CHOICES, default='raise')
    parser.add_argument('--local-menus', type=Path)
    parser.add_argument('--only', action='append', default=[], metavar='BAND:I[,I...]')
    args = parser.parse_args()
    try:
        counts = parse_flop_counts(args.flops)
        only = parse_only(args.only) if args.only else None
        if args.menu == 'gtow' and args.local_menus is None:
            raise ValueError('gtow requires --local-menus')
    except ValueError as error:
        parser.error(str(error))
    generate(args.tree, args.profile, args.selection, args.out_dir,
             max_time=args.max_time, target=args.target, flop_counts=counts,
             menu=args.menu, local_menus=args.local_menus, only=only)


if __name__ == '__main__':
    main()
