"""Check an interrupted job's second-pass replay and exact segment boundaries on g3."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import blake3

from screen import checksum,FIXTURES
from bit_compare import result


def check(binary,tmp,accelerated=False):
    source=FIXTURES/'g3.toml'
    def run(name,variables,error=None):
        root=tmp/name;root.mkdir();run=root/'run'
        with (root/'log').open('wb')as f:
            code=subprocess.call([binary,'solve',source,'--out',run,'--threads','2'],stdout=f,stderr=subprocess.STDOUT,
                                 env=dict(os.environ,**variables,LARGE_TELEMETRY=str(root)))
        log=(root/'log').read_text(encoding='utf8',errors='replace')
        if error:
            if code==0 or error not in log or 'COMPUTE 'in log:raise ValueError(log[-800:])
            return
        if code:raise ValueError(log[-1200:])
        if variables and list(root.glob('1-*.json')):raise ValueError('unnecessary pass 1')
        if not (run/'solution.mwsol').is_file()or not(run/'run.json').is_file():raise ValueError('missing final solution')
        stats=[json.loads(line[8:])for line in log.splitlines()if line.startswith('COMPUTE ')]
        checks=[json.loads(line[8:])for line in log.splitlines()if line.startswith('QUALITY ')]
        quality={}
        for r in checks:
            if r['phase']==2:
                r['eval'].pop('evaluation_seconds');quality[r['t']]=r['eval']
        return [r['t']for r in stats if r['phase']==2],quality
    normal,full=run('normal',{});profile=tmp/'normal/run/pass1.profile.json'
    env=dict(TRIAL_PROFILE=str(profile),TRIAL_CONFIG_HASH=json.loads((profile.parent/'manifest.json').read_bytes())['configHash'],
             TRIAL_PROFILE_HASH=blake3.blake3(profile.read_bytes()).hexdigest(),TRIAL_STOP='2',
             TRIAL_STATE=str(tmp/'half/run/checkpoint.mwckpt'))
    reference='normal'
    rejected=['wrong profile hash','existing destination']
    if accelerated:
        run('plain',env,'paired acceleration required')
        env.update(TRIAL_PRIME='1',TRIAL_DELTA='1')
        run('prime-only',dict(env,TRIAL_DELTA='0'),'paired acceleration required')
        reference='paired'
        normal,full=run(reference,dict(env,TRIAL_STATE=str(tmp/reference/'run/checkpoint.mwckpt'),TRIAL_STOP='4'))
        rejected+=['no acceleration','partial acceleration','wrong paired state']
    x,left=run('half',env)
    run('overwrite',env,'refusing to replace a state')
    end=dict(env,TRIAL_STATE=str(tmp/'end/run/checkpoint.mwckpt'),TRIAL_STOP='4',TRIAL_PREVIOUS=env['TRIAL_STATE'])
    run('wrong',dict(end,TRIAL_PROFILE_HASH='0'*64),'trial profile mismatch')
    if accelerated:
        marker=Path(env['TRIAL_STATE']).with_suffix('.prime-shallow')
        saved=marker.read_bytes()
        marker.write_bytes(bytes(32))
        run('different',end,'wrong paired state')
        marker.write_bytes(saved)
    y,right=run('end',end)
    if normal!=[1,2,3,4]or x!=[1,2]or y!=[3,4]or left|right!=full:raise ValueError('iteration or grade mismatch')
    for name,file in [('half','2-1.json'),('end','2-4.json')]:
        if checksum(tmp/name/file)!=checksum(tmp/reference/file):raise ValueError('profile mismatch')
    before,_=result(tmp/reference);after,_=result(tmp/'end')
    for key in ('iteration','header','pf','hu','regression','tables','actions','action_bytes'):
        if before[key]!=after[key]:raise ValueError('state mismatch: '+key)
    return dict(binary=checksum(binary),input=checksum(source),profile=checksum(profile),segments=[x,y],
                quality=full,final=after,rejected=rejected)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__);p.add_argument('binary',type=Path);p.add_argument('out',type=Path)
    p.add_argument('--accelerated',action='store_true');a=p.parse_args()
    with TemporaryDirectory(dir=a.out.parent)as folder:doc=check(a.binary,Path(folder),a.accelerated)
    with a.out.open('x',encoding='utf8')as f:json.dump(doc,f,allow_nan=False);f.write('\n')
    print('SEGMENTED_VERIFIED',doc['segments'],doc['final']['action_bytes'])
