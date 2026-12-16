"""Evaluate fixed-policy EV and unrestricted BR for a batch of caps (local Windows trial)."""
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
from time import perf_counter

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.with_name('cap-response-spans-20261122')))
from spans import Box, CAPS, Native, Settlement, evaluate, geometry, partition, previous, require, stop


def vector(box, settlement, a, b):
    """Contract endpoint chip tables at each leaf before interpolating in cap × hand space."""
    np, m = box.np, box.model
    low = dict(settlement.chips(a))
    high = dict(settlement.chips(b)) if b != a else low
    ts = np.arange(0, b - a + 1, 2)[:, None] / max(1, b - a)
    result = []
    for p in (0, 1):
        def walk(i, reach):
            if i in low:
                l = low[i][p] if p == 0 else low[i][p].T
                x = (l @ reach) / m.scale
                if b == a:
                    v = x[None, :]
                else:
                    h = high[i][p] if p == 0 else high[i][p].T
                    v = x + ts * ((h @ reach) / m.scale - x)
                return v, v
            node, probs = m.nodes[i], box.probs[i]
            mine = node['actor'] == p
            ev = br = None
            for j, weights in zip(node['children'], probs, strict=True):
                child_ev, child_br = walk(j, reach if mine else reach * weights)
                if ev is None:
                    ev = weights * child_ev if mine else child_ev.copy()
                    br = child_br.copy()
                elif mine:
                    ev += weights * child_ev
                    np.maximum(br, child_br, out=br)
                else:
                    ev += child_ev
                    br += child_br
            return ev, br
        ev, br = walk(0, m.weights[1-p])
        result.extend(v @ m.weights[p] / m.normalizer + m.offset[p] for v in (ev, br))
    return dict(zip(range(a, b+1, 2), np.stack(result, axis=1).tolist(), strict=True))


def incumbent(box, settlement, cells):
    memo, values = {}, {}
    def sample(c):
        if c not in memo:
            stop(); settlement.activate(c)
            memo[c] = evaluate(box, True)
            values[c] = memo[c][0]
        return memo[c]
    def fill(a, b):
        lo, ls = sample(a); hi, hs = sample(b)
        if b-a <= 2:
            return
        if ls != hs:
            mid = a + 2*((b-a)//4)
            fill(a, mid); fill(mid, b)
        else:
            for c in range(a+2, b, 2):
                t = (c-a)/(b-a)
                values[c] = [(1-t)*x + t*y for x,y in zip(lo, hi, strict=True)]
    for a,b in cells:
        fill(a,b)
    return values, len(memo)


def child(arm, scope, path):
    previous.set_limits(4)
    start = perf_counter()
    box = Box(); settlement = Settlement(box)
    cells = partition(box)[1] if scope == 'all' else [(330,330)]
    ready = perf_counter()
    if arm == 'span':
        values, count = incumbent(box, settlement, cells)
    else:
        values = {}; count = len({c for cell in cells for c in cell})
        for a,b in cells:
            stop(); values.update(vector(box, settlement, a, b))
    scored = perf_counter()
    rows = []
    for c, (x,y,u,v) in sorted(values.items()):
        gain = [y-x,v-u]
        rows.append([c,[x,u],[y,v],gain,sum(gain)*50/box.model.pot <= .05])
    pack = {'game':box.model.report['export_sha256'],'policy':box.policy,'answers':rows}
    previous.emit(path,pack); require(json.loads(path.read_bytes()) == pack, 'bad delivered answer')
    return {'prepare_s':ready-start,'evaluate_s':scored-ready,'deliver_s':perf_counter()-scored,'settlements':count,'bytes':path.stat().st_size}


def run(audit, scratch, output):
    scratch.mkdir(parents=True,exist_ok=False)
    box = Box(); native = Native(None,scratch); expected = {}; ids = {}
    for c in CAPS:
        stop(); path = audit / f'export-c{c}-w16-16.stdout.json'
        g = json.loads(path.read_bytes())['game']
        require(geometry(g)==geometry(box.game) and g['root_ranges']==box.game['root_ranges'],'bad audit input')
        model = previous.Original(g,{**box.rake,'cap_chips':c},box.np)
        expected[c] = model.score(box.policy); ids[c] = previous.sha(path)
    report = {'source':'90e79271','policy_sha256':box.digest,'game_sha256':box.model.report['export_sha256'],'stock_export_files_sha256':ids,'reference':expected,'scopes':{}}
    for scope in ('all','one'):
        pairs = []; caps = list(CAPS) if scope=='all' else [330]
        for i in range(4):
            pair = {}
            for arm in (('span','vector') if i%2==0 else ('vector','span')):
                stop(); path = scratch/f'{scope}-{i}-{arm}.json'
                start = perf_counter()
                with subprocess.Popen([sys.executable,'-B',__file__,'child',arm,scope,str(path)], stdout=subprocess.PIPE) as proc:
                    try:
                        raw = proc.communicate(timeout=60)[0]; elapsed = perf_counter()-start
                        peak = native.peak(int(proc._handle))
                        require(proc.returncode==0 and peak and peak>0,'child failed or missing high water')
                    finally:
                        if proc.poll() is None: proc.kill(); proc.wait()
                data = json.loads(path.read_bytes()); rows = data['answers']; err = 0.
                require(data['policy']==box.policy and data['game']==report['game_sha256'] and [r[0] for r in rows]==caps,'bad bundle')
                for c,ev,br,gain,ok in rows:
                    ref = expected[c]
                    err = max(err,*(abs(x-y) for k,w in [('ev_bb',ev),('br_bb',br),('gain_bb',gain)] for x,y in zip(w,ref[k],strict=True)))
                    require(ok==(ref['half_nashconv_pct_pot']<=.05),'bad threshold decision')
                require(err<=1e-10,'six-value audit failed')
                pair[arm] = {**json.loads(raw),'wall_s':elapsed,'peak_bytes':peak,'max_error_bb':err,'bundle_sha256':previous.sha(path)}
            pairs.append(pair)
        wall = median(p['vector']['wall_s']/p['span']['wall_s'] for p in pairs[1:]); peak = max(p['vector']['peak_bytes'] for p in pairs[1:])/max(p['span']['peak_bytes'] for p in pairs[1:])
        report['scopes'][scope] = {'warmup_then_pairs':pairs,'wall_ratio':wall,'peak_ratio':peak,'passed':wall<=.90 and peak<=1.10}
        print(scope,wall,peak,report['scopes'][scope]['passed'])
    previous.emit(output, report)


if __name__=='__main__':
    for k in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS','RAYON_NUM_THREADS'): os.environ[k]='1'
    stop()
    if sys.argv[1]=='child': print(json.dumps(child(sys.argv[2],sys.argv[3],Path(sys.argv[4]))))
    else: run(*map(Path, sys.argv[1:]))
