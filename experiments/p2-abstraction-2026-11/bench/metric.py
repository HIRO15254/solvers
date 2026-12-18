"""Flop-averaged class error, with chip-pot or ICM prize-swing normalization.

Input JSON to the CLI contains ``rows``. Each row has ``weight`` (preflop
class reach), ``errors`` (L1 minus P1 per sampled flop), ``masses`` (matchup
mass times the flop sampling weight), ``pot``, ``stacks`` (remaining stacks
at the flop), ``hero`` and ``opponent`` (zero-based seats). For ICM add
``payouts`` and optionally ``outside_field`` (remaining stacks of players
outside this table). Values and pot must use the same chip unit. Errors are
chips in cash and prize units in ICM. Missing flop values are JSON null.

The class metric follows bench_metric.py: mass-weighted flop means, a
leave-one-flop-out noise correction, and reach-weighted RMS across classes.
For ICM each class error is normalized by its own leaf's hero prize swing.
"""
import argparse
from functools import lru_cache
import json
import math
from pathlib import Path


def icm_equity(stacks, payouts, hero):
    """Exact sequential ICM equity; zero stacks cannot win a paid place."""
    stacks = tuple(float(x) for x in stacks)
    payouts = tuple(float(x) for x in payouts)
    if not 0 <= hero < len(stacks) or any(x < 0 or not math.isfinite(x) for x in stacks):
        raise ValueError("invalid stacks or hero")
    if len(payouts) > len(stacks) or any(x < 0 or not math.isfinite(x) for x in payouts):
        raise ValueError("invalid payouts")

    @lru_cache(None)
    def visit(mask, place):
        if place >= len(payouts) or not (mask & (1 << hero)):
            return 0.0
        total = sum(s for i, s in enumerate(stacks) if mask & (1 << i))
        if total == 0:
            # Simultaneously busted players are tied for all remaining prizes.
            count = mask.bit_count()
            return sum(payouts[place:place + count]) / count
        result = 0.0
        for i, stack in enumerate(stacks):
            if mask & (1 << i) and stack:
                probability = stack / total
                result += probability * (payouts[place] if i == hero else visit(mask ^ (1 << i), place + 1))
        return result

    return visit((1 << len(stacks)) - 1, 0)


def prize_swing(stacks, pot, hero, opponent, payouts, outside_field=()):
    """Hero ICM equity if hero wins the whole pot, minus if opponent wins it."""
    stacks = list(stacks) + list(outside_field)
    if hero == opponent or not 0 <= hero < len(stacks) - len(outside_field) or not 0 <= opponent < len(stacks) - len(outside_field):
        raise ValueError("hero and opponent must be different table seats")
    if not math.isfinite(pot) or pot <= 0:
        raise ValueError("pot must be positive")
    win, lose = stacks.copy(), stacks.copy()
    win[hero] += pot
    lose[opponent] += pot
    swing = icm_equity(win, payouts, hero) - icm_equity(lose, payouts, hero)
    if swing <= 0:
        raise ValueError("hero prize swing must be positive")
    return swing


def evaluate(rows, payouts=None, outside_field=()):
    """Return noise-corrected class RMS in percent and in the original units."""
    total = percent2 = raw2 = absent = 0.0
    for row in rows:
        weight = float(row['weight'])
        errors, masses = row['errors'], row['masses']
        if len(errors) != len(masses) or len(errors) < 2 or weight < 0 or not math.isfinite(weight):
            raise ValueError("invalid row weight or flop arrays")
        pairs = []
        for e, m in zip(errors, masses):
            m = float(m)
            if m < 0 or not math.isfinite(m) or (e is not None and not math.isfinite(float(e))):
                raise ValueError("invalid error or mass")
            pairs.append((0.0 if e is None else float(e), 0.0 if e is None else m))
        mass = sum(m for _, m in pairs)
        if sum(m > 0 for _, m in pairs) < 2 or weight == 0:
            absent += weight
            continue
        mean = sum(e * m for e, m in pairs) / mass
        minus = [(mean * mass - e * m) / (mass - m) for e, m in pairs]
        center = sum(minus) / len(minus)
        variance = (len(minus) - 1) / len(minus) * sum((x - center) ** 2 for x in minus)
        if payouts is None:
            denominator = float(row['pot'])
            if not math.isfinite(denominator) or denominator <= 0:
                raise ValueError("pot must be positive")
        else:
            denominator = prize_swing(row['stacks'], row['pot'], row['hero'], row['opponent'], payouts, outside_field)
        corrected = mean * mean - variance
        total += weight
        raw2 += weight * corrected
        percent2 += weight * corrected / denominator ** 2
    if not total:
        raise ValueError("no classes with at least two sampled flops")
    return {'A_percent': 100 * math.sqrt(max(0.0, percent2 / total)),
            'A_raw': math.sqrt(max(0.0, raw2 / total)),
            'raw_unit': 'chips' if payouts is None else 'prizes',
            'included_weight': total, 'absent_weight': absent}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    args = parser.parse_args()
    data = json.loads(args.input.read_text(encoding='utf-8'))
    print(json.dumps(evaluate(data['rows'], data.get('payouts'), data.get('outside_field', [])), indent=2))


if __name__ == '__main__':
    main()
