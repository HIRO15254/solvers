"""A single class policy for multiple fixed blind decisions, with a dual bound.

Optimize each blind separately. Every bank retains its own other actions,
including future actions of the same player. Never sum the two guarantees.
"""
from argparse import ArgumentParser
import json
from pathlib import Path

import numpy as np
from scipy.optimize import linprog
from scipy.sparse import eye, kron

from blind_price import extract, read_solution, reach
from screen import checksum


def certificate(cost):
    # min t : cost[b] . policy <= t for every bank b. Rows are simplices.
    b, n, k = cost.shape
    width = n*k
    if not np.isfinite(cost).all() or not 0 < min(b, n, k):
        raise ValueError('empty or nonfinite costs')
    scale = float(np.max(np.abs(cost))) or 1.
    inequalities = np.column_stack((cost.reshape(b, width)/scale, -np.ones(b)))
    equality = kron(eye(n, format='csr'), np.ones((1, k)), format='csr')
    equality.resize(n, width+1)
    result = linprog(np.r_[np.zeros(width), 1.], A_ub=inequalities, b_ub=np.zeros(b),
                     A_eq=equality, b_eq=np.ones(n), bounds=[(0, None)]*width+[(None, None)],
                     method='highs', options={'dual_feasibility_tolerance': 1e-10,
                                              'primal_feasibility_tolerance': 1e-10})
    if not result.success:
        raise ValueError(result.message)
    policy = result.x[:-1].reshape(n, k).clip(min=0.)
    policy /= policy.sum(1, keepdims=True)
    dual = np.maximum(-result.ineqlin.marginals, 0.)
    dual /= dual.sum()
    losses = np.einsum('bca,ca->b', cost, policy)
    lower = np.einsum('b,bca->ca', dual, cost).min(1).sum()
    upper = losses.max()
    if not (np.isfinite(upper) and abs(upper-lower) < 1e-10
            and abs(upper-result.fun*scale) < 1e-10):
        raise ValueError('unverified minimax value')
    return policy, dict(upper=float(upper), lower=float(lower), dual=dual.tolist(),
                        losses=losses.tolist())


def frontier(actions, ev, mass, policies, fit):
    if not 2 <= fit <= len(ev) or ev.shape != policies.shape or ev.shape[:2] != mass.shape:
        raise ValueError('unmatched panels')
    if (not np.isfinite(ev).all() or not np.isfinite(mass).all() or (mass < 0).any()
            or (policies < 0).any() or len(actions) != ev.shape[2]
            or not np.allclose(policies.sum(-1), 1., rtol=0, atol=1e-12)):
        raise ValueError('invalid payoffs, weights or strategy')
    regret = mass[:, :, None]*(ev.max(2, keepdims=True)-ev)
    own = np.einsum('bca,bca->b', regret, policies)
    joint = np.einsum('bca,tca->bt', regret, policies)
    result = dict(actions=actions, own=own.tolist(), cross=joint.tolist())
    for key, loss in [('absolute', regret), ('relative', regret-(regret*policies).sum(2, keepdims=True))]:
        x, proof = certificate(loss[:fit])
        final = np.einsum('bca,ca->b', regret, x)
        proof.update(regret=final.tolist(), gain=(own-final).tolist())
        if proof['upper'] > joint[:fit].max(0).min()+1e-10 and key == 'absolute':
            raise ValueError('worse than existing policy')
        result[key] = proof
    return result


def run(reader, inputs, n, fit, seed, count):
    data = []
    for folder, profile in inputs:
        source, values, meta = read_solution(reader, folder, profile, n)
        mass = reach(extract(profile, n)[0], seed, count).mean(0)
        data.append((source, values, mass, meta))
    proofs = []
    for i in (0, 1):
        menu = data[0][0][i][0]
        if any(s[i][0] != menu for s, *_ in data):
            raise ValueError('different blind options')
        proofs.append(frontier(menu, np.array([v[i] for _, v, _, _ in data], dtype=float),
                               np.array([m[i] for _, _, m, _ in data]),
                               np.array([s[i][1] for s, *_ in data]), fit))
    return dict(fit=fit, n=n, reader=checksum(reader), seed=None if n==3 else seed,
                count=1326 if n==3 else count, headers=[r[3] for r in data],
                files=[[checksum(f/'solution.mwsol'), checksum(p)] for f, p in inputs],
                SB=proofs[0], BB=proofs[1])


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('reader', type=Path)
    p.add_argument('--pair', nargs=2, action='append', required=True, type=Path,
                   metavar=('RUN', 'PROFILE'))
    p.add_argument('--n', type=int, choices=range(3, 10), required=True)
    p.add_argument('--fit', type=int, required=True)
    p.add_argument('--count', type=int, default=262144)
    p.add_argument('--seed', type=int, default=62003)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    if a.out.exists():
        raise FileExistsError(a.out)
    record = run(a.reader, a.pair, a.n, a.fit, a.seed, a.count)
    with a.out.open('x', encoding='utf8') as f:
        json.dump(record, f, indent=2, allow_nan=False)
        f.write('\n')
