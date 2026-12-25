"""Study234 guest: one solver at a time. The 7500 source inode is never edited."""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import statistics
import subprocess as sp
import sys
import time
from urllib.request import urlopen
from trace_batch import batch,store

ROOT=Path.cwd()
CK='checkpoint.mwckpt'
BASE=ROOT/'base'/CK
STATE=ROOT/'worker.json'
FILES=('run.toml','run.json','manifest.json','progress.jsonl','events.jsonl','solution.mwsol','pass1.profile.json')


def persist(path,data):
    tmp=path.with_suffix('.pending')
    with tmp.open('w') as out:
        json.dump(data,out);out.flush();os.fsync(out.fileno())
    tmp.replace(path)
    fd=os.open(path.parent,os.O_DIRECTORY|os.O_RDONLY)
    try:os.fsync(fd)
    finally:os.close(fd)


def update(**kw):
    live.update(kw,utc=dt.datetime.now(dt.timezone.utc).isoformat());persist(STATE,live)


def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()


def restore():
    proof=links['proof'];BASE.parent.mkdir(exist_ok=True)
    if not BASE.exists():
        partial=BASE.with_suffix('.partial');sha=hashlib.sha256()
        with partial.open('wb') as out,sp.Popen(['zstd','-dqc'],stdin=sp.PIPE,stdout=out) as p:
            for part in links['base']:
                with urlopen(part['url'],timeout=90) as response:data=response.read()
                assert len(data)==part['size'] and hashlib.sha256(data).hexdigest()==part['sha256']
                sha.update(data);p.stdin.write(data)
            p.stdin.close();assert p.wait()==0 and sha.hexdigest()==proof['compressed']
            out.flush();os.fsync(out.fileno())
        partial.replace(BASE)
    assert BASE.stat().st_size==proof['bytes'] and digest(BASE)==proof['sha256']
    print('RESTORED',proof['t'],proof['sha256'])


def archive(a,t,ck):
    folder=ROOT/a;receipt=folder/f'proof-{t}.json'
    if receipt.exists():return
    assert ck.stat().st_size>8*1024**3 and not ck.samefile(BASE)
    parts=[];sha=hashlib.sha256();piece=folder/'part.zst'
    with sp.Popen(['zstd','-1','-T2','-qc',ck],stdout=sp.PIPE) as p:
        while data:=p.stdout.read(links['chunk']):
            doc=links['checkpoints'][a][str(t)][len(parts)]
            piece.write_bytes(data);sha.update(data);md5=hashlib.md5(data).hexdigest()
            store(doc,piece,md5)
            parts.append(dict(key=doc['key'],size=len(data),md5=md5,sha256=hashlib.sha256(data).hexdigest()))
        assert p.wait()==0 and parts
    piece.unlink()
    persist(receipt,dict(phase=2,t=t,arm=a,parts=parts,bytes=ck.stat().st_size,sha256=digest(ck),compressed=sha.hexdigest(),size=sum(x['size'] for x in parts)))
    print('ARCHIVED',a,t,len(parts))


def estimate(times,available):
    # Conservative pilot: allow 30% training drift plus 9 formal evaluations,
    # startup, 6 sync/compress/upload passes and additional checkpoint IO.
    seconds=500*1.3*sum(times.values())+9*85+6*270+3*90
    if seconds>available:raise RuntimeError(f'budget gate: {seconds:.0f}s required, {available:.0f}s available')
    return seconds


def solve(a,pilot):
    folder=ROOT/('probe-'+a if pilot else a);active=folder/'active';monitor=folder/'monitor'
    active.mkdir(parents=True,exist_ok=True);monitor.mkdir(exist_ok=True)
    ck=active/CK
    if not ck.exists():os.link(BASE,ck)
    progress=live['arms'][a]
    start=7500 if pilot else progress['saved']
    if start==7750:archive(a,start,ck)
    update(arm=a,state='pilot' if pilot else 'running',t=start,saved_t=start,saved_phase=2)
    env=dict(os.environ,SWITCH_ARM=a,SWITCH_SITES=str(ROOT/'priority.txt'),SIX_CKPT_EVERY='250',SIX_MONITOR=str(monitor),SIX_SNAPSHOT_EVERY='1',SIX_LIGHT_EVERY='10000')
    times=[];clock=time.time()
    cmd=[ROOT/'solvers','resume',ck,'--max-iterations','8000','--threads','32']
    with sp.Popen(cmd,env=env,stdout=sp.PIPE,stderr=sp.STDOUT,text=True,bufsize=1) as p:
        try:
            for line in p.stdout:
                print(a,line.strip())
                if line.startswith('SWITCH_TIME '):
                    _,it,elapsed=line.split()
                    if 7501<=int(it)<=7510:times.append(float(elapsed))
                if line.startswith('SIX_PROGRESS '):
                    _,phase,it,seconds=line.split();t=int(it);assert int(phase)==2 and 7500<=t<=8000
                    if pilot and t==7510:
                        # Disposable pilot directory shares only the immutable input inode.
                        p.kill();p.wait();assert ck.samefile(BASE) and len(times)==10
                        m=statistics.mean(times);assert m>0
                        live['pilot'][a]=dict(seconds=m,usd_iter=m*rate/3600,wall=time.time()-clock,steps=times)
                        update(t=t);shutil.rmtree(folder);return
                    if not pilot and t>7500:
                        if t%25==0:
                            batch(monitor,t,links['traces'][a][str(t)])
                            progress['through']=max(t,progress['through'])
                        progress['t']=t
                    update(t=t)
                if line.startswith('SIX_SAVE '):
                    _,phase,it=line.split();t=int(it);assert int(phase)==2
                    if not pilot and t>7500:
                        assert not ck.samefile(BASE);progress['saved']=t;update(saved_t=t)
                        if t in (7750,8000):
                            # Prevent the next atomic replacement racing the compressor.
                            captured=folder/f'{t}.mwckpt';captured.unlink(missing_ok=True);os.link(ck,captured)
                            archive(a,t,captured);captured.unlink()
                            progress['archived']=t;update()
                if time.time()>=cutoff and p.poll() is None:
                    p.send_signal(signal.SIGINT);raise TimeoutError('study deadline')
            assert p.wait()==0 and not pilot
        finally:
            if p.poll() is None:p.kill()
    complete(a)


def complete(a):
    folder=ROOT/a;active=folder/'active';p=live['arms'][a]
    assert p['through']==p['saved']==8000
    archive(a,8000,active/CK)
    r=json.loads((active/'run.json').read_bytes());assert r['iterations']==8500 and r['pass1Iterations']==500
    for t in (7625,7750,8000):
        e=json.loads((folder/'monitor'/f'eval-{t}.json').read_bytes());assert e['formal'] and e['boards']==1024
    assert r['evaluation']['nash_conv']==e['nash'] and r['evaluation']['held_nash_conv']==e['held']
    persist(active/'proof.json',{n:digest(active/n) for n in FILES})
    p.update(archived=8000,done=True);update();(active/CK).unlink()


def run():
    assert len(os.sched_getaffinity(0))==32 and os.path.ismount(ROOT)
    for a in 'ABC':
        if a not in live['pilot']:solve(a,True)
    if 'estimate' not in live:
        secs=estimate({a:r['seconds'] for a,r in live['pilot'].items()},cutoff-time.time())
        update(estimate=dict(seconds=secs,compute_usd=secs*rate/3600,rate=rate))
    for a,p in live['arms'].items():
        if p.get('done'):continue
        if p['saved']==8000:complete(a)
        else:solve(a,False)
    update(state='done')


if __name__=='__main__':
    assert __debug__
    links=json.loads(Path('upload.json').read_bytes())
    if sys.argv[1]=='restore':restore()
    elif sys.argv[1]=='run':
        cutoff=float(sys.argv[2]);rate=float(sys.argv[3]);assert 0<rate<=.35
        live=json.loads(STATE.read_bytes()) if STATE.exists() else dict(phase=2,pilot={},arms={a:dict(t=7500,saved=7500,through=7500,archived=7500) for a in 'ABC'})
        try:run()
        except Exception as exc:
            update(state='error',error=type(exc).__name__);raise
