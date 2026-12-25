"""Linux lab controller, pinned tool and input hashes; no machine API calls.

Run from a private directory. The supplied output directory must be empty or
contain only earlier segments in the same chain. Does not remove run results.
The only temporary large file rotated here is the prior RAM-backed state.
"""
from argparse import ArgumentParser
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys


def sha(path):
    with path.open('rb')as f:return hashlib.file_digest(f,'sha256').hexdigest()


def solve(a,prior,t,info,proof):
    label=f'part{t}';out=Path(label+'-run');state=a.states/f'{label}.mwckpt';work=a.profiles
    if out.exists()or state.exists():raise ValueError('will not overwrite a run')
    previous=a.states/f'part{prior}.mwckpt'
    env=dict(os.environ,TRIAL_CONFIG_HASH=info['config_hash'],TRIAL_PROFILE_HASH=info['profile_hash'],
             TRIAL_PROFILE='pass1.profile.json',TRIAL_STOP=str(t),TRIAL_STATE=str(state),
             MALLOC_ARENA_MAX='8',LARGE_TELEMETRY=str(work))
    if prior:
        if not previous.is_file()or previous.is_symlink():raise ValueError('missing prior state')
        env['TRIAL_PREVIOUS']=str(previous)
    elif 'TRIAL_PREVIOUS'in env:raise ValueError('unexpected state')
    n=prior;ref=[];grade=None
    with Path(label+'.log').open('x',encoding='utf8',buffering=1) as log:
        cmd=['/usr/bin/time','-v','-o',label+'.time','./impact','solve','steady.toml','--out',str(out),'--threads',str(a.threads)]
        with subprocess.Popen(cmd,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,
                              encoding='utf8',start_new_session=True)as p:
            try:
                for line in p.stdout:
                    log.write(line);sys.stdout.write(line);sys.stdout.flush()
                    if line.startswith('QUALITY '):
                        grade=json.loads(line[8:]);continue
                    if not line.startswith('COMPUTE '):continue
                    r=json.loads(line[8:]);n+=1
                    if r['t']!=n or r['phase']!=2 or r['target']!=t:raise ValueError('unexpected pass boundary')
                    if n==prior+1 and prior:
                        # Reading and authentication have succeeded, a new iteration
                        # has run, and only this controller owns this scratch file.
                        previous.unlink();print('RELEASED',prior,flush=True)
                    if r['save']:ref.append(n)
                    # Telemetry is printed just before atomic profile publication.
                    # At the next iteration boundary the earlier save must exist.
                    if ref and ref[0]<n:verify(ref.pop(0),work,proof)
            except BaseException:
                if p.poll()is None:os.killpg(p.pid,signal.SIGINT)
                raise
            status=p.wait()
    for i in ref:verify(i,work,proof)
    files=['pass1.profile.json','manifest.json','progress.jsonl','run.json','run.toml','events.jsonl','solution.mwsol']
    if status or n!=t or not state.is_file()or not grade or grade['t']!=n or grade['phase']!=2:
        raise ValueError(f'unfinished segment: exit={status} iteration={n}')
    if sha(out/files[0])!=info['sha256'][files[0]]:raise ValueError('changed first-pass file')
    if json.loads((out/'manifest.json').read_bytes())['configHash']!=info['config_hash']:
        raise ValueError('changed output configuration')
    report=''.join(f'{sha(out/f)}  {f}\n'for f in files)
    with (out/'hashes.sha256').open('x',encoding='ascii')as f:f.write(report)
    print('SEGMENT_DONE',n,state.stat().st_size,flush=True)


def verify(n,work,proof):
    found=sha(work/f'2-{n}.json');known=proof.get(str(n))
    if known and found!=known:raise ValueError(f'profile mismatch at {n}')
    print('PROFILE_OK',n,found,'matched'if known else 'new',flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__);p.add_argument('states',type=Path);p.add_argument('profiles',type=Path)
    p.add_argument('limits',nargs='+',type=int);p.add_argument('--after',type=int,default=0)
    p.add_argument('--threads',type=int,default=96);a=p.parse_args()
    if not a.states.is_dir()or a.states.is_symlink()or a.states.stat().st_uid!=os.getuid()or a.states.stat().st_mode&0o077:
        raise ValueError('expected dedicated private scratch directory')
    if not a.profiles.is_dir()or a.threads<1:raise ValueError('missing output directory or bad thread count')
    info=json.loads(Path('identity.json').read_bytes());proof=json.loads(Path('references.json').read_bytes())
    subprocess.run(['sha256sum','--check','--quiet','input.sha256'],check=True)
    last=a.after
    for t in a.limits:
        if t<=last or t not in info['stop']:raise ValueError('unknown segment boundary')
        if Path('STOP').exists():break
        solve(a,last,t,info,proof);last=t
