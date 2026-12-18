"""Final conditional local comparison. Run at repo root, one process per arm per trial."""
import hashlib
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
from time import perf_counter

BASE = Path.cwd()/'experiments/p1-improve-2026-11'
ROOT = Path.cwd()
STOP = ROOT/'runs/p1-continuation/stop'
sys.path.insert(0,str(BASE/'river-support-repair-20261122'))
from repair_trial import Native, authenticate, previous

def stop():
    if STOP.exists(): raise InterruptedError('continuation stopped')

def read(path): return json.loads(path.read_bytes())

def put(path, obj):
    with path.open('x',encoding='utf8',newline='\n') as f:
        json.dump(obj,f,separators=(',',':'),allow_nan=False); f.write('\n')

def arm(case, seat, method, goal, direct, folder, fit_command):
    stop(); folder.mkdir(); cfg=ROOT/'runs/p1-river-rake-certificate-win'/case/'stock.toml'
    frozen,_,bridge=authenticate(); source=frozen['cases'][case]['game']; assert previous.sha(cfg)==source['config_sha256']
    ident=source['compatibility_hash']; counter=Native(bridge,folder); stages=[]
    def run(name, cmd, need_json=True):
        stop(); t=perf_counter(); path=folder/(name+'.stdout.json')
        with path.open('xb') as out, (folder/(name+'.stderr')).open('xb') as err, subprocess.Popen(cmd,stdout=out,stderr=err) as proc:
            try:
                while proc.poll() is None:
                    stop()
                    if perf_counter()-t>180: raise TimeoutError(name)
                    try: proc.wait(timeout=.05)
                    except subprocess.TimeoutExpired: pass
                assert proc.returncode==0,(name,folder,proc.returncode)
                peak=counter.peak(int(proc._handle)); assert peak
            finally:
                if proc.poll() is None: proc.kill();proc.wait()
        data=read(path) if need_json else None
        stages.append({'stage':name,'wall_s':perf_counter()-t,'process_peak_working_set_bytes':peak}); return data
    t=perf_counter(); policy_path=folder/'candidate.json'; iters=None
    if method=='direct':
        os.environ['P1_DIRECT_PCT']=str(goal)
        raw=run('direct',[direct,'cfr',cfg]); assert raw['compatibility_hash']==ident
        stage,=raw['targets']; iters=stage['iterations']; assert stage['target_pct_pot']==goal
        put(policy_path,{'compatibility_hash':ident,'policy':stage['policy']})
    else:
        exp=run('export',[bridge,'export',cfg]); assert exp['compatibility_hash']==ident
        put(folder/'stock-export.json',exp['game']); assert previous.digest(exp['game'])==source['export_sha256']
        acq=run('acquire',[bridge,'cfr',cfg]); assert acq['compatibility_hash']==ident
        latest=acq['targets'][-1]; assert latest['hit_native_stop'] and latest['target_pct_pot']==.001
        iters=latest['iterations']
        policy_path=folder/'fitted'/'candidate.json'
        args=[a.format(case=case,seat=seat,folder=str(folder),python=sys.executable) for a in fit_command]
        run('fit',args,False)
    replay=run('replay',[bridge,'score',cfg,policy_path]); assert replay['compatibility_hash']==ident and replay['iterations']==0
    path=folder/'answer.json'; answer={k:replay[k] for k in ('compatibility_hash','policy','metrics')};put(path,answer)
    decoded=read(path); assert decoded==answer; wall=perf_counter()-t
    return {'case':case,'seat':seat,'arm':method,'target_pct':goal,'wall_s':wall,'iterations':iters,'policy_sha256':previous.digest(decoded['policy']),'answer_bytes':path.stat().st_size,'answer_sha256':previous.sha(path),'metrics':decoded['metrics'],'met_stock_target':decoded['metrics']['half_nashconv_pct_pot']<=goal,'driver_peak_ws_bytes':counter.python_peak(),'stages':stages,'max_worker_peak_ws_bytes':max(s['process_peak_working_set_bytes'] for s in stages)}

def bench(spec,out):
    import psutil
    stop();psutil.Process().cpu_affinity([4]);out.mkdir(); spec=read(spec);rows=[]
    for v in spec['cases']:
        case,seat,goal=v['case'],v['seat'],v['goal_pct']; pairs=[]
        for n in range(4):
            pair={}
            for method in (('direct','fit') if n%2==0 else ('fit','direct')):
                stop(); folder=out/f'{case}-{seat}-{n}-{method}'
                cmd=[sys.executable,'-B',__file__,'child',case,str(seat),method,str(goal),spec['direct'],str(folder),json.dumps(spec['fit_command'])]
                launched=perf_counter()
                pair[method]=json.loads(subprocess.check_output(cmd,timeout=210))
                pair[method]['cold_process_wall_s']=perf_counter()-launched
                assert pair[method]['met_stock_target'] or method=='direct','LP failed the stock threshold on fresh data'
            pairs.append(pair)
        # Independent original-payoff check of the delivered policies, outside the arm clocks.
        import numpy as np
        from certificate import Original
        last=out/f'{case}-{seat}-3-fit'
        model=Original(read(last/'stock-export.json'),{'percent':5,'cap_chips':{'near-cap':330,'strong':1500}[case],'when':'flop_dealt'},np)
        for n,pair in enumerate(pairs):
            for method,r in pair.items():
                ans=read(out/f'{case}-{seat}-{n}-{method}'/'answer.json')
                r['independent']=model.score(ans['policy'])
                model.crosscheck(r['independent'],ans['metrics'])
        ds=[r['direct'] for r in pairs[1:]]; fs=[r['fit'] for r in pairs[1:]]
        rows.append({'case':case,'seat':seat,'pairs_with_warmup':pairs,'median_direct_s':median(r['cold_process_wall_s'] for r in ds),'median_lp_s':median(r['cold_process_wall_s'] for r in fs),'median_paired_wall_ratio':median(f['cold_process_wall_s']/d['cold_process_wall_s'] for f,d in zip(fs,ds,strict=True)),'max_paired_worker_peak_ratio':max(f['max_worker_peak_ws_bytes']/d['max_worker_peak_ws_bytes'] for f,d in zip(fs,ds,strict=True)),'same_native_quality':all(r['met_stock_target'] for r in ds+fs)})
        print(case,seat,rows[-1]['median_paired_wall_ratio'],flush=True)
    put(out/'result.json',{'spec':spec,'rows':rows})

if __name__=='__main__':
    for key in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','RAYON_NUM_THREADS'): os.environ[key]='1'
    if sys.argv[1]=='child':
        case,seat,method,goal,direct,folder,fit=sys.argv[2:]
        print(json.dumps(arm(case,int(seat),method,float(goal),Path(direct),Path(folder),json.loads(fit)),allow_nan=False))
    else: bench(Path(sys.argv[1]),Path(sys.argv[2]).resolve())
