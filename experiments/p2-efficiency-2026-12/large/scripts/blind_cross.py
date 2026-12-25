"""Compare own PF plans against fixed blind opponents, without more board passes."""
import argparse
import hashlib
import itertools
import json
import math
from pathlib import Path


def choose(regrets, pair):
    """Minimize worst regret on a closed line segment; prefer the first on ties."""
    i, j = pair
    lines = [(r[i], r[j] - r[i]) for r in regrets]
    knots = [0., 1.]
    for (a, b), (c, d) in itertools.combinations(lines, 2):
        if b != d:
            x = (c - a) / (b - d)
            if 0. < x < 1.:
                knots.append(x)
    return min((max(a + b * x for a, b in lines), x) for x in knots)


def fit(matrix, pairs):
    # matrix[opponent][own][half]; choose once per seat, never per opponent.
    folds = []
    for h in range(2):
        regrets = []
        for row in matrix:
            best = max(v[h] for v in row)
            regrets.append([best - v[h] for v in row])
        _, pair, weight = min((loss, pair, w) for pair in pairs
                              for loss, w in [choose(regrets, pair)])
        i, j = pair
        losses = []
        for row in matrix:
            test = [v[1 - h] for v in row]
            value = test[i] + weight * (test[j] - test[i])
            losses.append(max(test) - value)
        folds.append(dict(train=h, first=i, second=j, share_second=weight,
                          losses=losses, worst=max(losses)))
    return dict(folds=folds, held_worst=sum(r['worst'] for r in folds) / 2)


def exchanged(records, sb, bb):
    # With classification fixed, the opponent determines all action values
    # for a given hero. The PF best response therefore stays the same when
    # only the hero switches. Held[h] uses the payoff on half 1-h.
    rows = []
    for h, i, j in ((0, sb, bb), (1, bb, sb)):
        row = records[j]['scores'][h]
        delta = [a - b for a, b in zip(row['switch'][i], row['halves'], strict=True)]
        gain = row['gain'] - sum(delta) / 2
        held = [v - delta[1 - k] for k, v in enumerate(row['held'])]
        if len(held) != 2 or gain < -1e-12 or sum(held) / 2 > gain + 1e-12:
            raise ValueError('inconsistent exchanged policy')
        rows.append(dict(hero=h + 1, gain=gain, held=held))
    return dict(sb=sb, bb=bb, scores=rows)


def compare(doc):
    records = doc['scores']
    count = len(records)
    names = ['trained', 'reference', 'other'] + [f'replay{i}' for i in range(count - 3)]
    if [x['method'] for x in records] != names or not 0 <= records[0]['fixed'] < count:
        raise ValueError('expected the frozen continuation comparison in source order')
    seats = []
    pairs = list(itertools.combinations(range(count), 2))
    for h in range(2):
        matrix = []
        for i, rec in enumerate(records):
            if rec['fixed'] != records[0]['fixed'] or rec['relative'] != records[0]['relative']:
                raise ValueError('inconsistent mapping')
            row = rec['scores'][h]
            values = row['switch']
            if (row['hero'] != h + 1 or len(values) != count or values[i] != row['halves']
                    or any(len(x) != 2 or not all(map(math.isfinite, x)) for x in values)
                    or abs(sum(values[i]) / 2 - row['value']) > 1e-12
                    or any(sum(x) / 2 > row['value'] + row['gain'] + 1e-12 for x in values)):
                raise ValueError('payoff matrix and exact PF deviation do not agree')
            matrix.append(values)
        # Each pure benchmark is also evaluated out of sample, even if it
        # need not optimize a weight. All methods face the very same library.
        pure = [fit(matrix, [(i, i)])['held_worst'] for i in range(count)]
        seats.append(dict(hero=h + 1, pure=pure, standard_accelerated=fit(matrix, [(1, 2)]),
                          best_pair=fit(matrix, pairs)))
    # Restrict to the three named sources, not a best-looking combination
    # selected after seeing these evaluation boards.
    grid = [exchanged(records, i, j) for i in range(3) for j in range(3)]
    return dict(order=names, fixed=records[0]['fixed'], seats=seats, grid=grid)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    raw = args.input.read_bytes()
    result = compare(json.loads(raw))
    result['sha256'] = hashlib.sha256(raw).hexdigest()
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(result, stream, allow_nan=False, indent=2)
        stream.write('\n')
    for seat in result['seats']:
        print(seat['hero'], *seat['pure'], seat['standard_accelerated']['held_worst'],
              seat['best_pair']['held_worst'])


if __name__ == '__main__':
    main()
