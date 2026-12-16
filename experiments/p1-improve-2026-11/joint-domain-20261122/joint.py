"""Joint cap/private mass certificate; fixed river, supplied complete policy, Windows stock audit."""
import argparse
from itertools import product
import os
from pathlib import Path
import sys
from time import perf_counter

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.with_name('weighted-domains-20261122')))
from rectangle import Box, CORNERS, SINGLE, Native, previous, require, stop, weight

CAPS = range(300, 401)
PANEL = (*CORNERS, SINGLE)
MARGIN = 1e-9  # BB per seat, applied after chance normalization


def configure(box, folder, cap, coord):
    data = box.cfg.read_bytes()
    changes = [(b'cap = "330c"', f'cap = "{cap}c"'.encode())]
    for combo, base, k in zip(('4h4d','5c3c'), (.5,.55), coord, strict=True):
        changes.append((f'{combo}:{base},'.encode(), f'{combo}:{weight(base,k):.17g},'.encode()))
    for before, after in changes:
        require(data.count(before) == 1, 'unexpected source tokens')
        data = data.replace(before, after)
    path = folder / f'c{cap}-w{coord[0]}-{coord[1]}.toml'
    path.write_bytes(data)
    return path


def geometry(game):
    return ({k:v for k,v in game.items() if k not in ('nodes','root_ranges','normalizer','engine_zero_sum')},
            [{k:v for k,v in n.items() if k != 'raw_chips'} for n in game['nodes']])


def model(box, native, folder, cap, coord):
    cfg = configure(box, folder, cap, coord)
    exp = native.run('export-'+cfg.stem,'export',cfg)
    game = exp.pop('game')
    require(geometry(game) == geometry(box.game) and game['root_ranges'] == [w.tolist() for w in box.weights(coord)], 'target tree, hand order or parsed mass changed')
    return previous.Original(game, {**box.rake,'cap_chips':cap}, box.np), cfg, exp['compatibility_hash']


def partition(box):
    rake = box.rake
    require(rake['when'] != 'showdown' and rake['percent'] == 5, 'wrong rake law')
    thresholds = sorted({gross*rake['percent']//100 for _,_,gross,_ in box.model.report['rake_oracle_terminals_node_action_matched_chips_rake_chips']})
    cuts = sorted({CAPS.start,CAPS.stop-1,*set(CAPS).intersection(thresholds)})
    cells = [(v[0],v[-1]) for a,b in zip(cuts,cuts[1:]) for parity in (0,1) if (v := [c for c in range(a,b+1) if c%2 == parity])]
    return thresholds,cells


def vertices(c, cells):
    return next((a,b) for a,b in cells if a<=c<=b and (a-c)%2==0)


def cap_fraction(c,a,b):
    return (c-a)/(b-a) if a!=b else 0.


def bound(box, cap, coord, endpoints, cells):
    a,b = vertices(cap,cells)
    frac = cap_fraction(cap,a,b)
    # At fixed weights mass is cap-independent: interpolate endpoint numerator first.
    corners = {}
    for w in CORNERS:
        z,lo = endpoints[a,w]
        zz,hi = endpoints[b,w]
        require(zz == z, 'cap changed mass')
        corners[w] = z, [(1-frac)*x+frac*y for x,y in zip(lo,hi,strict=True)]
    return box.envelope(coord,corners)


def audit(folder):
    at = perf_counter()
    box = Box(); native = Native(box.bridge,folder)
    thresholds,cells = partition(box)
    ends = sorted({cap for cell in cells for cap in cell})
    endpoints,raw,output,controls = {},{},{},[]
    prepared = perf_counter()
    for cap in [*ends,*(c for c in CAPS if c not in ends)]:
        stop()
        m,_,_ = model(box,native,folder,cap,(16,16))
        box.model = m
        a,b = vertices(cap,cells)
        if cap in ends:
            raw[cap]=m.raw
        else:
            require(all(box.np.array_equal((b-a)*x,(b-cap)*raw[a][t]+(cap-a)*raw[b][t]) for t,x in m.raw.items()), 'non-affine integer settlement')
        for w in PANEL:
            mass,g = box.direct(w)
            if cap in ends and w in CORNERS: endpoints[cap,w] = mass,g
            output[cap,w] = (mass,g)
        if cap in (317,378):
            control,cfg,identity = model(box,native,folder,cap,SINGLE)
            policy = folder / f'{cfg.stem}.json'
            previous.emit(policy, {'compatibility_hash':identity,'policy':box.policy})
            score = native.run('score-'+cfg.stem,'score',cfg,policy)
            f64 = control.score(box.policy)
            require(score['iterations']==0 and score['compatibility_hash']==identity,'wrong native control')
            errors = control.crosscheck(f64,score['metrics'])
            require(max(abs(x-y) for x,y in zip(f64['gain_bb'],output[cap,SINGLE][1],strict=True))<=MARGIN,'weighted direct scorer disagreement')
            controls.append(dict(cap=cap,coord=SINGLE,identity=identity,config_sha256=previous.sha(cfg),independent=f64,stock=score['metrics'],errors=errors))
    rows = []
    for (c,w),(mass,g) in sorted(output.items()):
        z,upper = bound(box,c,w,endpoints,cells)
        require(abs(z-mass)<1e-10 and all(y>=x for x,y in zip(g,upper,strict=True)), 'invalid bound')
        rows.append(dict(cap=c,coord=w,mass=mass,gain_bb=g,upper_bb=upper,actual_pct=sum(g)*50/box.model.pot,upper_pct=sum(upper)*50/box.model.pot))
    # The maximum corner bound also bounds the entire continuous weight rectangle.
    summary={k:sum(r[k]<=.1 for r in rows) for k in ('actual_pct','upper_pct')}
    summary.update(whole_weight_box_caps=sum(max(r['upper_pct'] for r in rows if r['cap']==c and r['coord'] in CORNERS)<=.1 for c in CAPS),
        max_actual_pct=max(r['actual_pct'] for r in rows),max_upper_pct=max(r['upper_pct'] for r in rows),max_gap_pct=max(r['upper_pct']-r['actual_pct'] for r in rows))
    return dict(policy_sha256=box.digest,source_config_sha256=previous.sha(box.cfg),bridge_sha256=previous.sha(box.bridge),thresholds=thresholds,cells=cells,endpoint_profiles=len(endpoints),margin_bb=MARGIN,summary=summary,controls=controls,rows=rows,preparation_s=prepared-at,wall_through_audit_s=perf_counter()-at,python_peak_bytes_excluding_native=native.python_peak())


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('scratch',type=Path); p.add_argument('output',type=Path); args=p.parse_args()
    for name in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS','RAYON_NUM_THREADS'): os.environ[name]='1'
    stop(); previous.set_limits(4); args.scratch.mkdir(parents=True,exist_ok=False)
    result=audit(args.scratch); previous.emit(args.output,result); print(result['summary'])
