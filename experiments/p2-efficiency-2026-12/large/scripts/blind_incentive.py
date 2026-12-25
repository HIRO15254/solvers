"""Compare check/raise EV spreads on the same cards; isolate folds to the raise.

Full-range cash. The residual after deducting immediate wins is not a solver
call value: physical deal weights and the solver's reach approximation differ.
"""
from argparse import ArgumentParser
import json
from pathlib import Path

import numpy as np

from blind_price import check_oracle, extract, line, reach, read_solution
from compare import Document
from screen import checksum


def replies(profile, n, actions):
    keys = [p+(a,) for p, a in zip(line(n), actions, strict=True)]
    by_key = {}
    with profile.open(encoding='utf8') as f:
        for row in Document(f).nodes():
            key = tuple(row['path'])
            if key not in keys:
                continue
            i = keys.index(key)
            labels = row['actions']
            p = np.asarray(row['probabilities'], dtype=float)
            if (row['actor'] != 2-i or labels.count('fold') != 1 or p.shape != (169, len(labels))
                    or not np.allclose(p.sum(1), 1., rtol=0, atol=1e-6) or not np.all(p >= 0)):
                raise ValueError('not a blind facing a raise')
            by_key[key] = p[:, labels.index('fold')]/p.sum(1)
            if len(by_key) == 2:
                break
    return [by_key[k] for k in keys]


def conditional(profile, n, actions, seed, count):
    # BB after a check faces the distribution of SB checkers only. When SB
    # raises first, BB has no earlier decision. Interchanging the two blinds
    # in the reach integral gives the actor mass followed by a defender fold.
    policy, _ = extract(profile, n)
    w = reach(policy, seed, count)
    check = policy[-2].copy()
    folds = []
    for i, response in enumerate(replies(profile, n, actions)):
        policy[-2] = response if i == 0 else response*check
        folds.append(reach(policy, seed, count)[:, 1])
    f = np.stack(folds, axis=1)
    if np.min(f) < 0 or np.max(f-w) > 1e-12:
        raise ValueError('invalid response mass')
    return w, f


def contrast(start, end, win):
    """Use endpoint arrivals for both solutions. EV columns are check, raise."""
    (w0, f0, q0), (w1, f1, q1) = start, end
    if (not all(np.isfinite(x).all() for x in (*start, *end))
            or any((f < 0).any() or (w <= f).any() for w, f in ((w0, f0), (w1, f1)))):
        raise ValueError('non-finite input, unobserved hand or no response after a raise')
    p0, p1 = f0/w0, f1/w1
    a = w1/w1.sum()
    check, raise_ev = (q1-q0).T
    gap = raise_ev-check
    # Exact change of variables q = f*win + (1-f)*residual. Split the
    # cross-term symmetrically, not by choosing one solution as the truth.
    r0 = (q0[:, 1]-win*p0)/(1.-p0)
    r1 = (q1[:, 1]-win*p1)/(1.-p1)
    immediate = (p1-p0)*(win-.5*(r0+r1))
    other = (r1-r0)*(1.-.5*(p0+p1))
    np.testing.assert_allclose(immediate+other, raise_ev, rtol=0, atol=1e-10)
    return dict(hands=int((gap > 0).sum()), mass=float(a @ (gap > 0)),
                minimum=float(gap.min()), maximum=float(gap.max()),
                spread=float(a@gap), raise_ev=float(a@raise_ev), check=float(a@check),
                original_fold=float(a@p0), final_fold=float(a@p1),
                fold_effect=float(a@immediate), residual_effect=float(a@other))


def summarize(start, end, win):
    def average(data):
        w, f, ev = data
        return w.mean(0), f.mean(0), ev
    result = contrast(average(start), average(end), win)
    if len(start[0]) > 1:
        blocks = [contrast((a,b,start[2]), (c,d,end[2]), win)
                  for a,b,c,d in zip(*start[:2], *end[:2], strict=True)]
        result['block_range'] = {k:[min(r[k] for r in blocks), max(r[k] for r in blocks)]
                                 for k in ('spread', 'fold_effect', 'residual_effect')}
    return result


def study(a):
    check_oracle()
    choices = None
    samples = []
    files = []
    for run, profile in a.pair:
        source, ev, header = read_solution(a.reader, run, profile, a.n)
        if choices is None:
            choices = [labels for labels,_ in source]
        if choices != [labels for labels,_ in source] or any(not act.startswith('raise-to:') for act in a.raise_to):
            raise ValueError('different tree or raise expected')
        w, f = conditional(profile, a.n, a.raise_to, a.seed, a.count)
        q = np.asarray([np.asarray(x)[:, [labels.index('check'), labels.index(action)]]
                        for x, labels, action in zip(ev, choices, a.raise_to, strict=True)])
        files.append(dict(solution=checksum(run/'solution.mwsol'), profile=checksum(profile),
                          config=header['hash'], boards=header['boards']))
        samples.append([(w[:, i], f[:, i], q[i]) for i in (0, 1)])
    if len(samples) < 2 or len({d['config'] for d in files}) != 1:
        raise ValueError('need at least two matched solutions')
    cases = [{s:summarize(old[i], samples[-1][i], a.win[i]) for i,s in enumerate(('SB','BB'))}
             for old in samples[:-1]]
    return dict(reader=checksum(a.reader), files=files, seats=a.n, actions=a.raise_to, win=a.win,
                count=1326 if a.n == 3 else a.count, seed=None if a.n == 3 else a.seed, cases=cases)


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('reader', type=Path)
    p.add_argument('--pair', nargs=2, action='append', type=Path, required=True)
    p.add_argument('--n', type=int, choices=range(3,10), required=True)
    p.add_argument('--raise-to', nargs=2, required=True, metavar=('SB_ACTION','BB_ACTION'))
    p.add_argument('--win', nargs=2, type=float, required=True, help='net BB won after a fold, SB then BB')
    p.add_argument('--seed', type=int, default=62003)
    p.add_argument('--count', type=int, default=262144)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    report = study(a)
    with a.out.open('x', encoding='utf8') as fp:
        json.dump(report, fp, indent=2, allow_nan=False)
        fp.write('\n')
