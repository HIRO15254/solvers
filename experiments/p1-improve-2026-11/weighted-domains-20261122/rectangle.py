"""Fixed-policy validity over a two-combo box. Run on Windows from repo root."""
import argparse
from itertools import product
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
from time import perf_counter

from measure import HERE, REPAIR, Native, authenticate, previous, read, require, stop

CORNERS = tuple(product((0, 16), repeat=2))
SINGLE = (3, 11)
MARGIN = 1e-9


def weight(base, k):
    return base * (1008+k) / 1024


class Box:
    def __init__(self):
        import numpy as np
        self.np = np
        _, old, self.bridge = authenticate()
        rec = read(REPAIR/'results-windows.json')
        cert = REPAIR/'certificates-windows.json'
        src = rec['cases']['near-cap']['game']
        self.cfg = old/'near-cap/stock.toml'
        original = old/'near-cap/stock-export.json'
        require(all(previous.sha(p) == h for p,h in [(cert, rec['certificates_file_sha256']),
            (original, src['stock_export_file_sha256']), (self.cfg, src['config_sha256'])]), 'wrong source files')
        self.donor = read(cert)['first_certificate_by_case']['near-cap']
        self.policy = self.donor['policy']
        self.digest = previous.digest(self.policy)
        require(self.digest == self.donor['policy_rows_sha256'] and self.donor['compatibility_hash'] == src['compatibility_hash'], 'wrong policy')
        self.game = read(original)
        self.rake = src['rake']
        self.model = previous.Original(self.game, self.rake, np)
        hands = self.game['combos']
        require([s[0] for s in hands] == ['4h4d', '5c3c'], 'coordinate order changed')
        self.allowed = np.array([[not {a[:2], a[2:]}.intersection([b[:2], b[2:]]) for b in hands[1]] for a in hands[0]], dtype=float)
        self.grid = [[float(np.float32(weight(x,k))) for k in range(17)] for x in (0.5,0.55)]
        self.probs = self.model.columns(self.policy)

    def weights(self, coord):
        weights = [w.copy() for w in self.model.weights]
        for p,k in enumerate(coord): weights[p][0] = self.grid[p][k]
        return weights

    def direct(self, coord):
        np = self.np
        m = self.model
        w = self.weights(coord)
        mass = float(w[0] @ self.allowed @ w[1])
        require(mass > 0, 'unplayable range')
        gains = []
        for seat in (0,1):
            def walk(n, reach):
                if n in m.bb:
                    mat = m.bb[n][seat]
                    value = (mat if seat == 0 else mat.T) @ reach
                    return value, value
                node, probs = m.nodes[n], self.probs[n]
                mine = node['actor'] == seat
                ev, br = zip(*(walk(child, reach if mine else reach * p) for child,p in zip(node['children'],probs,strict=True)),strict=True)
                return ((np.sum(probs * ev, axis=0),np.max(br,axis=0)) if mine else (np.sum(ev,axis=0),np.sum(br,axis=0)))
            ev, br = walk(0,w[1-seat])
            gains.append(float(w[seat] @ (br-ev))/mass)
        return mass, gains

    def envelope(self, pt, corners):
        fractions = [(g[k]-g[0])/(g[-1]-g[0]) for g,k in zip(self.grid,pt,strict=True)]
        numer = [0.,0.]
        mass = 0.
        for (i,j),(z,gains) in corners.items():
            a,b = fractions
            m = (a if i else 1-a)*(b if j else 1-b)*z
            mass += m
            for seat in (0,1): numer[seat] += m*gains[seat]
        return mass,[v/mass+MARGIN for v in numer]

    def qualifies(self, gains):
        return sum(gains)*50/self.model.pot <= .1


def deliver(arm, work, out):
    import psutil
    at = perf_counter()
    box = Box()
    ready = perf_counter()
    corners = {pt:box.direct(pt) for pt in CORNERS} if arm=='bound' else {}
    after_basis = perf_counter()
    rows = []
    for pt in ([SINGLE] if work=='one' else product(range(17),repeat=2)):
        stop()
        z,g = box.envelope(pt,corners) if corners else box.direct(pt)
        fallback = bool(corners) and not box.qualifies(g)
        if fallback: z,g = box.direct(pt)
        rows.append({'k':pt, 'mass':z, 'seat_upper_bb':g, 'qualifies':box.qualifies(g), 'fallback':fallback})
    previous.emit(out,{'policy':box.policy,'range_game_export_digest':box.model.report['export_sha256'],'answers':rows})
    result = read(out)
    require(result['answers']==json.loads(json.dumps(rows)) and previous.digest(result['policy'])==box.digest,'answer bundle readback failed')
    return {'hash':previous.sha(out),'size':out.stat().st_size,'prepare_s':ready-at,'corner_s':after_basis-ready,
            'through_readback_s':perf_counter()-at,'child_peak_before_exit':psutil.Process().memory_info().peak_wset}


def audit(folder):
    box = Box()
    native = Native(box.bridge,folder)
    panel = {}
    for i,j in (*CORNERS,SINGLE):
        tag = f'{i}-{j}'
        cfg = folder/f'{tag}.toml'
        text = box.cfg.read_bytes()
        for label,base,k in [('4h4d',.5,i),('5c3c',.55,j)]:
            old = f'{label}:{base},'.encode()
            require(text.count(old)==1,'unexpected fixture')
            text=text.replace(old,f'{label}:{weight(base,k):.17g},'.encode())
        cfg.write_bytes(text)
        exp = native.run('export-'+tag,'export',cfg)
        game = exp.pop('game')
        require(game['root_ranges']==[w.tolist() for w in box.weights((i,j))] and all(game[k]==v for k,v in box.game.items() if k not in ('root_ranges','normalizer')), 'stock input geometry mismatch')
        m=previous.Original(game,box.rake,box.np)
        score=m.score(box.policy)
        z,g=box.direct((i,j))
        require(abs(m.normalizer-z)<1e-10 and max(abs(a-b) for a,b in zip(g,score['gain_bb'],strict=True))<=1e-9,'direct scorer disagrees with original tree')
        path=folder/f'{tag}.json'
        previous.emit(path,{'compatibility_hash':exp['compatibility_hash'],'policy':box.policy})
        stock=native.run('score-'+tag,'score',cfg,path)
        require(stock['iterations']==0 and stock['compatibility_hash']==exp['compatibility_hash'],'wrong stock replay')
        m.crosscheck(m.score(stock.pop('policy')),stock['metrics'])
        m.crosscheck(score,stock['metrics'])
        panel[tag]={'f64':score,'stock':stock,'mass':z,'config_sha256':previous.sha(cfg)}
    return panel


def bench(folder, output):
    folder.mkdir(parents=True,exist_ok=False)
    native=Native(None,folder)
    results={}
    for work in ('one','grid'):
        trials=[]
        for n in range(4):
            pair={}
            for arm in (('bound','direct') if n%2==0 else ('direct','bound')):
                stop()
                path=folder/f'{work}-{arm}-{n}.json'
                at=perf_counter()
                with subprocess.Popen([sys.executable,'-B',__file__,'--worker',arm,work,str(path)],stdout=subprocess.PIPE) as p:
                    try:
                        stdout,_=p.communicate(timeout=45)
                        elapsed=perf_counter()-at
                        peak=native.peak(int(p._handle))
                    finally:
                        if p.poll() is None: p.kill(); p.wait()
                require(p.returncode==0 and peak, 'workload failed')
                pair[arm]={**json.loads(stdout),'wall_s':elapsed,'peak_bytes':peak}
            both=[read(folder/f'{work}-{arm}-{n}.json') for arm in ('direct','bound')]
            require(both[0]['policy']==both[1]['policy'] and both[0]['range_game_export_digest']==both[1]['range_game_export_digest'],'delivery mismatch')
            slacks=[]
            for a,b in zip(*(r['answers'] for r in both),strict=True):
                require(a['k']==b['k'] and a['qualifies']==b['qualifies'] and abs(a['mass']-b['mass'])<1e-10,'classification/mass mismatch')
                slacks.extend(y-x for x,y in zip(a['seat_upper_bb'],b['seat_upper_bb'],strict=True))
            require(min(slacks)>=-MARGIN,'insufficient gain bound')
            pair['min_bound_minus_direct_bb']=min(slacks)
            pair['max_bound_minus_direct_bb']=max(slacks)
            pair['qualifying']=sum(x['qualifies'] for x in both[0]['answers'])
            pair['fallbacks']=sum(x['fallback'] for x in both[1]['answers'])
            trials.append(pair)
        ratios={s:statistics.median(p['bound'][s]/p['direct'][s] for p in trials[1:]) for s in ('wall_s','peak_bytes')}
        results[work]={'warm_then_pairs':trials,'paired_median_ratio':ratios,'local_gate':ratios['wall_s']<=.9 and ratios['peak_bytes']<=1.1}
    results['native_probes']=audit(folder)
    results['source_hashes']={p.name:previous.source_hash(p) for p in (Path(__file__),HERE/'rectangle-protocol.md',HERE/'measure.py')}
    previous.emit(output,results)
    for k in ('one','grid'): print(k,results[k]['paired_median_ratio'],results[k]['local_gate'])


if __name__=='__main__':
    for name in ('RAYON_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS'): os.environ[name]='1'
    stop()
    if sys.argv[1]=='--worker':
        previous.set_limits(4)
        print(json.dumps(deliver(sys.argv[2],sys.argv[3],Path(sys.argv[4]))))
    else:
        parser=argparse.ArgumentParser(description=__doc__)
        parser.add_argument('scratch',type=Path)
        parser.add_argument('output',type=Path)
        args=parser.parse_args()
        bench(args.scratch.resolve(),args.output)
