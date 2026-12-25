"""Test two-block DCFR averages from a single run, without changing its training.

Use three DFS-ordered snapshots in ONE phase with t^2 averaging. This is a
retrospective profile comparison, not an EV or NashConv evaluator. NumPy required.
"""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import numpy as np
from compare import COMBOS, Document, TOTAL_COMBOS


def mass(t):
    return t * (t+1) * (2*t+1) // 6


def score(paths, iterations, multipliers):
    early, middle, late = iterations
    if not 0 < early < middle < late:
        raise ValueError('expected increasing positive iteration counts')
    if not all(np.isfinite(a) and a >= 0 for a in multipliers):
        raise ValueError('expected finite non-negative weights')
    prefix = mass(early) / mass(middle)
    current = mass(middle) / mass(late)
    coeff = (np.asarray(multipliers) - 1) * prefix
    combos = np.asarray(COMBOS, dtype=float) / TOTAL_COMBOS
    totals = np.zeros((len(coeff), 3))
    next_block = np.zeros((len(coeff), 2))
    next_denom = 0.0
    denom = 0.0
    decisions = 0
    # Each frame holds reach per snapshot, seat and class. Retain one path,
    # not all strategies. Multiplying the actor's earlier probabilities is
    # essential: subtracting conditional rows would not remove the prefix.
    stack = []
    with ExitStack() as handles:
        docs = [Document(handles.enter_context(p.open(encoding='utf-8'))).nodes() for p in paths]
        for triple in zip(*docs, strict=True):
            node = triple[0]
            path, actor, labels = (node[k] for k in ('path', 'actor', 'actions'))
            if any((other['path'], other['actor'], other['actions']) != (path, actor, labels)
                   for other in triple[1:]):
                raise ValueError(f'different tree or action ordering at {path}')
            while len(stack) > len(path):
                stack.pop()
            if not path and decisions == 0:
                reaches = np.ones((3, 9, len(COMBOS)))
            elif not path or len(stack) != len(path) or stack[-1][0] != path[:-1]:
                raise ValueError('expected one DFS-ordered tree')
            else:
                _, seat, actions, previous, joint = stack[-1]
                reaches = previous.copy()
                reaches[:, seat] = joint[:, :, actions.index(path[-1])]
            probs = np.asarray([n['probabilities'] for n in triple], dtype=float)
            if (probs.shape != (3, len(COMBOS), len(labels)) or not np.isfinite(probs).all()
                    or probs.min() < 0 or np.max(np.abs(probs.sum(axis=2)-1)) > 1e-8):
                raise ValueError(f'invalid probabilities at {path}')
            joint = reaches[:, actor, :, None] * probs
            stack.append((path, actor, labels, reaches, joint))
            decisions += 1
            if np.min(joint[1] - prefix*joint[0]) < -1e-10 or np.min(joint[2] - current*joint[1]) < -1e-10:
                raise ValueError('inconsistent cumulative realization weights; check phase and iterations')
            q = joint[1] + coeff[:, None, None] * joint[0]
            np.maximum(q, 0, out=q)
            norm = q.sum(axis=2, keepdims=True)
            # Do not invent a new action when later iterations never reached a row.
            conditional = np.broadcast_to(probs[1], q.shape).copy()
            np.divide(q, norm, out=conditional, where=norm > 1e-14)
            # The ordinary later snapshot includes the entire candidate
            # period. Remove it from BOTH realization plans before measuring
            # disagreement on iterations middle+1..late alone. Zero incoming
            # mass contributes zero, so no arbitrary reference row is needed.
            incoming = (reaches[2] - current * reaches[1]) / (1 - current)
            np.maximum(incoming, 0, out=incoming)
            future = (joint[2] - current * joint[1]) / (1 - current)
            np.maximum(future, 0, out=future)
            seat_mass = incoming @ combos
            seat_mass[actor] = 1.0
            others = float(np.prod(seat_mass))
            class_mass = incoming[actor]
            next_denom += others * (class_mass @ combos)
            error = np.abs(conditional * class_mass[None, :, None] - future).sum(axis=2) * 0.5
            next_block[:, 0] += others * (error @ combos)
            next_block[:, 1] += others * ((norm[:, :, 0] <= 1e-14) @ (class_mass * combos))
            by_seat = reaches[2] @ combos
            if by_seat[actor] == 0:
                continue
            weight = float(np.prod(by_seat))
            class_weight = reaches[2, actor] * combos / by_seat[actor]
            to_future = np.abs(conditional - probs[2]).sum(axis=2) * 0.5
            to_current = np.abs(conditional - probs[1]).sum(axis=2) * 0.5
            totals[:, 0] += weight * (to_future @ class_weight)
            totals[:, 1] += weight * (to_current @ class_weight)
            totals[:, 2] += weight * ((norm[:, :, 0] <= 1e-14) @ class_weight)
            denom += weight
    if denom == 0 or next_denom == 0:
        raise ValueError('empty profile')
    return {'iterations': iterations, 'decisions': decisions, 'path_mass': denom,
            'next_block_mass': next_denom,
            'arms': [dict(prefix_multiplier=m, tv_future=tv, tv_current=change, fallback_mass=fallback,
                          tv_next_block=block_tv, next_block_fallback=block_fallback)
                     for m, (tv, change, fallback), (block_tv, block_fallback) in
                     zip(multipliers, totals / denom, next_block / next_denom, strict=True)]}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('profiles', type=Path, nargs=3)
    parser.add_argument('--iterations', type=int, nargs=3, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    result = score(args.profiles, args.iterations, [2.0, 1.0, 0.5, 0.25, 0.0])
    args.out.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(result))
