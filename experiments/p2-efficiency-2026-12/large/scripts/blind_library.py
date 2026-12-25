"""Select two independent distributions over frozen PF plans, then reverse the board split."""
import argparse
import json
from pathlib import Path

import numpy as np

from blind_cross import compare
from screen import checksum


def regret(game, sb, bb):
    u, v = game[0] @ bb, sb @ game[1]
    return np.array([u.max() - sb @ u, v.max() - v @ bb])


def solve(game, steps):
    # Simultaneous RM+, with a linear average. A raked game need not be zero
    # sum. Keep the lowest measured peak regret, not the final iterate by fiat.
    n = game.shape[1]
    actions = np.eye(n)
    best = None

    def consider(source, sb, bb):
        nonlocal best
        delta = regret(game, sb, bb)
        key = (delta.max(), delta.sum())
        if best is None or key < best[0]:
            best = key, source, sb, bb

    for i in range(n):
        for j in range(n):
            consider('pure', actions[i], actions[j])
    regrets = np.zeros((2, n))
    average = np.zeros_like(regrets)
    for t in range(1, steps + 1):
        total = regrets.sum(axis=1, keepdims=True)
        plans = np.divide(regrets, total, out=np.full_like(regrets, 1./n), where=total > 0.)
        sb, bb = plans
        scores = np.stack((game[0] @ bb, sb @ game[1]))
        regrets += scores - (scores * plans).sum(axis=1, keepdims=True)
        np.maximum(regrets, 0., out=regrets)
        average += t * plans
        if t == steps or t & (t - 1) == 0:
            consider(f'average_{t}', *(average / (t * (t+1) / 2)))
    return best[1:]


def assess(game, ceiling, sb, bb):
    # For the pooled boards, max over a PF response to an unobserved plan
    # is at most the expected max with knowledge of the other seat's draw.
    # This is for ex ante draws of whole strategies, NOT averaged PF rows.
    upper = [sb @ table @ bb for table in ceiling]
    lower = regret(game.mean(axis=-1), sb, bb)
    if np.min(upper - lower) < -1e-11:
        raise ValueError('restricted gain exceeds full response bound')
    return dict(held_by_plan=[regret(board, sb, bb).tolist() for board in game.transpose(3, 0, 1, 2)],
                pooled_lower=lower.tolist(), pooled_upper=upper)


def study(doc, steps):
    order = compare(doc)['order']
    results = doc['scores']
    game = np.asarray([[s['switch'] for s in r['scores']] for r in results], dtype=float)
    game = np.stack((game[:, 0].transpose(1, 0, 2), game[:, 1]))
    response = np.array([[z['value'] + z['gain'] for z in r['scores']] for r in results])
    ceiling = np.array([response[:, 0][None, :] - game[0].mean(axis=-1),
                        response[:, 1][:, None] - game[1].mean(axis=-1)])
    base = [assess(game, ceiling, unit, unit) for unit in np.eye(len(order))]
    folds = []
    for h in range(2):
        source, sb, bb = solve(game[:, :, :, h], steps)
        metrics = assess(game, ceiling, sb, bb)
        folds.append(dict(train=h, source=source, sb=sb.tolist(), bb=bb.tolist(),
                          held=metrics['held_by_plan'][1-h], **metrics))
    return dict(order=order, steps=steps, base=base, folds=folds,
                held=np.mean([f['held'] for f in folds], axis=0).tolist())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('source', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('--steps', type=int, default=1024)
    a = p.parse_args()
    doc = json.loads(a.source.read_bytes())
    result = study(doc.get('trial', doc), a.steps)
    result['input'] = checksum(a.source)
    with a.output.open('x', encoding='utf-8') as f:
        json.dump(result, f, allow_nan=False, indent=2)
        f.write('\n')
    for row in result['folds']:
        print('PLAN', row['source'], row['sb'], row['bb'], row['held'], row['pooled_upper'])
    print('HELD', result['held'])


if __name__ == '__main__':
    main()
