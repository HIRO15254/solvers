"""Independent dense contraction and cash settlement for rank_panel.py's HU jam trees."""
import json
from pathlib import Path
import sys

import numpy as np

import jam_consistency as jc
from jam_transfer import plain, rank_apply, rank_matrix
from played import terminal
from rank_panel import CACHE, GAMES


def check(row, matrix, base):
    players, stack, _ = GAMES[row['game']]
    nodes = {tuple(n['path']): n for n in row['nodes']}
    actors = {k: n['seat'] for k, n in nodes.items()}
    live, ante = [0,1,1]+[0]*(players-3), [0,0,1]+[0]*(players-3)
    sites = 0
    errors = np.zeros(3)
    for path, node in nodes.items():
        if not path or not path[-1].endswith(':all-in'):
            continue
        p, q = actors[path], actors[path[:-1]]
        paid = live.copy()
        pi = np.ones((players,169))
        for j, act in enumerate(path):
            prefix = nodes[path[:j]]
            seat = prefix['seat']
            pi[seat] *= np.reshape(prefix['strategy'], (169,-1))[:,prefix['actions'].index(act)]
            if act.startswith('raise-to:'):
                paid[seat] = int(act.split(':')[1])
            else:
                assert act in ('check','fold')
        assert node['actions'][0]=='fold' and node['actions'][1].startswith('call:')
        pot, active, _, locked = terminal(path+(node['actions'][1],), actors, live, ante, stack)
        assert locked and active == 2 and min(paid[q], stack-ante[p]) == stack-1
        net = pot - min(4,(pot+19)//20)
        tie = net//2 + (net%2 if (p-1)%players < (q-1)%players else 0)
        folds = np.delete(pi,[p,q],axis=0)
        prob, wt = rank_apply(matrix, folds, base)
        mass = prob.reshape(169,169) * jc.VALID
        win, draw = wt.T.reshape(2,169,169)
        caller = win*net + draw*tie - (stack-1+ante[p])
        jammer = (1-win-draw)*net + draw*(net-tie) - (stack-1+ante[q])
        call_value = ((mass*caller)@pi[q]) / (mass@pi[q])
        fold_value = -paid[p]-ante[p]
        uncontested = sum(paid)+sum(ante)-paid[q]-ante[q]
        policy = np.reshape(node['strategy'],(169,2))
        weighted = (policy[:,0,None]*uncontested + policy[:,1,None]*jammer)
        # This is joint combo mass, not conditional on the caller's class.
        weights = jc.N * pi[p]
        jam_value = (weights@(mass*weighted)) / (weights@mass)
        fold, call = np.reshape(node['ev'],(169,2)).T
        parent = nodes[path[:-1]]
        jam = np.reshape(parent['ev'],(169,-1))[:,parent['actions'].index(path[-1])]
        delta = [np.max(abs(fold-fold_value)),np.max(abs(call-call_value)),np.max(abs(jam-jam_value))]
        assert max(delta) < 2e-5, (row['game'],row['arm'],row['t'],path,delta)
        errors = np.maximum(errors,delta)
        sites += 1
    assert sites == players
    return dict(game=row['game'],arm=row['arm'],seed=row['seed'],t=row['t'],sites=sites,
                hands=sites*169,fold_max=errors[0],call_max=errors[1],jam_max=errors[2])


def main(work):
    cache = CACHE/'p2-trunk'
    jc.VALID,jc.WON = jc.equity_table(cache/'t2-v1.bin')
    jc.EQUITY,jc.TIE_GAIN,jc.TIES = jc.rank_slope(cache/'t2-v1.bin',cache/'t2-ranks-v1.bin')
    ds = np.arange(169)
    matrix = np.concatenate([rank_matrix(i,ds) for i in ds])
    base = np.vstack([plain(i,ds) for i in ds])
    with (work/'panel.jsonl').open('rb') as f:
        reports = [check(json.loads(line),matrix,base) for line in f]
    jc.output(work/'rank-ledger.csv',reports)
    print('closing hands:',sum(r['hands'] for r in reports), 'maximum bb differences:',
          {k:max(r[k] for r in reports) for k in ('fold_max','call_max','jam_max')})


if __name__ == '__main__':
    main(Path(sys.argv[1]))
