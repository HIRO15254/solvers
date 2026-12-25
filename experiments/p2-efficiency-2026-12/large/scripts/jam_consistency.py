"""Research only. Compare folded-card approximations, never update the input strategy.

Inputs: six-232 public folder, raw average-strategy sums for its tree (LE f64),
T2 cache and jam_reference executable. Run with OPENBLAS_NUM_THREADS=1.
"""
import argparse
import csv
import json
import subprocess
from pathlib import Path

import numpy as np

from bunched_calls import rank_slope
from call_transport import equity_table
from checked_blinds import CLASS, CLASSES, COMBOS
from closing_mass import LIVE, draw
from played import terminal

A, B = np.triu_indices(52, 1)
KIND = CLASS[A, B]
N = np.asarray(COMBOS)
HELD = np.eye(13)[np.arange(169) // 13] + np.eye(13)[np.arange(169) % 13]


def output(path, rows):
    with path.open('w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def kernel(folds):
    # Reconstruct both native terminal formulas. No card belonging to the
    # caller can appear in the fractional deck used by the own-fold walk.
    deck = LIVE.copy()
    chance = np.ones(170)
    for f in folds:
        chance *= draw(deck, f)
    fit = chance[:-1] / chance[-1]
    rank = deck[-1, ::4][::-1]
    counts = np.array([np.bincount(KIND, d[A]*d[B], minlength=169) for d in deck[:-1]])
    fold = chance[:-1,None] * counts / counts.sum(1, keepdims=True)
    call = chance[:-1,None] * VALID * fit / 1225
    slope = rank / rank.mean() - 1
    return fold, call, (WON + EQUITY @ slope)/VALID, (TIES + TIE_GAIN @ slope)/VALID, slope, chance[-1]


def project(slope, prior):
    # Project the folded-seat likelihood onto single-card effects. For k
    # known cards the slope of a zero-sum signal conditional on one of them
    # is (52-k)/51. Use k=4 for the hand pair, k=9 after dealing a board.
    # A linear likelihood may leave [0,1] for concentrated multi-fold ranges.
    # Contract the entire signal just enough that every possible nine-card
    # subset is valid. This keeps the hand-only marginal and board law linked.
    ordered = np.sort(np.repeat(slope,4)) * (51/43)
    low, high = ordered[:9].sum(), ordered[-9:].sum()
    scale = 1/max(1., -low, prior*high/(1-prior) if prior<1 else 1.)
    slope = slope * scale
    held = HELD @ slope[::-1]
    fit = 1 + (held[:,None] + held[None,:]) * (51/48)
    if fit.min() <= 0:
        raise ValueError('linear projection outside probability support')
    mass = (prior/1225) * VALID * fit
    moved = slope * (51/43)
    eq = (WON + (EQUITY @ moved)/fit)/VALID
    tied = (TIES + (TIE_GAIN @ moved)/fit)/VALID
    if min((eq-tied/2).min(), (1-eq-tied/2).min(), tied.min()) < -1e-10:
        raise ValueError('invalid showdown probability')
    return mass, eq, tied, scale


def joint(c, villain, folds, net, odd):
    # Condition on both live hands *before* walking the folds. Keep suit
    # multiplicities in the reach. Within-class board tilts still average suits.
    active = (LIVE[c,A] * LIVE[c,B] * villain[KIND]) > 0
    a, b, d = A[active], B[active], KIND[active]
    deck = np.tile(LIVE[c], (len(d), 1))
    ix = np.arange(len(d))
    deck[ix,a] = deck[ix,b] = 0
    start = deck.reshape(-1,13,4).sum(2)
    prob = villain[d] / 1225
    for f in folds:
        prob *= draw(deck, f)
    rank = deck.reshape(-1,13,4).sum(2)
    slope = np.divide(rank, start, out=np.zeros_like(rank), where=start>0)
    slope = (slope * (48/(48-2*len(folds))) - 1)[:,::-1]
    # First-order inclusion correction for five draws without replacement.
    slope *= 47/43
    paid = ((WON[c,d]*net + TIES[c,d]*odd) + np.einsum('ij,ij->i',
            EQUITY[c,d]*net + TIE_GAIN[c,d]*odd, slope)) / VALID[c,d]
    return prob.sum(), prob @ paid / prob.sum()


def token(a):
    if a.startswith('raise-to:'):
        return 'r'+a.split(':')[1]
    return {'fold':'f','check':'x','call':'c'}[a.split(':')[0]]


def load(public, sums):
    rows = np.fromfile(sums, dtype='<f8')
    nodes, actors = {}, {}
    offset = 0
    for hist, p, menu in json.loads((public/'tree.json').read_bytes()):
        path = tuple(hist)
        key = ''.join(map(token, path))
        assert key not in nodes
        end = offset + len(menu)*169
        s = rows[offset:end].reshape(169,-1)
        den = s.sum(1, keepdims=True)
        strat = np.divide(s, den, where=den>0, out=np.full_like(s,1/len(menu)))
        nodes[key] = path, menu, strat
        actors[path] = p
        offset = end
    assert offset == rows.size and np.all(rows>=0)
    with (public/'jam-7500-pairs.csv').open(encoding='utf-8-sig') as f:
        pairs = [r for r in csv.DictReader(f) if r['pair']=='call - fold' and r['history'].count('f')==4]
    return nodes, actors, pairs


def site(nodes, actors, key):
    path, menu, policy = nodes[key]
    assert menu[0]=='fold' and len(menu)==2 and menu[1].startswith('call:')
    assert key+'c' not in nodes and key+'f' not in nodes
    pot, n, _, locked = terminal(path+(menu[1],), actors, [0,1,1,0,0,0], [0,0,1,0,0,0], 150)
    assert n==2 and locked and pot>80
    cost = int(menu[1].split(':')[1])
    p = actors[path]
    ranges = np.ones((6,169))
    folds = []
    prefix = ''
    for i, a in enumerate(path):
        seat = actors[path[:i]]
        _, actions, probs = nodes[prefix]
        ranges[seat] *= probs[:,actions.index(a)]
        if a=='fold':
            folds.append(seat)
        prefix += token(a)
    q, = set(range(6)) - {p,*folds}
    net = pot-4
    tie = net//2 + (net%2 if (p-1)%6 < (q-1)%6 else 0)
    return policy, cost, net, tie, ranges[q], list(ranges[folds])


def replay(nodes, actors, pairs, exe, samples):
    examples = [('r3r12fffr36fr150','AKo'),('r3r12ffr36ffr150','AKo'),('r3r12r27fffr54r150f','QQ')]
    top = sorted(pairs, key=lambda r:-float(r['weight']))[:3]
    examples.extend((r['history'],r['hand']) for r in top)
    seen = {key for key, _ in examples}
    for r in sorted(pairs, key=lambda r:-float(r['weight'])):
        if r['history'] not in seen:
            examples.append((r['history'],r['hand']))
            seen.add(r['history'])
            if len(examples)==18:
                break
    trials, rows = [], []
    by_node = {}
    for r in pairs:
        by_node.setdefault(r['history'],[]).append(r)
    for key, group in by_node.items():
        policy, cost, net, tie, v, folds = site(nodes, actors, key)
        fold, call, eq, ties, slope, prior = kernel(folds)
        projected, corrected, tie_new, scale = project(slope, prior)
        odd = tie - net/2
        for r in group:
            c = CLASSES.index(r['hand'])
            f, a = fold[c]*v, call[c]*v
            ratio = f.sum()/a.sum()
            reward = eq[c]*net + ties[c]*odd
            price = a @ reward / a.sum() - cost
            raw = price + (1-ratio)*float(r['mean_ev_b'])
            shifted = raw + 150*(1-ratio)
            np.testing.assert_allclose([ratio,policy[c,1]], [float(r['m_b_over_m_a']),float(r['avg_a'])], atol=1e-10, rtol=1e-9)
            assert abs(price-float(r['reported_delta_bb']))<5e-5, (key,r['hand'],price,r['reported_delta_bb'])
            z = projected[c]*v
            row = dict(history=key,seat=r['actor'],hand=r['hand'],weight=r['weight'],call=policy[c,1],
                       call_mass=a.sum(),fold_mass=f.sum(),mass_ratio=ratio,raw=raw,raw_plus150=shifted,
                       common=price,deck=f @ reward / f.sum() - cost,projected_mass=z.sum(),
                       projected=z @ (corrected[c]*net+tie_new[c]*odd)/z.sum()-cost,projection_scale=scale)
            rows.append(row)
            if (key,r['hand']) in examples:
                mass, paid = joint(c, v, folds, net, odd)
                i = examples.index((key,r['hand']))
                args = dict(hero=c,ranges=np.array([v,*folds]).tolist(),pot=net,tie=tie,
                            samples=samples,seed=160031+i)
                trials.append((dict(row, cohort='pilot' if i<6 else 'holdout',
                                    joint_mass=mass,joint=paid-cost), args, cost))
    assert len(trials)==len(examples)
    buf = ''.join(json.dumps(t[1])+'\n' for t in trials)
    result = subprocess.run([str(exe)],input=buf, text=True, stdout=subprocess.PIPE, check=True)
    refs = []
    for (row, args, cost), line in zip(trials,result.stdout.splitlines(),strict=True):
        scale, blocks = json.loads(line)
        accepted, paid = np.array(blocks).T
        assert np.all(accepted>0)
        gap = paid.sum()/accepted.sum() - cost
        err = (paid-(gap+cost)*accepted)/accepted.mean()
        refs.append(dict(row,seed=args['seed'],samples=samples,accepted=accepted.sum(),
                         physical_mass=scale*accepted.sum()/samples, mass_se=scale*accepted.std(ddof=1)*np.sqrt(len(blocks))/samples,
                         physical=gap,se=err.std(ddof=1)/np.sqrt(len(blocks))))
    return rows, refs


def exact(g):
    # A deliberately tractable *physical* third hand folds with probability
    # (g_i+g_j)/2. Given two hands and board, integrating out that hand gives
    # exactly the mean g over the 43 unaccounted cards, including blockers.
    left = 4*g.sum() - (HELD @ g)[:,None] - (HELD @ g)[None,:]
    mass = VALID * (left/48) / 1225
    won = (WON * (left/48) - EQUITY @ g[::-1] / 43) / 1225
    np.testing.assert_allclose(won*N[:,None]+won.T*N, mass*N[:,None],atol=1e-14)
    return mass, won


def solve(f, a, won, committed, dead, stack, priors, shift, steps):
    # Two players remaining after a known fold. The first can fold or jam,
    # the second can fold or call. Each seat has exactly one decision.
    # Rows are hero classes; columns are opponent classes. Fold utilities
    # apply to f; showdown utilities to a. Payoff offsets stay explicit.
    x,y = committed
    net = 2*stack+dead-4
    p,q = priors
    showdown = won*net + (shift-stack)*a
    jam = (showdown - (shift+y+dead)*f)*q
    base = (x+y+dead)*(f @ q)
    call = (showdown - (shift-y)*f)*p
    def rm(r, z, gap):
        r[0] -= z*gap
        r[1] += (1-z)*gap
        r *= np.where(r>0,alpha,beta)
    def current(r):
        den = np.maximum(0,r[0])+np.maximum(0,r[1])
        return np.divide(np.maximum(0,r[1]),den,where=den>0,out=np.full(169,.5))
    regrets = np.zeros((2,2,169))
    avg = np.zeros((2,169))
    push = reply = np.full(169,.5)
    for t in range(1,steps+1):
        alpha,beta = t**1.5/(1+t**1.5), t/(1+t)
        avg[0] += t*t*push
        avg[1] += t*t*reply
        rm(regrets[0],push,base+jam@reply)
        push = current(regrets[0])
        rm(regrets[1],reply,call@push)
        reply = current(regrets[1])
    return avg/(steps*(steps+1)*(2*steps+1)/6)


def experiments(steps):
    # Exact joint prior and all boards are held out of all approximate runs.
    results = []
    for name, g, invested, dead, stack in [
        ('wide',np.linspace(.12,1.,13),(12,36),3,150),
        ('narrow',np.array([1.,.9,.7,.4,.25,.15,.08,.04,.03,.02,.01,.01,.01]),(27,54),12,150),
        ('uniform',np.full(13,.7),(12,36),3,150)]:
        df = HELD@g/2
        f, a, eq, _, slope, prior = kernel([df])
        proj, adjusted, _, scale = project(slope, prior)
        assert scale==1.
        m, w = exact(g)
        np.testing.assert_allclose(proj, m, atol=1e-14, rtol=0)
        np.testing.assert_allclose(proj*adjusted, w, atol=1e-14, rtol=0)
        # Entry ranges from fixed showdown equities against a random hand.
        strength = WON.sum(1)/1225
        p,q = [1/(1+np.exp(-(strength-center)*45)) for center in [.59,.65]]
        weights = m*N[:,None]*p[:,None]*q
        weights /= weights.sum()
        equity = w/m
        x,y = invested
        pot = 2*stack+dead-4
        for mode, ff, aa, ww in [('native',f,a,a*eq),('common',a,a,a*eq),('deck',f,f,f*eq),
                                 ('projected',proj,proj,proj*adjusted),('exact',m,m,w)]:
            profiles = [solve(ff,aa,ww,invested,dead,stack,(p,q),s,steps) for s in [0,stack]]
            (j,c), other = profiles
            # Unilateral best responses in the exact conditional game, not
            # the mass approximation on which strategies were trained.
            dj = (weights*((1-c)*(x+y+dead)+c*(equity*pot-stack+x))).sum(1)
            dc = (weights*j[:,None]*((1-equity)*pot-stack+y)).sum(0)
            br1 = np.maximum(dj,0).sum() - j @ dj
            br2 = np.maximum(dc,0).sum() - c @ dc
            tv = weights.sum(1)@abs(j-other[0]) + weights.sum(0)@abs(c-other[1])
            if mode!='native' or name=='uniform':
                assert tv<1e-7, (name,mode,tv)
            results.append(dict(case=name,method=mode,iterations=steps,shift_bb=stack,
                                shift_mean_tv=tv/2,exact_jam_gain=br1,exact_call_gain=br2,
                                nashconv=br1+br2,jam=weights.sum(1)@j,call_given_jam=j@weights@c/(j@weights.sum(1))))
    return results


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ['public','sums','cache','reference','out']:
        parser.add_argument(name,type=Path)
    parser.add_argument('--samples',type=int,default=4_000_000)
    args = parser.parse_args()
    table = args.cache/'t2-v1.bin'
    VALID, WON = equity_table(table)
    EQUITY, TIE_GAIN, TIES = rank_slope(table,args.cache/'t2-ranks-v1.bin')
    args.out.mkdir(parents=True,exist_ok=True)
    rows, physical = replay(*load(args.public,args.sums),args.reference,args.samples)
    small = experiments(250)+experiments(1000)
    for label, data in [('closing',rows),('physical',physical),('controls',small)]:
        output(args.out/f'jam-consistency-{label}.csv',data)
        print(label,len(data))
