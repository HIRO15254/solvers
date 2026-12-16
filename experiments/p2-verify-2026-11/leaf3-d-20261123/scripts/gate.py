"""Local gate for form D: compare the product-crate three_leaf engine with the step-1 self3 tool.

The engine reports utilities relative to the starting ICM equity, the tool absolute prizes, so
both are compared as T = seat mean of (solved value - checkdown value). The engine's checkdown
is its own run with no bets (`--l1-leaf3-d-bet 0`). Seat means use the tool's class
frequencies (the same ranges).
Gate 1: |T_D - T_tool| <= 25% of |T_tool|. Gate 2: |T_D(short) - T_D(long)| <= 0.005.
Input files: <leaf>.<label>.json written by three_leaf into --d.
"""
import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tool', type=Path, default=Path('E:/solvers-data/p2-verify/self3/run10m'))
    parser.add_argument('--d', type=Path, default=Path('E:/solvers-data/p2-verify/leaf3d/gate'))
    parser.add_argument('--short', default='2000000')
    parser.add_argument('--long', default='10000000')
    parser.add_argument('--checkdown', default='bet0')
    parser.add_argument('--extra', nargs='*', default=[], help='more labels to print (no gate)')
    args = parser.parse_args()
    names = [line.split()[0] for line in (args.d / 'leaves.txt').read_text().splitlines() if line.strip()]
    load = lambda name, label: json.loads((args.d / f'{name}.{label}.json').read_text())
    ok1 = ok2 = True
    extra = ''.join(f' T_D {x} |' for x in args.extra)
    print(f'| leaf | seat | T tool | T_D {args.short} | T_D {args.long} |{extra} gate 1 | gate 2 |')
    print('|---|---|---:|---:|---:|' + '---:|' * len(args.extra) + '---|---|')
    for name in names:
        tool = json.loads((args.tool / f'{name}.output.json').read_text())
        check = load(name, args.checkdown)
        for seat in tool['seats']:
            w = seat['weight']
            total = sum(w)
            t = sum(x * (v - c) for x, v, c in zip(w, seat['value'], seat['checkdown'])) / total
            pos = check['active'].index(seat['seat'])

            def t_d(label):
                doc = load(name, label)
                # A class without a compatible deal has no value (null).
                return sum(x * (v - c) for x, v, c in zip(w, doc['table']['active'][pos], check['table']['active'][pos])
                           if v is not None and c is not None) / total

            short, long = t_d(args.short), t_d(args.long)
            g1 = abs(short - t) <= 0.25 * abs(t)
            g2 = abs(short - long) <= 0.005
            ok1 &= g1
            ok2 &= g2
            cells = ''.join(f' {t_d(x):+.4f} |' for x in args.extra)
            print(f"| {name} | {seat['seat']} | {t:+.4f} | {short:+.4f} | {long:+.4f} |{cells} {'pass' if g1 else 'fail'} | {'pass' if g2 else 'fail'} |")
    print()
    print(f"gate 1 (tool agreement): {'PASS' if ok1 else 'FAIL'}")
    print(f"gate 2 (convergence): {'PASS' if ok2 else 'FAIL'}")
    for name in names:
        doc = load(name, args.short)
        print(f"{name}: seconds {doc['seconds']:.1f}, infosets {doc['infosets']}")


if __name__ == '__main__':
    main()
