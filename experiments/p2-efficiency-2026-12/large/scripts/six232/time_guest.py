"""Measure phase-two sweeps, not provisioning, refresh, evaluation or checkpoint I/O."""
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess as sp
import time


def digest(p):
    with Path(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()


def main():
    print('BENCH START',flush=True)
    here=Path.cwd()
    run=Path('/dev/shm/bench')
    env=dict(os.environ,SOLVERS_CACHE_DIR=str(here/'cache'),SIX_MONITOR=str(here/'monitor'),
             SIX_CKPT_EVERY='250',SIX_SNAPSHOT_EVERY='1')
    cpu=next(line.split(':',1)[1].strip() for line in Path('/proc/cpuinfo').read_text().splitlines() if line.startswith('model name'))
    threads=len(os.sched_getaffinity(0))
    config=here/'bench.toml'
    config.write_bytes(config.read_bytes().replace(b'threads = 32',f'threads = {threads}'.encode()))
    resources=json.loads(sp.check_output(['./solvers','validate','bench.toml','--resources','--format','json','--show-effective'],env=env))['resources']
    if resources['nodes']!=5719 or not resources['withinLimit']:raise ValueError(resources)
    samples=[]
    with sp.Popen(['./solvers','solve','bench.toml','--out',run],env=env,stdout=sp.PIPE,stderr=sp.STDOUT,text=True) as proc:
        try:
            for line in proc.stdout:
                print(line.strip()[:240],flush=True)
                if not line.startswith('SIX_PROGRESS 2 '):continue
                _,_,it,secs=line.split();it=int(it)
                if it!=len(samples):raise ValueError('nonconsecutive phase-two sweeps')
                samples.append(float(secs))
                if it==10:break
            else:raise ValueError('solver stopped before measurement')
        finally:
            if proc.poll() is None:proc.kill()
            proc.wait()
    dt=[round(samples[i]-samples[i-1],6) for i in range(3,11)]
    if min(dt)<=0:raise ValueError('invalid elapsed seconds')
    path=here/'monitor'
    for i in range(1,11):
        if (path/f'feedback-{i}.bin').stat().st_size!=966342*16:raise ValueError('missing training feedback')
    result=dict(cpu=cpu,measured_at=int(time.time()),seconds=dt,median=statistics.median(dt),
                mean=statistics.mean(dt),config=digest('bench.toml'),binary=digest('solvers'),
                range10=digest(path/'range-10.bin'),tree=digest(path/'tree.json'),nodes=resources['nodes'])
    print('RESULT '+json.dumps(result),flush=True)


if __name__=='__main__':main()
