"""Compare cold final-pass inputs against replay using the same lab binary."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from screen import checksum, FIXTURES


def solve(args, name, cache, expect):
    with tempfile.TemporaryDirectory(dir=args.dest) as directory:
        path=Path(directory)
        env=dict(os.environ,REPLAY_PHASE=str(cache.resolve()),LARGE_TELEMETRY=str(path.resolve()))
        start=time.perf_counter()
        cmd=[args.binary,'solve',FIXTURES/(name+'.toml'),'--out',path/'run','--threads','2']
        proc=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,env=env)
        seconds=time.perf_counter()-start
        text=proc.stdout.decode('utf-8',errors='replace')
        if expect=='reject':
            if (not proc.returncode or 'incompatible handoff or corrupt data' not in text
                    or 'COMPUTE ' in text or (path/'run'/'solution.mwsol').exists()):
                raise ValueError(text[-700:])
            return 'rejected before training'
        if proc.returncode or 'HANDOFF '+expect not in text:
            raise ValueError(text[-700:])
        out=path/'run'
        if not (out/'solution.mwsol').is_file():
            raise ValueError('missing final solution')
        evals={}
        for line in text.splitlines():
            if line.startswith('QUALITY '):
                rec=json.loads(line[8:])
                if rec['phase']==2:
                    ev=rec['eval'];ev.pop('evaluation_seconds')
                    evals[rec['t']]=hashlib.sha256(json.dumps(ev,sort_keys=True).encode()).hexdigest()
        profiles={f.name:checksum(f)for f in path.glob('2-*.json')}
        if not profiles or len(evals)<2 or bool(list(path.glob('1-*.json')))!=(expect=='stored'):
            raise ValueError('unexpected pass execution')
        return dict(wall=seconds,results=dict(profile=checksum(out/'pass1.profile.json'),final=profiles,quality=evals))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path)
    p.add_argument('dest',type=Path)
    args=p.parse_args()
    args.dest.mkdir(parents=True,exist_ok=False)
    results=dict(binary=checksum(args.binary),threads=2,cases=[])
    for name in ['g3','g4c','g4i']:
        cache=args.dest/(name+'.handoff')
        cold=solve(args,name,cache,'stored')
        replay=solve(args,name,cache,'hit')
        if cold['results']!=replay['results']:
            raise ValueError('change to pass input, final profile or non-time evaluation')
        results['cases'].append(dict(game=name,config=checksum(FIXTURES/(name+'.toml')),
                                    cold=cold['wall'],replay=replay['wall'],bytes=cache.stat().st_size,
                                    **cold['results']))
        print('REPLAY',name,cold['wall'],replay['wall'],cache.stat().st_size,flush=True)
    test=args.dest/'g3.handoff'
    results['mismatch']=solve(args,'g4c',test,'reject')
    bad=bytearray(test.read_bytes());bad[-1]^=1
    other=args.dest/'corrupted.handoff'
    other.write_bytes(bad)
    results['corruption']=solve(args,'g3',other,'reject')
    (args.dest/'handoff.json').write_text(json.dumps(results,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print('REJECTED',results['mismatch'],results['corruption'],flush=True)


if __name__=='__main__':
    main()
