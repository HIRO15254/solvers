"""Restore the missing first 11 of 32 iterations only. Existing final PF and prices stay read-only."""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
import os
import subprocess

import numpy as np

from bank_replay import replay
from ordered_train import inputs,load,write
from policy_curve import prepare
from screen import checksum
from six_effect import ESTIMATORS,KEYS,parse,summarize
from split_forward import WEIGHTS,estimate,mass
from transfer_scores import cohort


def capture(binary,source,root,t):
    config=source/'input.toml'
    if (checksum(config)!=t['config'] or (t['steps'],t['first'],t['boards'],t['seats'],t['threads'])!=(32,4,2,6,3) or
            t['mode']!='single' or t['arm']!='seed3+shallow'):
        raise ValueError('wrong prefix settings')
    root.mkdir(parents=True)
    env=dict(os.environ,PROBE_SEED=str(t['seed']),PROBE_EVAL_SEED=str(t['eval_seed']),PROBE_ARM=t['arm'],
             PROBE_DIR=str(root),PROBE_ENDPOINT_ONLY='1',RAYON_NUM_THREADS='3',SYNC_MODE='single',
             SYNC_WINDOW=str(t['window']),SYNC_VARIANT=t['variant'],SYNC_PLANES='1',SYNC_MATCH='1')
    for k in ('SYNC_SECONDS','SYNC_COMPLETE','SYNC_COMPARE','SYNC_INITIAL'):
        env.pop(k,None)
    start=perf_counter()
    tables=[]
    with TemporaryDirectory(dir=root) as tmp,(root/'prefix.log').open('w',encoding='utf-8') as log:
        run=Path(tmp)/'run'
        env['FIRST_PROFILE']=str(run/'pass1.profile.json')
        cmd=[binary,'solve',config,'--out',run,'--threads','3']
        # The research program flushes pf-cut.json before SPLIT_CAPTURE. Stop
        # only the subprocess we own, before computing unused later iterations.
        with subprocess.Popen(cmd,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,encoding='utf-8') as process:
            for line in process.stdout:
                log.write(line)
                if line.startswith('TABLE '):
                    tables.append(line.split()[:-1])
                if line.startswith('SPLIT_CAPTURE '):
                    process.terminate()
                    process.wait(timeout=10)
                    _,step,entries,seconds=line.split()
                    break
            else:
                raise RuntimeError('failed to reach prefix; see prefix.log')
        if checksum(Path(env['FIRST_PROFILE']))!=t['prefix'] or checksum(root/'prefix-4.json')!=t['prefix']:
            raise ValueError('first pass changed')
    expected=[line.split()[:-1] for line in t['tables'] if int(line.split()[2])<=11]
    if tables!=expected or int(step)!=11 or int(entries)<1 or float(seconds)<=0:
        raise ValueError('wrong prefix or different table refreshes')
    evidence=dict(seed=t['seed'],binary=checksum(binary),trial=checksum(source/'trial.json'),config=t['config'],prefix=t['prefix'],
                  tables=tables,entries=int(entries),steps=int(step),capture=float(seconds),elapsed=perf_counter()-start,
                  cut=checksum(root/'pf-cut.json'))
    write(root/'capture.json',evidence)
    print('SIX_PREFIX',t['seed'],evidence['elapsed'],evidence['capture'],tables,flush=True)


def transform(folder,base,record):
    start=perf_counter()
    prefix=load(folder/'pf-cut.json')
    final=load(base)
    p,u,_=prepare(prefix)
    r,w,_=prepare(final)
    actors={tuple(row['path']):row['actor'] for row in final['nodes']}
    if len(actors)!=4635:
        raise ValueError('wrong game')
    first=forced=entries=0
    peak=error=drift=0.
    ratio=mass(11)/mass(32)
    before=perf_counter()
    for left,node in zip(prefix['nodes'],final['nodes'],strict=True):
        if any(left[k]!=node[k] for k in ('actor','path','actions')):
            raise ValueError('different paths or actions')
        k=tuple(node['path'])
        initial=all(actors[k[:j]]!=actors[k] for j in range(len(k)))
        _,q,e=estimate(p[k],r[k],u[k]/WEIGHTS,w[k]/WEIGHTS,ratio,initial)
        first+=initial and q.shape[1]>1
        forced+=initial and q.shape[1]==1
        entries+=q.size
        error=max(error,e)
        peak=max(peak,float(abs(q-r[k]).max()))
        if initial:
            drift=max(drift,float(abs(WEIGHTS@(q-r[k])).max()))
        node['probabilities']=q.tolist()
    compute=perf_counter()-before
    if (first,forced)!=(97,22) or entries!=record['entries'] or error>1e-10 or drift>1e-9 or peak<=0:
        raise ValueError('inconsistent phases or initial mass')
    dest=folder/'first.json'
    write(dest,final)
    elapsed=perf_counter()-start
    prepare(load(dest))
    result=dict(record,output=checksum(dest),regular=checksum(base),reconstruction=error,drift=drift,
                max_change=peak,initial=first,forced=forced,compute=compute,transform_wall=elapsed)
    write(folder/'profile.json',result)
    print('SIX_CONSENSUS',record['seed'],compute,elapsed,error,drift,peak,flush=True)


def run(a):
    src=a.study/'study69/G'
    bank=a.study/'study114/base/bank'
    root=a.study/'study165'
    fp=a.records/'six-exchange.json'
    ref=load(fp)
    evaluator=ref['bank']
    if (evaluator['binary']!=checksum(a.replay) or evaluator['eval_boards']!=24 or evaluator['seed']!=1623 or
            ref['seeds']!=[71400,71510] or any(checksum(bank/k)!=v for k,v in evaluator['sha256'].items())):
        raise ValueError('different evaluation bank')
    fixed=[cohort(src/g/'pf-all.json','raise-to:3') for g in 'ab']
    panel=[]
    records=[]
    for i,g in enumerate('ab'):
        if g not in a.learners:
            continue
        folder=root/g
        source=src/g
        base=source/'pf-all.json'
        prior=load(source/'trial.json')
        if (prior['seed']!=1603+10*i or inputs(source)!=inputs(bank) or
                checksum(base)!=ref['training'][i]['base'] or checksum(base)!=checksum(source/'32.json')):
            raise ValueError('wrong endpoint')
        if a.stage=='prefix':
            capture(a.binary,source,folder,prior)
        record=load(folder/'capture.json')
        if (record['binary']!=checksum(a.binary) or record['trial']!=checksum(source/'trial.json') or
                record['cut']!=checksum(folder/'pf-cut.json') or record['prefix']!=prior['prefix']):
            raise ValueError('changed prefix')
        if a.stage in ('prefix','make'):
            transform(folder,base,record)
            continue
        result=load(folder/'profile.json')
        candidate=folder/'first.json'
        if (any(result[k]!=v for k,v in record.items()) or checksum(candidate)!=result['output'] or checksum(base)!=result['regular']):
            raise ValueError('different candidate')
        draw=ref['seeds'][i]
        if a.stage=='grade':
            write(folder/'prices.json',replay(a.replay,a.cache,bank,folder/'prices',[candidate],seed=draw))
        item=ref['data'][i]
        item.update(parse(folder/'prices',folder/'prices.json',dict(evaluator,eval_seed=draw),fixed,i,{'first':result['output']}))
        for est in ESTIMATORS:
            for x,y in zip(item['first'],item['all'],strict=True):
                for k in ('weight','classes'):
                    if {str(s):v[k] for s,v in x[est]['seat'].items()}!={s:v[k] for s,v in y[est]['seat'].items()}:
                        raise ValueError('fixed hands changed')
            old,new=[summarize([item],est,k) for k in ('all','first')]
            print('SIX_SCORE',g,est,*[round(new[k]-old[k],7) for k in KEYS],flush=True)
        records.append(dict(result,evaluation=load(folder/'prices.json')['wall']))
        panel.append(item)
    if a.stage=='saved' and a.learners=='ab':
        summary={k:{v:summarize(panel,k,v) for v in ('all','both','overlay','first')} for k in ESTIMATORS}
        if any(summary[k][v]!=r for k,s in ref['summary'].items() for v,r in s.items()):
            raise ValueError('different previous estimates')
        write(a.records/'split-six.json',dict(training=records,source=checksum(fp),bank=evaluator,seeds=ref['seeds'],data=panel,summary=summary))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','replay','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('prefix','make','grade','saved'))
    p.add_argument('--learners',choices=('a','b','ab'),default='ab')
    run(p.parse_args())
