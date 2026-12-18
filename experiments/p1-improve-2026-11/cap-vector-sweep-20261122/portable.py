"""Cold, fixture-specific exact-payoff evaluators. No solver or scratch input in either child."""
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
from time import perf_counter

HERE = Path(__file__).resolve().parent
GAME = HERE.with_name('continuous-hull-20261122')/'inputs/near-cap/stock-export.json'
CERT = HERE.with_name('river-support-repair-20261122')/'certificates-windows.json'
GID = 'a1d2291f6ca274c85db25ded81a83947af3a7671cdd5f82092e587870cf3bdca'
PID = 'fffeccbcb43ecec77883ed8aeb5d9c8716d5731326a6c2ab9037aadb09c61cc2'
CID = '641f7c99c511d5c81233378d8698d68e3d3f63b42bc17a70241978d9400d6a68'
STOP = HERE.parents[2]/'runs/p1-continuation/stop'


def check(ok, why):
    if not ok: raise ValueError(why)


def stop(): check(not STOP.exists(),'stopped')
def encode(v): return json.dumps(v,separators=(',',':'),allow_nan=False).encode()
def digest(v): return hashlib.sha256(encode(v)).hexdigest()
def load(p): return json.loads(p.read_bytes())


def prepare(g, policy, p):
    """Return a postorder plan; each leaf holds unnormalized CF win/tie/loss masses per hand."""
    nodes = g['nodes']; root = nodes[0]['contrib_chips']; ws = g['root_ranges']; cards = [[{h[:2],h[2:]} for h in hands] for hands in g['combos']]
    probs = {}
    for row in policy:
        i = row['node']; d = len(ws[nodes[i]['actor']]); v = row['probabilities']; norm = [sum(v[h::d]) for h in range(d)]
        probs[i] = [[q/s for q,s in zip(v[k:k+d],norm,strict=True)] for k in range(0,len(v),d)]
    plan = []
    def walk(i, reach, parent=None, action=None):
        stop(); n = nodes[i]
        if 'actor' in n:
            mine = n['actor']==p; kids = []
            for a,j,w in zip(n['actions'],n['children'],probs[i],strict=True):
                kids.append(walk(j, reach if mine else [r*s for r,s in zip(reach,w,strict=True)],n,a))
            plan.append(('own' if mine else 'opp',kids,probs[i] if mine else None))
        else:
            actor = parent['actor']; adds = [x-y for x,y in zip(parent['contrib_chips'],root,strict=True)]
            matched = adds[1-actor] if action=='call' else adds[actor]; gross = g['pot_chips']+2*matched
            net = gross-min(330,gross//20); cost = matched+root[p]; raw = n['raw_chips'][p]; d1 = len(ws[1]); groups = []
            for h,hs in enumerate(cards[p]):
                mass = [0.,0.,0.]
                for k,ks in enumerate(cards[1-p]):
                    if hs.isdisjoint(ks):
                        prize = raw[h*d1+k if p==0 else k*d1+h]+cost
                        check(prize in (0,(net+1-p)//2,net),'unrecognized original chip award')
                        mass[2 if prize==net else 0 if prize==0 else 1] += reach[k]
                groups.append(mass)
            plan.append(('leaf',(gross,cost),groups))
        return len(plan)-1
    walk(0,ws[1-p]); return plan


def scalar(plan, caps, g, p):
    out = []
    for c in caps:
        stop(); vals = []
        for tag, ix, weights in plan:
            if tag=='leaf':
                gross,cost = ix; net = gross-min(c,gross//20); half = (net+1-p)//2
                ev = [loss*(-cost)+tie*(half-cost)+win*(net-cost) for loss,tie,win in weights]; br = ev
            else:
                es, bs = zip(*(vals[i] for i in ix),strict=True)
                if tag=='own':
                    ev = [sum(x*y for x,y in zip(v,w,strict=True)) for v,w in zip(zip(*es,strict=True),zip(*weights,strict=True),strict=True)]
                    br = list(map(max,zip(*bs,strict=True)))
                else:
                    ev,br = (list(map(sum,zip(*v,strict=True))) for v in (es,bs))
            vals.append((ev,br))
        out.append([sum(x*y for x,y in zip(v,g['root_ranges'][p],strict=True))/(g['normalizer']*g['chip_scale'])+g['ev_offset_bb'][p] for v in vals[-1]])
    return out


def arrays(plan, caps, g, p):
    import numpy as np
    cs = np.asarray(caps)[:,None]; vals = []
    for tag,ix,weights in plan:
        if tag=='leaf':
            gross,cost = ix; net = gross-np.minimum(cs,gross//20); l,t,w = np.asarray(weights).T
            ev = -cost*l+((net+1-p)//2-cost)*t+(net-cost)*w; br = ev
        else:
            es,bs = zip(*(vals[i] for i in ix),strict=True)
            if tag=='own':
                ev = sum(a*b for a,b in zip(es,np.asarray(weights),strict=True)); br = np.maximum.reduce(bs)
            else: ev,br = sum(es),sum(bs)
        vals.append((ev,br))
    return np.stack([v@g['root_ranges'][p]/(g['normalizer']*g['chip_scale'])+g['ev_offset_bb'][p] for v in vals[-1]],axis=1).tolist()


def child(arm, caps, path):
    start = perf_counter(); stop(); g = load(GAME); cert = load(CERT)
    check(digest(g)==GID and digest(cert)==CID,'changed game or certificate'); policy = cert['first_certificate_by_case']['near-cap']['policy']; check(digest(policy)==PID,'changed donor')
    plans = [prepare(g,policy,p) for p in (0,1)]; ready = perf_counter()
    seats = [(scalar if arm=='stdlib' else arrays)(plan,caps,g,p) for p,plan in enumerate(plans)]; scored = perf_counter(); rows = []
    for c,(x,y),(u,v) in zip(caps,*seats,strict=True):
        gain = [y-x,v-u]; rows.append([c,[x,u],[y,v],gain,sum(gain)*50/g['pot_bb']<=.05])
    pack = {'game':GID,'policy':policy,'answers':rows}; path.write_bytes(encode(pack)); check(load(path)==pack,'readback failed')
    return {'setup_s':ready-start,'score_and_backend_import_s':scored-ready,'deliver_s':perf_counter()-scored,'answer_bytes':path.stat().st_size}


def trial(folder,output):
    import psutil
    from sweep import Native
    psutil.Process().cpu_affinity([4]); folder.mkdir(parents=True,exist_ok=False); native = Native(None,folder)
    oracle = load(HERE/'results-windows.json'); policy = load(CERT)['first_certificate_by_case']['near-cap']['policy']; report = {'game':GID,'certificate':CID,'policy':PID,'source':'0293616b07','scopes':{}}
    for scope,caps in [('one',[359]),('all',list(range(300,401)))]:
        pairs = []
        for i in range(4):
            pair = {}
            for arm in (('numpy','stdlib') if i%2==0 else ('stdlib','numpy')):
                stop(); path = folder/f'{scope}-{i}-{arm}.json'; t = perf_counter()
                with subprocess.Popen([sys.executable,'-B',__file__,'child',arm,scope,str(path)],stdout=subprocess.PIPE) as proc:
                    try:
                        raw = proc.communicate(timeout=45)[0]; elapsed = perf_counter()-t; peak = native.peak(int(proc._handle)); check(proc.returncode==0 and peak,'failed child or peak')
                    finally:
                        if proc.poll() is None: proc.kill(); proc.wait()
                data = load(path); check(data['game']==GID and data['policy']==policy and [r[0] for r in data['answers']]==caps,'wrong bundle'); err = 0.
                for c,ev,br,gain,ok in data['answers']:
                    ref = oracle['reference'][str(c)]; check(ok==(ref['half_nashconv_pct_pot']<=.05),'wrong flag')
                    err = max(err,*(abs(x-y) for k,v in [('ev_bb',ev),('br_bb',br),('gain_bb',gain)] for x,y in zip(v,ref[k],strict=True)))
                check(err<=1e-10,'original score mismatch'); pair[arm] = {**json.loads(raw),'wall_s':elapsed,'peak_bytes':peak,'max_error_bb':err,'bundle_sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
            pairs.append(pair)
        wall = statistics.median(p['stdlib']['wall_s']/p['numpy']['wall_s'] for p in pairs[1:]); peak=max(p['stdlib']['peak_bytes'] for p in pairs[1:])/max(p['numpy']['peak_bytes'] for p in pairs[1:]); report['scopes'][scope]={'warmup_then_pairs':pairs,'wall_ratio':wall,'peak_ratio':peak,'passed':wall<=.90 and peak<=1.10}; print(scope,wall,peak)
    output.write_bytes(encode(report)+b'\n')


if __name__=='__main__':
    for k in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS'): os.environ[k]='1'
    stop()
    if sys.argv[1]=='child': print(json.dumps(child(sys.argv[2],[359] if sys.argv[3]=='one' else list(range(300,401)),Path(sys.argv[4]))))
    else: trial(Path(sys.argv[1]),Path(sys.argv[2]))
