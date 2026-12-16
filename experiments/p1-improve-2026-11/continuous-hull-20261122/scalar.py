"""Cover both continuous scalar checkpoint weights with full-response lower planes."""
import argparse
from itertools import product
import json
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.with_name('raked-cross-time-20261122')))
from hand_screen import best_policy, rows
from mixtures import Native, authenticate, previous, read, require, stop


def decode(m, early, late, weights):
    """Fractions may be scalars or private-hand vectors, fixed throughout each hand."""
    out = {}
    def walk(i, a, b):
        if i not in late:
            return
        n = m.nodes[i]; p = n['actor']; t = weights[p]
        na, nb = early[i] * a[p], late[i] * b[p]
        den = t*a[p] + (1-t)*b[p]
        num = t*na + (1-t)*nb
        out[i] = m.np.divide(num, den, where=den>0, out=late[i].copy()).clip(0, 1)
        require(m.np.max(abs(den*out[i]-num)) < 1e-12, 'bad realization decode')
        for k, j in enumerate(n['children']):
            x, y = a.copy(), b.copy(); x[p], y[p] = na[k], nb[k]; walk(j,x,y)
    root = [m.np.ones(d) for d in m.dims]; walk(0,root,root)
    return out


def setup(case, folder):
    import numpy as np
    frozen, old, bridge = authenticate(); ref = frozen['cases'][case]['game']
    cfg = old/case/'stock.toml'; game = read(old/case/'stock-export.json')
    require(previous.sha(cfg)==ref['config_sha256'] and previous.digest(game)==ref['export_sha256'], 'fixture mismatch')
    m = previous.Original(game,ref['configured_rake'],np); native = Native(bridge,folder)
    acq = native.run('acquire','cfr',cfg); captures=acq.pop('targets'); archived=read(HERE.with_name('raked-cross-time-20261122')/'results-windows.json')[case]
    for state, prior in zip(captures,archived['stages'],strict=True):
        require(previous.digest(state['policy'])==prior['policy_sha256'] and state['iterations']==prior['iterations'] and state['hit_native_stop'], 'checkpoint mismatch')
    require(acq['compatibility_hash']==ref['compatibility_hash'], 'incompatible checkpoint')
    return m, [m.columns(state['policy']) for state in captures], native, cfg, ref, acq


def replay(m, policy, folder, native, cfg, ref):
    path=folder/'selected.json'; previous.emit(path,{'policy':rows(policy),'compatibility_hash':ref['compatibility_hash']})
    loaded=read(path); score=m.score(loaded['policy']); stock=native.run('replay','score',cfg,path)
    require(stock['iterations']==0 and stock['compatibility_hash']==ref['compatibility_hash'], 'wrong replay')
    m.crosscheck(score,stock['metrics']); m.crosscheck(m.score(stock.pop('policy')),stock['metrics'])
    return score,stock,previous.sha(path)


def weights(t):
    return (1-t,t)


def run(case,folder):
    m, (early,late), native, cfg, ref, acq = setup(case,folder)
    start=perf_counter(); corners={}; witnesses=[{},{}]; evaluated={}
    def policy(x,y): return decode(m,early,late,(x,y))
    def evaluate(x,y):
        stop(); coord=(x,y)
        if coord in evaluated: return
        q=policy(x,y); actual=m.score(rows(q)); evaluated[coord]=actual
        for seat,t in enumerate((y,x)):
            if t in witnesses[seat]: continue
            pure=best_policy(m,seat,q); ends=[]
            for v in (0,1):
                # Keep the feasible responder; vary only its opponent.
                opp=(late,early)[v]; mixed={i:(pure[i] if m.nodes[i]['actor']==seat else opp[i]) for i in q}
                ends.append(m.score(rows(mixed))['ev_bb'][seat])
            require(abs(sum(a*b for a,b in zip(weights(t),ends))-actual['br_bb'][seat])<=1e-10,'response is not tight')
            witnesses[seat][t]=ends
    for x,y in product((0.,1.),repeat=2):
        evaluate(x,y); corners[x,y]=sum(evaluated[x,y]['ev_bb'])
    latest=sum(evaluated[0.,0.]['gain_bb']); target=latest/2
    def value(x,y):
        # Maximum of a subset of affine response utilities per seat, minus exact EV sum.
        def envelope(p,t): return max((1-t)*a+t*b for a,b in witnesses[p].values())
        return envelope(0,y)+envelope(1,x)-sum(weights(x)[i]*weights(y)[j]*v for (i,j),v in int_corners.items())
    int_corners={(int(i),int(j)):v for (i,j),v in corners.items()}
    def knots(p,a,b):
        # Splitting at *all* pairs of line intersections includes every envelope kink.
        out={a,b}; lines=list(witnesses[p].values())
        for i,(u,v) in enumerate(lines):
            for h,k in lines[:i]:
                den=(v-u)-(k-h)
                if den:
                    t=(h-u)/den
                    if a<t<b: out.add(t)
        return out
    boxes=[(0.,1.,0.,1.)]; splits=0
    while True:
        stop(); lower, at, which=min((value(x,y),(x,y),box) for box in boxes for x,y in product(knots(1,*box[:2]),knots(0,*box[2:])))
        evaluate(*at); upper, best=min((sum(v['gain_bb']),k) for k,v in evaluated.items()); lower=max(0.,lower-1e-9)
        require(lower<=upper+1e-10,'bounds inverted')
        if lower>target or upper<=target or splits==1024: break
        a,b,c,d=which; mx,my=(a+b)/2,(c+d)/2; evaluate(mx,my); boxes.remove(which)
        boxes.extend((u,v,w,z) for u,v in [(a,mx),(mx,b)] for w,z in [(c,my),(my,d)]); splits+=1
    construction=perf_counter()-start; checked,stock,digest=replay(m,policy(*best),folder,native,cfg,ref)
    require(abs(sum(checked['gain_bb'])-upper)<1e-10, 'delivered upper mismatch')
    return {'case':case,'lower_sum_bb':lower,'upper_sum_bb':upper,'target_sum_bb':target,'latest_sum_bb':latest,'decision':'excluded' if lower>target else ('achieved' if upper<=target else 'unresolved'),'early_weights':best,'best':checked,'lower_planes_by_responding_seat':witnesses,'ev_sums_bb_xy':[[corners[x,y] for y in (0,1)] for x in (0,1)],'cover_boxes':boxes,'subdivisions':splits,'full_scores':len(evaluated),'roundoff_allowance_bb':1e-9,'acquisition':acq,'construction_seconds':construction,'stock_replay':stock,'solution_file_sha256':digest,'game':ref['export_sha256'],'peak_python_bytes':native.python_peak()}


def main(worker):
    for key in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS','RAYON_NUM_THREADS'): os.environ[key]='1'
    stop()
    if sys.argv[1]=='--child':
        previous.set_limits(2); print(json.dumps(worker(sys.argv[2],Path(sys.argv[3])),allow_nan=False)); return
    p=argparse.ArgumentParser(); p.add_argument('scratch',type=Path); p.add_argument('output',type=Path); a=p.parse_args()
    a.scratch.mkdir(parents=True,exist_ok=False); result={}
    for case in ('near-cap','strong'):
        stop(); f=a.scratch/case; f.mkdir(); t=perf_counter()
        r=json.loads(subprocess.check_output([sys.executable,'-B',sys.argv[0],'--child',case,str(f)],timeout=180)); r['process_to_checked_answer_exit_s']=perf_counter()-t
        result[case]=r; print(case,r['decision'],r['lower_sum_bb'],r['upper_sum_bb'],r['process_to_checked_answer_exit_s'])
    previous.emit(a.output,result)


if __name__=='__main__': main(run)
