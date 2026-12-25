"""Run two uninstrumented release solvers. Compare saved strategy rows, values and all graded seats."""
from argparse import ArgumentParser
import hashlib
import json
import os
from pathlib import Path
import subprocess
from time import perf_counter
import tomllib

import psutil

from active_rows import fixture
from holdout_transfer import CASES
from ordered_train import load,write
from screen import checksum


PLANS={'3a':(3,13800,'AB'),'3b':(3,13810,'BA'),'4a':(4,13900,'BA'),'4b':(4,13910,'AB'),
       'river':(3,14401,'AB'),'early':(3,14402,'BA'),'none':(3,14403,'AB')}


def make(key):
    seats,seed,_=PLANS[key]
    standard=key[0].isdigit()
    text=fixture(seats,8 if standard else 4,32 if standard else 4,16,2,seed,game=CASES[f'N{seats}'][0],large=standard)
    if standard:
        return text
    streets={'river':'river','early':'flop,turn','none':'none'}[key]
    text=(text.replace('low_spr_levels = "2.5:2"','low_spr_levels = "none"')
              .replace('opponent_levels = "flop,turn,river"',f'opponent_levels = "{streets}"'))
    if key=='river':
        text=text.replace('levels = 4','levels = 3')
    if key=='early':
        text=text.replace('reach = "current"','reach = "average"')
    leaves=tomllib.loads(text)['solver']['leaves']
    if (leaves['opponent_levels'],leaves['levels'],leaves['reach'])!=(streets,3 if key=='river' else 4,'average' if key=='early' else 'current'):
        raise ValueError('unexpected edge fixture')
    return text


def solve(binary,cfg,dest):
    if psutil.virtual_memory().available<8*2**30:
        raise RuntimeError('memory reserve reached')
    log=dest.with_suffix('.log')
    env=dict(os.environ,RAYON_NUM_THREADS='3')
    with log.open('xb') as out:
        start=perf_counter()
        child=subprocess.run([binary,'solve',cfg,'--out',dest,'--threads','3'],env=env,stdout=out,stderr=subprocess.STDOUT)
        elapsed=perf_counter()-start
    if child.returncode:
        raise RuntimeError(log.read_text(encoding='utf-8',errors='replace')[-1500:])
    write(dest.with_suffix('.json'),dict(binary=checksum(binary),wall=elapsed,config=checksum(cfg)))


def inspect(reader,folder,cfg,binary):
    run=load(folder/'run.json')
    t=load(folder.with_suffix('.json'))
    if t['config']!=checksum(cfg) or t['binary']!=checksum(binary):
        raise ValueError('incorrect input or solver')
    params=tomllib.loads(cfg.read_text(encoding='utf-8'))
    s=params['solver']
    ev=run['evaluation']
    seats=params['table']['players']
    if (run['status']!='max-iterations' or run['pass1Iterations']!=s['leaves']['first_pass_iterations'] or
            run['iterations']!=run['pass1Iterations']+s['stop']['max_iterations'] or len(ev['seats'])!=seats or
            run['utilityUnit']!='BB' or abs(sum(v['gain'] for v in ev['seats'])-ev['nash_conv'])>1e-9):
        raise ValueError('incomplete solver run')
    with subprocess.Popen([reader,folder/'solution.mwsol'],stdout=subprocess.PIPE) as proc:
        header=json.loads(next(proc.stdout))
        digest=hashlib.sha256()
        count=values=0
        for line in proc.stdout:
            digest.update(line)
            path,actor,actions,pot,probs,prices=json.loads(line)
            if len(probs)!=169 or len(prices)!=169 or not all(len(p)==len(actions) for p in probs):
                raise ValueError('incomplete strategy')
            values+=sum(len(row) for row in prices)
            count+=1
        if proc.wait() or not values or count!=header['count'] or header['iterations']!=run['iterations'] or header['hash']!=run['configHash']:
            raise ValueError('missing output or mismatched solution')
    progress=[json.loads(line) for line in (folder/'progress.jsonl').read_bytes().splitlines() if line]
    for row in progress:
        row.pop('elapsed_secs')
    if not progress or progress[-1]['iteration']!=run['iterations']:
        raise ValueError('missing final evaluation')
    seconds=ev.pop('evaluation_seconds')
    history=hashlib.sha256(json.dumps(progress,sort_keys=True,allow_nan=False).encode()).hexdigest()
    proof=dict(header=header,solution=digest.hexdigest(),values=values,evaluation=ev,history=history,
               first=checksum(folder/'pass1.profile.json'),conv=ev['nash_conv']/seats,held=ev['held_nash_conv']/seats)
    return proof,dict(wall=t['wall'],reported=run['wallSecs'],evaluation=seconds)


def compare(a,c):
    root=a.study/'study144'/c
    cfg=root/'input.toml'
    text=make(c)
    if not a.saved:
        root.mkdir(parents=True)
        cfg.write_text(text,encoding='utf-8',newline='\n')
    if cfg.read_bytes()!=text.encode():
        raise ValueError('changed configuration')
    bins={'A':a.base,'B':a.fast}
    hashes={k:checksum(v) for k,v in bins.items()}
    if hashes['A']==hashes['B']:
        raise ValueError('expected two release binaries')
    seats,seed,order=PLANS[c]
    proof=None
    timings={}
    for k in order:
        dest=root/k
        if not a.saved:
            solve(bins[k],cfg,dest)
        evidence,timings[k]=inspect(a.reader,dest,cfg,bins[k])
        print('RELEASE_RUN',c,k,timings[k],flush=True)
        if proof is not None and evidence!=proof:
            raise ValueError(('solver output changed',c,[f for f in evidence if evidence[f]!=proof[f]]))
        proof=evidence
    delta=100*(timings['B']['wall']/timings['A']['wall']-1)
    print('RELEASE_MATCH',c,proof['header']['count'],proof['values'],proof['conv'],proof['held'],delta,flush=True)
    write(a.records/f'release-packed-{c}.json',dict(case=c,seed=seed,seats=seats,order=order,threads=3,
          binaries=hashes,config=checksum(cfg),proof=proof,time=timings,delta=delta))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('base','fast','reader','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('cases',nargs='+',choices=PLANS)
    p.add_argument('--saved',action='store_true')
    args=p.parse_args()
    for c in args.cases:
        compare(args,c)
