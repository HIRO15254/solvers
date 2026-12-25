"""One shared probability adjustment per class, preserving each bank's totals."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from scipy.optimize import linprog
from scipy.sparse import csr_matrix, eye, kron, vstack, hstack

from blind_price import extract, read_solution, reach
from extend_pair import WARM
from panel import gap, grade
from robust_reply import replace_bb
from screen import checksum


def shift(ev, weights, old):
    """Maximize the smallest one-move gain, at most doubling any probability."""
    banks, n, k = ev.shape
    if (old.shape != ev.shape or weights.shape != (banks, n) or banks < 2 or k < 2
            or not np.isfinite(ev).all() or not np.isfinite(weights).all()
            or (weights < 0).any() or (old < 0).any()
            or not np.allclose(old.sum(2), 1., atol=1e-12, rtol=0)):
        raise ValueError('invalid joint input')
    # With zero row sums, centering on action 0 does not change any payoff.
    utility = (weights[:, :, None]*(ev-ev[:, :, :1])).reshape(banks, -1)
    cap = old.min(0).ravel()
    scale = float(abs(utility).max()) or 1.
    w = weights/np.maximum(weights.max(1, keepdims=True), 1e-200)
    # The last action's flow follows by conservation of every row.
    equal = vstack((kron(eye(n), np.ones((1, k))), kron(csr_matrix(w), np.eye(k)[:-1])), format='csr')
    full = hstack((equal, csr_matrix((equal.shape[0], 1))), format='csr')
    opt = linprog(np.r_[np.zeros(n*k), 1.],
                  A_ub=np.column_stack((-utility/scale, -np.ones(banks))), b_ub=np.zeros(banks),
                  A_eq=full, b_eq=np.zeros(full.shape[0]), bounds=[*zip(-cap, cap), (None, None)],
                  method='highs', options={'dual_feasibility_tolerance': 1e-10,
                                           'primal_feasibility_tolerance': 1e-10})
    if not opt.success:
        raise ValueError(opt.message)
    delta = opt.x[:-1].reshape(n, k)
    policy = old+delta
    flow = weights @ delta
    if (np.max(abs(flow)) > 1e-10 or np.min(policy) < -1e-11
            or np.max(abs(delta.sum(1))) > 1e-10 or np.max(policy-2*old) > 1e-11):
        raise ValueError('invalid class or action totals')
    # Remove only LP roundoff, then recheck the realized policies and values.
    policy = policy.clip(min=0.)
    policy /= policy.sum(2, keepdims=True)
    change = policy-old
    error = float(abs(np.einsum('bc,bca->ba', weights, change)).max())
    gains = np.einsum('bc,bca,bca->b', weights, ev, change)
    # Any convex combination of games and any multiple of an equality give
    # an upper bound, since each delta lies in [-cap, cap].
    dual = np.maximum(-opt.ineqlin.marginals, 0.)
    dual /= dual.sum()
    potential = dual @ utility + scale*(equal.T @ opt.eqlin.marginals)
    upper = float(cap @ abs(potential))
    if (not np.isfinite(upper) or abs(upper-gains.min()) > 1e-9 or error > 1e-10
            or np.max(abs(change-delta)) > 1e-10 or gains.min() < -1e-10):
        raise ValueError('uncertified shift')
    return policy, dict(gains=gains.tolist(), upper=upper, error=error, dual=dual.tolist(),
                        movement=(.5*np.einsum('bc,bca->b', weights, abs(change))).tolist())


def panel(args):
    prior = json.loads(args.reference.read_bytes())
    if (prior['reader'] != checksum(args.reader) or prior['n'] != 3
            or checksum(args.native) != json.loads(args.panel.read_bytes())['native_scorer']
            or args.out.exists()):
        raise ValueError('different source or output exists')
    control = json.loads(args.reply.read_bytes())
    if control['previous'] != checksum(args.reference) or control['panel'] != checksum(args.panel):
        raise ValueError('unmatched comparison')
    os.environ.update(PANEL_VERIFY_FIRST='1', RAYON_NUM_THREADS='2')
    groups = []
    for index, origin in enumerate(args.origins):
        raw = json.loads((origin/'result.json').read_bytes())
        data = []
        for i, arm in enumerate(('base', WARM)):
            folder = origin/arm
            profile = folder/'512.json'
            run = folder/'run'
            case, = [r for r in raw['cases'] if r['arm'] == arm]
            ref = control['cases'][2*index+i]
            if (prior['files'][2*index+i] != [checksum(run/'solution.mwsol'), checksum(profile)]
                    or ref['profiles'][0] != checksum(profile) or ref['seed'] != case['seed']):
                raise ValueError('input differs')
            source, ev, _ = read_solution(args.reader, run, profile, 3)
            actions, x = source[1]
            if actions != prior['BB']['actions']:
                raise ValueError('different blind menu')
            mass = reach(extract(profile, 3)[0], 0, 1326)[0, 1]
            data.append((case, ref, profile, ev[1], x, mass))
        new, proof = shift(*(np.array([r[i] for r in data]) for i in (3, 5, 4)))
        tests = []
        for x, (case, ref, profile, _, p, _) in zip(new, data, strict=True):
            with TemporaryDirectory(dir=args.out.parent) as tmp:
                target = Path(tmp)/'shifted.json'
                replace_bb(profile, target, 3, p, actions, x, 1.)
                os.environ['PANEL_TRAINING_SEEDS'] = f"{case['seed']}:{case['eval_seed']}"
                before, replay, after = grade(args.native, profile.parent/'run/checkpoint.mwckpt',
                                             [profile, target], ['--seed', str(ref['evaluation']),
                                                                 '--eval-boards', '32'])
                if gap(before, replay) or before['nash_conv']/3 != ref['scores'][0]['conv']:
                    raise ValueError('mismatched reference')
                scores = [{k:[s[k] for s in row['seats']] for k in ('gain', 'value', 'held_gain')}
                          for row in (before, after)]
                tests.append(dict(arm=case['arm'], seed=case['seed'], hash=checksum(target), scores=scores))
                print('SHIFT_GRADED', case['seed'], case['arm'], before['nash_conv']/3,
                      after['nash_conv']/3, flush=True)
        groups.append(dict(proof=proof, tests=tests))
    record = dict(reference=checksum(args.reference), reply=checksum(args.reply), groups=groups)
    with args.out.open('x', encoding='utf8') as f:
        json.dump(record, f, indent=2, allow_nan=False)
        f.write('\n')


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    for key in ('reader', 'native', 'reference', 'panel', 'reply'):
        p.add_argument(key, type=Path)
    p.add_argument('origins', type=Path, nargs=2)
    p.add_argument('--out', type=Path, required=True)
    panel(p.parse_args())
