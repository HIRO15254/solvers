"""Factor the evaluation of independent realized-policy mixtures in a nonconstant-sum river."""
import argparse
from itertools import product
import json
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.with_name('river-support-repair-20261122')))
from repair_trial import Native, authenticate, previous, read, require, stop

ALPHA=(0.,1/256,1/64,1/16,1/4,1.)


def decoded(m, early, late):
    a,b=m.columns(early),m.columns(late); np=m.np
    rows={v:{} for v in ALPHA}
    def walk(i,x,y):
        if i not in a:return
        n=m.nodes[i];p=n['actor']; ar=a[i]*x[p];br=b[i]*y[p]
        for v in ALPHA:
            den=v*x[p]+(1-v)*y[p];num=v*ar+(1-v)*br
            pol=np.divide(num,den,out=b[i].copy(),where=den>0)
            require(np.max(np.abs(pol*den-num))<1e-12,'inconsistent own realization')
            rows[v][i]={'node':i,'probabilities':pol.clip(0.,1.).ravel().tolist()}
        for k,child in enumerate(n['children']):
            nx=list(x);ny=list(y);nx[p]=ar[k];ny[p]=br[k];walk(child,nx,ny)
    root=[np.ones(d) for d in m.dims];walk(0,root,root)
    return lambda v,w:[rows[(v,w)[n['actor']]][i] for i,n in enumerate(m.nodes) if 'actor' in n]


def run(case,folder):
    start=perf_counter(); frozen,old,bridge=authenticate(); import numpy as np
    rec=frozen['cases'][case]['game']; cfg=old/case/'stock.toml'; game=read(old/case/'stock-export.json')
    require(previous.digest(game)==rec['export_sha256'] and previous.sha(cfg)==rec['config_sha256'],'wrong game input')
    m=previous.Original(game,rec['configured_rake'],np); require(len(m.totals)>1,'not varying total')
    native=Native(bridge,folder);acq=native.run('acquire','cfr',cfg);stages=acq.pop('targets')
    require([s['target_pct_pot'] for s in stages]==[.1,.001] and all(s['hit_native_stop'] for s in stages) and stages[0]['iterations']<stages[1]['iterations'] and acq['compatibility_hash']==rec['compatibility_hash'],'wrong checkpoints or game')
    policies=[s.pop('policy') for s in stages]
    for s,policy in zip(stages,policies,strict=True):
        s['policy_sha256']=previous.digest(policy);m.crosscheck(m.score(policy),s['metrics'])
    t=perf_counter();profile=decoded(m,*policies);vertices={(v,w):m.score(profile(v,w)) for v,w in product((0.,1.),repeat=2)}
    # A diagonal full score supplies each seat's BR to the corresponding opponent mixture.
    br={v:(vertices[v,v] if (v,v) in vertices else m.score(profile(v,v)))['br_bb'] for v in ALPHA}
    predictions={}
    for v,w in product(ALPHA,repeat=2):
        e=sum((v if i else 1-v)*(w if j else 1-w)*np.array(s['ev_bb']) for (i,j),s in vertices.items())
        b=np.array([br[w][0],br[v][1]]);g=b-e
        predictions[v,w]={'ev_bb':e.tolist(),'br_bb':b.tolist(),'gain_bb':g.tolist(),'half_nashconv_pct_pot':float(g.sum()*50/m.pot)}
    best=min(predictions,key=lambda k:predictions[k]['half_nashconv_pct_pot']); selection=perf_counter()-t
    path=folder/'selected.json';previous.emit(path,{'policy':profile(*best),'compatibility_hash':rec['compatibility_hash']})
    require(read(path)['policy']==profile(*best),'delivery readback mismatch')
    score=native.run('replay','score',cfg,path);require(score['iterations']==0 and score['compatibility_hash']==rec['compatibility_hash'],'wrong replay')
    loaded=score.pop('policy');m.crosscheck(m.score(loaded),score['metrics']);m.crosscheck(predictions[best],score['metrics'])
    checked=perf_counter()-start;error=0.;rows=[]
    for k,pred in predictions.items():
        stop();full=m.score(profile(*k));delta=max(abs(float(x)-y) for key in ('ev_bb','br_bb','gain_bb') for x,y in zip(pred[key],full[key],strict=True))
        require(delta<=1e-10,'bilinear EV or opponent-only BR mismatch');error=max(error,delta);rows.append({'early_weights':k,'prediction':pred,'direct':full})
    ratio=predictions[best]['half_nashconv_pct_pot']/predictions[0.,0.]['half_nashconv_pct_pot']
    return {'case':case,'config_sha256':previous.sha(cfg),'source_game_sha256':rec['export_sha256'],'stock_source':frozen['source']['source_revision'],'bridge_sha256':previous.sha(bridge),'acquisition':acq,'stages':stages,'selection_s':selection,'selected_early_weights':best,'selected_file_sha256':previous.sha(path),'selected_native_replay':score,'ratio_to_latest':ratio,'passes_quality':ratio<=.5,'max_prediction_error_bb':error,'start_auth_through_checked_delivery_s':checked,'audit_inclusive_s':perf_counter()-start,'python_peak_bytes_separate_from_native':native.python_peak(),'rows':rows}


if __name__=='__main__':
    for key in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS','RAYON_NUM_THREADS'):os.environ[key]='1'
    stop()
    if sys.argv[1]=='--child':
        previous.set_limits(4);print(json.dumps(run(sys.argv[2],Path(sys.argv[3])),allow_nan=False))
    else:
        p=argparse.ArgumentParser(description=__doc__);p.add_argument('scratch',type=Path);p.add_argument('output',type=Path);args=p.parse_args()
        args.scratch.mkdir(parents=True,exist_ok=False);res={}
        for case in ('near-cap','strong'):
            stop();folder=args.scratch/case;folder.mkdir();start=perf_counter()
            r=json.loads(subprocess.check_output([sys.executable,'-B',__file__,'--child',case,str(folder)],timeout=120));r['process_wall_including_validation_exit_receipt_s']=perf_counter()-start;res[case]=r
            print(case,r['selected_early_weights'],r['ratio_to_latest'],r['passes_quality'])
        previous.emit(args.output,res)
