"""Upper bounds on physical deals that need a missing three-way value.

For a given seat, fix every opponent to the original policy. Compare its
original play, a supplied full response and an adversary maximizing exposure.
Only reached *active* seats need a class value. Do not interpret these as
probabilities inside the solver's approximate fold-card model, or as EVs.
"""
from argparse import ArgumentParser
import json
import math
from pathlib import Path

import numpy as np

from compare import COMBOS, TOTAL_COMBOS, index, rows_at
from coverage import deal_bounds
from exclusive import conditional_bound, first_opponent
from screen import checksum


PRIOR = np.array(COMBOS, dtype=float) / TOTAL_COMBOS


def deals():
    """Two opponents' ordered deal counts conditional on one exact hero hand."""
    left, right = np.triu_indices(52, k=1)
    a, b = left // 4, right // 4
    kinds = np.where(left % 4 == right % 4, 13*a+b, 13*b+a)
    if not np.array_equal(np.bincount(kinds), COMBOS):
        raise ValueError('class convention mismatch')
    for hero in range(169):
        # All hands of this class give the same counts by suit permutation.
        h = np.flatnonzero(kinds == hero)[0]
        live = (left != left[h]) & (right != left[h]) & (left != right[h]) & (right != right[h])
        labels = kinds[live]
        totals = np.bincount(labels, minlength=169)
        by_card = np.zeros((52, 169), dtype=np.int16)
        np.add.at(by_card, (left[live], labels), 1)
        np.add.at(by_card, (right[live], labels), 1)
        # Remove pairs sharing a card, then restore identical hands once.
        counts = np.outer(totals, totals) - by_card.T @ by_card
        counts[np.diag_indices(169)] += totals
        if counts.min() < 0 or not np.array_equal(counts.sum(axis=1), totals * 1128):
            raise ValueError('invalid conditional pair counts')
        yield counts


def pair_masses(first, second):
    """Batch one row per history, one output column per hero class."""
    result = np.empty((len(first), 169))
    for hero, counts in enumerate(deals()):
        result[:, hero] = np.einsum('ij,ij->i', first @ counts, second)
    return result / (1225 * 1128)


def maximum(frontier, parents):
    # The full sequence of the hero's own decisions must be consistent.
    # Nodes separated by other seats' moves add; incompatible actions max.
    total = np.zeros(169)
    for path in sorted(parents, key=len, reverse=True):
        choices = frontier.pop(path, None)
        if choices is None:
            continue
        best = np.maximum.reduce(list(choices.values()))
        if parents[path] is None:
            total += best
        else:
            step, action = parents[path]
            append(frontier, step, action, best)
    if frontier:
        raise ValueError('unmatched sequence')
    return float(PRIOR @ np.minimum(total, 1.))


def append(frontier, path, action, values):
    choices = frontier.setdefault(path, {})
    if action in choices:
        choices[action] += values
    else:
        choices[action] = values


def analyze(profile, response, tables, *, cash_stack=None):
    with index(profile) as (nodes, base), index(response) as (others, plan), tables.open('rb') as source:
        if nodes.keys() != others.keys() or any(r[:2] != others[k][:2] for k, r in nodes.items()):
            raise ValueError('different decision tree')
        n = 1 + max(entry[0] for entry in nodes.values())
        visited = set()
        fixed = np.zeros((n, 169))
        changed = np.zeros_like(fixed)
        unrestricted = np.zeros_like(fixed)
        parents = [{} for _ in range(n)]
        frontier = [{} for _ in range(n)]
        if cash_stack is not None:
            if cash_stack <= 0:
                raise ValueError('expected a positive starting stack in chips')
            exposure = np.zeros_like(fixed)
            bonus = [{} for _ in range(n)]
        missing = partial = tagged = 0
        joint = 0.
        active_pairs = []
        queries = []
        for line in source:
            item = json.loads(line)
            path = tuple(item['path'])
            if path in visited or path in nodes:
                raise ValueError('repeated or nonterminal history')
            visited.add(path)
            active = item['active']
            if len(active) != 3 or len(set(active)) != 3 or not set(active) <= set(range(n)):
                raise ValueError('expected three distinct active seats')
            table = item['table']
            if table is None:
                missing += 1
                gaps = {s: True for s in active}
            else:
                tagged += int(table.get('excess', False))
                gaps = {}
                for s, row in zip(active, table['active'], strict=True):
                    if len(row) != 169:
                        raise ValueError('invalid table shape')
                    if None in row:
                        gaps[s] = np.array([v is None for v in row])
                        partial += int(gaps[s].sum())
                if not gaps:
                    continue
            own = np.ones((n, 169))
            alternative = np.ones_like(own)
            last = [None] * n
            for j, label in enumerate(path):
                key = path[:j]
                actor, actions, offset = nodes[key]
                width = len(actions)
                a = actions.index(label)
                own[actor] *= rows_at(base, offset, width)[a::width]
                if actor in gaps:
                    alternative[actor] *= rows_at(plan, others[key][2], width)[a::width]
                    parents[actor][key] = last[actor]
                    last[actor] = (key, a)
            weights = own * COMBOS
            subsets = deal_bounds(weights)
            first = first_opponent(weights)
            remaining = subsets[-1 - sum(1 << s for s in active)]
            for seat, mask in gaps.items():
                # Conditional on the hero hand, reveal one other seat exactly;
                # bound every remaining reveal by its best possible live deck.
                if last[seat] is None:
                    raise ValueError('expected a preflop decision for the active seat')
                bound = conditional_bound(seat, first, subsets, subsets[-1-(1 << seat)])
                u, v = (s for s in active if s != seat)
                active_pairs.append((own[u], own[v]))
                queries.append((seat, mask, remaining, bound, own[seat], alternative[seat],
                                last[seat], subsets[-1] if table is None and seat == active[0] else None,
                                item['pot']))
        if queries:
            first, second = (np.stack(col) for col in zip(*active_pairs))
            for pair, query in zip(pair_masses(first, second), queries, strict=True):
                seat, mask, remaining, simple, current, reply, action, whole, pot = query
                # Use the active players first for a second valid reveal order.
                # The products contain only nonnegative terms.
                joint_bound = pair * remaining * (1 + 1e-12)
                if whole is not None:
                    joint += min(whole, float(PRIOR @ (joint_bound * current)))
                bound = np.minimum(simple, joint_bound) * mask
                fixed[seat] += bound * current
                changed[seat] += bound * reply
                unrestricted[seat] += bound
                append(frontier[seat], *action, bound)
                if cash_stack is not None:
                    # A change in the gain of a fixed deviation scales with
                    # |q-p|, not q+p. Its maximum over deviations is attained
                    # by a pure plan (q=0 or 1). Bound each term in units of
                    # the whole table, so maximum's probability cap still holds.
                    if not 0 < pot <= n * cash_stack:
                        raise ValueError('pot incompatible with cash stacks')
                    scaled = bound * min(1., (pot + 3 * cash_stack) / (n * cash_stack))
                    exposure[seat] += scaled * current
                    append(bonus[seat], *action, scaled * np.maximum(0., 1 - 2 * current))
        if not visited:
            raise ValueError('empty diagnostic')
        rows = []
        for s in range(n):
            a, b, c = [float(PRIOR @ np.minimum(v[s], 1.)) for v in (fixed, changed, unrestricted)]
            d = maximum(frontier[s], parents[s])
            if not all(math.isfinite(x) and 0 <= x <= 1 + 1e-12 for x in (a, b, c, d)) or max(a, b) > d + 1e-12 or d > c + 1e-12:
                raise ValueError('inconsistent response bounds')
            rows.append(dict(seat=s, fixed=min(1., a), response=min(1., b), any=min(1., d), independent=min(1., c)))
            if cash_stack is not None:
                baseline = float(PRIOR @ np.minimum(exposure[s], 1.))
                extra = maximum(bonus[s], parents[s])
                rows[-1]['cash_gain_bound'] = (baseline + extra) * n * cash_stack
    return dict(profile=checksum(profile), response=checksum(response), tables=checksum(tables),
                count=len(visited), missing=missing, partial=partial, excess=tagged,
                joint_missing_upper=min(1., joint), seats=rows)


def main():
    p = ArgumentParser(description=__doc__)
    p.add_argument('profile', type=Path)
    p.add_argument('response', type=Path)
    p.add_argument('tables', type=Path)
    p.add_argument('--cash-stack', type=int, help='equal starting stacks in chips; bound physical-deal deviation gain changes')
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    result = analyze(a.profile, a.response, a.tables, cash_stack=a.cash_stack)
    if a.cash_stack is not None:
        result['cash_stack'] = a.cash_stack
    with a.out.open('x', encoding='utf8') as f:
        json.dump(result, f, indent=2, allow_nan=False)
        f.write('\n')
    print('ABSENT', result['missing'], result['partial'], result['excess'], result['joint_missing_upper'],
          [max(r[k] for r in result['seats']) for k in ('fixed', 'response', 'any')])


if __name__ == '__main__':
    main()
