"""In-guest P2 worker. Run on /mnt/large, an encrypted reattachable EBS volume."""
import datetime as dt
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess as sp
import sys
import time
import hashlib
import threading
import tempfile

VOL=Path.cwd()
ROOT=VOL/'active'
SOLVER=VOL/'solvers'
CK=ROOT/'checkpoint.mwckpt'
LIMIT=float(sys.argv[1])
SEGMENT=500
FIRST=500
GOAL=7500
FILES=('run.toml','run.json','manifest.json','progress.jsonl','events.jsonl','solution.mwsol','pass1.profile.json')


def now():return dt.datetime.now(dt.timezone.utc).isoformat()
def persist(path,data):
    tmp=path.with_suffix('.tmp')
    with tmp.open('w') as f:
        json.dump(data,f);f.flush();os.fsync(f.fileno())
    tmp.replace(path)
    fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)


def digest(path):
    with path.open('rb')as f:return hashlib.file_digest(f,'sha256').hexdigest()


def status(**values):
    live.update(values,utc=now());persist(VOL/'worker.json',live)


def checkpoint(phase,t):
    assert CK.stat().st_size>8*1024**3
    # Retain this complete inode while the solver creates its next temporary file.
    # The checkpoint embeds the pass-one profile and checksums the full state.
    tmp=VOL/'latest.new';tmp.unlink(missing_ok=True);os.link(CK,tmp);tmp.replace(VOL/'latest.mwckpt');tmp.unlink(missing_ok=True)
    ts=now();proof=dict(utc=ts,phase=phase,t=t,bytes=CK.stat().st_size)
    persist(VOL/'last-save.json',proof)
    status(checkpoint=ts,saved_phase=phase,saved_t=t)
    print('SAVED',phase,t,proof['bytes'],flush=True)


def publish(n):
    out=VOL/f'part{n}-run'
    if out.exists():return
    tmp=VOL/f'export-{n}'
    tmp.mkdir(exist_ok=True)
    for filename in FILES:shutil.copyfile(ROOT/filename,tmp/filename)
    r=json.loads((tmp/'run.json').read_bytes())
    assert r['iterations']==n+FIRST and r['pass1Iterations']==FIRST and len(r['evaluation']['seats'])==6
    persist(tmp/'proof.json',{f:digest(tmp/f) for f in FILES})
    os.sync();tmp.rename(out);os.sync()
    print('READY',n,r['evaluation']['nash_conv']/6,flush=True)
    status(completed=sorted(set(live['completed']+[n])))


def upload(end):
    return sp.Popen([sys.executable,'trace_batch.py',str(end)])


def finish_upload(job,end):
    if job.wait()!=0:
        raise RuntimeError(f'failed to archive traces at {end}; retain EBS')
    status(traced=end)


def cancelled(code):
    if code==0:return False
    if code==130 and json.loads((ROOT/'manifest.json').read_bytes())['completion']=='cancelled':
        saved=json.loads((VOL/'last-save.json').read_bytes())
        if CK.samefile(VOL/'latest.mwckpt') and (saved['phase'],saved['t'])==(live['phase'],live['t']):
            return True
    raise RuntimeError(f'solver exited {code} without a matching committed cancellation')


def segment(n):
    if CK.exists():
        args=['resume',str(ROOT),'--max-iterations',str(n)]
    else:
        assert n==SEGMENT
        if ROOT.exists():ROOT.rename(VOL/f'no-state-{int(time.time())}')
        args=['solve','input.toml','--out',str(ROOT)]
    stop=threading.Event()
    pending=None
    # Use the existing read-only instrumentation. Its output frequency does not
    # change the independent light/formal evaluations or checkpoint cadence.
    env=dict(os.environ,SIX_SNAPSHOT_EVERY='1',SIX_MONITOR=str(VOL/'monitor'),SIX_CKPT_EVERY='250')
    # On recovery the same disk can move between 32- and 64-core hosts.
    args.extend(['--threads',str(len(os.sched_getaffinity(0)))])
    with sp.Popen([SOLVER,*args],stdout=sp.PIPE,stderr=sp.STDOUT,text=True,bufsize=1,env=env)as p:
        def deadline():
            if not stop.wait(max(0,LIMIT-time.time())) and p.poll() is None:p.send_signal(signal.SIGINT)
        threading.Thread(target=deadline,daemon=True).start()
        for line in p.stdout:
            print(line.strip(),flush=True)
            if line.startswith('SIX_PROGRESS '):
                _,phase,t,clock=line.split();phase=int(phase);t=int(t)
                status(phase=phase,t=t,seconds=float(clock),target=FIRST if phase==1 else GOAL)
                if phase==2 and pending and pending[0].poll() is not None:
                    job,end=pending
                    pending=None
                    if job.returncode:
                        status(warning=f'trace upload failed {end}; pausing at checkpoint')
                        p.send_signal(signal.SIGINT)
                    else:finish_upload(job,end)
                if phase==2 and t and t%25==0 and t<=live.get('traced',0):
                    # A Spot rewind can regenerate a block already verified on S3.
                    # Reclaim only the extra samples in that published block.
                    if not (VOL/f'monitor/trace-{t}.json').exists():
                        raise ValueError('missing S3 receipt for replay')
                    sp.run([sys.executable,'trace_batch.py',str(t)],check=True)
                if phase==2 and not pending and not live.get('warning'):
                    end=live.get('traced',0)+25
                    if end<=t:pending=upload(end),end
            elif line.startswith('SIX_SAVE '):
                _,phase,t=line.split();checkpoint(int(phase),int(t))
            elif 'checkpoint save failed' in line:
                status(warning=line.strip()[:180]);p.send_signal(signal.SIGINT)
        stop.set()
        stopped=cancelled(p.wait())
    if pending:finish_upload(*pending)
    if stopped:return None
    run=json.loads((ROOT/'run.json').read_bytes())
    return run['iterations']-run['pass1Iterations'] if (ROOT/'solution.mwsol').exists() else 0


def run():
    assert os.path.ismount(VOL) and (VOL/'owner').exists()
    if (VOL/'last-save.json').exists():
        assert CK.is_file() and CK.stat().st_size>8*1024**3
    # A power cut can leave a partial temporary file. Remove only the solver's orphan staging files.
    if ROOT.exists():
        for tmp in ROOT.glob('.tmp*'):
            if tmp.is_file() and tmp.stat().st_nlink==1:tmp.unlink()
    live.pop('warning',None)
    live.pop('error',None)
    status(state='running',attempt_started=now(),target=GOAL if live['phase']==2 else FIRST)
    for n in range(SEGMENT,GOAL+1,SEGMENT):
        if (VOL/f'part{n}-run').exists():continue
        if time.time()>=LIMIT:break
        completed=segment(n)
        if completed!=n or live.get('warning'):break
        for end in range(live.get('traced',0)+25,n+1,25):
            finish_upload(upload(end),end)
        publish(n)
    os.sync()
    if GOAL not in live['completed']:
        status(state='paused')
        return
    last=json.loads((VOL/'last-save.json').read_bytes())
    assert (last['phase'],last['t'])==(2,GOAL) and CK.samefile(VOL/'latest.mwckpt')
    status(state='verifying',phase=2,t=GOAL)
    # Load this exact state with the production resume path, no extra iterations.
    with tempfile.TemporaryDirectory(dir=VOL) as scratch:
        env=os.environ.copy()
        env.pop('SIX_MONITOR',None)
        sp.run([SOLVER,'resume',ROOT,'--out',Path(scratch)/'check','--max-iterations',str(GOAL)],
               env=env,check=True,timeout=900)
        replay=json.loads((Path(scratch)/'check/run.json').read_bytes())
        saved=json.loads((ROOT/'run.json').read_bytes())
        assert replay['iterations']==saved['iterations']==FIRST+GOAL
        for metric in ('nash_conv','held_nash_conv','seats'):
            assert replay['evaluation'][metric]==saved['evaluation'][metric]
    archive=VOL/'final.zst'
    if not archive.exists():
        tmp=VOL/'final.zst.part'
        sp.run(['zstd','-q','-f','-T4','-1',CK,'-o',tmp],check=True)
        tmp.replace(archive)
    proof=dict(last,sha256=digest(CK),compressed=digest(archive),size=archive.stat().st_size,resume=replay['iterations'])
    persist(VOL/'verified.json',proof)
    os.sync()
    status(state='done',proof=proof)


if __name__=='__main__':
    live=json.loads(Path('worker.json').read_bytes())if Path('worker.json').exists()else dict(phase=1,t=0,first=FIRST,target=FIRST,completed=[],checkpoint=None)
    live['completed']=sorted(int(p.name[4:-4]) for p in VOL.glob('part*-run') if (p/'proof.json').is_file())
    try:run()
    except BaseException as e:
        status(state='error',error=repr(e)[:180]);raise
