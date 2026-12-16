"""Minimize one certified opposing-response plane over every legal policy of one seat."""
from fractions import Fraction as F
import json
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
sys.path.insert(0,str(BASE/'hand-hull-lp-20261122'))
sys.path.insert(0,str(BASE/'river-rake-certificate-20261122'))
from certificate import check, digest, Original


def load(p): return json.loads(p.read_bytes())
def stop(): check(not (BASE.parents[1]/'runs/p1-continuation/stop').exists(),'stopped')
def emit(p,v): p.write_text(json.dumps(v,separators=(',',':'),allow_nan=False)+'\n',encoding='utf8')


def solve(case,hero,folder):
    import numpy as np
    from hull import Hull, dot, normalize, policy_rows, ratios
    start = perf_counter(); stop(); inputs = BASE/'continuous-hull-20261122/inputs'/case
    game = load(inputs/'stock-export.json'); source = load(BASE/'raked-cross-time-20261122/results-windows.json')[case]
    targets = load(inputs/'acquire.stdout.json')['targets']; late = targets[-1]['policy']
    check(digest(game)==source['source_game_sha256'] and digest(late)==source['stages'][-1]['policy_sha256'],'source mismatch')
    cap = {'near-cap':330,'strong':1500}[case]; model = Original(game,{'cap_chips':cap,'when':'flop_dealt','percent':5},np)
    h = Hull(model,late,late,hero); o = 1-hero
    old = load(BASE/'hand-hull-lp-20261122/results-windows.json')[case][str(hero)]['certificate']; check(F(*old['fraction_exact_latest'])==h.latest,'latest value mismatch')
    witness = {}
    for i, node in h.runs.items():
        if node.get('actor')==o:
            m = old['opposite_response_action_masses'][str(i)]
            cols = [normalize(tuple(max(F(0),F(x)) for x in v),fallback) for v,fallback in zip(zip(*m,strict=True),zip(*h.late[i],strict=True),strict=True)]
            witness[i] = tuple(zip(*cols,strict=True))
    wr = h.realize(witness,o); chosen = dict(h.late)
    def minimum(i):
        stop()
        if i in h.leaves:
            _,opp,total = h.leaves[i]; return [dot(a,wr[i])-dot(b,h.other[i]) for a,b in zip(opp,total,strict=True)]
        rows = [minimum(j) for j in h.runs[i]['children']]; cols = list(zip(*rows,strict=True))
        if h.runs[i]['actor']==o: return list(map(sum,cols))
        best = [min(range(len(v)),key=v.__getitem__) for v in cols]
        chosen[i] = tuple(tuple(F(j==a) for a in best) for j in range(len(rows)))
        return [v[a] for v,a in zip(cols,best,strict=True)]
    val = (h.hero_br+dot(h.weights[hero],minimum(0)))/h.divisor
    # Evaluate this minimizer in sequence form independently of the backward selection.
    x = h.realize(chosen,hero); total = h.hand_values(x,h.other,2); candidate = h.objective(x,total)
    check(val==(h.hero_br+sum(h.hand_values(x,wr,1))-sum(total))/h.divisor and val<=candidate,'infeasible lower plane')
    low = max(F(0),val); upper = min(F(*old['fraction_exact_upper']),candidate); target=h.latest/2; check(low<=upper,'invalid interval')
    path=folder/f'{case}-{hero}.json'; policy = policy_rows(chosen); emit(path,{'source':digest(game),'policy':policy}); saved=load(path); check(saved['policy']==policy,'policy readback failed'); metrics=model.score(saved['policy']);check(abs(sum(metrics['gain_bb'])-float(candidate))<1e-10,'unrestricted original responses disagree')
    return {'case':case,'free_seat':hero,'game':digest(game),'latest_policy':digest(late),'candidate_policy':digest(policy),'witness_plane_bb':float(val),'lower_exact':ratios(low),'target_bb':float(target),'upper_bb':float(upper),'minimizer_gain_sum_bb':float(candidate),'minimizer_original_metrics':metrics,'verdict':'excluded' if low>target else 'candidate' if upper<=target else 'unresolved','through_readback_and_audit_s':perf_counter()-start}


def bench(folder,out):
    import psutil
    sys.path.insert(0,str(BASE/'joint-domain-20261122')); from delivery import Native
    psutil.Process().cpu_affinity([4]); folder.mkdir(parents=True,exist_ok=False); native=Native(None,folder); rows=[]
    for case in ('near-cap','strong'):
        for h in (0,1):
            stop(); at=perf_counter()
            with subprocess.Popen([sys.executable,'-B',__file__,'child',case,str(h),str(folder)],stdout=subprocess.PIPE) as p:
                try:
                    raw=p.communicate(timeout=45)[0]; wall=perf_counter()-at; peak=native.peak(int(p._handle)); check(p.returncode==0 and peak,'worker failed')
                finally:
                    if p.poll() is None: p.kill(); p.wait()
            v=json.loads(raw); rows.append({**v,'wall_s':wall,'peak_bytes':peak}); print(case,h,v['witness_plane_bb'],v['upper_bb'],v['verdict'])
    emit(out,rows)


if __name__=='__main__':
    for key in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS'): os.environ[key]='1'
    stop()
    if sys.argv[1]=='child': print(json.dumps(solve(sys.argv[2],int(sys.argv[3]),Path(sys.argv[4]))))
    else: bench(Path(sys.argv[1]),Path(sys.argv[2]))
