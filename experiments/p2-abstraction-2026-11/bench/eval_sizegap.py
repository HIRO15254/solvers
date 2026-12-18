"""Bet-size gap: score the single-size P1 truth as if it were L1 against the multi-size truth.

Same arguments as eval_p1.py. The KPI column is then the weighted error of the single-size truth
against the multi-size truth (L1 reach mass as weights); A is 0. eval_p1 rescales L1 values by each
row's ICM swing factor (1 for cash), so the substituted values are divided by it first.

--menu-truth VARIANT=DIR (repeatable) scores the single-size truth in DIR (tasks named L<index>-raise,
as bench/p1_tasks.py writes for every named menu) for that variant instead of the --p1 truth, so one run
compares several menus with paired differences against the base variant. Every variant reads its L1
reach mass from its own diagnosis directory under --root; give each the same diagnoses (copies) so the
menus share one weighting. A then compares each menu with the --p1 truth.
"""
import argparse
import json
import runpy
import sys
import tomllib
from pathlib import Path

import numpy as np

repo = Path(__file__).resolve().parents[3]
sys.path.append(str(repo / 'experiments/p2-method-2026-10/gtow-fixed'))
sys.path.insert(0, str(repo / 'experiments/p2-abstraction-2026-11/bench'))
import bench_metric as bm  # noqa: E402
import eval_p1  # noqa: E402

parser = argparse.ArgumentParser(add_help=False)
parser.add_argument('--reach', type=Path, required=True)
parser.add_argument('--tree', type=Path, required=True)
parser.add_argument('--menu-truth', action='append', default=[], metavar='VARIANT=DIR')
args, remaining = parser.parse_known_args()
if any('=' not in spec for spec in args.menu_truth):
    sys.exit('--menu-truth expects VARIANT=DIR')
menu_dirs = dict(spec.split('=', 1) for spec in args.menu_truth)
tree = tomllib.loads(args.tree.read_text(encoding='utf-8'))
conversions = {(leaf['line'], int(seat)): eval_p1.row_conversion(tree, leaf, int(seat))
               for leaf in json.loads(args.reach.read_text(encoding='utf-8'))['leaves']
               for seat in leaf['seats']}
original = bm.Data.l1
menu_cache = {}


def menu_truth(data, variant, band):
    """The variant's single-size truth on the band's rows and flops, hand-start baseline, before the swing factor."""
    key = (variant, band['band'], tuple(row['index'] for row in band['rows']))
    if key not in menu_cache:
        values = np.full((len(band['rows']), 169, len(band['flops'])), np.nan)
        for r, row in enumerate(band['rows']):
            offset = conversions[(row['line'], row['seat'])][0]
            for f, flop in enumerate(band['flops']):
                found = bm.find_p1([menu_dirs[variant]], f"L{row['index']:02d}-raise", flop)
                if found is None:
                    raise ValueError(f"no {variant} truth for {row['leaf']} {flop}")
                classes = found['seats'][str(row['seat'])]['classes']
                for c, name in enumerate(data.classes):
                    if name in classes:
                        values[r, c, f] = classes[name][0] + offset
        menu_cache[key] = values
    return menu_cache[key].copy()


def l1(data, root, variant, band):
    _, mass = original(data, root, variant, band)
    if variant in menu_dirs:
        return menu_truth(data, variant, band), mass
    values = band['p1'].copy()
    for r, row in enumerate(band['rows']):
        values[r] /= conversions[(row['line'], row['seat'])][1]
    return values, mass


bm.Data.l1 = l1
sys.argv = ['eval_p1.py', '--reach', str(args.reach), '--tree', str(args.tree), *remaining]
runpy.run_path(str(repo / 'experiments/p2-abstraction-2026-11/bench/eval_p1.py'), run_name='__main__')
