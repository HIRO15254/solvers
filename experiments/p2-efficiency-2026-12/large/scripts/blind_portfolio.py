"""Choose independent policies from saved checkpoints using full PF response cuts.

The relaxation can correlate the policy indices for the payoff term. Only
independent products are playable and scored. Bounds concern the interpolated
terminal values on the selection boards, not the true game or a held-out deal.
"""
import argparse
import json
from pathlib import Path

import numpy as np
from scipy.optimize import linprog

from blind_prices import load, value


def mix(plans, weights):
    n = len(plans)
    if (weights.shape != (2,n) or (weights < 0.).any() or
            not np.allclose(weights.sum(axis=1), 1., rtol=0., atol=1e-12)):
        raise ValueError('invalid policy mixture')
    root = np.broadcast_to(weights[:, :, None], (2,n,169))
    reach = {(): root}
    result = {}
    for path, row in plans[0].items():
        prior = reach.pop(path)
        hero = row['actor'] - 1
        probs = np.asarray([plan[path]['probabilities'] for plan in plans])
        joint = prior[hero, :, :, None] * probs
        total = joint.sum(axis=0)
        mass = total.sum(axis=1, keepdims=True)
        policy = np.divide(total, mass, out=probs[0].copy(), where=mass > 0.)
        result[path] = dict(row, probabilities=policy.tolist())
        for a, name in enumerate(row['actions']):
            key = (*path, name)
            if key in plans[0]:
                child = prior.copy()
                child[hero] = joint[:, :, a]
                reach[key] = child
    if reach:
        raise ValueError('incomplete tree')
    return result


def response(plan, hero, leaves, opponent):
    # Carry the chosen response's payoff against *each* original opponent,
    # not just the mixture. The same action must be used against all of them.
    work = leaves.copy()
    for path, row in reversed(plan.items()):
        children = [work.pop((*path, name)) for name in row['actions']]
        if row['actor'] != hero:
            work[path] = sum(children)
        else:
            x = np.stack(children, axis=-1)
            action = np.einsum('i,ica->ca', opponent, x).argmax(axis=-1)
            work[path] = x[:, np.arange(169), action]
    return work[()].sum(axis=1)


def prices(folder, ids):
    doc, plans, banks, meta = load(folder)
    if len(ids) < 2 or min(ids) < 0 or max(ids) >= len(plans) or len(set(ids)) != len(ids):
        raise ValueError('invalid candidate list')
    selected = [plans[i] for i in ids]
    panels = []
    for hero, bank in enumerate(banks, 1):
        leaves = {k: np.stack([bank[i][k].mean(axis=0) for i in ids]) for k in bank[0]}
        payoff = np.stack([value(plan, hero, leaves) for plan in selected])
        panels.append((leaves, payoff))
    return selected, panels, dict(seed=doc['eval_seed'], boards=doc['boards'], source=meta['source'])


def cut(panel, weights):
    plans, pair, _ = panel
    (sb, a), (bb, b) = pair
    x, y = weights
    first = response(plans[0], 1, sb, y)[None, :] - a
    second = response(plans[0], 2, bb, x)[:, None] - b.T
    # Variable rake: keep the entire A + B^T matrix, not a zero-sum shortcut.
    return (first+second)*.5, np.array([x@first@y, x@second@y])


def optimize(panels, size, budget):
    # Any fixed pair of response strategies gives a linear lower bound in
    # joint policy probabilities. Relax independence for a small LP; evaluate
    # its independent marginals and retain the best playable incumbent.
    next_weights = np.zeros((2, size))
    next_weights[:, 0] = 1.
    cuts = []
    upper = np.inf
    trace = []
    for _ in range(budget):
        rows, scores = zip(*(cut(panel, next_weights) for panel in panels), strict=True)
        plane = np.mean(rows, axis=0)
        score = np.mean(scores)
        if abs(next_weights[0]@plane@next_weights[1]-score) > 1e-10:
            raise ValueError('invalid active response')
        if score < upper:
            upper, chosen = score, next_weights.copy()
        cuts.append(np.append(plane.ravel(), -1.))
        result = linprog(np.r_[np.zeros(size*size), 1.], A_ub=cuts, b_ub=np.zeros(len(cuts)),
                         A_eq=[np.r_[np.ones(size*size), 0.]], b_eq=[1.], method='highs-ds',
                         options={'primal_feasibility_tolerance':1.e-9, 'dual_feasibility_tolerance':1.e-9})
        if not result.success or result.fun > upper + 1e-8:
            raise ValueError(f'relaxation failed: {result.message}')
        joint = np.maximum(result.x[:-1].reshape(size, size), 0.)
        joint /= joint.sum()
        trace.append(dict(lower=result.fun, best=upper, current=score))
        candidate = np.stack([joint.sum(axis=1), joint.sum(axis=0)])
        if upper - result.fun <= 1.e-8 or np.max(abs(candidate-next_weights)) <= 1.e-10:
            break
        next_weights = candidate
    return chosen, trace


def propose(panels, weights):
    output = []
    for plans, pair, meta in panels:
        plan = mix(plans, weights)
        for hero, (leaves, payoff) in enumerate(pair, 1):
            np.testing.assert_allclose(value(plan, hero, leaves), weights[hero-1]@payoff,
                                       rtol=0., atol=1.e-12)
        scores = cut((plans, pair, meta), weights)[1]
        if not np.isfinite(scores).all() or scores.min() < -1.e-11:
            raise ValueError('invalid projected gains')
        output.append((plan, dict(**meta, forecast=scores.tolist())))
    return output


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('out', type=Path)
    p.add_argument('--fit', nargs='+', type=Path, required=True)
    p.add_argument('--ids', nargs='+', type=int, required=True)
    args = p.parse_args()
    panels = [prices(f, args.ids) for f in args.fit]
    if len(set(m['source'] for _, _, m in panels)) != len(panels):
        raise ValueError('repeated selection panel')
    weights, trace = optimize(panels, len(args.ids), 64)
    proposals = propose(panels, weights)
    args.out.mkdir()
    for i, (plan, _) in enumerate(proposals):
        with (args.out/f'{i}.json').open('x', encoding='utf8') as out:
            json.dump(list(plan.values()), out, allow_nan=False)
    record = dict(ids=args.ids, weights=weights.tolist(), trace=trace,
                  panels=[m for _, m in proposals])
    with (args.out/'report.json').open('x', encoding='utf8') as out:
        json.dump(record, out, allow_nan=False, indent=2)
        out.write('\n')
    print('PORTFOLIO', weights.tolist(), len(trace), trace[-1])
