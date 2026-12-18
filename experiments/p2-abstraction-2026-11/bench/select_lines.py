"""Select heads-up non-all-in flop leaves from a class profile.

Usage: python select_lines.py CONFIG PROFILE --out-dir DIR [--count 36] [--seed 0]
The profile supplies the preflop tree; CONFIG supplies the table and stacks.
Reach is the product of per-seat class-averaged action reach (card removal is not
modelled), matching the legacy benchmark's preflop line-probability convention.
Outputs legacy semicolon line lists and bands, plus selection.json with scores
and per-line flop samples. Profile action amounts are in configured chip units.
"""
import argparse
import csv
import json
import math
from pathlib import Path
import sys
import tomllib

OLD = Path(__file__).resolve().parents[2] / 'p2-method-2026-10' / 'gtow-fixed'
sys.path.insert(0, str(OLD))
from bench_flops import population, systematic  # noqa: E402

POSITIONS = {
    2: ('BTN', 'BB'), 3: ('BTN', 'SB', 'BB'),
    4: ('BTN', 'SB', 'BB', 'CO'), 5: ('BTN', 'SB', 'BB', 'HJ', 'CO'),
    6: ('BTN', 'SB', 'BB', 'UTG', 'HJ', 'CO'),
    7: ('BTN', 'SB', 'BB', 'UTG', 'LJ', 'HJ', 'CO'),
    8: ('BTN', 'SB', 'BB', 'UTG', 'UTG1', 'LJ', 'HJ', 'CO'),
    9: ('BTN', 'SB', 'BB', 'UTG', 'UTG1', 'UTG2', 'LJ', 'HJ', 'CO'),
}
BANDS = ('limp', 'srp', '3bet', '4bet', '5bet')
FLOPS = {'limp': 16, 'srp': 16, '3bet': 32, '4bet': 64, '5bet': 64}
# Profile classes are a 13x13 matrix: pairs on diagonal, suited above.
WEIGHTS = [6 if i == j else 4 if i < j else 12 for i in range(13) for j in range(13)]


def amount(value, scale):
    if isinstance(value, str):
        if value.endswith('c'):
            return float(value[:-1])
        if value.endswith('bb'):
            return float(value[:-2]) * scale
    return float(value) * scale


def candidates(config, profile):
    table = config['table']
    seats = POSITIONS[table['players']]
    scale = table.get('bb_chips', 1000)
    stacks = [amount(table.get('stacks', {}).get(s, table.get('stack')), scale) for s in seats]
    ante = amount(table.get('ante', 0), scale)
    bb_ante = amount(table.get('bb_ante', 0), scale)
    small = amount(table.get('sb', 0.5), scale)
    bb = seats.index('BB')
    sb = 0 if len(seats) == 2 else seats.index('SB')
    nodes = {tuple(n['path']): n for n in profile['nodes']}
    result = []
    for path, node in nodes.items():
        for action in node['actions']:
            line = path + (action,)
            if line in nodes or not (action.startswith('call:') or action == 'check'):
                continue
            folded = set()
            dead = [ante] * len(seats)
            dead[bb] += bb_ante
            contrib = [0.] * len(seats)
            contrib[sb] = small
            contrib[bb] = scale
            for i, value in enumerate(table.get('straddles', [])):
                contrib[(bb + 1 + i) % len(seats)] = amount(value, scale)
            reach = [[1.] * 169 for _ in seats]
            raiser = None
            for i, move in enumerate(line):
                current = nodes[line[:i]]
                seat = current['actor']
                a = current['actions'].index(move)
                for c in range(169):
                    reach[seat][c] *= current['probabilities'][c][a]
                if move == 'fold':
                    folded.add(seat)
                elif move.startswith('raise-to:'):
                    contrib[seat] = float(move.split(':')[1]); raiser = seat
                elif move.startswith('call:'):
                    contrib[seat] += float(move.split(':')[1])
                elif move != 'check':
                    raise ValueError(f'unsupported action {move}')
            active = [s for s in range(len(seats)) if s not in folded]
            raises = sum(x.startswith('raise-to:') for x in line)
            if len(active) != 2 or (raises and raiser not in active) or any(contrib[s] + dead[s] >= stacks[s] for s in active):
                continue
            pot = (sum(contrib) + sum(dead)) / scale
            effective_stack = min(stacks[s] - contrib[s] - dead[s] for s in active) / scale
            spr = effective_stack / pot
            probability = math.prod(sum(w * r for w, r in zip(WEIGHTS, rs)) / 1326 for rs in reach)
            order = (1, 0) if len(seats) == 2 else tuple(range(1, len(seats))) + (0,)
            if raises:
                other = next(s for s in active if s != raiser)
                position = 'IP' if order.index(raiser) > order.index(other) else 'OOP'
            else:
                raiser, other = sorted(active, key=order.index)
                position = 'none'
            result.append(dict(line='/'.join(line), band=BANDS[min(raises, 4)], pot=pot, spr=spr,
                               effective_stack=effective_stack, raiser=seats[raiser], caller=seats[other],
                               position=position, reach=probability, score=probability * pot))
    return result


def allocate(rows, count):
    available = {b: sum(r['band'] == b and r['score'] > 0 for r in rows) for b in BANDS}
    present = [b for b in BANDS if available[b]]
    minimum = {b: min(2, available[b]) for b in present}
    if count < sum(minimum.values()) or count > sum(available.values()):
        raise ValueError(f'cannot select {count} lines from available bands {available}')
    weights = {b: sum(r['score'] for r in rows if r['band'] == b) for b in present}
    quotas = minimum.copy()
    # Allocate remaining slots to the band furthest below its proportional share,
    # while respecting minimums and finite candidate counts.
    while sum(quotas.values()) < count:
        b = max((b for b in present if quotas[b] < available[b]),
                key=lambda b: (count * weights[b] / sum(weights.values()) - quotas[b], -BANDS.index(b)))
        quotas[b] += 1
    return quotas


def select(rows, count, min_share=0.05):
    if not math.isfinite(min_share) or not 0 <= min_share <= 1:
        raise ValueError('min_share must be finite and between 0 and 1')
    quotas = allocate(rows, count)
    selected = []
    for band in BANDS:
        if band not in quotas:
            continue
        pool = sorted((r for r in rows if r['band'] == band and r['score'] > 0),
                      key=lambda r: (-r['score'], r['line']))
        material = [r for r in pool if r['score'] >= min_share * pool[0]['score']]
        chosen = []
        # Reserve positions and SPR extremes only among material candidates.
        positions = () if band == 'limp' else ('IP', 'OOP')
        for position in positions:
            match = next((r for r in material if r['position'] == position and r not in chosen), None)
            if match and len(chosen) < quotas[band]:
                chosen.append(match)
        for key in (lambda r: r['spr'], lambda r: -r['spr']):
            if len(chosen) >= quotas[band]:
                break
            remaining = [r for r in material if r not in chosen]
            if remaining:
                chosen.append(min(remaining, key=lambda r: (key(r), -r['score'], r['line'])))
        chosen.extend(r for r in pool if r not in chosen and len(chosen) < quotas[band])
        selected.extend(sorted(chosen, key=lambda r: (-r['score'], r['line'])))
    return selected


def sample(rows, n, seed):
    return [r[0] for r in systematic(rows, n, seed)]


def candidate_listing(rows, chosen):
    """All candidates, with band-local diagnostic indexes only for selected lines."""
    selected = {}
    counts = {band: 0 for band in BANDS}
    for row in chosen:
        counts[row['band']] += 1
        selected[row['line']] = counts[row['band']]
    return [dict(band=row['band'], diag=selected.get(row['line'], ''), line=row['line'],
                 selected=int(row['line'] in selected), reach=row['reach'], pot=row['pot'],
                 effective_stack=row['effective_stack'], spr=row['spr'], position=row['position'],
                 pot_type=row['band'], score=row['score'])
            for row in rows]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('config'); p.add_argument('profile'); p.add_argument('--out-dir', required=True)
    p.add_argument('--count', type=int, default=36); p.add_argument('--seed', type=int, default=0)
    p.add_argument('--min-share', type=float, default=0.05)
    args = p.parse_args()
    with open(args.config, 'rb') as f:
        config = tomllib.load(f)
    profile = json.loads(Path(args.profile).read_text(encoding='utf-8'))
    rows = candidates(config, profile)
    chosen = select(rows, args.count, args.min_share)
    out = Path(args.out_dir); out.mkdir(parents=True, exist_ok=True)
    population_rows = population()
    bands = []
    for band in BANDS:
        subset = [r for r in chosen if r['band'] == band]
        if not subset:
            continue
        linefile = f'lines-{band}.txt'; flopfile = f'flops{FLOPS[band]}.txt'
        (out / linefile).write_text(';'.join(r['line'] for r in subset) + '\n', encoding='utf-8')
        # Legacy bands consumers use a shared sample per band; richer task consumers
        # use the separately seeded per-line files recorded below.
        (out / flopfile).write_text(''.join(' '.join(f) + '\n' for f in sample(population_rows, FLOPS[band], args.seed)), encoding='utf-8')
        bands.append(f'{band} {linefile} {flopfile}\n')
    for i, row in enumerate(chosen, 1):
        row['id'] = f'L{i:02d}'
        row['flops'] = f'flops-{row["id"]}.txt'
        (out / row['flops']).write_text(''.join(' '.join(f) + '\n' for f in sample(population_rows, FLOPS[row['band']], args.seed + i)), encoding='utf-8')
    (out / 'bands.txt').write_text(''.join(bands), encoding='utf-8')
    (out / 'all-lines.txt').write_text(';'.join(r['line'] for r in chosen) + '\n', encoding='utf-8')
    fields = ('band', 'diag', 'line', 'selected', 'reach', 'pot', 'effective_stack',
              'spr', 'position', 'pot_type', 'score')
    with (out / 'candidates.tsv').open('w', encoding='utf-8', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fields, delimiter='\t', lineterminator='\n')
        writer.writeheader()
        writer.writerows(candidate_listing(rows, chosen))
    (out / 'selection.json').write_text(json.dumps(dict(config=args.config, profile=args.profile, seed=args.seed,
        min_share=args.min_share, reach_model='independent per-seat class averages; no card removal',
        candidates=len(rows), leaves=chosen), indent=2) + '\n', encoding='utf-8')
    print(f'selected {len(chosen)} of {len(rows)} candidates: ' + ', '.join(f'{b}={sum(r["band"] == b for r in chosen)}' for b in BANDS))


if __name__ == '__main__':
    main()
