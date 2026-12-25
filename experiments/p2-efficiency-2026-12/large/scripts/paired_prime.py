"""Validate the lab-only second-pass replay before testing another game."""
from argparse import ArgumentParser
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

import blake3

from screen import checksum, FIXTURES


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path)
    p.add_argument('dest',type=Path)
    p.add_argument('--delta',action='store_true',help='also test the combined shallow residual binary')
    a=p.parse_args()
    a.dest.mkdir(parents=True,exist_ok=False)
    fixture=FIXTURES/'g3.toml'
    results=dict(binary=checksum(a.binary),game=checksum(fixture))
    with tempfile.TemporaryDirectory(dir=a.dest)as temp:
        root=Path(temp)
        profile=root/'normal/run/pass1.profile.json'
        def case(label,env,expected=None):
            work=root/label
            work.mkdir()
            log=work/'log.txt'
            with log.open('wb')as output:
                proc=subprocess.run([a.binary,'solve',fixture,'--out',work/'run','--threads','2'],
                                    env=dict(os.environ,**env,LARGE_TELEMETRY=str(work)),
                                    stdout=output,stderr=subprocess.STDOUT)
            text=log.read_text(encoding='utf-8',errors='replace')
            if expected:
                if not proc.returncode or expected not in text or 'COMPUTE ' in text:
                    raise ValueError(text[-800:])
                results[label]=expected
                return
            if proc.returncode:
                raise ValueError(text[-800:])
            if label!='normal' and ((work/'run/checkpoint.mwckpt').exists() or list(work.glob('1-*.json'))):
                raise ValueError('unexpected storage or first-pass work')
            if ('PRIMED 1' in text)!=(label in ('seed3','combined')):
                raise ValueError('unexpected prior switch')
            evals={}
            for line in text.splitlines():
                if line.startswith('QUALITY '):
                    r=json.loads(line[8:])
                    if r['phase']==2:
                        value=r['eval']
                        value.pop('evaluation_seconds')
                        evals[r['t']]=hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()
            profiles={f.name:checksum(f)for f in work.glob('2-*.json')}
            if not (work/'run/solution.mwsol').is_file() or not profiles or len(evals)<2:
                raise ValueError('incomplete output')
            results[label]=dict(profile=checksum(work/'run/pass1.profile.json'),decisions=profiles,evaluations=evals)
            print('PAIRED',label,len(profiles),len(evals),flush=True)
        case('normal',{})
        key=json.loads((root/'normal/run/manifest.json').read_bytes())['configHash']
        env=dict(TRIAL_CONFIG_HASH=key,TRIAL_PROFILE=str(profile),TRIAL_STOP='4',
                 TRIAL_PROFILE_HASH=blake3.blake3(profile.read_bytes()).hexdigest())
        case('replay',env)
        if results['normal']!=results['replay']:
            raise ValueError('control mismatch')
        case('seed3',dict(env,TRIAL_PRIME='1',TRIAL_STOP='2'))
        x,y=results['normal'],results['seed3']
        if x['profile']!=y['profile'] or x['evaluations'][0]!=y['evaluations'][0] or x['evaluations'][2]==y['evaluations'][2] or max(y['evaluations'])!=2:
            raise ValueError('incorrect paired trajectory')
        if a.delta:
            case('combined',dict(env,TRIAL_PRIME='1',TRIAL_DELTA='1',TRIAL_STOP='2'))
            z=results['combined']
            if x['profile']!=z['profile'] or x['evaluations'][0]!=z['evaluations'][0] or z['evaluations'][2]==y['evaluations'][2]:
                raise ValueError('unexpected combined trajectory')
        case('mismatch',dict(env,TRIAL_CONFIG_HASH='0'*64),'trial configuration mismatch')
        case('corrupted',dict(env,TRIAL_PROFILE_HASH='0'*64),'trial profile mismatch')
    (a.dest/'paired-prime.json').write_text(json.dumps(results,indent=2)+'\n',encoding='utf-8')
    print('PAIRED_VERIFIED',flush=True)


if __name__=='__main__':
    main()
