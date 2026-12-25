"""Exercise a trusted checkpoint once per evaluation seed, with multiple PF policies."""
import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile

from screen import checksum, FIXTURES


def grade(binary,run,profiles,extra=()):
    env=dict(os.environ,PANEL_PF=os.pathsep.join(str(p.resolve())for p in profiles))
    res=subprocess.run([binary,'evaluate',run,*extra],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    if res.returncode:
        raise ValueError(res.stderr.decode(errors='replace')[-1000:])
    rows=[json.loads(r[6:])for r in res.stderr.splitlines()if r.startswith(b'PANEL ')]
    if [r['id']for r in rows]!=list(range(1+len(profiles))):
        raise ValueError('incomplete panel output')
    return [r['evaluation']for r in rows]


def gap(d,e):
    fields=['nash_conv','held_nash_conv','auxiliary_nash_conv','auxiliary_held_nash_conv']
    errors=[abs(d[k]-e[k])for k in fields]
    for a,b in zip(d['seats'],e['seats'],strict=True):
        if a.keys()!=b.keys() or a['seat']!=b['seat']:
            raise ValueError('different seat order or fields')
        errors.extend(abs(a[k]-b[k])for k in a if isinstance(a[k],float))
    if not all(math.isfinite(x)for x in errors):
        raise ValueError('nonfinite replay')
    return max(errors)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path)
    p.add_argument('sampler',type=Path)
    p.add_argument('dest',type=Path)
    a=p.parse_args()
    a.dest.mkdir(parents=True,exist_ok=False)
    doc=dict(binary=checksum(a.binary),sampler=checksum(a.sampler),cases=[])
    for name in ['g3','g4c']:
        cfg=FIXTURES/f'{name}.toml'
        with tempfile.TemporaryDirectory(dir=a.dest)as temp:
            root=Path(temp)
            run=root/'run'
            env=dict(os.environ,LARGE_TELEMETRY=str(root))
            res=subprocess.run([a.binary,'solve',cfg,'--out',run,'--threads','2'],env=env,
                               stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
            if res.returncode:
                raise ValueError(res.stderr.decode(errors='replace')[-700:])
            last=[json.loads(r[8:])for r in res.stderr.splitlines()if r.startswith(b'QUALITY ')][-1]
            if last['phase']!=2:
                raise ValueError('need a two-pass fixture')
            t=last['t']
            native=root/f'2-{t}.json'
            start=root/'2-1.json'
            block=root/'tail.json'
            subprocess.run([a.sampler,'--export-window','1',str(t),start,native,block],check=True)
            profs=[native,start,block]
            regular=grade(a.binary,run,profs)
            other=grade(a.binary,run,profs,['--seed','11923','--eval-boards','16'])
            repeat=gap(regular[0],last['eval'])
            replay=max(gap(data[0],data[1])for data in (regular,other))
            if repeat>1e-10 or replay>1e-10 or gap(regular[0],other[0])==0 or any(
                    gap(data[0],item)==0 for data in (regular,other) for item in data[2:]):
                raise ValueError((repeat,replay,'unexpected common evaluation'))
            result=dict(game=name,config=checksum(cfg),t=t,hashes=[checksum(p)for p in profs],
                        initial_error=repeat,replay_error=replay)
            for key,values in [('original',regular),('held_out',other)]:
                result[key]=[dict(conv=e['nash_conv']/len(e['seats']),held=e['held_nash_conv']/len(e['seats']))for e in values]
            bad=root/'bad.json'
            profile=json.loads(start.read_bytes())
            profile['nodes'].pop()
            bad.write_text(json.dumps(profile),encoding='utf-8')
            try:
                grade(a.binary,run,[bad])
            except ValueError as e:
                if 'incomplete decision tree'not in str(e):
                    raise
            else:
                raise ValueError('incomplete policy accepted')
            result['incomplete_rejected']=True
            print('PANEL_VERIFIED',name,t,repeat,replay,flush=True)
            doc['cases'].append(result)
    (a.dest/'panel.json').write_text(json.dumps(doc,indent=2,allow_nan=False)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
