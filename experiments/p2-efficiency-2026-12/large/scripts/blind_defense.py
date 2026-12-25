"""One-decision losses against a blind raise, per deal and per visit, in bb."""
from argparse import ArgumentParser
import json
from pathlib import Path
import subprocess

import numpy as np

from blind_price import extract, line, reach
from compare import Document
from screen import checksum


def decomposition(mass, p, q, fold):
    if (q.shape != p.shape or p.ndim != 2 or not 0 <= fold < p.shape[1] or p.shape[1] < 2
            or mass.shape != p.shape[:1] or np.any(mass < 0) or np.any(p < 0)
            or not np.isfinite(q).all() or not np.allclose(p.sum(1), 1., atol=1e-12, rtol=0)
            or not np.isfinite(mass).all() or mass.sum() <= 0):
        raise ValueError('invalid one-move comparison')
    best_play = np.delete(q, fold, 1).max(1)
    gap = best_play-q[:, fold]
    density = mass/mass.sum()
    defend = np.delete(p, fold, 1)
    missed = p[:, fold]*np.maximum(gap, 0.)
    excess = defend.sum(1)*np.maximum(-gap, 0.)
    selection = (defend*(best_play[:, None]-np.delete(q, fold, 1))).sum(1)
    opportunity = q.max(1)-(q*p).sum(1)
    np.testing.assert_allclose(opportunity, missed+excess+selection, rtol=0, atol=1e-10)
    return dict(visit=float(mass.sum()), observed_fold=float(density@p[:, fold]),
                strictly_fold=float(density@(gap < 0)), tied=float(density@(gap == 0)),
                fold_cost=float(density@missed), continue_cost=float(density@excess),
                choice_cost=float(density@selection), per_visit=float(density@opportunity),
                per_deal=float(mass@opportunity))


def gather(reader, run, profile, n, actions):
    meta = json.loads((run/'run.json').read_bytes())
    if meta['utilityUnit'] != 'BB' or len(meta['evaluation']['seats']) != n:
        raise ValueError('not the expected game')
    starts = line(n)
    keys = [x+(a,) for x,a in zip(starts,actions,strict=True)]
    if not all(a.startswith('raise-to:') for a in actions):
        raise ValueError('raise required')
    wanted = set(keys+starts)
    nodes = {}
    with profile.open(encoding='utf8') as f:
        for node in Document(f).nodes():
            key = tuple(node['path'])
            if key not in wanted:
                continue
            p = np.array(node['probabilities'])
            if (p.shape != (169, len(node['actions'])) or (p < 0).any()
                    or not np.allclose(p.sum(1), 1., rtol=0, atol=1e-6)):
                raise ValueError('invalid strategy')
            nodes[key] = (node['actor'], node['actions'], p/p.sum(1, keepdims=True))
            if len(nodes) == len(wanted):
                break
    if nodes.keys() != wanted:
        raise ValueError('missing action')
    ev = {}
    with subprocess.Popen([reader, run/'solution.mwsol'], stdout=subprocess.PIPE) as child:
        header = json.loads(next(child.stdout))
        if (header['hash'], header['iterations'], header['first']) != (
                meta['configHash'], meta['iterations'], meta['pass1Iterations']):
            raise ValueError('unmatched solution and run')
        count = 0
        for raw in child.stdout:
            count += 1
            path, seat, menu, _, p, values = json.loads(raw)
            key = tuple(path)
            if key not in nodes:
                continue
            active, choices, expected = nodes[key]
            if seat != active or choices != menu or key in ev:
                raise ValueError('different menu, actor or repeated path')
            np.testing.assert_allclose(p, expected, rtol=0, atol=1e-4)
            ev[key] = np.asarray(values)
        if child.wait() or count != header['count'] or ev.keys() != wanted:
            raise ValueError('incomplete solution')
    return nodes, ev, header


def study(a):
    plan, _ = extract(a.profile, a.n)
    nodes, ev, head = gather(a.reader, a.run, a.profile, a.n, a.actions)
    result = dict(config=head['hash'], boards=head['boards'], solution=checksum(a.run/'solution.mwsol'),
                  reader=checksum(a.reader), profile=checksum(a.profile), actions=a.actions,
                  n=a.n, seed=None if a.n == 3 else a.seed, count=1326 if a.n == 3 else a.count)
    own_check = plan[-2].copy()
    for i, (prefix, action) in enumerate(zip(line(a.n), a.actions, strict=True)):
        attacker, menu, offense = nodes[prefix]
        target = prefix+(action,)
        defender, options, p = nodes[target]
        if (attacker, defender) != (1+i, 2-i) or options.count('fold') != 1:
            raise ValueError('wrong blind or missing fold')
        # The second reach row is the mass of the unrestricted responder's
        # class given earlier folds and the aggressor's named action. SB also
        # had to check first; its own reach multiplies that mass exactly once.
        plan[-2] = offense[:, menu.index(action)]
        w = reach(plan, a.seed, a.count)[:, 1].mean(0)
        if i == 1:
            w *= own_check
        row = decomposition(w, p, ev[target], options.index('fold'))
        row['options'] = options
        result['BB' if i == 0 else 'SB'] = row
    return result


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    for key in ('reader','run','profile'):
        p.add_argument(key,type=Path)
    p.add_argument('--actions', nargs=2, required=True)
    p.add_argument('--n', type=int, choices=range(3,10), required=True)
    p.add_argument('--seed', type=int, default=62003)
    p.add_argument('--count', type=int, default=65536)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    output = study(a)
    with a.out.open('x', encoding='utf8') as f:
        json.dump(output, f, allow_nan=False, indent=2)
        f.write('\n')
