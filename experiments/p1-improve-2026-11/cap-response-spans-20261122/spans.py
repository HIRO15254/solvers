"""Exact values across a discrete affine-payoff segment when endpoint full responses agree."""
import argparse
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
from time import perf_counter

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.with_name('joint-domain-20261122')))
from delivery import Box, CAPS, Native, Settlement, geometry, partition, previous, require, stop


def evaluate(box,witness):
    np=box.np; m=box.model; signatures=[]; metrics=[]
    for p in (0,1):
        def walk(i,reach):
            if i in m.bb:
                mat=m.bb[i][p]; v=(mat if p==0 else mat.T)@reach; return v,v
            n=m.nodes[i]; mine=n['actor']==p; probs=box.probs[i]
            ev,br=zip(*(walk(j,reach if mine else reach*a) for j,a in zip(n['children'],probs,strict=True)),strict=True)
            if not mine: return np.sum(ev,axis=0),np.sum(br,axis=0)
            if witness: signatures.append(np.argmax(br,axis=0).tobytes())
            return np.sum(ev*probs,axis=0),np.max(br,axis=0)
        ev,br=walk(0,m.weights[1-p]); metrics.extend(float(v@m.weights[p]/m.normalizer+m.offset[p]) for v in (ev,br))
    return metrics,tuple(signatures)


def deliver(arm,path):
    box=Box(); settle=Settlement(box); m=box.model; memo={}; values={}; spans=[]
    def sample(c):
        if c not in memo:
            stop(); settle.activate(c); memo[c]=evaluate(box,arm=='span'); values[c]=memo[c][0]
        return memo[c]
    def fill(a,b):
        lo,ra=sample(a); hi,rb=sample(b)
        if b-a<=2: return
        if ra==rb:
            spans.append([a,b]);
            for c in range(a+2,b,2):
                t=(c-a)/(b-a); values[c]=[(1-t)*l+t*h for l,h in zip(lo,hi,strict=True)]
        else:
            c=a+2*((b-a)//4);fill(a,c);fill(c,b)
    if arm=='span':
        for a,b in partition(box)[1]: fill(a,b)
    else:
        for c in CAPS: sample(c)
    result=[]
    for c in CAPS:
        a,b,d,e=values[c]; gains=[b-a,e-d]; result.append([c,[a,d],[b,e],gains,sum(gains)*50/m.pot<=.05])
    pack={'game':box.model.report['export_sha256'],'policy':box.policy,'answers':result};previous.emit(path,pack);require(json.loads(path.read_bytes())==pack,'bad answer readback')
    return {'direct':sorted(memo),'spans':spans,'bytes':path.stat().st_size}


def bench(audit,scratch):
    box=Box(); expected={}; native=Native(None,scratch); pairs=[]; maxerr=0.
    for c in CAPS:
        stop(); g=json.loads((audit/f'export-c{c}-w16-16.stdout.json').read_bytes())['game']; require(geometry(g)==geometry(box.game) and g['root_ranges']==box.game['root_ranges'],'different game')
        m=previous.Original(g,{**box.rake,'cap_chips':c},box.np); expected[c]=m.score(box.policy)
    for i in range(4):
        pair={}
        for arm in (('direct','span') if i%2==0 else ('span','direct')):
            stop(); path=scratch/f'{i}-{arm}.json'; t=perf_counter()
            with subprocess.Popen([sys.executable,'-B',__file__,'--child',arm,str(path)],stdout=subprocess.PIPE) as proc:
                try:
                    data=proc.communicate(timeout=60)[0];require(proc.returncode==0,'delivery failed'); wall=perf_counter()-t; peak=native.peak(int(proc._handle));require(peak and peak>0,'no high-water counter')
                finally:
                    if proc.poll() is None: proc.kill();proc.wait()
            pair[arm]={**json.loads(data),'wall_s':wall,'peak_bytes':peak,'artifact_sha256':previous.sha(path)}
            pack=json.loads(path.read_bytes()); require(pack['policy']==box.policy and pack['game']==box.model.report['export_sha256'] and [r[0] for r in pack['answers']]==list(CAPS),'wrong payload')
            for c,ev,br,gains,ok in pack['answers']:
                ref=expected[c]; err=max(abs(v-w) for k,vs in [('ev_bb',ev),('br_bb',br),('gain_bb',gains)] for v,w in zip(vs,ref[k],strict=True));require(err<1e-10 and ok==(ref['half_nashconv_pct_pot']<=.05),'invalid interpolated value');maxerr=max(maxerr,err)
        pairs.append(pair)
    measured=pairs[1:]; wall=statistics.median(r['span']['wall_s']/r['direct']['wall_s'] for r in measured); peak=max(r['span']['peak_bytes'] for r in measured)/max(r['direct']['peak_bytes'] for r in measured)
    return {'source_game_sha256':box.model.report['export_sha256'],'policy_sha256':box.digest,'trials_warm_first':pairs,'wall_ratio':wall,'peak_ratio':peak,'passed':wall<=.90 and peak<=1.10,'max_error_bb':maxerr,'exact_reference':expected}


if __name__=='__main__':
    for k in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS','RAYON_NUM_THREADS'): os.environ[k]='1'
    stop()
    if sys.argv[1]=='--child':
        previous.set_limits(2);print(json.dumps(deliver(sys.argv[2],Path(sys.argv[3]))))
    else:
        p=argparse.ArgumentParser();p.add_argument('audit',type=Path);p.add_argument('scratch',type=Path);p.add_argument('output',type=Path);a=p.parse_args();a.scratch.mkdir(parents=True,exist_ok=False);r=bench(a.audit,a.scratch);previous.emit(a.output,r);print(r['passed'],r['wall_ratio'],r['peak_ratio'],len(r['trials_warm_first'][-1]['span']['direct']),r['max_error_bb'])
