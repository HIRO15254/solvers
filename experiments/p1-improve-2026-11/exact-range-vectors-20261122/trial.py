"""Exact per-hand optional caching on a fixed cap, policy, geometry and opponent range."""
import argparse
from itertools import product
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
from time import perf_counter

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.with_name('joint-domain-20261122')))
from delivery import Box, Native, Settlement, previous, require, stop

CAPS=(329,378)


def coords(work):
    return product(range(17),repeat=2) if work=='grid' else ((i,i) for i in range(17))


def vectors(box, seat, opponent):
    np=box.np; m=box.model
    def walk(i,reach):
        if i in m.bb:
            mat=m.bb[i][seat]; v=(mat if seat==0 else mat.T)@reach
            return v,v
        n=m.nodes[i]; mine=n['actor']==seat; actions=box.probs[i]
        ev,br=zip(*(walk(child,reach if mine else reach*p) for p,child in zip(actions,n['children'],strict=True)),strict=True)
        return (np.sum(actions*ev,axis=0), np.max(br,axis=0)) if mine else (np.sum(ev,axis=0),np.sum(br,axis=0))
    return walk(0,opponent)


def deliver(arm,work,path):
    box=Box(); settle=Settlement(box); records=[]; visits=0
    for cap in CAPS:
        settle.activate(cap); cache={}
        for w in coords(work):
            stop(); weights=box.weights(w); mass=float(weights[0]@box.allowed@weights[1]); metrics=[]
            for p in (0,1):
                key=(p,w[1-p])  # only this index varies on that opponent's fixed range
                if arm=='reuse' and key in cache:
                    ev,br=cache[key]
                else:
                    ev,br=vectors(box,p,weights[1-p]);visits+=1
                    if arm=='reuse':cache[key]=(ev,br)
                e=float(weights[p]@ev/mass+box.model.offset[p]);b=float(weights[p]@br/mass+box.model.offset[p]);metrics.append([e,b,b-e])
            records.append([cap,list(w),metrics])
    answer={'source':box.model.report['export_sha256'],'policy':box.policy,'rows':records};previous.emit(path,answer)
    require(json.loads(path.read_bytes())==answer,'failed answer readback')
    return {'seat_tree_traversals':visits,'answer_sha256':previous.sha(path),'bytes':path.stat().st_size}


def reference(box, audit):
    result={}
    for cap in CAPS:
        game=json.loads((audit/f'export-c{cap}-w16-16.stdout.json').read_bytes())['game']
        # Independent stock integer utility tensors; do not read candidate columns or terminal maps.
        m=previous.Original(game,{**box.rake,'cap_chips':cap},box.np)
        for w in coords('grid'):
            stop();m.weights=box.weights(w)
            m.normalizer=float(box.np.sum((m.weights[0][:,None]*m.weights[1])[box.allowed.astype(bool)]))
            full=m.score(box.policy)
            result[cap,w]=box.np.array([full[key] for key in ('ev_bb','br_bb','gain_bb')]).T
    return result


def bench(audit,folder):
    box=Box();expected=reference(box,audit);native=Native(None,folder);results={}
    for work in ('diagonal','grid'):
        trials=[];worst=0.
        for i in range(4):
            pair={}
            for arm in (('direct','reuse') if i%2==0 else ('reuse','direct')):
                stop();out=folder/f'{work}-{arm}-{i}.json';start=perf_counter()
                with subprocess.Popen([sys.executable,'-B',__file__,'--child',arm,work,str(out)],stdout=subprocess.PIPE) as proc:
                    try:
                        stdout,_=proc.communicate(timeout=60);require(proc.returncode==0,'failed delivery');r=json.loads(stdout)
                        elapsed=perf_counter()-start;peak=native.peak(int(proc._handle));require(peak and peak>0,'missing peak')
                    finally:
                        if proc.poll() is None:proc.kill();proc.wait()
                pair[arm]={**r,'wall_s':elapsed,'peak_bytes':peak}
                bundle=json.loads(out.read_bytes()); require(bundle['policy']==box.policy and bundle['source']==box.model.report['export_sha256'],'different policy or source')
                require([(c,tuple(w)) for c,w,_ in bundle['rows']]==[(c,w) for c in CAPS for w in coords(work)],'missing or reordered requests')
                for c,w,metrics in bundle['rows']:
                    ref=expected[c,tuple(w)];err=float(box.np.max(box.np.abs(ref-metrics)));require(err<=1e-10,'EV/BR/gain mismatch');worst=max(worst,err)
            require(pair['direct']['answer_sha256']==pair['reuse']['answer_sha256'],'different deliveries');trials.append(pair)
        ratios={k:statistics.median(t['reuse'][k]/t['direct'][k] for t in trials[1:]) for k in ('wall_s','peak_bytes')}
        results[work]={'pairs_warm_first':trials,'median_paired_ratios':ratios,'max_error_bb':worst,'passed':ratios['wall_s']<=.9 and ratios['peak_bytes']<=1.1}
    return {'workloads':results,'policy_sha256':box.digest,'source_export_sha256':box.model.report['export_sha256'],'stock_bridge_sha256':previous.sha(box.bridge),'caps':CAPS,'metrics_order':['ev_bb','br_bb','gain_bb']}


if __name__=='__main__':
    for key in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS','RAYON_NUM_THREADS'):os.environ[key]='1'
    stop()
    if sys.argv[1]=='--child':
        previous.set_limits(4);print(json.dumps(deliver(sys.argv[2],sys.argv[3],Path(sys.argv[4]))))
    else:
        p=argparse.ArgumentParser(description=__doc__);p.add_argument('audit',type=Path);p.add_argument('scratch',type=Path);p.add_argument('output',type=Path);args=p.parse_args()
        args.scratch.mkdir(parents=True,exist_ok=False);result=bench(args.audit,args.scratch);previous.emit(args.output,result)
        for k,r in result['workloads'].items():print(k,r['median_paired_ratios'],r['max_error_bb'],r['passed'])
