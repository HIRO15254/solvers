"""Frozen Study232 paired repricing. From the repository root:
DEAL_WORK=runs/large/study232/physical-delta bash experiments/p2-efficiency-2026-12/large/scripts/deal_build.sh
python experiments/p2-efficiency-2026-12/large/scripts/delta_panel.py

Reuses the archived reader and average sums. No best response, relearning or tree pruning.
"""
import argparse
from collections import defaultdict
import json
import os
from pathlib import Path
import subprocess
import time

from deal_panel import CHECKPOINT, W, calibrate_fresh, ratio
from deal_grade import PUBLIC, Estimate, archived, key as hand_key, save, summarize_estimates
from delta_stats import CASE, grade
from jam_consistency import load
from residual_gauge import CLASS, MASS_UNIT, SEATS, label, read_csv
import numpy as np

WORK = W.parent / 'physical-delta'
DEST = PUBLIC / 'bunching-evaluation/frozen'
CASH = len(SEATS)
KINDS = ('hero_fold', 'fixed', 'flop', 'jam', 'saved_three', 'multi_showdown')


def population(gauge, limit):
    groups = defaultdict(list)
    for k, r in gauge.items():
        if r['in_id'] != '1':
            continue
        pair = r['pair']
        if r['spot'] == 'RFI':
            spot = 'RFI'
        elif pair.startswith(('3bet - ', '4bet - ')):
            spot = pair.split()[0]
        elif ' jam - ' in pair:
            spot = 'Jam raise'
        elif r['spot'].endswith(' jam') and pair == 'call - fold':
            spot = 'Jam call'
        else:
            continue
        groups[spot, pair].append(k)
    for (spot, pair), keys in sorted(groups.items()):
        keys.sort(key=lambda k: (-float(gauge[k]['weight']), k))
        chosen = keys if spot == 'RFI' or not limit else keys[:limit]
        weight = lambda items: sum(float(gauge[k]['weight']) for k in items)
        yield dict(spot=spot, pair=pair, selected=len(chosen), population=len(keys),
                   weight_fraction=weight(chosen)/weight(keys)), chosen


def prepare(limit):
    gauge, panels, seeds, _ = archived(PUBLIC)
    nodes, actors, _ = load(PUBLIC, W.parent / 'jam/profile-sums.f64')
    paths = {path: (menu, prob) for path, menu, prob in nodes.values()}
    jobs = defaultdict(set)
    cases = []
    coverage = []
    selected = []
    for group, keys in population(gauge, limit):
        coverage.append(group)
        selected.extend((group['spot'], k) for k in keys)
    # Separate from the fixed mixed band. UTG 65s opens below the 10% threshold.
    probe = ('root', '65s', 'raise to 3', 'fold')
    # No independent eight-panel archive for this hand: fresh comparison only.
    selected.append(('UTG probe', probe))
    for spot, k in selected:
        row = gauge[k]
        hist, hand, a, b = k
        root, menu, policy = nodes['' if hist == 'root' else hist]
        p = actors[root]
        c = CLASS[hand]
        assert SEATS[p] == row['actor']
        indices = [list(map(label, menu)).index(x) for x in (a,b)]
        np.testing.assert_allclose(policy[c, indices], [float(row['p_a']), float(row['p_b'])], atol=2e-15)
        prior = None
        if k != probe:
            prior = np.array([float(panels[k][s]) for s in seeds])
            np.testing.assert_allclose(prior.mean(), float(row['pooled_display']), atol=1e-12)

        def walk(path, prob=1.):
            if not prob:
                return
            if path[-1] == 'fold' and actors[path[:-1]] == p:
                q = CASH  # cash fold prefix: no counterfactual play by hero below here
            elif path in paths:
                actions, probs = paths[path]
                for j, action in enumerate(actions):
                    yield from walk(path+(action,), prob * probs[c,j] if actors[path] == p else prob)
                return
            else:
                folded = [actors[path[:i]] for i, action in enumerate(path) if action == 'fold']
                assert p not in folded
                q = CASH
                if len(folded) >= 4:
                    q, = set(range(CASH)) - {p, *folded[:4]}
            job = path, p, q
            jobs[job].add(c)
            yield job, prob

        routes = [list(walk(root+(menu[i],))) for i in indices]
        own = 1.
        for j, action in enumerate(root):
            if actors[root[:j]] == p:
                actions, probs = paths[root[:j]]
                own *= probs[c, actions.index(action)]
        cases.append((spot, row, c, own, routes, prior))
    return jobs, cases, coverage


def terminals(jobs, blocks):
    lookup = list(jobs)
    out = {}
    with (WORK / 'terminals.jsonl').open() as f:
        for record in map(json.loads, f):
            job = lookup[record['id']]
            key = job, record['c']
            assert key not in out and key[1] in jobs[job] and record['q'] == job[2]
            values = np.asarray(record['panels'], dtype=float)
            assert values.shape == (blocks,4) and np.isfinite(values).all()
            if record['kind'] == 'flop':
                # No fitted slope, board or denominator shared across train/test halves.
                fresh = np.asarray(record['fresh'])
                assert fresh.shape == (blocks,5) and np.all(fresh[:,4] > 0)
                for half, moments in zip(np.split(values,2), np.split(fresh,2), strict=True):
                    calibrate_fresh(dict(record, fresh=moments), half)
            out[key] = record['kind'], record['mass'], record['pi'], values[:,:3]
    assert len(out) == sum(map(len,jobs.values()))
    return out


def independent(rows):
    # Earlier deep HU replay used different seeds, twice as many boards and
    # twice as many hole draws. RFI there was partial, so never match it.
    old = defaultdict(dict)
    for r in read_csv(W/'deals.csv'):
        old[hand_key(r)][int(r['block'])] = float(r['physical_gap'])-float(r['model_gap'])
    overlap = defaultdict(list)
    for row in rows:
        if hand_key(row) in old:
            overlap[row['pair']].append(row)
    checks = []
    for pair, group in overlap.items():
        weights = [r['weight'] for r in group]
        prior = np.array([[old[hand_key(r)][i] for i in range(16)] for r in group])
        fresh = np.array([r['physical']-r['model'] for r in group])
        prior_est, fresh_est = [Estimate.sample(np.average(x, axis=0, weights=weights))
                                for x in (prior, fresh)]
        checks.append(dict(pair=pair, hands=len(group),
                           same_sign=int((prior.mean(1)*fresh.mean(1)>0).sum()),
                           **summarize_estimates(dict(previous=prior_est, fresh=fresh_est,
                                                       diff=fresh_est.combine(prior_est,-1)))))
    if checks:
        save(DEST/'delta-independent-hu.csv', checks)


def summarize(cases, data, blocks):
    rows, audit, ledger, checks = [], [], [], []
    references = {(r['history'],r['hand']):r for r in read_csv(DEST.parent/'jam-full.csv')}
    for spot, row, c, own, routes, prior in cases:
        key = {k:row[k] for k in CASE}
        key['spot'] = spot
        by_action = []
        for side, route in zip('ab', routes, strict=True):
            native_mass = 0.
            totals = np.zeros((blocks,3))
            detail = defaultdict(lambda:np.zeros_like(totals))
            masses = defaultdict(float)
            # Revalue the *physical* paths first at frozen legacy leaf EVs,
            # then at physical leaf EVs. The first difference includes the
            # action denominator. A folded hero is one constant-payoff path.
            transported = defaultdict(lambda:np.zeros(blocks))
            prob = float(row['p_'+side])
            for job, cont in route:
                kind, mass, pi, values = data[job,c]
                assert abs(own * prob * cont - pi) < 2e-12, (key,pi,own,prob,cont)
                detail[kind] += cont * values
                masses[kind] += cont * mass
                if mass > 0:
                    half_avg = values[:,2].reshape(2,-1).mean(1)
                    transported[kind] += cont * values[:,0] * np.repeat(half_avg/mass, blocks//2)
                else:
                    assert not np.any(values), (key, job, 'physical path outside native support')
            for kind in detail:
                native_mass += masses[kind]
                totals += detail[kind]
            original = float(row['mass_'+side])/MASS_UNIT
            assert abs(native_mass/original-1) < 1e-8, (key,side,native_mass,original)
            w, actual, model = totals.T
            assert np.all(w>0)
            price = np.concatenate([ratio(part[:,1],part[:,0]) for part in np.split(totals,2)])
            by_action.append((price, model/native_mass, w))
            audit.append(dict(**key, side=side, routes=len(route), native_mass=native_mass,
                              native_rel_error=native_mass/original-1, physical_mass=w.mean(),
                              saved_three_fraction=detail['saved_three'][:,0].mean()/w.mean(),
                              multi_showdown_fraction=detail['multi_showdown'][:,0].mean()/w.mean()))
            # Additive decomposition, including action-specific normalization.
            for kind in KINDS:
                if kind not in masses:
                    continue
                v = detail[kind]
                parts = [ratio(s[:,1],t[:,0]) for s,t in zip(np.split(v,2),np.split(totals,2),strict=True)]
                shift = Estimate.sample(np.concatenate(parts) - v[:,2]/native_mass)
                transported_mean = np.mean([u.mean()/d.mean() for u,d in zip(
                    np.split(transported[kind],2), np.split(w,2), strict=True)])
                reach_move = transported_mean - v[:,2].mean()/native_mass
                ledger.append(dict(**key, side=side, kind=kind, native_reach=masses[kind]/native_mass,
                                   physical_reach=v[:,0].mean()/w.mean(), delta_bb=shift.center,
                                   se_bb=shift.sem2**.5, reach_component_bb=reach_move,
                                   continuation_component_bb=shift.center-reach_move))
        physical, model, reach = np.subtract(*by_action)
        diff = Estimate.sample(reach)
        audit[-2]['relative_mass_gap'] = audit[-1]['relative_mass_gap'] = diff.center/by_action[1][2].mean()
        audit[-2]['mass_gap_se'] = audit[-1]['mass_gap_se'] = diff.sem2**.5
        if prior is None:
            scores = summarize_estimates(dict(model=Estimate.sample(model), physical=Estimate.sample(physical),
                                               physical_minus_model=Estimate.sample(physical-model)))
            save(DEST/'delta-probe.csv',[dict(**key, p_a=row['p_a'], **scores)])
            continue
        rows.append(dict(**key, weight=float(row['weight']), p_a=float(row['p_a']), p_b=float(row['p_b']),
                         archived=prior, baseline=prior.mean(), model=model, physical=physical))
        ref = references.get((row['history'],row['hand'])) if spot == 'Jam call' else None
        if ref:
            estimate = Estimate.sample(physical)
            reference, se = float(ref['physical']), float(ref['se'])
            np.testing.assert_allclose(model, float(ref['native']), atol=8e-6)
            checks.append(dict(**key, weight=row['weight'], native=model.mean(), ordered=ref['ordered'],
                               reference3=ref['physical3'], reference3_se=ref['se3'],
                               reference=reference, reference_se=se, fresh=estimate.center,
                               fresh_se=estimate.sem2**.5, z=(estimate.center-reference)/(estimate.sem2+se**2)**.5))
    grade(rows, DEST)
    independent(rows)
    split = []
    for group in read_csv(DEST/'delta-groups.csv'):
        def member(r):
            return r['spot'] == group['spot'] and (not group['pair'] or r['pair'] == group['pair'])
        weights = {hand_key(r):r['weight']/float(group['weight']) for r in rows if member(r)}
        sums = np.zeros(3)
        for entry in ledger:
            if member(entry):
                sign = 1 if entry['side']=='a' else -1
                sums += sign * weights[hand_key(entry)] * np.array([
                    entry['delta_bb'], entry['reach_component_bb'], entry['continuation_component_bb']])
        np.testing.assert_allclose(sums[0], float(group['physical_minus_model_bb']), atol=1e-11)
        np.testing.assert_allclose(sums[0], sums[1]+sums[2], atol=1e-11)
        split.append(dict(spot=group['spot'], pair=group['pair'], cases=group['cases'], delta_bb=sums[0],
                          reach_component_bb=sums[1], continuation_component_bb=sums[2]))
    save(DEST/'delta-components.csv', split)
    save(DEST/'delta-mass.csv',audit)
    save(DEST/'delta-breakdown.csv',ledger)
    if checks:
        save(DEST/'delta-independent-jam.csv', checks)
    print('max native mass relative error', max(abs(r['native_rel_error']) for r in audit),
          'independent jam matches',len(checks), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--limit', type=int, default=12, help='top by ID weight per pair except RFI (0 = all)')
    ap.add_argument('--blocks', type=int, default=16)
    ap.add_argument('--boards', type=int, default=16)
    ap.add_argument('--draws', type=int, default=96)
    ap.add_argument('--seed', type=int, default=86251033)
    ap.add_argument('--grade-only', action='store_true')
    args = ap.parse_args()
    assert args.limit >= 0 and args.blocks >= 4 and not args.blocks%2 and args.boards > 0 and args.draws > 0
    jobs, cases, coverage = prepare(args.limit)
    print(len(cases),'pairs',len(jobs),'jobs',sum(map(len,jobs.values())),'classes',vars(args),flush=True)
    DEST.mkdir(parents=True, exist_ok=True)
    save(DEST/'delta-coverage.csv',coverage)
    seeds = [str(args.seed + 7523*i) for i in range(args.blocks)]
    payload = json.dumps([[path,p,q,sorted(classes)] for (path,p,q),classes in jobs.items()]).encode()
    settings = dict(seeds=seeds,boards=args.boards,draws=args.draws,limit=args.limit)
    if args.grade_only:
        assert (WORK/'requests.json').read_bytes() == payload
        run = json.loads((WORK/'settings.json').read_bytes())
        assert all(run[k] == v for k,v in settings.items())
    else:
        exe = WORK/'build/release/examples/rfi_matched.exe'
        env = dict(os.environ, DEAL_DRAWS=str(args.draws), DEAL_DELTA='1', RAYON_NUM_THREADS='3')
        env.pop('DEAL_CONTROLS',None)
        t = time.monotonic()
        with (WORK/'partial.jsonl').open('wb') as stream:
            subprocess.run([exe,CHECKPOINT,W.parent/'rfi-matched/cache',str(args.boards),*seeds],
                           input=payload,stdout=stream,check=True,env=env,
                           creationflags=getattr(subprocess,'BELOW_NORMAL_PRIORITY_CLASS',0))
        settings.update(seconds=time.monotonic()-t, pairs=len(cases), requests=len(jobs))
        (WORK/'partial.jsonl').replace(WORK/'terminals.jsonl')
        (WORK/'requests.json').write_bytes(payload)
        (WORK/'settings.json').write_text(json.dumps(settings),encoding='utf-8')
        run = settings
    summarize(cases, terminals(jobs,args.blocks), args.blocks)
    (DEST/'delta-run.json').write_text(json.dumps(run,indent=2),encoding='utf-8')
    print(run,flush=True)


if __name__=='__main__':
    main()
