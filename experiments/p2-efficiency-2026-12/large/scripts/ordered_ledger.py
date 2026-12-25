"""Direct 52-card walks, independently priced from the evaluated strategies."""
import json
import numpy as np
import jam_consistency as jc
from jam_transfer import informative_first, walk
from ordered_panel import ROOT, CACHE, GAMES
from played import terminal


def check(row):
    players,stack,_ = GAMES[row['game']]
    nodes = {tuple(x['path']):x for x in row['nodes']}
    actors = {path:x['seat'] for path,x in nodes.items()}
    blinds,antes = [0,1,1]+[0]*(players-3),[0,0,1]+[0]*(players-3)
    for path,node in nodes.items():
        if not path or not path[-1].endswith(':all-in'): continue
        caller, jammer = actors[path], actors[path[:-1]]
        paid = blinds.copy()
        pi = np.ones((players,169))
        folders = []
        for j,act in enumerate(path):
            parent = nodes[path[:j]]
            p = parent['seat']
            pi[p] *= np.reshape(parent['strategy'],(169,-1))[:,parent['actions'].index(act)]
            if act.startswith('raise-to:'): paid[p] = int(act.split(':')[1])
            if act=='fold': folders.append(p)
        pot,n,_,locked = terminal(path+(node['actions'][1],),actors,blinds,antes,stack)
        assert locked and n==2 and len(folders)==players-2
        net = pot-min(4,(pot+19)//20)
        tie = net//2+(net%2 if (caller-1)%players < (jammer-1)%players else 0)
        uncontested = sum(paid)+sum(antes)-paid[jammer]-antes[jammer]
        f = pi[folders]
        policy = np.reshape(node['strategy'],(169,2))
        fold,call = np.reshape(node['ev'],(169,2)).T
        jam = np.reshape(parent['ev'],(169,-1))[:,parent['actions'].index(path[-1])]
        assert np.all(fold==-paid[caller]-antes[caller])
        if row['judge']=='mass':
            _,m,eq,tied,_,_ = jc.kernel(f)
            chosen = range(169)
        else:
            chosen = [jc.CLASSES.index(h) for h in ('AA','AKs','AKo','TT','QJs','76s','32o')]
            f = informative_first(f)
        errors = []
        for c in chosen:
            if row['judge']=='mass':
                prob, win, draw = m[c],eq[c]-.5*tied[c],tied[c]
            else:
                pr,wt = walk(c,np.arange(169),f)
                prob, win, draw = pr*jc.VALID[c],wt[:,0],wt[:,1]
            # Same live class in the opposite role: reverse the odd chip,
            # not the win probability. Both prices are hero-oriented.
            price = win*net + draw*tie - (stack-1+antes[caller])
            opposite = win*net + draw*(net-tie) - (stack-1+antes[jammer])
            u,v = prob*pi[jammer],prob*pi[caller]
            errors.append([abs(call[c]-u@price/u.sum()),abs(jam[c]-v@(policy[:,0]*uncontested+policy[:,1]*opposite)/v.sum())])
        ca,ja = np.max(errors,axis=0)
        assert max(ca,ja)<2e-5,(row['game'],path,ca,ja)
        yield dict(game=row['game'],arm=row['arm'],judge=row['judge'],node=node['id'],classes=len(chosen),call_max=ca,jam_max=ja)


def main():
    cache = CACHE/'p2-trunk'
    jc.VALID,jc.WON = jc.equity_table(cache/'t2-v1.bin')
    jc.EQUITY,jc.TIE_GAIN,jc.TIES = jc.rank_slope(cache/'t2-v1.bin',cache/'t2-ranks-v1.bin')
    report = []
    with (ROOT/'smoke/panel.jsonl').open('rb') as stream:
        for row in map(json.loads,stream):
            if row['judge']==row['arm'] and row['arm'] in ('ordered','mass'):
                report.extend(check(row))
    assert len(report)==2*sum(v[0] for v in GAMES.values())
    jc.output(ROOT/'ordered-ledger.csv',report)
    print(sum(r['classes'] for r in report),'paired class checks; maximum delta',max(max(r['call_max'],r['jam_max']) for r in report))


if __name__=='__main__': main()
