"""Run the legacy evaluator with campaign-specific pots and payoff baselines.

Usage: python eval_p1.py --bands FILE --reach FILE --tree FILE VARIANT [eval_level options...]
Cash errors are percent of flop pot; tournament errors are percent of the
hero's whole-pot ICM prize-equity swing.
"""
import argparse
import collections
import importlib.util
import json
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP
import math
from pathlib import Path
import sys
import tomllib

from metric import icm_equity
from p1_leaf import SEATS


def amount(value, bb_chips, rounding='nearest'):
    if isinstance(value, str) and value.endswith('c'):
        return int(value[:-1]) / bb_chips
    if isinstance(value, str) and value.endswith('bb'):
        value = value[:-2]
    mode = {'nearest': ROUND_HALF_UP, 'down': ROUND_FLOOR, 'up': ROUND_CEILING}[rounding]
    chips = (Decimal(str(value)) * bb_chips).to_integral_value(rounding=mode)
    return int(chips) / bb_chips


def leaf_state(tree, leaf):
    """Return starting and remaining stacks, active seats and contributions in BB."""
    table = tree['table']
    seats = SEATS[table['players']]
    n = len(seats)
    scale = table.get('bb_chips', 1000)
    rounding = table.get('chip_rounding', 'nearest')
    default = table.get('stack')
    configured = table.get('stacks', {})
    starts = [amount(configured.get(seat, default), scale, rounding) for seat in seats]
    ante = amount(table.get('ante', 0), scale, rounding)
    invested = [ante] * n
    wagers = [0.0] * n
    bb = seats.index('BB')
    sb = seats.index('SB') if 'SB' in seats else 0
    wagers[sb] = amount(table.get('sb', 0.5), scale, rounding)
    wagers[bb] = 1.0
    invested[sb] += wagers[sb]
    invested[bb] += wagers[bb] + amount(table.get('bb_ante', 0), scale, rounding)
    straddles = table.get('straddles', [])
    for i, value in enumerate(straddles):
        seat = (bb + 1 + i) % n
        wagers[seat] = amount(value, scale, rounding)
        invested[seat] += wagers[seat]
    actor = (bb + 1 + len(straddles)) % n
    folded = set()
    for action in leaf['line'].split('/'):
        kind = action.split(':')[0]
        if kind == 'fold':
            folded.add(actor)
        elif kind in ('call', 'raise-to'):
            value = int(action.split(':')[1]) / scale
            delta = value if kind == 'call' else value - wagers[actor]
            wagers[actor] += delta
            invested[actor] += delta
        elif kind != 'check':
            raise ValueError(f'unsupported action: {action}')
        actor = (actor + 1) % n
        while actor in folded:
            actor = (actor + 1) % n
    active = [i for i in range(n) if i not in folded]
    if len(active) != 2:
        raise ValueError(f"expected two active seats: {leaf['line']}")
    # Replay refunds an unmatched final wager before constructing the flop pot.
    highest = max(range(n), key=wagers.__getitem__)
    second = max(wagers[i] for i in range(n) if i != highest)
    if highest in active and wagers[highest] > second:
        invested[highest] -= wagers[highest] - second
    if not math.isclose(sum(invested), leaf['pot'], rel_tol=1e-9, abs_tol=1e-9):
        raise ValueError(f"replayed pot differs from reach: {leaf['line']}")
    return starts, [round((s - v) * scale) / scale for s, v in zip(starts, invested)], active, invested


def table_equity(starts, stacks, outside, payouts, hero):
    """Match PreparedIcm's starting-stack ordering for simultaneous busts."""
    busted = sorted((starts[i], i) for i, stack in enumerate(stacks) if stack == 0)
    bottom = len(payouts)
    index = 0
    while index < len(busted):
        end = index + 1
        while end < len(busted) and busted[end][0] == busted[index][0]:
            end += 1
        first = bottom - (end - index)
        if any(seat == hero for _, seat in busted[index:end]):
            return sum(payouts[first:bottom]) / (end - index)
        bottom = first
        index = end
    survivors = [i for i, stack in enumerate(stacks) if stack > 0]
    remaining = [stacks[i] for i in survivors] + outside
    return icm_equity(remaining, payouts[:bottom], survivors.index(hero))


def row_conversion(tree, leaf, hero):
    starts, remaining, active, invested = leaf_state(tree, leaf)
    if hero not in active:
        raise ValueError('hero is not active')
    economics = tree.get('economics', {'kind': 'cash'})
    if economics.get('kind', 'cash') == 'cash':
        return -invested[hero], 1.0
    if economics.get('kind') != 'tournament':
        raise ValueError('unsupported economics kind')
    payouts = economics['payouts']
    scale = tree['table'].get('bb_chips', 1000)
    outside = [amount(x, scale, tree['table'].get('chip_rounding', 'nearest'))
               for x in economics.get('outside_field', [])]
    offset = (table_equity(starts, remaining, outside, payouts, hero)
              - table_equity(starts, starts, outside, payouts, hero))
    opponent = next(seat for seat in active if seat != hero)
    win, lose = remaining.copy(), remaining.copy()
    win[hero] += leaf['pot']
    lose[opponent] += leaf['pot']
    swing = (table_equity(starts, win, outside, payouts, hero)
             - table_equity(starts, lose, outside, payouts, hero))
    if swing <= 0:
        raise ValueError('hero prize swing must be positive')
    # The legacy evaluator divides by pot; this factor changes it to swing.
    return offset, leaf['pot'] / swing


def main():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument('--bands', type=Path, required=True)
    parser.add_argument('--reach', type=Path, required=True)
    parser.add_argument('--tree', type=Path, required=True)
    parser.add_argument('--json', type=Path)
    args, remaining_args = parser.parse_known_args()
    if args.json is not None:
        remaining_args += ['--json', str(args.json)]
    legacy = (Path(__file__).resolve().parents[2] / 'p2-method-2026-10' /
              'gtow-fixed/results/abs-level/eval_level.py')
    spec = importlib.util.spec_from_file_location('eval_level', legacy)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    tree = tomllib.loads(args.tree.read_text(encoding='utf-8'))
    leaves = {leaf['line']: leaf for leaf in
              json.loads(args.reach.read_text(encoding='utf-8'))['leaves']}
    conversions = {(line, int(seat)): row_conversion(tree, leaf, int(seat))
                   for line, leaf in leaves.items() for seat in leaf['seats']}
    module.flop_pot = lambda line: leaves[line]['pot']
    module.BANDS_FILE = args.bands
    # With --lines, truths may exist only for the kept lines (e.g. own-range truths for a
    # subset). Other rows are dropped after loading, so they may lack P1 values.
    line_parser = argparse.ArgumentParser(add_help=False)
    line_parser.add_argument('--lines', action='append')
    specs = line_parser.parse_known_args(remaining_args)[0].lines
    if specs:
        band_lines = {band: lines for band, lines, _ in module.bm.read_bands(args.bands)}
        kept = set()
        for spec in specs:
            band, _, diags = spec.partition(':')
            kept |= {leaves[band_lines[band][int(i) - 1]]['index'] for i in diags.split(',')}
        original_find = module.bm.find_p1

        def find_p1(dirs, task, flop):
            found = original_find(dirs, task, flop)
            if found is None and int(task[1:3]) not in kept:
                return {'seats': collections.defaultdict(lambda: {'classes': {}})}
            return found

        module.bm.find_p1 = find_p1

    original_init = module.bm.Data.__init__
    original_l1 = module.bm.Data.l1
    original_multi = module.bm.load_multi

    def init(data, *a, **kw):
        original_init(data, *a, **kw)
        for band in data.bands:
            for r, row in enumerate(band['rows']):
                offset, factor = conversions[(row['line'], row['seat'])]
                band['p1'][r] = (band['p1'][r] + offset) * factor

    def l1(data, root, variant, band):
        values, mass = original_l1(data, root, variant, band)
        for r, row in enumerate(band['rows']):
            values[r] *= conversions[(row['line'], row['seat'])][1]
        return values, mass

    def load_multi(data, dirs, band):
        result = original_multi(data, dirs, band)
        if result is not None:
            rows, flops, truth = result
            for i, r in enumerate(rows):
                row = band['rows'][r]
                offset, factor = conversions[(row['line'], row['seat'])]
                truth[i] = (truth[i] + offset) * factor
        return result

    module.bm.Data.__init__ = init
    module.bm.Data.l1 = l1
    module.bm.load_multi = load_multi
    original_markdown = module.markdown
    unit = ('percent of hero whole-pot ICM prize-equity swing' if
            tree.get('economics', {}).get('kind') == 'tournament' else 'percent of flop pot')
    module.markdown = lambda *a: f'Units: {unit}; P1 converted to hand-start baseline.\n\n' + original_markdown(*a)
    sys.argv = [str(legacy), '--reach', str(args.reach), *remaining_args]
    module.main()
    json_path = args.json or module.HERE / 'eval-level.json'
    result = json.loads(json_path.read_text(encoding='utf-8'))
    result['units'] = unit
    result['p1_baseline'] = 'hand start'
    json_path.write_text(json.dumps(result, indent=1) + '\n', encoding='utf-8', newline='\n')


if __name__ == '__main__':
    main()
